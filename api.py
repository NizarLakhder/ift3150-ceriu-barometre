"""L'API du baromètre, en lecture seule : les municipalités, l'état de leur PGA-Eau et les démarches classées.

    python api.py          (http://127.0.0.1:8000 ; la documentation interactive est sur /docs)

Quatre routes : une municipalité par son code, la liste des municipalités filtrée par région, MRC ou état, la
répartition des quatre états, et les démarches classées à la main. Elles lisent la base avec les classes de
barometre/modele/ (SQLModel) et la vue analyses.etat_pga_eau.

La base est celle du chargement : mêmes variables BAROMETRE_HOTE, BAROMETRE_PORT, BAROMETRE_BASE et
BAROMETRE_COMPTE ; le mot de passe vient de pgpass.conf, jamais du code. Les routes ne font que lire, et
chaque connexion s'ouvre en lecture seule par défaut. Ce n'est pas un compte limité à la lecture : pour une
mise en ligne, il faudra en créer un. Les montants sont rendus en texte, pour garder les cents exacts.
"""

import os
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Query
from pydantic import BaseModel
from sqlalchemy import CHAR, URL, BigInteger, Column, Date, Integer, MetaData, Table, Text, func, select
from sqlmodel import Session, create_engine

from barometre.modele.analyses import CLASSEMENT_DEMARCHE, ETAT_DEMARCHE, Demarche
from barometre.modele.organismes import Organisme
from barometre.modele.seao import Dossier
from barometre.modele.territoire import Mrc, Municipalite, Region

# Les quatre états de la vue analyses.etat_pga_eau, avec le mot court que la carte emploie aussi (exporter_carte.py).
ETATS = {"pga": "PGA-Eau repéré dans le SEAO", "liee": "démarche liée repérée dans le SEAO",
         "outil": "outil seulement repéré dans le SEAO", "aucune": "aucune trace dans les exports chargés"}
CODES_ETATS = {libelle: code for code, libelle in ETATS.items()}
# La vue analyses.etat_pga_eau (vues.sql), lue telle quelle. Elle a sa propre MetaData : les classes ne la créent pas.
ETAT_PGA_EAU = Table(
    "etat_pga_eau", MetaData(), Column("code_geographique", CHAR(5)), Column("nom", Text), Column("designation", Text),
    Column("population", Integer), Column("region_code", CHAR(2)), Column("mrc_code", Text),
    Column("nb_dossiers_pga_eau", BigInteger), Column("nb_dossiers_lies", BigInteger), Column("nb_outils", BigInteger),
    Column("derniere_date", Date), Column("etat", Text), schema="analyses")
# Les routes ne font que lire, et chaque connexion s'ouvre en lecture seule par défaut. Ce n'est pas un compte
# limité à la lecture : pour une mise en ligne, il faudra en créer un.
OPTIONS_DE_CONNEXION = {"connect_timeout": 10, "options": "-c default_transaction_read_only=on"}


class EtatMunicipalite(BaseModel):
    """Une municipalité du répertoire et l'état de son PGA-Eau dans les exports chargés (jamais « pas de plan »)."""

    code_geographique: str
    nom: str
    designation: str
    population: int | None
    region_code: str
    mrc_code: str | None
    etat: str                    # pga, liee, outil ou aucune
    etat_libelle: str            # le texte de la vue, comme « aucune trace dans les exports chargés »
    nb_dossiers_pga_eau: int
    nb_dossiers_lies: int
    nb_outils: int
    derniere_date: date | None   # la dernière attribution, à défaut la dernière publication


class DemarcheLue(BaseModel):
    """Une démarche classée à la main dans demarches.csv, avec son organisme et son dossier du SEAO."""

    demarche_id: int
    organisme: str
    code_geographique: str | None  # la municipalité de l'organisme, s'il en est une
    plan: str
    classement: str
    etat: str
    date_attribution: date | None
    date_publication: date | None
    montant: Decimal | None      # montant attribué, recopié de l'avis ; ce n'est pas une dépense payée
    ocid: str | None             # le dossier du SEAO
    lien: str | None
    source: str


class FicheMunicipalite(EtatMunicipalite):
    """Une municipalité, son territoire et ses démarches."""

    region: str
    mrc: str | None
    superficie_km2: Decimal | None
    demarches: list[DemarcheLue]


class PageMunicipalites(BaseModel):
    """Une page de la liste des municipalités : total trouvé, et les municipalités de la page."""

    total: int
    limite: int
    decalage: int
    municipalites: list[EtatMunicipalite]


class NombreParEtat(BaseModel):
    """Le nombre de municipalités dans un état."""

    etat: str
    libelle: str
    nombre: int


def etat_de(ligne):
    """Une ligne de la vue etat_pga_eau, avec le mot court de son état."""
    valeurs = dict(ligne._mapping)
    return {**valeurs, "etat": CODES_ETATS[valeurs["etat"]], "etat_libelle": valeurs["etat"]}


class Depot:
    """Les lectures de l'API, dans une session ouverte en lecture seule."""

    def __init__(self, session):
        self.session = session

    def municipalite(self, code):
        """La fiche d'une municipalité, ou None si son code n'est pas dans le répertoire."""
        ligne = self.session.exec(select(ETAT_PGA_EAU).where(ETAT_PGA_EAU.c.code_geographique == code)).first()
        if ligne is None:
            return None
        municipalite = self.session.get(Municipalite, code)
        mrc = self.session.get(Mrc, municipalite.mrc_code) if municipalite.mrc_code else None
        return {**etat_de(ligne), "region": self.session.get(Region, municipalite.region_code).nom,
                "mrc": mrc.nom if mrc else None, "superficie_km2": municipalite.superficie_km2,
                "demarches": self.demarches(code_geographique=code)}

    def municipalites(self, region=None, mrc=None, etat=None, limite=50, decalage=0):
        """(nombre trouvé, municipalités de la page), dans l'ordre des codes géographiques."""
        requete = select(ETAT_PGA_EAU)
        for colonne, valeur in ((ETAT_PGA_EAU.c.region_code, region), (ETAT_PGA_EAU.c.mrc_code, mrc),
                                (ETAT_PGA_EAU.c.etat, ETATS[etat] if etat else None)):
            if valeur is not None:
                requete = requete.where(colonne == valeur)
        total = self.session.exec(select(func.count()).select_from(requete.subquery())).one()[0]
        lignes = self.session.exec(requete.order_by(ETAT_PGA_EAU.c.code_geographique).limit(limite).offset(decalage)).all()
        return total, [etat_de(ligne) for ligne in lignes]

    def etats(self):
        """Le nombre de municipalités dans chacun des quatre états, même nul. Un état inconnu est une erreur."""
        comptes = dict(self.session.exec(select(ETAT_PGA_EAU.c.etat, func.count()).group_by(ETAT_PGA_EAU.c.etat)).all())
        inconnus = set(comptes) - set(CODES_ETATS)
        if inconnus:
            raise ValueError(f"état inconnu dans analyses.etat_pga_eau : {sorted(inconnus)}")
        return [{"etat": code, "libelle": libelle, "nombre": comptes.get(libelle, 0)} for code, libelle in ETATS.items()]

    def demarches(self, classement=None, etat=None, code_geographique=None):
        """Les démarches classées à la main, dans l'ordre de leur numéro."""
        requete = (select(Demarche, Organisme.nom, Organisme.code_geographique, Dossier.ocid)
                   .join(Organisme, Demarche.organisme_id == Organisme.organisme_id)
                   .outerjoin(Dossier, Demarche.dossier_id == Dossier.dossier_id))
        for colonne, valeur in ((Demarche.classement, classement), (Demarche.etat, etat),
                                (Organisme.code_geographique, code_geographique)):
            if valeur is not None:
                requete = requete.where(colonne == valeur)
        return [{"demarche_id": d.demarche_id, "organisme": nom, "code_geographique": code, "plan": d.plan,
                 "classement": d.classement, "etat": d.etat, "date_attribution": d.date_attribution,
                 "date_publication": d.date_publication, "montant": d.montant, "ocid": ocid, "lien": d.lien,
                 "source": d.source}
                for d, nom, code, ocid in self.session.exec(requete.order_by(Demarche.demarche_id)).all()]


def adresse_de_la_base():
    """L'adresse de la base, sans mot de passe : psycopg le lit dans pgpass.conf."""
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


app = FastAPI(title="API du baromètre CERIU", version="1",
              description="Lecture seule. L'état d'une municipalité vient des démarches repérées dans les exports du SEAO "
                          "chargés : « aucune trace » ne veut pas dire « pas de plan ».")


@app.get("/")
def accueil():
    """Les routes de l'API et sa documentation."""
    return {"documentation": "/docs", "routes": ["/municipalites/{code}", "/municipalites", "/etats", "/demarches"]}


@app.get("/municipalites/{code}", response_model=FicheMunicipalite)
def lire_municipalite(code: str = Path(pattern=r"^\d{5}$", description="code géographique, à cinq chiffres"),
                      depot: Depot = Depends(obtenir_depot)):
    """Une municipalité par son code géographique : territoire, état du PGA-Eau et démarches."""
    fiche = depot.municipalite(code)
    if fiche is None:
        raise HTTPException(status_code=404, detail=f"Aucune municipalité de code {code} dans le répertoire.")
    return fiche


@app.get("/municipalites", response_model=PageMunicipalites)
def lister_municipalites(region: str | None = Query(None, pattern=r"^\d{2}$", description="code de la région, comme 05"),
                         mrc: str | None = Query(None, max_length=10, description="code de la MRC, comme AR790"),
                         etat: Literal[tuple(ETATS)] | None = Query(None, description="pga, liee, outil ou aucune"),
                         limite: int = Query(50, ge=1, le=2000), decalage: int = Query(0, ge=0),
                         depot: Depot = Depends(obtenir_depot)):
    """Les municipalités, filtrées par région, MRC ou état, par pages."""
    total, municipalites = depot.municipalites(region, mrc, etat, limite, decalage)
    return {"total": total, "limite": limite, "decalage": decalage, "municipalites": municipalites}


@app.get("/etats", response_model=list[NombreParEtat])
def repartir_les_etats(depot: Depot = Depends(obtenir_depot)):
    """Le nombre de municipalités dans chacun des quatre états."""
    return depot.etats()


@app.get("/demarches", response_model=list[DemarcheLue])
def lister_demarches(classement: Literal[tuple(CLASSEMENT_DEMARCHE.enums)] | None = None,
                     etat: Literal[tuple(ETAT_DEMARCHE.enums)] | None = None,
                     depot: Depot = Depends(obtenir_depot)):
    """Les démarches classées à la main, filtrées par classement ou par état."""
    return depot.demarches(classement=classement, etat=etat)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
