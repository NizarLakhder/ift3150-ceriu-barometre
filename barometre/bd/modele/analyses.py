"""Les deux tables des analyses : le classement de chaque fiche et les démarches classées à la main.

Le chargement (barometre/bd/chargement/analyses.py) calcule les valeurs (règles de repérage, codes
permis, dossiers et fournisseurs) et garde ses contrôles ; ces classes décrivent les lignes et les écrivent.
Les calculs faits à la lecture de la BD (l'état du PGA-Eau, le contrat courant) sont dans barometre/bd/requetes/.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import DateTime, Identity, Numeric, Text, text
from sqlalchemy.dialects.postgresql import ENUM
from sqlmodel import Field

from barometre.bd.modele.table import Table, genere

# La nature d'une transaction selon les règles d'analyser_seao.py.
NATURE_TRANSACTION = ENUM("achat", "subvention_ou_contribution", "vente_immeuble", "partenariat",
                          name="nature_transaction", schema="analyses")
# Les familles du repérage large (voir gestion_actifs_eau dans barometre/reperage/regles.py).
FAMILLE_ACTIFS_EAU = ENUM("pga_eau", "outil", "etape", "plan_intervention", "gestion_actifs",
                          name="famille_actifs_eau", schema="analyses")
# Le plan visé par une démarche : le PGA-Eau pour l'instant. Les autres plans du baromètre, comme le plan climat,
# s'ajouteront ici.
PLAN = ENUM("pga_eau", name="plan", schema="analyses")
# Ce que le dossier montre de la démarche, classé à la main dans demarches.csv.
CLASSEMENT_DEMARCHE = ENUM("elaboration", "etape", "plan_intervention", "plan_gestion_actifs", "demarche_voisine", "outil",
                           name="classement_demarche", schema="analyses")
# Où en est la démarche. Les deux derniers états, plan adopté et plan publié, ne peuvent pas venir du SEAO.
ETAT_DEMARCHE = ENUM("mandat_attribue", "appel_offres_en_cours", "appel_offres_annule", "plan_adopte", "plan_publie",
                     name="etat_demarche", schema="analyses")


class FicheClassee(Table, table=True):
    """Le classement d'une fiche par les règles de repérage, avec la version de ces règles : une ligne de
    analyses.fiche_classee."""

    __tablename__ = "fiche_classee"
    __table_args__ = {"schema": "analyses"}
    TABLE = "analyses.fiche_classee"
    CLE = ("fiche_id",)  # une fiche reclassée remplace son classement

    fiche_id: int = Field(foreign_key="seao.fiche.fiche_id", ondelete="CASCADE", primary_key=True)  # la fiche classée
    nature_transaction: str = Field(sa_type=NATURE_TRANSACTION)    # achat, subvention ou contribution, vente d'immeuble, partenariat
    lie_eau: bool                                                  # la fiche parle d'eau : un filet large
    pga_eau: bool                                                  # le titre annonce un PGA-Eau
    gestion_actifs_eau: str | None = Field(sa_type=FAMILLE_ACTIFS_EAU)  # la famille du repérage large, ou vide
    version_regles: str = Field(sa_type=Text)                      # empreinte des règles : analyser_seao.py, le TOML et barometre/
    calcule_le: datetime = Field(sa_type=DateTime(timezone=True), sa_column_kwargs={"server_default": text("now()")})  # moment du calcul : écrit par le programme, même si la base a une valeur par défaut


class Demarche(Table, table=True):
    """Une démarche repérée et classée à la main dans demarches.csv, une ligne par dossier, rechargée telle
    quelle : une ligne de analyses.demarche. Un dossier n'est qu'une trace : Windsor a deux dossiers pour un seul
    PGA-Eau. Une démarche tirée d'une autre source, comme le site d'une municipalité, n'aura pas de dossier."""

    __tablename__ = "demarche"
    __table_args__ = {"schema": "analyses"}
    TABLE = "analyses.demarche"
    CLE = ()
    CONFLIT = "DO NOTHING"  # comme avant : une ligne en conflit (dossier déjà présent) est écartée sans message

    demarche_id: int | None = Field(default=None, primary_key=True, sa_column_args=[Identity(always=True)],
                                    sa_column_kwargs=genere())  # numéro attribué par la base
    organisme_id: int = Field(foreign_key="organismes.organisme.organisme_id")  # l'organisme qui mène la démarche
    plan: str = Field(sa_type=PLAN)                                   # le plan visé : pga_eau
    classement: str = Field(sa_type=CLASSEMENT_DEMARCHE)              # ce que le dossier montre de la démarche : elaboration, etape...
    etat: str = Field(sa_type=ETAT_DEMARCHE)                          # où en est la démarche : mandat_attribue, appel_offres_en_cours...
    date_attribution: date | None                                     # date d'attribution du mandat, recopiée de l'avis
    date_publication: date | None                                     # date de publication de l'avis
    montant: Decimal | None = Field(sa_type=Numeric(14, 2))           # montant attribué, recopié de l'avis
    dossier_id: int | None = Field(foreign_key="seao.dossier.dossier_id", unique=True)  # le dossier du SEAO ; vide pour une autre source
    fournisseur_id: int | None = Field(foreign_key="seao.fournisseur.fournisseur_id")  # le fournisseur retenu, retrouvé dans les attributions du dossier
    lien: str | None = Field(sa_type=Text)                            # lien vers la source
    source: str = Field(sa_type=Text)                                 # d'où vient l'information : « SEAO » pour l'instant
    notes: str | None = Field(sa_type=Text)                           # remarques sur le classement
