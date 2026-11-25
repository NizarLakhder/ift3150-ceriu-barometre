"""Les deux tables des organismes : qui achète, et à quel territoire il correspond.

Le chargement (barometre/chargement/organismes.py) lit le contexte et garde ses contrôles ;
type_organisme décide du type d'un organisme d'après le répertoire ; ces classes décrivent les lignes
et les écrivent.
"""

from sqlalchemy import CHAR, CheckConstraint, ForeignKey, Identity, Index, Integer, Text
from sqlalchemy.dialects.postgresql import ENUM

from barometre.modele.conversions import texte
from barometre.modele.table import Table, colonne

# Municipalité, MRC ou communauté métropolitaine, ou organisme non municipal (régie, société de transport,
# office d'habitation...).
TYPE_ORGANISME = ENUM("municipalite", "mrc_ou_communaute", "non_municipal", name="type_organisme", schema="organismes")


class Organisme(Table, table=True):
    """Un organisme réel (la Ville de Montréal, une régie, une MRC...), tiré de contexte_municipalites.csv : une
    ligne de organismes.organisme. Sa population se lit dans son territoire. Le contexte fait foi : il met la
    ligne à jour."""

    __tablename__ = "organisme"
    __table_args__ = (
        # le type doit suivre le lien vers le territoire
        CheckConstraint("(type = 'municipalite') = (code_geographique IS NOT NULL)", name="organisme_check"),
        CheckConstraint("(type = 'mrc_ou_communaute') = (mrc_code IS NOT NULL)", name="organisme_check1"),
        Index("organisme_nom_proche", "nom", postgresql_using="gin", postgresql_ops={"nom": "gin_trgm_ops"}),
        {"schema": "organismes"})
    TABLE = "organismes.organisme"
    CLE = ("nom",)

    organisme_id: int | None = colonne(Integer, Identity(always=True), primary_key=True, genere=True)  # numéro attribué par la base, gardé d'un chargement à l'autre
    nom: str = colonne(Text, nullable=False, unique=True)   # nom tel qu'écrit dans contexte_municipalites.csv
    type: str = colonne(TYPE_ORGANISME, nullable=False)     # municipalite, mrc_ou_communaute ou non_municipal
    code_geographique: str | None = colonne(CHAR(5), ForeignKey("territoire.municipalite.code_geographique"))  # la municipalité, pour un organisme municipal seulement
    mrc_code: str | None = colonne(Text, ForeignKey("territoire.mrc.code"))  # la MRC ou la communauté, pour un organisme de ce type seulement
    type_milieu: str | None = colonne(Text)                 # urbain ou rural : vide pour l'instant
    source_contexte: str | None = colonne(Text)             # d'où viennent les informations de contexte
    notes: str | None = colonne(Text)                       # remarques saisies à la main


class Acheteur(Table, table=True):
    """Un identifiant d'acheteur du SEAO et son organisme réel : une ligne de organismes.acheteur. Montréal en a
    plusieurs dizaines, un par arrondissement ou service.

    Chaque source ne met à jour que sa colonne : le contexte, organisme_id ; un export, nom_seao.
    Une écriture doit donc toujours dire laquelle (mises_a_jour).
    """

    __tablename__ = "acheteur"
    __table_args__ = (CheckConstraint("acheteur_id LIKE 'OP-%'", name="acheteur_acheteur_id_check"),
                      {"schema": "organismes"})
    TABLE = "organismes.acheteur"
    CLE = ("acheteur_id",)
    MISES_A_JOUR_OBLIGATOIRES = True

    acheteur_id: str = colonne(Text, primary_key=True)  # identifiant publié par le SEAO, comme « OP-70456 »
    organisme_id: int = colonne(Integer, ForeignKey("organismes.organisme.organisme_id"), nullable=False)  # l'organisme réel
    nom_seao: str | None = colonne(Text)                # le dernier nom lu dans les fiches


def type_organisme(code, municipalites, mrc):
    """Le type d'un organisme d'après son code, cherché dans le répertoire.

    Un code absent du répertoire lève ValueError : il n'est pas deviné d'après sa forme.
    """
    code = texte(code)
    if code is None:
        return "non_municipal"
    if code in municipalites:
        return "municipalite"
    if code in mrc:
        return "mrc_ou_communaute"
    raise ValueError(f"le code {code} n'est ni une municipalité ni une MRC du répertoire.")
