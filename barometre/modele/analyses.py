"""Les deux tables des analyses : le classement de chaque fiche et les démarches classées à la main.

Le chargement (barometre/chargement/analyses.py) calcule les valeurs (règles de repérage, codes
permis, dossiers et fournisseurs) et garde ses contrôles ; ces classes décrivent les lignes et les écrivent.
Les vues de consultation sont dans vues.sql.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Identity, Integer, Numeric, Text, text
from sqlalchemy.dialects.postgresql import ENUM

from barometre.modele.table import Table, colonne

# La nature d'une transaction selon les règles d'analyser_seao.py.
NATURE_TRANSACTION = ENUM("achat", "subvention_ou_contribution", "vente_immeuble", "partenariat",
                          name="nature_transaction", schema="analyses")
# Les familles du repérage large (voir gestion_actifs_eau dans barometre/regles.py).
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

    fiche_id: int = colonne(Integer, ForeignKey("seao.fiche.fiche_id", ondelete="CASCADE"), primary_key=True)  # la fiche classée
    nature_transaction: str = colonne(NATURE_TRANSACTION, nullable=False)  # achat, subvention ou contribution, vente d'immeuble, partenariat
    lie_eau: bool = colonne(Boolean, nullable=False)                       # la fiche parle d'eau : un filet large
    pga_eau: bool = colonne(Boolean, nullable=False)                       # le titre annonce un PGA-Eau
    gestion_actifs_eau: str | None = colonne(FAMILLE_ACTIFS_EAU)           # la famille du repérage large, ou vide
    version_regles: str = colonne(Text, nullable=False)                    # empreinte des règles : analyser_seao.py, le TOML et barometre/
    calcule_le: datetime = colonne(DateTime(timezone=True), nullable=False, server_default=text("now()"))  # moment du calcul : écrit par le programme, même si la base a une valeur par défaut


class Demarche(Table, table=True):
    """Une démarche repérée et classée à la main dans demarches.csv, une ligne par dossier, rechargée telle
    quelle : une ligne de analyses.demarche. Un dossier n'est qu'une trace : Windsor a deux dossiers pour un seul
    PGA-Eau. Une démarche tirée d'une autre source, comme le site d'une municipalité, n'aura pas de dossier."""

    __tablename__ = "demarche"
    __table_args__ = {"schema": "analyses"}
    TABLE = "analyses.demarche"
    CLE = ()
    CONFLIT = "DO NOTHING"  # comme avant : une ligne en conflit (dossier déjà présent) est écartée sans message

    demarche_id: int | None = colonne(Integer, Identity(always=True), primary_key=True, genere=True)  # numéro attribué par la base
    organisme_id: int = colonne(Integer, ForeignKey("organismes.organisme.organisme_id"), nullable=False)  # l'organisme qui mène la démarche
    plan: str = colonne(PLAN, nullable=False)                         # le plan visé : pga_eau
    classement: str = colonne(CLASSEMENT_DEMARCHE, nullable=False)    # ce que le dossier montre de la démarche : elaboration, etape...
    etat: str = colonne(ETAT_DEMARCHE, nullable=False)                # où en est la démarche : mandat_attribue, appel_offres_en_cours...
    date_attribution: date | None = colonne(Date)                     # date d'attribution du mandat, recopiée de l'avis
    date_publication: date | None = colonne(Date)                     # date de publication de l'avis
    montant: Decimal | None = colonne(Numeric(14, 2))                 # montant attribué, recopié de l'avis
    dossier_id: int | None = colonne(Integer, ForeignKey("seao.dossier.dossier_id"), unique=True)  # le dossier du SEAO ; vide pour une autre source
    fournisseur_id: int | None = colonne(Integer, ForeignKey("seao.fournisseur.fournisseur_id"))   # le fournisseur retenu, retrouvé dans les attributions du dossier
    lien: str | None = colonne(Text)                                  # lien vers la source
    source: str = colonne(Text, nullable=False)                       # d'où vient l'information : « SEAO » pour l'instant
    notes: str | None = colonne(Text)                                 # remarques sur le classement
