"""Les cinq tables du territoire : fichiers de référence, régions, MRC, municipalités, indicateurs d'eau.

Le répertoire du ministère et la Stratégie québécoise d'économie d'eau potable. Une classe par table du schéma
territoire, avec ses colonnes, ses clés et ses contraintes. Le chargement (barometre/bd/chargement/territoire.py)
lit chaque ligne du répertoire du MAMH, décide quoi écrire et garde ses contrôles ; charger_base.py décide des
transactions.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CHAR, CheckConstraint, DateTime, Identity, Index, SmallInteger, Text, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlmodel import Field

from barometre.bd.modele.table import Table, genere


class FichierReference(Table, table=True):
    """Un fichier de référence chargé (répertoire, eau, fichiers tenus à la main), comme MUN.csv ou demarches.csv,
    dans sa version actuelle seulement : une ligne de territoire.fichier_reference."""

    __tablename__ = "fichier_reference"
    __table_args__ = {"schema": "territoire"}
    TABLE = "territoire.fichier_reference"
    CLE = ("nom",)

    fichier_reference_id: int | None = Field(default=None, primary_key=True, sa_column_args=[Identity(always=True)],
                                             sa_column_kwargs=genere())  # numéro attribué par la base
    nom: str = Field(sa_type=Text, unique=True)   # nom du fichier, comme « MUN.csv »
    description: str = Field(sa_type=Text)        # ce que contient le fichier, et où le trouver
    date_fichier: date                            # date du fichier sur le disque : elle ne prouve ni sa publication, ni son téléchargement, ni la dernière modification de son contenu
    empreinte_sha256: str = Field(sa_type=Text)   # empreinte SHA-256 du contenu
    charge_le: datetime | None = Field(default=None, sa_type=DateTime(timezone=True), nullable=False,
                                       sa_column_kwargs=genere(server_default=text("now()")))  # moment du chargement


class Region(Table, table=True):
    """Une région administrative du Québec : une ligne de territoire.region."""

    __tablename__ = "region"
    __table_args__ = {"schema": "territoire"}
    TABLE = "territoire.region"
    CLE = ("code",)

    code: str = Field(sa_type=CHAR(2), primary_key=True)  # code officiel, comme « 05 » pour l'Estrie
    nom: str = Field(sa_type=Text)                        # nom de la région


class Mrc(Table, table=True):
    """Une MRC du répertoire, ou l'une des deux communautés métropolitaines, ou l'Administration régionale
    Kativik, que le ministère range dans le même fichier : une ligne de territoire.mrc."""

    __tablename__ = "mrc"
    __table_args__ = {"schema": "territoire"}
    TABLE = "territoire.mrc"
    CLE = ("code",)

    code: str = Field(sa_type=Text, primary_key=True)             # « AR930 » pour une MRC, « CM663 » pour une communauté
    nom: str = Field(sa_type=Text)                                # nom de la MRC ou de la communauté
    designation: str = Field(sa_type=Text)                        # MRC, communauté métropolitaine...
    population: int | None                                        # population publiée dans le répertoire
    superficie_km2: Decimal | None                                # superficie, en kilomètres carrés
    code_postal: str | None = Field(sa_type=Text)                 # code postal publié dans le répertoire
    region_code: str | None = Field(sa_type=CHAR(2), foreign_key="territoire.region.code")  # vide pour les communautés métropolitaines


class Municipalite(Table, table=True):
    """Une municipalité actuelle du répertoire du MAMH : une ligne de territoire.municipalite.

    Une municipalité regroupée laisse son code et son nom à celle qui l'a absorbée : ses données sur l'eau sont
    encore publiées sous l'ancien code. Les sources sont dans regroupements.csv.
    """

    __tablename__ = "municipalite"
    __table_args__ = (
        CheckConstraint("cardinality(anciens_codes) = cardinality(anciens_noms)", name="municipalite_check"),  # un nom pour chaque ancien code
        Index("municipalite_nom_proche", "nom", postgresql_using="gin", postgresql_ops={"nom": "gin_trgm_ops"}),
        {"schema": "territoire"})
    TABLE = "territoire.municipalite"
    CLE = ("code_geographique",)  # une nouvelle version du répertoire met la ligne à jour

    code_geographique: str = Field(sa_type=CHAR(5), primary_key=True)      # code géographique officiel, à cinq chiffres
    nom: str = Field(sa_type=Text)                                         # nom de la municipalité
    designation: str = Field(sa_type=Text)                                 # Ville, Municipalité, Paroisse, Canton, Village...
    population: int | None                                                 # population publiée dans le répertoire
    superficie_km2: Decimal | None                                         # superficie totale, plans d'eau compris
    superficie_terrestre_km2: Decimal | None                               # superficie sans les plans d'eau
    code_postal: str | None = Field(sa_type=Text)                          # celui de l'hôtel de ville
    date_constitution: date | None                                         # date de constitution de la municipalité
    region_code: str = Field(sa_type=CHAR(2), foreign_key="territoire.region.code")  # région administrative
    mrc_code: str | None = Field(sa_type=Text, foreign_key="territoire.mrc.code")         # vide pour un territoire hors MRC
    communaute_code: str | None = Field(sa_type=Text, foreign_key="territoire.mrc.code")  # communauté métropolitaine, s'il y a lieu
    anciens_codes: list[str] = Field(sa_type=ARRAY(CHAR(5)), sa_column_kwargs={"server_default": text("'{}'")})  # codes des municipalités regroupées dans celle-ci
    anciens_noms: list[str] = Field(sa_type=ARRAY(Text), sa_column_kwargs={"server_default": text("'{}'")})      # leurs noms, dans le même ordre


class IndicateurEau(Table, table=True):
    """Les données d'une municipalité dans la Stratégie québécoise d'économie d'eau potable, pour une année :
    une ligne de territoire.indicateur_eau."""

    __tablename__ = "indicateur_eau"
    __table_args__ = {"schema": "territoire"}
    TABLE = "territoire.indicateur_eau"
    CLE = ("code_source", "annee")

    code_source: str = Field(sa_type=CHAR(5), primary_key=True)          # code tel que publié, parfois un ancien code, complété à cinq chiffres
    annee: int = Field(sa_type=SmallInteger, primary_key=True)           # année des données
    nom_source: str | None = Field(sa_type=Text)                         # nom tel que publié
    code_geographique: str | None = Field(sa_type=CHAR(5), foreign_key="territoire.municipalite.code_geographique")  # la municipalité actuelle, même par un ancien code ; vide si le code n'est plus dans le répertoire
    classe_population: str | None = Field(sa_type=Text)                  # classe de la population desservie, pas de la population totale
    population_desservie: int | None                                     # population desservie par le réseau
    indice_fuites: Decimal | None                                        # indice des fuites d'infrastructures (IFI), sans troncature
    validite_audit_pct: Decimal | None                                   # validité de l'audit de l'eau, en pour cent
    consommation_l_pers_jour: Decimal | None                             # consommation résidentielle, en litres par personne et par jour
    longueur_reseau_km: Decimal | None                                   # longueur du réseau, en kilomètres
