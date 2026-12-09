"""Les lectures de l'API, dans une session ouverte en lecture seule : chaque méthode du Depot rend des dictionnaires.

Ici, on ne fait que lire : les filtres, les comptes et les pages se font dans la requête. Les routes sont dans
api.py, les formats de réponse dans barometre/api/reponses.py et les règles de comparaison dans
barometre/api/comparaison.py.

Les noms se comparent sans tenir compte de la casse ni des accents, avec lower(unaccent(...)) : unaccent est
une extension de PostgreSQL, créée par barometre/bd/modele/structure.py. Les tests SQLite en déclarent une
équivalente.
"""

from sqlalchemy import func, select

from barometre.bd.modele.analyses import Demarche, FicheClassee
from barometre.bd.modele.organismes import Acheteur, Organisme
from barometre.bd.modele.seao import Dossier, Fiche, Fournisseur
from barometre.bd.modele.territoire import IndicateurEau, Mrc, Municipalite, Region
from barometre.bd.requetes.contrat_courant import CONTRAT_COURANT
from barometre.bd.requetes.etat_pga_eau import ETAT_PGA_EAU, ETATS
from barometre.bd.requetes.donnees_chargees import EXPORTS, FICHIERS_DE_REFERENCE, periodes

# Le texte d'un état, ramené à son mot court (pga, liee, outil ou aucune).
CODES_ETATS = {libelle: code for code, libelle in ETATS.items()}
# Le caractère qui protège %, _ et lui-même dans une recherche par nom : ils y sont pris tels quels.
ECHAPPEMENT = "!"
# Les noms du répertoire n'ont que l'apostrophe droite ; un nom copié d'une page web a souvent la courbe.
APOSTROPHE_COURBE = chr(0x2019)


def nom_normalise(nom):
    """Un nom, ou une colonne de noms, en minuscules et sans accents, dans la requête."""
    return func.lower(func.unaccent(nom))


def texte_tape(texte):
    """Le texte tapé, sans espaces autour et avec l'apostrophe droite des noms du répertoire."""
    return texte.strip().replace(APOSTROPHE_COURBE, "'")


def motif_contenant(texte):
    """Le motif LIKE de « contient ce texte », avec %, _ et ! pris tels quels."""
    for caractere in (ECHAPPEMENT, "%", "_"):
        texte = texte.replace(caractere, ECHAPPEMENT + caractere)
    return f"%{texte}%"


def etat_de(ligne):
    """Une ligne de ETAT_PGA_EAU, avec le mot court de son état et son texte."""
    valeurs = dict(ligne._mapping)
    return {**valeurs, "etat": CODES_ETATS[valeurs["etat"]], "etat_libelle": valeurs["etat"]}


def municipalites_avec_territoire():
    """ETAT_PGA_EAU, avec les noms de la région et de la MRC : une ligne par municipalité du répertoire."""
    return (select(ETAT_PGA_EAU, Region.nom.label("region"), Mrc.nom.label("mrc"))
            .join(Region, Region.code == ETAT_PGA_EAU.c.region_code)
            .outerjoin(Mrc, Mrc.code == ETAT_PGA_EAU.c.mrc_code))


def filtrer_territoire(requete, region=None, mrc=None, etat=None):
    """La requête, réduite à une région, une MRC ou un état de repérage, s'ils sont donnés."""
    for colonne, valeur in ((ETAT_PGA_EAU.c.region_code, region), (ETAT_PGA_EAU.c.mrc_code, mrc),
                            (ETAT_PGA_EAU.c.etat, ETATS[etat] if etat else None)):
        if valeur is not None:
            requete = requete.where(colonne == valeur)
    return requete


class Depot:
    """Les lectures de l'API, dans une session ouverte en lecture seule."""

    def __init__(self, session):
        self.session = session

    def ligne_de(self, code):
        """La ligne de ETAT_PGA_EAU d'une municipalité, avec son territoire, ou None."""
        return self.session.exec(municipalites_avec_territoire()
                                 .where(ETAT_PGA_EAU.c.code_geographique == code)).first()

    def municipalite(self, code):
        """La fiche d'une municipalité, ou None si son code n'est pas dans le répertoire."""
        ligne = self.ligne_de(code)
        if ligne is None:
            return None
        superficie = self.session.exec(select(Municipalite.superficie_km2)
                                       .where(Municipalite.code_geographique == code)).one()[0]
        return {**etat_de(ligne), "superficie_km2": superficie, "demarches": self.demarches(code_geographique=code)}

    def municipalites(self, region=None, mrc=None, etat=None, nom=None, population_min=None, population_max=None,
                      limite=50, decalage=0):
        """(nombre trouvé, municipalités de la page), dans l'ordre des codes géographiques.

        nom garde les municipalités dont le nom contient ce texte ; les bornes de population sont comprises.
        """
        requete = filtrer_territoire(municipalites_avec_territoire(), region, mrc, etat)
        if nom is not None:
            requete = requete.where(nom_normalise(ETAT_PGA_EAU.c.nom)
                                    .like(nom_normalise(motif_contenant(texte_tape(nom))), escape=ECHAPPEMENT))
        if population_min is not None:
            requete = requete.where(ETAT_PGA_EAU.c.population >= population_min)
        if population_max is not None:
            requete = requete.where(ETAT_PGA_EAU.c.population <= population_max)
        total = self.session.exec(select(func.count()).select_from(requete.subquery())).one()[0]
        lignes = self.session.exec(requete.order_by(ETAT_PGA_EAU.c.code_geographique).limit(limite).offset(decalage)).all()
        return total, [etat_de(ligne) for ligne in lignes]

    def etats(self, region=None, mrc=None):
        """Le nombre de municipalités dans chacun des quatre états, même nul, pour tout le Québec ou pour une
        région ou une MRC. Un état inconnu est une erreur."""
        requete = filtrer_territoire(select(ETAT_PGA_EAU.c.etat, func.count()), region, mrc)
        comptes = dict(self.session.exec(requete.group_by(ETAT_PGA_EAU.c.etat)).all())
        inconnus = set(comptes) - set(CODES_ETATS)
        if inconnus:
            raise ValueError(f"état inconnu dans ETAT_PGA_EAU : {sorted(inconnus)}")
        return [{"etat": code, "libelle": libelle, "nombre": comptes.get(libelle, 0)} for code, libelle in ETATS.items()]

    def demarches(self, classement=None, etat=None, code_geographique=None):
        """Les démarches classées à la main, dans l'ordre de leur numéro. etat est l'état de la démarche
        (mandat attribué, appel d'offres en cours...), pas l'état du repérage d'une municipalité."""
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

    def municipalites_nommees(self, nom):
        """Les municipalités dont le nom est celui donné, sans tenir compte de la casse, des accents ni de
        l'apostrophe courbe, dans l'ordre des codes : aucune, une seule, ou des homonymes (Bedford, la ville et
        le canton)."""
        requete = (municipalites_avec_territoire()
                   .where(nom_normalise(ETAT_PGA_EAU.c.nom) == nom_normalise(texte_tape(nom)))
                   .order_by(ETAT_PGA_EAU.c.code_geographique))
        return [etat_de(ligne) for ligne in self.session.exec(requete).all()]

    def donnees_de_comparaison(self, annee_eau):
        """Toutes les municipalités du répertoire, {code: municipalité}, avec leur territoire, l'état de leur
        PGA-Eau et, dans « eau », leurs lignes de la Stratégie pour l'année donnée, telles que publiées. Une
        municipalité regroupée peut en avoir plusieurs : rien n'est additionné ni choisi ici."""
        municipalites = {ligne.code_geographique: {**etat_de(ligne), "eau": []}
                         for ligne in self.session.exec(municipalites_avec_territoire()).all()}
        lignes = self.session.exec(
            select(IndicateurEau.code_geographique, IndicateurEau.code_source, IndicateurEau.nom_source,
                   IndicateurEau.population_desservie, IndicateurEau.longueur_reseau_km)
            .where(IndicateurEau.annee == annee_eau, IndicateurEau.code_geographique.is_not(None))
            .order_by(IndicateurEau.code_source)).all()
        for ligne in lignes:
            if ligne.code_geographique in municipalites:
                municipalites[ligne.code_geographique]["eau"].append(dict(ligne._mapping))
        return municipalites

    def contrats(self, code, eau=None, limite=50, decalage=0):
        """Les contrats des organismes d'une municipalité, chacun dans sa dernière version (CONTRAT_COURANT), avec
        sa fiche, son fournisseur et le classement de la fiche : {municipalite, total, contrats}, ou None si le
        code n'est pas dans le répertoire. Les plus récemment signés d'abord, sans date à la fin, puis par dossier
        et numéro. eau garde les contrats dont la fiche parle d'eau (True) ou les autres (False)."""
        municipalite = self.ligne_de(code)
        if municipalite is None:
            return None
        contrat = CONTRAT_COURANT.c
        requete = (select(contrat.ocid, contrat.numero, contrat.release_id, Fiche.titre, Fiche.url_avis,
                          Organisme.nom.label("organisme"), contrat.acheteur_id, contrat.statut, contrat.date_signature,
                          contrat.date_fin, contrat.montant, contrat.devise, Fournisseur.nom.label("fournisseur"),
                          Fournisseur.neq, contrat.identifiant_fournisseur, FicheClassee.lie_eau, FicheClassee.pga_eau)
                   .select_from(CONTRAT_COURANT)
                   .join(Acheteur, Acheteur.acheteur_id == contrat.acheteur_id)
                   .join(Organisme, Organisme.organisme_id == Acheteur.organisme_id)
                   .join(Fiche, Fiche.fiche_id == contrat.fiche_id)
                   .join(Fournisseur, Fournisseur.fournisseur_id == contrat.fournisseur_id)
                   .outerjoin(FicheClassee, FicheClassee.fiche_id == contrat.fiche_id)
                   .where(Organisme.code_geographique == code))
        if eau is not None:
            requete = requete.where(FicheClassee.lie_eau == eau)
        total = self.session.exec(select(func.count()).select_from(requete.subquery())).one()[0]
        lignes = self.session.exec(requete.order_by(contrat.date_signature.desc().nulls_last(), contrat.ocid,
                                                    contrat.numero).limit(limite).offset(decalage)).all()
        return {"municipalite": etat_de(municipalite), "total": total, "contrats": [dict(l._mapping) for l in lignes]}

    def sources(self):
        """Les exports du SEAO chargés, les périodes qu'ils couvrent et celles qui manquent, et les fichiers de
        référence."""
        exports = [dict(ligne._mapping) for ligne in self.session.exec(EXPORTS).all()]
        couvertes, manquantes = periodes(exports)
        return {"exports": exports, "periodes_couvertes": couvertes, "periodes_manquantes": manquantes,
                "fichiers_de_reference": [dict(l._mapping) for l in self.session.exec(FICHIERS_DE_REFERENCE).all()]}
