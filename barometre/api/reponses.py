"""Les formats de réponse de l'API, en classes Pydantic : ce que rend chaque route, champ par champ.

FastAPI s'en sert pour vérifier chaque réponse et pour écrire la documentation de /docs. Les décimaux, comme
les montants, sont rendus en texte, pour garder leurs chiffres exacts.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from barometre.api.comparaison import STATUTS

Statut = Literal[STATUTS]
Nombre = int | Decimal | None   # un entier, un décimal (rendu en texte) ou rien


class EtatMunicipalite(BaseModel):
    """Une municipalité du répertoire et l'état de son PGA-Eau dans les exports chargés (jamais « pas de plan »)."""

    code_geographique: str
    nom: str
    designation: str
    population: int | None       # population municipale (décrétée), pas la population desservie
    region_code: str
    region: str
    mrc_code: str | None
    mrc: str | None              # vide pour un territoire hors MRC, comme Montréal
    etat: str                    # pga, liee, outil ou aucune
    etat_libelle: str            # le texte de l'état, comme « aucune trace dans les exports chargés »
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
    etat: str                    # l'état de la démarche (mandat attribué...), pas l'état du repérage d'une municipalité
    date_attribution: date | None
    date_publication: date | None
    montant: Decimal | None      # montant attribué, recopié de l'avis ; ce n'est pas une dépense payée
    ocid: str | None             # le dossier du SEAO
    lien: str | None
    source: str


class FicheMunicipalite(EtatMunicipalite):
    """Une municipalité, son territoire et ses démarches."""

    superficie_km2: Decimal | None
    demarches: list[DemarcheLue]
    rappel: str


class PageMunicipalites(BaseModel):
    """Une page de la liste des municipalités : total trouvé, et les municipalités de la page."""

    total: int
    limite: int
    decalage: int
    municipalites: list[EtatMunicipalite]
    rappel: str


class NombreParEtat(BaseModel):
    """Le nombre de municipalités dans un état."""

    etat: str
    libelle: str
    nombre: int
    remarque: str | None = None  # pour « aucune » : ce que l'état ne dit pas


class MunicipaliteResumee(BaseModel):
    """De quoi reconnaître une municipalité, même parmi des homonymes."""

    code_geographique: str
    nom: str
    designation: str
    region_code: str
    region: str
    mrc_code: str | None
    mrc: str | None


class MunicipaliteComparee(MunicipaliteResumee):
    """Le contexte d'une municipalité comparée : l'état de son repérage et le nombre de ses démarches."""

    etat: str
    etat_libelle: str
    nb_demarches: int            # toutes ses démarches classées : PGA-Eau, liées et outils
    nb_dossiers_pga_eau: int
    nb_dossiers_lies: int
    nb_outils: int
    derniere_date: date | None


class LigneEau(BaseModel):
    """Une ligne publiée par la Stratégie, parfois sous l'ancien code d'une municipalité regroupée."""

    code_source: str
    nom_source: str | None
    valeur: Nombre


class ValeurComparee(BaseModel):
    """La valeur d'un chiffre pour une municipalité, avec son statut ; lignes seulement pour plusieurs_lignes."""

    code_geographique: str
    nom: str
    statut: Statut
    valeur: Nombre
    lignes: list[LigneEau] | None = None


class Couverture(BaseModel):
    """Le nombre de municipalités du répertoire dans chaque statut, pour un chiffre."""

    presente: int
    zero_publie: int
    non_disponible: int
    aucune_ligne: int
    plusieurs_lignes: int
    total: int


class Chiffre(BaseModel):
    """Un chiffre comparé : définition, unité, année (vide si elle n'est pas connue) et source."""

    cle: str
    libelle: str
    definition: str
    unite: str
    annee: int | None
    source: str
    note: str | None


class IndicateurCompare(Chiffre):
    couverture: Couverture
    valeurs: list[ValeurComparee]


class Comparaison(BaseModel):
    """Deux à quatre municipalités côte à côte, dans l'ordre demandé : une comparaison descriptive, sans classement."""

    municipalites: list[MunicipaliteComparee]
    indicateurs: list[IndicateurCompare]
    statuts: dict[str, str]      # le sens de chaque statut présent dans la réponse
    remarques: list[str]
    rappel: str


class Reference(MunicipaliteResumee):
    """La municipalité de départ et sa valeur pour le critère choisi."""

    statut: Statut
    valeur: Nombre
    lignes: list[LigneEau] | None = None


class Intervalle(BaseModel):
    min: float
    max: float


class MunicipaliteComparable(MunicipaliteResumee):
    valeur: int
    rapport: float               # la plus grande des deux valeurs divisée par la plus petite : 1 = identiques
    etat: str
    etat_libelle: str


class Comparables(BaseModel):
    """Les municipalités de taille comparable, selon un seul critère, avec la règle et l'intervalle utilisés."""

    reference: Reference
    critere: Chiffre
    regle: str
    facteur: float
    meme_region: bool
    intervalle: Intervalle | None  # vide si la municipalité de départ n'a pas de valeur utilisable
    trouvees: int                # toutes les municipalités retenues, même au-delà de la limite
    exclues: dict[str, int]      # les municipalités écartées faute de valeur utilisable, par statut
    municipalites: list[MunicipaliteComparable]
    explication: str
    remarques: list[str]
    rappel: str


class ContratLu(BaseModel):
    """Un contrat d'une municipalité, dans sa dernière version, avec sa fiche et son fournisseur."""

    ocid: str                    # le dossier du SEAO
    numero: str                  # le numéro du contrat dans la fiche
    release_id: str              # la fiche de cette version, un horodatage
    titre: str | None
    url_avis: str | None         # l'avis sur le site du SEAO
    organisme: str               # l'organisme acheteur, comme « Ville de Mascouche »
    acheteur_id: str
    statut: str | None
    date_signature: datetime | None
    date_fin: datetime | None    # fin prévue
    montant: Decimal | None      # tel que publié ; ce n'est pas une dépense payée
    devise: str | None
    fournisseur: str             # le dernier nom lu de l'entreprise
    neq: str | None
    identifiant_fournisseur: str
    lie_eau: bool | None         # la fiche parle d'eau : un filet large, pas un PGA-Eau
    pga_eau: bool | None         # le titre de la fiche annonce un PGA-Eau


class PageContrats(BaseModel):
    """Une page des contrats d'une municipalité, avec le nombre total trouvé et ce que ces contrats ne disent pas."""

    municipalite: MunicipaliteResumee
    total: int
    limite: int
    decalage: int
    eau: bool | None             # le filtre demandé, ou vide pour tous les contrats
    contrats: list[ContratLu]
    filtre_eau: str
    remarques: list[str]
    rappel: str


class Export(BaseModel):
    """Un export du SEAO chargé : la période de ses publications, et les dates de ses fiches."""

    nom: str
    type: str                    # hebdomadaire ou mensuel
    periode_debut: date          # lue dans le nom du fichier
    periode_fin: date
    date_publication: datetime | None
    nb_fiches: int               # toutes les fiches de l'export
    nb_fiches_municipales: int   # celles qui sont chargées
    premiere_date_fiche: datetime | None  # release.date : en pratique, l'ouverture de l'avis
    derniere_date_fiche: datetime | None


class Periode(BaseModel):
    debut: date
    fin: date


class FichierDeReference(BaseModel):
    nom: str
    description: str
    date_fichier: date           # la date du fichier sur le disque, pas celle de sa publication


class Sources(BaseModel):
    """Ce que couvrent les données chargées : les exports, leurs périodes et leurs trous, les fichiers de référence."""

    exports: list[Export]
    periodes_couvertes: list[Periode]
    periodes_manquantes: list[Periode]
    fichiers_de_reference: list[FichierDeReference]
    remarques: list[str]
    rappel: str
