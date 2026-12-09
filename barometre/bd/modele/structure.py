"""La structure de la BD, créée depuis le code : extensions, schémas et recherche, puis les types énumérés, les
tables et les index que déclarent les classes de barometre/bd/modele/.

instructions() les donne dans l'ordre d'exécution, chaque objet après ce dont il a besoin. Rien n'est exécuté ici :
barometre/bd/chargement/base_de_donnees.py exécute ces instructions dans la transaction du chargement.
"""

from sqlalchemy.dialects.postgresql import psycopg
from sqlalchemy.dialects.postgresql.named_types import CreateEnumType
from sqlalchemy.schema import CreateIndex, CreateSchema, CreateTable
from sqlmodel import SQLModel

from barometre.bd.modele import analyses, organismes, seao, territoire

# Les extensions restent écrites en SQL : SQLAlchemy n'a pas d'objet pour elles. unaccent retire les accents, pg_trgm
# compare des noms proches (index organisme_nom_proche et municipalite_nom_proche). IF NOT EXISTS : --reinitialiser
# efface les quatre schémas, pas les extensions.
EXTENSIONS = ("CREATE EXTENSION IF NOT EXISTS unaccent", "CREATE EXTENSION IF NOT EXISTS pg_trgm")
# Un schéma par groupe de tables. « analyse » est un mot réservé de PostgreSQL, d'où « analyses ».
SCHEMAS = ("territoire", "organismes", "seao", "analyses")
# La recherche en français qui ignore les accents, en SQL elle aussi : « reseau eau » trouve « Réseau d'eau ». La
# colonne calculée seao.fiche.titre_recherche s'en sert, donc elle vient avant les tables.
RECHERCHE = ("CREATE TEXT SEARCH CONFIGURATION analyses.fr_sans_accents (COPY = pg_catalog.french)",
             "ALTER TEXT SEARCH CONFIGURATION analyses.fr_sans_accents "
             "ALTER MAPPING FOR hword, hword_part, word WITH unaccent, french_stem")
# Les types énumérés, dans l'ordre de leur création.
TYPES = (organismes.TYPE_ORGANISME, seao.TAG, seao.STATUT_AVIS, seao.METHODE, seao.CATEGORIE, seao.STATUT_ATTRIBUTION,
         seao.STATUT_CONTRAT, seao.DEVISE, seao.TYPE_FICHIER, analyses.NATURE_TRANSACTION, analyses.FAMILLE_ACTIFS_EAU,
         analyses.PLAN, analyses.CLASSEMENT_DEMARCHE, analyses.ETAT_DEMARCHE)
# Paramètres nommés : le « % » d'un CHECK ... LIKE 'OP-%' reste simple, comme il doit être exécuté.
DIALECTE = psycopg.dialect(paramstyle="named")


def tables():
    """Les tables des quatre schémas, celles dont d'autres dépendent d'abord (clés étrangères)."""
    return [table for table in SQLModel.metadata.sorted_tables if table.schema in SCHEMAS]


def instructions():
    """Les instructions SQL qui créent la structure : extensions, schémas, recherche, types énumérés, tables, puis
    index."""
    sql = list(EXTENSIONS)
    sql += [str(CreateSchema(schema).compile(dialect=DIALECTE)).strip() for schema in SCHEMAS]
    sql += list(RECHERCHE)
    sql += [str(CreateEnumType(type_enumere).compile(dialect=DIALECTE)).strip() for type_enumere in TYPES]
    sql += [str(CreateTable(table).compile(dialect=DIALECTE)).strip() for table in tables()]
    for table in tables():
        sql += [str(CreateIndex(index).compile(dialect=DIALECTE)).strip() for index in sorted(table.indexes, key=lambda i: i.name)]
    return sql
