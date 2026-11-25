"""Les cinq tables du territoire : fichiers de référence, régions, MRC, municipalités, indicateurs d'eau.

Le répertoire du ministère et la Stratégie québécoise d'économie d'eau potable. Une classe par table du schéma
territoire, avec ses colonnes, ses clés et ses contraintes, et la lecture d'une ligne du répertoire du MAMH. Le
chargement (barometre/chargement/territoire.py) décide quoi écrire et garde ses contrôles ; charger_base.py
décide des transactions.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CHAR, CheckConstraint, Date, DateTime, ForeignKey, Identity, Index, Integer, Numeric, SmallInteger, Text, text
from sqlalchemy.dialects.postgresql import ARRAY

from barometre.modele.conversions import code_mrc_de, entier, nombre, region_de, texte
from barometre.modele.table import Table, colonne


class FichierReference(Table, table=True):
    """Un fichier de référence chargé (répertoire, eau, fichiers tenus à la main), comme MUN.csv ou demarches.csv,
    dans sa version actuelle seulement : une ligne de territoire.fichier_reference."""

    __tablename__ = "fichier_reference"
    __table_args__ = {"schema": "territoire"}
    TABLE = "territoire.fichier_reference"
    CLE = ("nom",)

    fichier_reference_id: int | None = colonne(Integer, Identity(always=True), primary_key=True, genere=True)  # numéro attribué par la base
    nom: str = colonne(Text, nullable=False, unique=True)   # nom du fichier, comme « MUN.csv »
    description: str = colonne(Text, nullable=False)        # ce que contient le fichier, et où le trouver
    date_fichier: date = colonne(Date, nullable=False)      # date du fichier sur le disque : elle ne prouve ni sa publication, ni son téléchargement, ni la dernière modification de son contenu
    empreinte_sha256: str = colonne(Text, nullable=False)   # empreinte SHA-256 du contenu
    charge_le: datetime | None = colonne(DateTime(timezone=True), nullable=False, server_default=text("now()"), genere=True)  # moment du chargement


class Region(Table, table=True):
    """Une région administrative du Québec : une ligne de territoire.region."""

    __tablename__ = "region"
    __table_args__ = {"schema": "territoire"}
    TABLE = "territoire.region"
    CLE = ("code",)

    code: str = colonne(CHAR(2), primary_key=True)  # code officiel, comme « 05 » pour l'Estrie
    nom: str = colonne(Text, nullable=False)        # nom de la région


class Mrc(Table, table=True):
    """Une MRC du répertoire, ou l'une des deux communautés métropolitaines, ou l'Administration régionale
    Kativik, que le ministère range dans le même fichier : une ligne de territoire.mrc."""

    __tablename__ = "mrc"
    __table_args__ = {"schema": "territoire"}
    TABLE = "territoire.mrc"
    CLE = ("code",)

    code: str = colonne(Text, primary_key=True)                   # « AR930 » pour une MRC, « CM663 » pour une communauté
    nom: str = colonne(Text, nullable=False)                      # nom de la MRC ou de la communauté
    designation: str = colonne(Text, nullable=False)              # MRC, communauté métropolitaine...
    population: int | None = colonne(Integer)                     # population publiée dans le répertoire
    superficie_km2: Decimal | None = colonne(Numeric)             # superficie, en kilomètres carrés
    code_postal: str | None = colonne(Text)                       # code postal publié dans le répertoire
    region_code: str | None = colonne(CHAR(2), ForeignKey("territoire.region.code"))  # vide pour les communautés métropolitaines

    @classmethod
    def depuis_repertoire(cls, m):
        """Une ligne de MRC_CM_Arg.csv."""
        return cls(code=m["mrccod"].strip(), nom=m["mrcnom"].strip(), designation=m["mrcdescdesi"].strip(),
                   population=entier(m["mrcpopul"]), superficie_km2=nombre(m["msupf"]),
                   code_postal=texte(m["mrccodp"]), region_code=region_de(m["mrcregion"])[0])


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

    code_geographique: str = colonne(CHAR(5), primary_key=True)            # code géographique officiel, à cinq chiffres
    nom: str = colonne(Text, nullable=False)                               # nom de la municipalité
    designation: str = colonne(Text, nullable=False)                       # Ville, Municipalité, Paroisse, Canton, Village...
    population: int | None = colonne(Integer)                              # population publiée dans le répertoire
    superficie_km2: Decimal | None = colonne(Numeric)                      # superficie totale, plans d'eau compris
    superficie_terrestre_km2: Decimal | None = colonne(Numeric)            # superficie sans les plans d'eau
    code_postal: str | None = colonne(Text)                                # celui de l'hôtel de ville
    date_constitution: date | None = colonne(Date)                         # date de constitution de la municipalité
    region_code: str = colonne(CHAR(2), ForeignKey("territoire.region.code"), nullable=False)  # région administrative
    mrc_code: str | None = colonne(Text, ForeignKey("territoire.mrc.code"))         # vide pour un territoire hors MRC
    communaute_code: str | None = colonne(Text, ForeignKey("territoire.mrc.code"))  # communauté métropolitaine, s'il y a lieu
    anciens_codes: list[str] = colonne(ARRAY(CHAR(5)), nullable=False, server_default=text("'{}'"))  # codes des municipalités regroupées dans celle-ci
    anciens_noms: list[str] = colonne(ARRAY(Text), nullable=False, server_default=text("'{}'"))      # leurs noms, dans le même ordre

    @classmethod
    def depuis_repertoire(cls, m, anciens):
        """Une ligne de MUN.csv ; anciens relie un code à ses anciens codes et noms (regroupements.csv)."""
        return cls(code_geographique=m["mcode"].strip(), nom=m["munnom"].strip(), designation=m["mdes"].strip(),
                   population=entier(m["mpopul"]), superficie_km2=nombre(m["msuperf"]),
                   superficie_terrestre_km2=nombre(m["msupft"]), code_postal=texte(m["mcodpos"]),
                   date_constitution=date.fromisoformat(m["mdatcons"]) if texte(m["mdatcons"]) else None,
                   region_code=region_de(m["regadm"])[0], mrc_code=code_mrc_de(m["mrc"]),
                   communaute_code=code_mrc_de(m["mcm"], "CM"),
                   anciens_codes=anciens.get(m["mcode"].strip(), ([], []))[0],
                   anciens_noms=anciens.get(m["mcode"].strip(), ([], []))[1])


class IndicateurEau(Table, table=True):
    """Les données d'une municipalité dans la Stratégie québécoise d'économie d'eau potable, pour une année :
    une ligne de territoire.indicateur_eau."""

    __tablename__ = "indicateur_eau"
    __table_args__ = {"schema": "territoire"}
    TABLE = "territoire.indicateur_eau"
    CLE = ("code_source", "annee")

    code_source: str = colonne(CHAR(5), primary_key=True)                # code tel que publié, parfois un ancien code, complété à cinq chiffres
    annee: int = colonne(SmallInteger, primary_key=True)                 # année des données
    nom_source: str | None = colonne(Text)                               # nom tel que publié
    code_geographique: str | None = colonne(CHAR(5), ForeignKey("territoire.municipalite.code_geographique"))  # la municipalité actuelle, même par un ancien code ; vide si le code n'est plus dans le répertoire
    classe_population: str | None = colonne(Text)                        # classe de la population desservie, pas de la population totale
    population_desservie: int | None = colonne(Integer)                  # population desservie par le réseau
    indice_fuites: Decimal | None = colonne(Numeric)                     # indice des fuites d'infrastructures (IFI), sans troncature
    validite_audit_pct: Decimal | None = colonne(Numeric)                # validité de l'audit de l'eau, en pour cent
    consommation_l_pers_jour: Decimal | None = colonne(Numeric)          # consommation résidentielle, en litres par personne et par jour
    longueur_reseau_km: Decimal | None = colonne(Numeric)                # longueur du réseau, en kilomètres
