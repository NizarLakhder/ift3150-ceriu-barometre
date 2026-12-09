"""Les deux tables des organismes : qui achète, et à quel territoire il correspond.

Le chargement (barometre/bd/chargement/organismes.py) lit le contexte, décide du type de chaque organisme
d'après le répertoire et garde ses contrôles ; ces classes décrivent les lignes et les écrivent.
"""

from sqlalchemy import CHAR, CheckConstraint, Identity, Index, Text
from sqlalchemy.dialects.postgresql import ENUM
from sqlmodel import Field

from barometre.bd.modele.table import Table, genere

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

    organisme_id: int | None = Field(default=None, primary_key=True, sa_column_args=[Identity(always=True)],
                                     sa_column_kwargs=genere())  # numéro attribué par la base, gardé d'un chargement à l'autre
    nom: str = Field(sa_type=Text, unique=True)              # nom tel qu'écrit dans contexte_municipalites.csv
    type: str = Field(sa_type=TYPE_ORGANISME)                # municipalite, mrc_ou_communaute ou non_municipal
    code_geographique: str | None = Field(sa_type=CHAR(5), foreign_key="territoire.municipalite.code_geographique")  # la municipalité, pour un organisme municipal seulement
    mrc_code: str | None = Field(sa_type=Text, foreign_key="territoire.mrc.code")  # la MRC ou la communauté, pour un organisme de ce type seulement
    type_milieu: str | None = Field(sa_type=Text)            # urbain ou rural : vide pour l'instant
    source_contexte: str | None = Field(sa_type=Text)        # d'où viennent les informations de contexte
    notes: str | None = Field(sa_type=Text)                  # remarques saisies à la main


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

    acheteur_id: str = Field(sa_type=Text, primary_key=True)                    # identifiant publié par le SEAO, comme « OP-70456 »
    organisme_id: int = Field(foreign_key="organismes.organisme.organisme_id")  # l'organisme réel
    nom_seao: str | None = Field(sa_type=Text)                                  # le dernier nom lu dans les fiches
