"""La dernière version de chaque contrat, celle de la fiche la plus récente de son dossier.

Elle remplace la vue analyses.contrat_courant, avec la même règle. Quand on charge plusieurs exports, un même
contrat revient dans plusieurs fiches de son dossier : on ne garde que la version la plus récente, pour le compter
une seule fois. Le numéro de fiche (release_id) est un horodatage à 14 chiffres : l'ordre alphabétique est aussi
l'ordre du temps. Rien n'est exécuté ici : charger_base.py compte ces contrats à la fin du chargement, et l'API lit
ceux d'une municipalité (barometre/bd/requetes/depot.py).
"""

from sqlalchemy import func
from sqlmodel import select

from barometre.bd.modele.seao import Attribution, Contrat, Dossier, Fiche, IdentifiantFournisseur
from barometre.bd.modele.structure import DIALECTE

# Le rang de chaque version d'un contrat (même dossier, même numéro), 1 pour celle de la fiche la plus récente.
# La vue utilisait DISTINCT ON, propre à PostgreSQL ; row_number() donne le même choix et marche aussi sous SQLite.
rang = func.row_number().over(partition_by=(Fiche.dossier_id, Contrat.numero), order_by=Fiche.release_id.desc())

VERSIONS = (
    select(Contrat.contrat_id, Fiche.dossier_id, Dossier.ocid, Contrat.numero, Fiche.fiche_id, Fiche.release_id,
           Contrat.statut, Contrat.date_signature, Contrat.date_fin, Contrat.montant, Contrat.devise,
           Attribution.identifiant_fournisseur, IdentifiantFournisseur.fournisseur_id, Fiche.acheteur_id,
           rang.label("rang"))
    .select_from(Contrat)
    .join(Attribution, Attribution.attribution_id == Contrat.attribution_id)
    .join(Fiche, Fiche.fiche_id == Attribution.fiche_id)
    .join(Dossier, Dossier.dossier_id == Fiche.dossier_id)
    .join(IdentifiantFournisseur, IdentifiantFournisseur.identifiant == Attribution.identifiant_fournisseur)
    .subquery("versions"))

# Les colonnes de l'ancienne vue, dans le même ordre ; le rang ne sert qu'au choix.
CONTRAT_COURANT = (select(*(colonne for colonne in VERSIONS.c if colonne.name != "rang"))
                   .where(VERSIONS.c.rang == 1)
                   .subquery("contrat_courant"))

NOMBRE = select(func.count()).select_from(CONTRAT_COURANT)

# Le filtre eau des contrats, et ce qu'un contrat ne dit pas : repris dans les réponses de l'API.
FILTRE_EAU = ("eau=true garde les contrats dont la fiche parle d'eau (lie_eau) : le mot « eau » ou « eaux », ou un mot "
              "clé comme « aqueduc » ou « égout », dans le titre ou les libellés UNSPSC (config/regles_reperage.toml, "
              "[lie_eau]). C'est volontairement trop large : une seule classification suffit, comme « Camion-citerne à "
              "eau pour la lutte contre les incendies ». eau=false garde les autres.")
REMARQUES = ("Un contrat lié à l'eau n'est pas un PGA-Eau : les PGA-Eau repérés sont dans les démarches "
             "(/municipalites/{code} et /demarches).",
             "Le montant est celui publié pour le contrat : ce n'est pas une dépense payée.",
             "Chaque contrat est donné dans sa dernière version, celle de la fiche la plus récente de son dossier.",
             "Seuls les exports du SEAO chargés sont lus (voir /sources) ; un contrat peut y avoir été signé bien avant.")


def requete_du_nombre():
    """Le texte SQL de NOMBRE, pour la connexion psycopg du chargement : le 1 du rang y est écrit en clair."""
    return str(NOMBRE.compile(dialect=DIALECTE, compile_kwargs={"literal_binds": True}))
