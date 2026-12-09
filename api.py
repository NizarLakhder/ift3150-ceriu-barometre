"""L'API du baromètre, en lecture seule : trouver une municipalité, lire sa fiche et ses contrats, trouver des
municipalités de taille comparable, en comparer de deux à quatre, et savoir ce que couvrent les données chargées.

    python api.py          (http://127.0.0.1:8000 ; la documentation interactive est sur /docs)

Ici, les routes (leurs adresses, leurs paramètres et leurs codes d'erreur), la connexion à la BD et le lancement.
Chaque route part d'une question qu'un employé municipal, une personne du CERIU ou un citoyen pourrait se poser.
Le reste du code de l'API est dans barometre/ : les lectures dans barometre/bd/requetes/depot.py, les règles de
comparaison dans barometre/api/comparaison.py et les formats de réponse dans barometre/api/reponses.py.

La BD est celle du chargement : mêmes variables BAROMETRE_HOTE, BAROMETRE_PORT, BAROMETRE_BASE et
BAROMETRE_COMPTE ; le mot de passe vient de pgpass.conf, jamais du code. Les routes ne font que lire, et
chaque connexion s'ouvre en lecture seule par défaut. Ce n'est pas un compte limité à la lecture : pour une
mise en ligne, il faudra en créer un et vérifier ses droits. Les montants et les décimaux sont rendus en texte,
pour garder leurs chiffres exacts.
"""

import os
import re
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Query
from sqlalchemy import URL
from sqlmodel import Session, create_engine

from barometre.api.comparaison import (CRITERES, FACTEUR_MAX, FACTEUR_PAR_DEFAUT, LIMITE_MAX, DemandeInvalide,
                                   MunicipalitesIntrouvables, NomsNonResolus, comparables, comparer, resoudre_noms)
from barometre.bd.modele.analyses import CLASSEMENT_DEMARCHE, ETAT_DEMARCHE
from barometre.api.reponses import (Comparables, Comparaison, DemarcheLue, FicheMunicipalite, NombreParEtat, PageContrats,
                                PageMunicipalites, Sources)
from barometre.bd.requetes import contrat_courant, donnees_chargees
from barometre.bd.requetes.depot import Depot
from barometre.bd.requetes.etat_pga_eau import ETATS, RAPPEL

# Les routes ne font que lire, et chaque connexion s'ouvre en lecture seule par défaut. Ce n'est pas un compte
# limité à la lecture : pour une mise en ligne, il faudra en créer un.
OPTIONS_DE_CONNEXION = {"connect_timeout": 10, "options": "-c default_transaction_read_only=on"}
CODE = r"^\d{5}$"        # un code géographique : cinq chiffres
REGION = r"^\d{2}$"      # un code de région : deux chiffres


def adresse_de_la_base():
    """L'adresse de la BD, sans mot de passe : psycopg le lit dans pgpass.conf."""
    return URL.create("postgresql+psycopg", username=os.environ.get("BAROMETRE_COMPTE", "barometre"),
                      host=os.environ.get("BAROMETRE_HOTE", "localhost"),
                      port=int(os.environ.get("BAROMETRE_PORT", "5433")),
                      database=os.environ.get("BAROMETRE_BASE", "barometre"))


_moteur = None


def moteur():
    """Le moteur SQLAlchemy, créé au premier usage : importer api.py n'ouvre aucune connexion."""
    global _moteur
    if _moteur is None:
        _moteur = create_engine(adresse_de_la_base(), connect_args=OPTIONS_DE_CONNEXION, pool_pre_ping=True)
    return _moteur


def obtenir_depot():
    """Un dépôt par requête, avec sa session ; les tests le remplacent par un dépôt simulé."""
    with Session(moteur()) as session:
        yield Depot(session)


def erreur_http(erreur):
    """Une erreur des règles de comparaison, traduite en code HTTP : 404 pour une municipalité introuvable, 422
    pour une demande incohérente ou un nom ambigu (avec les candidates)."""
    if isinstance(erreur, NomsNonResolus):
        return HTTPException(status_code=422 if erreur.ambigus else 404, detail=erreur.detail())
    if isinstance(erreur, MunicipalitesIntrouvables):
        return HTTPException(status_code=404, detail=str(erreur))
    return HTTPException(status_code=422, detail=str(erreur))


app = FastAPI(title="API du baromètre CERIU", version="2",
              description="Lecture seule. L'état d'une municipalité vient des démarches repérées dans les exports du SEAO "
                          "chargés : « aucune trace » ne veut pas dire « pas de plan ». Les comparaisons sont descriptives : "
                          "aucun classement des municipalités.")


@app.get("/")
def accueil():
    """Les routes de l'API et sa documentation."""
    return {"documentation": "/docs",
            "routes": ["/municipalites", "/municipalites/{code}", "/municipalites/{code}/comparables",
                       "/municipalites/{code}/contrats", "/comparaison", "/etats", "/demarches", "/sources"]}


@app.get("/municipalites", response_model=PageMunicipalites)
def lister_municipalites(
        nom: str | None = Query(None, min_length=1, max_length=100,
                                description="une partie du nom, sans tenir compte de la casse ni des accents, comme mascouche"),
        population_min: int | None = Query(None, ge=0, description="population municipale (décrétée) minimale, comprise"),
        population_max: int | None = Query(None, ge=0, description="population municipale (décrétée) maximale, comprise"),
        region: str | None = Query(None, pattern=REGION, description="code de la région, comme 14"),
        mrc: str | None = Query(None, max_length=10, description="code de la MRC, comme AR640"),
        etat: Literal[tuple(ETATS)] | None = Query(None, description="état du repérage : pga, liee, outil ou aucune"),
        limite: int = Query(50, ge=1, le=2000), decalage: int = Query(0, ge=0),
        depot: Depot = Depends(obtenir_depot)):
    """Besoin : « Je travaille à Mascouche ou j'y habite : je connais son nom, pas son code géographique. »

    Les municipalités dont le nom contient le texte donné, filtrées aussi par population municipale, région, MRC
    ou état du repérage, par pages, avec le nombre total trouvé. Chaque résultat donne son code, sa région et sa
    MRC, pour distinguer les homonymes."""
    if nom is not None and not nom.strip():
        raise HTTPException(status_code=422, detail="Le nom cherché est vide.")
    if population_min is not None and population_max is not None and population_min > population_max:
        raise HTTPException(status_code=422, detail=f"population_min ({population_min}) est plus grande que "
                                                    f"population_max ({population_max}).")
    total, municipalites = depot.municipalites(region=region, mrc=mrc, etat=etat, nom=nom, population_min=population_min,
                                               population_max=population_max, limite=limite, decalage=decalage)
    return {"total": total, "limite": limite, "decalage": decalage, "municipalites": municipalites, "rappel": RAPPEL}


@app.get("/municipalites/{code}", response_model=FicheMunicipalite)
def lire_municipalite(code: str = Path(pattern=CODE, description="code géographique, à cinq chiffres"),
                      depot: Depot = Depends(obtenir_depot)):
    """Besoin : « Où en est ma municipalité ? » Sa fiche : territoire, état du PGA-Eau dans les exports chargés et
    démarches classées."""
    fiche = depot.municipalite(code)
    if fiche is None:
        raise HTTPException(status_code=404, detail=f"Aucune municipalité de code {code} dans le répertoire.")
    return {**fiche, "rappel": RAPPEL}


@app.get("/municipalites/{code}/comparables", response_model=Comparables)
def trouver_comparables(
        code: str = Path(pattern=CODE, description="code géographique de la municipalité de départ"),
        critere: Literal[tuple(CRITERES)] = Query(
            description="population_municipale ou population_desservie : obligatoire, jamais remplacé par l'autre"),
        facteur: float = Query(FACTEUR_PAR_DEFAUT, gt=1, le=FACTEUR_MAX,
                               description="2 : de la moitié au double de la valeur de départ"),
        limite: int = Query(10, ge=1, le=LIMITE_MAX, description="municipalités rendues au plus"),
        meme_region: bool = Query(False, description="seulement la région de la municipalité de départ"),
        depot: Depot = Depends(obtenir_depot)):
    """Besoin : « Je cherche des exemples à une échelle comparable à ma municipalité : comparer Mascouche à Montréal
    n'est pas forcément pertinent. »

    Les municipalités dont la population (municipale ou desservie, au choix) est entre la valeur de départ divisée
    par le facteur et multipliée par lui, de la plus proche à la moins proche, puis par code. Règle provisoire, à
    valider avec le CERIU. Sans valeur de départ utilisable, rien n'est calculé, et la réponse dit pourquoi."""
    try:
        return comparables(depot, code, critere, facteur=facteur, limite=limite, meme_region=meme_region)
    except (DemandeInvalide, MunicipalitesIntrouvables) as erreur:
        raise erreur_http(erreur) from erreur


@app.get("/municipalites/{code}/contrats", response_model=PageContrats)
def lister_contrats(code: str = Path(pattern=CODE, description="code géographique, à cinq chiffres"),
                    eau: bool | None = Query(None, description="true : seulement les contrats dont la fiche parle d'eau, "
                                                               "un filet large ; false : les autres"),
                    limite: int = Query(50, ge=1, le=500), decalage: int = Query(0, ge=0),
                    depot: Depot = Depends(obtenir_depot)):
    """Besoin : « J'habite Mascouche : quels contrats ma municipalité a-t-elle publiés, et lesquels touchent l'eau ? »

    Les contrats des organismes de la municipalité, chacun dans sa dernière version, les plus récemment signés
    d'abord : dates, montant et devise, fournisseur, dossier et lien vers l'avis. Un contrat lié à l'eau n'est pas
    un PGA-Eau, et un montant n'est pas une dépense payée."""
    page = depot.contrats(code, eau=eau, limite=limite, decalage=decalage)
    if page is None:
        raise HTTPException(status_code=404, detail=f"Aucune municipalité de code {code} dans le répertoire.")
    return {**page, "limite": limite, "decalage": decalage, "eau": eau, "filtre_eau": contrat_courant.FILTRE_EAU,
            "remarques": list(contrat_courant.REMARQUES), "rappel": RAPPEL}


@app.get("/comparaison", response_model=Comparaison)
def comparer_des_municipalites(
        codes: list[str] | None = Query(None, description="de 2 à 4 codes géographiques : codes=64015&codes=66142"),
        noms: list[str] | None = Query(None, description="ou de 2 à 4 noms exacts, sans tenir compte de la casse ni "
                                                         "des accents : noms=Mascouche&noms=Dollard-des-Ormeaux"),
        depot: Depot = Depends(obtenir_depot)):
    """Besoin : « Au CERIU, je veux comparer plusieurs municipalités ; employé municipal, je veux situer la mienne. »

    De deux à quatre municipalités côte à côte, dans l'ordre demandé : région, MRC, état du repérage, démarches,
    puis la population municipale, la population desservie et la longueur du réseau, chacune avec son unité, son
    année, sa source et le statut de chaque valeur. Par codes ou par noms, jamais les deux. Un nom inconnu donne
    404 ; un nom porté par plusieurs municipalités donne 422, avec les candidates. Aucun classement."""
    if (codes is None) == (noms is None):
        raise HTTPException(status_code=422, detail="Donner soit des codes, soit des noms, et pas les deux.")
    if codes is not None:
        mal_formes = [code for code in codes if not re.fullmatch(CODE, code)]
        if mal_formes:
            raise HTTPException(status_code=422, detail=f"Code géographique mal formé (cinq chiffres) : {', '.join(mal_formes)}.")
    elif any(not nom.strip() for nom in noms):
        raise HTTPException(status_code=422, detail="Un des noms est vide.")
    try:
        return comparer(depot, codes if codes is not None else resoudre_noms(depot, noms))
    except (DemandeInvalide, MunicipalitesIntrouvables, NomsNonResolus) as erreur:
        raise erreur_http(erreur) from erreur


@app.get("/etats", response_model=list[NombreParEtat])
def repartir_les_etats(region: str | None = Query(None, pattern=REGION, description="code de la région, comme 14"),
                       mrc: str | None = Query(None, max_length=10, description="code de la MRC, comme AR640"),
                       depot: Depot = Depends(obtenir_depot)):
    """Besoin : « Au CERIU, combien de municipalités de cette région présentent des traces de démarches dans les
    données chargées ? »

    Le nombre de municipalités dans chacun des quatre états, pour tout le Québec, une région ou une MRC. Pour la
    liste de ces municipalités, voir /municipalites?etat=..."""
    return [{**ligne, "remarque": RAPPEL if ligne["etat"] == "aucune" else None}
            for ligne in depot.etats(region=region, mrc=mrc)]


@app.get("/demarches", response_model=list[DemarcheLue])
def lister_demarches(classement: Literal[tuple(CLASSEMENT_DEMARCHE.enums)] | None = None,
                     etat: Literal[tuple(ETAT_DEMARCHE.enums)] | None = Query(
                         None, description="état de la démarche, comme mandat_attribue : ce n'est pas l'état du "
                                           "repérage d'une municipalité (pga, liee, outil, aucune)"),
                     code_geographique: str | None = Query(None, pattern=CODE,
                                                           description="seulement les démarches de cette municipalité"),
                     depot: Depot = Depends(obtenir_depot)):
    """Besoin : « Au CERIU, quelles démarches ont été repérées et classées, et où en sont-elles ? »

    Les démarches classées à la main, filtrées par classement, par état de la démarche ou par municipalité."""
    return depot.demarches(classement=classement, etat=etat, code_geographique=code_geographique)


@app.get("/sources", response_model=Sources)
def decrire_les_sources(depot: Depot = Depends(obtenir_depot)):
    """Besoin : « Au CERIU, sur quelles données repose cette réponse, et qu'est-ce qui manque ? »

    Les exports du SEAO chargés, avec la période de leurs publications et les dates de leurs fiches, les périodes
    couvertes et manquantes, et les fichiers de référence."""
    return {**depot.sources(), "remarques": list(donnees_chargees.REMARQUES), "rappel": RAPPEL}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
