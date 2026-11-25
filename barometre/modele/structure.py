"""La structure de la base, tirée des classes de barometre/modele/ : types énumérés, tables et index.

schema.sql crée d'abord les extensions, les quatre schémas et la configuration de recherche ; instructions()
donne ensuite, dans l'ordre, les types énumérés, les tables (celles dont d'autres dépendent d'abord) et les
index, tels que les classes les déclarent ; vues.sql crée enfin les vues. Rien n'est exécuté ici :
barometre/chargement/base_de_donnees.py exécute ces instructions dans la transaction du chargement.
"""

from sqlalchemy.dialects.postgresql import psycopg
from sqlalchemy.dialects.postgresql.named_types import CreateEnumType
from sqlalchemy.schema import CreateIndex, CreateTable
from sqlmodel import SQLModel

from barometre.modele import analyses, organismes, seao, territoire

SCHEMAS = ("territoire", "organismes", "seao", "analyses")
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
    """Les instructions SQL qui créent les types énumérés, les tables, puis les index des classes."""
    sql = [str(CreateEnumType(type_enumere).compile(dialect=DIALECTE)).strip() for type_enumere in TYPES]
    sql += [str(CreateTable(table).compile(dialect=DIALECTE)).strip() for table in tables()]
    for table in tables():
        sql += [str(CreateIndex(index).compile(dialect=DIALECTE)).strip() for index in sorted(table.indexes, key=lambda i: i.name)]
    return sql
