"""Les tables du SEAO : les exports chargés, les fiches et ce qu'elles publient, les fournisseurs.

Le chargement (barometre/chargement/exports.py et fournisseurs.py) lit les exports, regroupe les
fournisseurs et garde ses contrôles ; ces classes décrivent les lignes et les écrivent. Comme avant, une
ligne déjà en base est gardée telle quelle (DO NOTHING), sauf pour les exports, les fournisseurs et leurs
identifiants : un doublon y arrête l'export (CONFLIT = None). Seules ces deux premières tables rendent les
numéros que la base leur donne (NUMERO).
"""

from datetime import date, datetime
from decimal import Decimal

from psycopg.types.json import Jsonb
from sqlalchemy import (Boolean, CheckConstraint, Computed, Date, DateTime, ForeignKey, Identity, Index, Integer, Numeric,
                        Text, UniqueConstraint, text)
from sqlalchemy.dialects.postgresql import ARRAY, ENUM, JSONB, TSVECTOR

from barometre.modele.table import Table, colonne

# Les listes fermées du standard OCDS 1.1, que suit le SEAO, dans l'ordre : releaseTag, tenderStatus, method,
# procurementCategory, awardStatus, contractStatus. Les codes gardent leur orthographe.
TAG = ENUM("planning", "planningUpdate", "tender", "tenderAmendment", "tenderUpdate", "tenderCancellation", "award",
           "awardUpdate", "awardCancellation", "contract", "contractUpdate", "contractAmendment", "implementation",
           "implementationUpdate", "contractTermination", "compiled", name="tag", schema="seao")
STATUT_AVIS = ENUM("planning", "planned", "active", "cancelled", "unsuccessful", "complete", "withdrawn",
                   name="statut_avis", schema="seao")
METHODE = ENUM("open", "selective", "limited", "direct", name="methode", schema="seao")
CATEGORIE = ENUM("goods", "works", "services", name="categorie", schema="seao")
STATUT_ATTRIBUTION = ENUM("pending", "active", "cancelled", "unsuccessful", name="statut_attribution", schema="seao")
STATUT_CONTRAT = ENUM("pending", "active", "cancelled", "terminated", name="statut_contrat", schema="seao")
# Le dollar canadien, seule devise rencontrée : une autre arrête le chargement.
DEVISE = ENUM("CAD", name="devise", schema="seao")
# Les deux sortes d'exports publiés sur Données Québec.
TYPE_FICHIER = ENUM("hebdomadaire", "mensuel", name="type_fichier", schema="seao")
CASCADE = {"ondelete": "CASCADE"}


class FichierSource(Table, table=True):
    """Un export du SEAO chargé : une ligne de seao.fichier_source. L'empreinte empêche de recharger un même
    fichier, même renommé."""

    __tablename__ = "fichier_source"
    __table_args__ = (CheckConstraint("periode_debut <= periode_fin", name="fichier_source_check"), {"schema": "seao"})
    TABLE = "seao.fichier_source"
    CLE = ("nom",)
    CONFLIT = None
    NUMERO = "fichier_id"  # les liens fiche_fichier y renvoient

    fichier_id: int | None = colonne(Integer, Identity(always=True), primary_key=True, genere=True)  # numéro attribué par la base
    nom: str = colonne(Text, nullable=False, unique=True)            # comme « hebdo_20260907_20260913.json »
    type: str = colonne(TYPE_FICHIER, nullable=False)                # hebdomadaire ou mensuel, lu dans le nom du fichier
    periode_debut: date = colonne(Date, nullable=False)              # premier jour couvert, lu dans le nom du fichier
    periode_fin: date = colonne(Date, nullable=False)                # dernier jour couvert, lu dans le nom du fichier
    date_publication: datetime | None = colonne(DateTime(timezone=True))  # date de publication de l'export (publishedDate)
    empreinte_sha256: str = colonne(Text, nullable=False, unique=True)    # empreinte SHA-256 du fichier
    nb_fiches: int = colonne(Integer, nullable=False)                # toutes les fiches de l'export, municipales ou non
    charge_le: datetime | None = colonne(DateTime(timezone=True), nullable=False, server_default=text("now()"), genere=True)  # moment du chargement


class Nomenclature(Table, table=True):
    """Un code de la nomenclature du SEAO, comme « S3 - Services d'architecture et d'ingénierie » : une ligne de
    seao.nomenclature."""

    __tablename__ = "nomenclature"
    __table_args__ = {"schema": "seao"}
    TABLE = "seao.nomenclature"
    CLE = ("code",)
    CONFLIT = "DO NOTHING"  # un code connu garde son premier libellé

    code: str = colonne(Text, primary_key=True)  # code de la nomenclature, comme « S3 »
    libelle: str = colonne(Text, nullable=False)  # libellé publié dans la fiche


class Classification(Table, table=True):
    """Un code UNSPSC employé dans une fiche : une ligne de seao.classification."""

    __tablename__ = "classification"
    __table_args__ = {"schema": "seao"}
    TABLE = "seao.classification"
    CLE = ("code",)
    CONFLIT = "DO NOTHING"  # un code connu garde son premier libellé

    code: str = colonne(Text, primary_key=True)  # code UNSPSC, à huit chiffres
    libelle: str = colonne(Text, nullable=False)  # libellé publié dans la fiche


class Fournisseur(Table, table=True):
    """Une entreprise, retenue ou soumissionnaire : une ligne de seao.fournisseur. Une entreprise peut avoir
    plusieurs identifiants FO (seao.identifiant_fournisseur)."""

    __tablename__ = "fournisseur"
    __table_args__ = {"schema": "seao"}
    TABLE = "seao.fournisseur"
    CLE = ()                   # le NEQ peut manquer : pas de clé naturelle sûre
    CONFLIT = None
    NUMERO = "fournisseur_id"  # ses identifiants FO y sont rattachés

    fournisseur_id: int | None = colonne(Integer, Identity(always=True), primary_key=True, genere=True)  # numéro attribué par la base
    nom: str = colonne(Text, nullable=False)       # le dernier nom lu : un même identifiant est parfois écrit autrement
    neq: str | None = colonne(Text, unique=True)   # numéro d'entreprise du Québec (NEQ), tel que publié
    adresse: str | None = colonne(Text)            # dernière adresse publiée
    localite: str | None = colonne(Text)           # ville de l'adresse
    region: str | None = colonne(Text)             # province de l'adresse, comme « QC »
    code_postal: str | None = colonne(Text)        # code postal de l'adresse
    pays: str | None = colonne(Text)               # pays de l'adresse, comme « CAN »


class IdentifiantFournisseur(Table, table=True):
    """Un identifiant FO du SEAO et son entreprise : une ligne de seao.identifiant_fournisseur. Même NEQ, même
    entreprise ; les autres regroupements se font à la main. Les fiches gardent l'identifiant publié : regrouper
    deux identifiants ne change qu'une ligne ici."""

    __tablename__ = "identifiant_fournisseur"
    __table_args__ = (CheckConstraint("identifiant LIKE 'FO-%'", name="identifiant_fournisseur_identifiant_check"),
                      Index("identifiant_fournisseur_entreprise", "fournisseur_id"),
                      {"schema": "seao"})
    TABLE = "seao.identifiant_fournisseur"
    CLE = ("identifiant",)
    CONFLIT = None

    identifiant: str = colonne(Text, primary_key=True)  # identifiant publié par le SEAO, comme « FO-1142385377 »
    fournisseur_id: int = colonne(Integer, ForeignKey("seao.fournisseur.fournisseur_id"), nullable=False)  # l'entreprise


class Dossier(Table, table=True):
    """Un dossier du SEAO : un appel d'offres ou un contrat, suivi d'une publication à l'autre ; chaque mise à
    jour du dossier est une nouvelle fiche. Une ligne de seao.dossier."""

    __tablename__ = "dossier"
    __table_args__ = {"schema": "seao"}
    TABLE = "seao.dossier"
    CLE = ("ocid",)
    CONFLIT = "DO NOTHING"  # un dossier déjà connu garde son numéro

    dossier_id: int | None = colonne(Integer, Identity(always=True), primary_key=True, genere=True)  # numéro attribué par la base
    ocid: str = colonne(Text, nullable=False, unique=True)  # numéro OCDS du dossier, comme « ocds-ec9k95-20170481 » : il ne change pas


class Fiche(Table, table=True):
    """Une publication d'un dossier, avec son état à ce moment, pas un contrat : une ligne de seao.fiche.

    release_id est un horodatage à la seconde, unique seulement avec le dossier. La base garde la version du
    premier export chargé, dans l'ordre des périodes.
    """

    __tablename__ = "fiche"
    __table_args__ = (UniqueConstraint("dossier_id", "release_id"),
                      Index("fiche_acheteur", "acheteur_id"),
                      Index("fiche_tags", "tags", postgresql_using="gin"),
                      Index("fiche_titre_recherche", "titre_recherche", postgresql_using="gin"),
                      {"schema": "seao"})
    TABLE = "seao.fiche"
    CLE = ("dossier_id", "release_id")
    CONFLIT = "DO NOTHING"  # la base garde la version du premier export chargé

    fiche_id: int | None = colonne(Integer, Identity(always=True), primary_key=True, genere=True)  # numéro attribué par la base
    dossier_id: int = colonne(Integer, ForeignKey("seao.dossier.dossier_id"), nullable=False)  # le dossier dont la fiche est une publication
    release_id: str = colonne(Text, nullable=False)                    # numéro de la fiche, un horodatage à la seconde
    date_deduite_numero: date | None = colonne(Date)                   # lue dans le numéro de la fiche : sans doute sa publication
    date_fiche: datetime | None = colonne(DateTime(timezone=True))     # release.date : en pratique, l'ouverture de l'avis
    acheteur_id: str = colonne(Text, ForeignKey("organismes.acheteur.acheteur_id"), nullable=False)  # l'identifiant d'acheteur publié
    tags: list[str] = colonne(ARRAY(TAG), nullable=False)              # étiquettes de la fiche : tender, contract...
    numero_avis: str | None = colonne(Text)                            # numéro de l'avis donné par l'organisme (tender.id)
    titre: str | None = colonne(Text)                                  # titre de l'avis
    statut: str | None = colonne(STATUT_AVIS)                          # statut de l'appel d'offres
    methode_code: str | None = colonne(METHODE)                        # mode de sollicitation, en code du standard
    methode: str | None = colonne(Text)                                # le même en toutes lettres, comme « Contrat de gré à gré »
    justification_methode: str | None = colonne(Text)                  # justification publiée du mode de sollicitation
    categorie_principale: str | None = colonne(CATEGORIE)              # biens, travaux ou services
    type_contrat: str | None = colonne(Text)                           # catégorie du SEAO, comme « Services professionnels »
    nomenclature_code: str | None = colonne(Text, ForeignKey("seao.nomenclature.code"))  # code de la nomenclature du SEAO
    date_ouverture: datetime | None = colonne(DateTime(timezone=True))  # début de la période de soumission
    date_fermeture: datetime | None = colonne(DateTime(timezone=True))  # fin de la période de soumission
    duree_jours: int | None = colonne(Integer)                         # durée de cette période, en jours, telle que publiée
    nb_soumissionnaires: int | None = colonne(Integer)                 # nombre de soumissionnaires, tel que déclaré dans la fiche
    url_avis: str | None = colonne(Text)                               # lien vers l'avis sur le site du SEAO
    brut: Jsonb = colonne(JSONB, nullable=False)                       # la fiche complète, telle que publiée
    titre_recherche: str | None = colonne(TSVECTOR, Computed(          # le titre, prêt pour une recherche sans accents ; calculé par la base
        "to_tsvector('analyses.fr_sans_accents'::regconfig, coalesce(titre, ''))", persisted=True), genere=True)


class FicheFichier(Table, table=True):
    """Un export où figure une fiche : une ligne de seao.fiche_fichier. Une fiche hebdomadaire revient souvent
    dans le mensuel, parfois avec d'autres étiquettes ou un autre rôle pour une entreprise. Un simple changement
    d'ordre des listes n'est pas une autre version."""

    __tablename__ = "fiche_fichier"
    __table_args__ = (Index("fiche_fichier_fichier", "fichier_id"), {"schema": "seao"})
    TABLE = "seao.fiche_fichier"
    CLE = ("fiche_id", "fichier_id")
    CONFLIT = "DO NOTHING"

    fiche_id: int = colonne(Integer, ForeignKey("seao.fiche.fiche_id", **CASCADE), primary_key=True)  # la fiche
    fichier_id: int = colonne(Integer, ForeignKey("seao.fichier_source.fichier_id"), primary_key=True)  # un export où elle figure
    version_publiee: Jsonb | None = colonne(JSONB)  # la version de cet export, si elle diffère de celle gardée dans seao.fiche


class FicheClassification(Table, table=True):
    """Un code UNSPSC d'une fiche, le principal ou un additionnel : une ligne de seao.fiche_classification."""

    __tablename__ = "fiche_classification"
    __table_args__ = {"schema": "seao"}
    TABLE = "seao.fiche_classification"
    CLE = ("fiche_id", "code")
    CONFLIT = "DO NOTHING"

    fiche_id: int = colonne(Integer, ForeignKey("seao.fiche.fiche_id", **CASCADE), primary_key=True)  # la fiche
    code: str = colonne(Text, ForeignKey("seao.classification.code"), primary_key=True)  # le code UNSPSC
    principale: bool = colonne(Boolean, nullable=False)  # vrai pour le code principal, faux pour les autres


class Soumissionnaire(Table, table=True):
    """Une entreprise qui a soumissionné, fiche par fiche : une ligne de seao.soumissionnaire."""

    __tablename__ = "soumissionnaire"
    __table_args__ = (Index("soumissionnaire_fournisseur", "identifiant_fournisseur"), {"schema": "seao"})
    TABLE = "seao.soumissionnaire"
    CLE = ("fiche_id", "identifiant_fournisseur")
    CONFLIT = "DO NOTHING"

    fiche_id: int = colonne(Integer, ForeignKey("seao.fiche.fiche_id", **CASCADE), primary_key=True)  # la fiche
    identifiant_fournisseur: str = colonne(Text, ForeignKey("seao.identifiant_fournisseur.identifiant"), primary_key=True)  # l'identifiant FO publié du soumissionnaire


class Attribution(Table, table=True):
    """Une attribution publiée dans une fiche, avec son fournisseur : une ligne de seao.attribution. Chacune a
    exactement un fournisseur dans les exports chargés : il est rangé ici, et le chargement s'arrête sinon."""

    __tablename__ = "attribution"
    __table_args__ = (UniqueConstraint("fiche_id", "numero"),
                      Index("attribution_fournisseur", "identifiant_fournisseur"),
                      {"schema": "seao"})
    TABLE = "seao.attribution"
    CLE = ("fiche_id", "numero")
    CONFLIT = "DO NOTHING"

    attribution_id: int | None = colonne(Integer, Identity(always=True), primary_key=True, genere=True)  # numéro attribué par la base
    fiche_id: int = colonne(Integer, ForeignKey("seao.fiche.fiche_id", **CASCADE), nullable=False)  # la fiche qui la publie
    numero: str = colonne(Text, nullable=False)               # numéro de l'attribution dans la fiche (award.id)
    identifiant_fournisseur: str = colonne(Text, ForeignKey("seao.identifiant_fournisseur.identifiant"), nullable=False)  # l'identifiant FO publié du fournisseur
    statut: str | None = colonne(STATUT_ATTRIBUTION)          # statut de l'attribution
    date_attribution: datetime | None = colonne(DateTime(timezone=True))  # date de l'attribution
    montant: Decimal | None = colonne(Numeric)                # tel que publié ; ce n'est pas une dépense payée
    montant_total: Decimal | None = colonne(Numeric)          # totalAmount, dont le sens reste à valider
    devise: str | None = colonne(DEVISE)                      # devise des montants


class Contrat(Table, table=True):
    """Un contrat, qui découle d'une attribution : une ligne de seao.contrat. Dans les données, il en reprend le
    numéro, et aucune attribution n'a plus d'un contrat."""

    __tablename__ = "contrat"
    __table_args__ = {"schema": "seao"}
    TABLE = "seao.contrat"
    CLE = ("attribution_id",)
    CONFLIT = "DO NOTHING"

    contrat_id: int | None = colonne(Integer, Identity(always=True), primary_key=True, genere=True)  # numéro attribué par la base
    attribution_id: int = colonne(Integer, ForeignKey("seao.attribution.attribution_id", **CASCADE), nullable=False, unique=True)  # l'attribution dont il découle
    numero: str = colonne(Text, nullable=False)                         # numéro du contrat dans la fiche (contract.id)
    statut: str | None = colonne(STATUT_CONTRAT)                        # statut du contrat
    date_signature: datetime | None = colonne(DateTime(timezone=True))  # date de signature
    date_fin: datetime | None = colonne(DateTime(timezone=True))        # fin prévue du contrat
    montant: Decimal | None = colonne(Numeric)                          # montant du contrat, tel que publié
    devise: str | None = colonne(DEVISE)                                # devise du montant
