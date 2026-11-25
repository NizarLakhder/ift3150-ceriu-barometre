"""La connexion à PostgreSQL, et la création des schémas, des tables et des vues dans une base déjà créée.

Rien n'est validé ici : charger_base.py décide des commits.
"""

import os

import psycopg

from barometre.chemins import SCHEMA_SQL, VUES_SQL
from barometre.modele.structure import instructions


def connecter():
    """Ouvre la connexion. Le mot de passe vient du fichier pgpass.conf de PostgreSQL."""
    return psycopg.connect(
        host=os.environ.get("BAROMETRE_HOTE", "localhost"), port=int(os.environ.get("BAROMETRE_PORT", "5433")),
        dbname=os.environ.get("BAROMETRE_BASE", "barometre"), user=os.environ.get("BAROMETRE_COMPTE", "barometre"),
        connect_timeout=10)


def preparer_schemas(connexion, reinitialiser):
    """Efface les quatre schémas si on le demande, puis crée les schémas, les tables et les vues s'ils manquent.

    Dans l'ordre : schema.sql (extensions, schémas, recherche), les instructions tirées des classes de
    barometre/modele/ (types énumérés, tables, index), puis vues.sql. La base elle-même existe déjà. Rien n'est
    validé ici : executer_chargement fait le commit.
    """
    if reinitialiser:
        connexion.execute("DROP SCHEMA IF EXISTS analyses, seao, organismes, territoire CASCADE")
        print("Schémas du projet effacés.")
    if connexion.execute("SELECT to_regnamespace('seao')").fetchone()[0] is None:
        connexion.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
        for instruction in instructions():
            connexion.execute(instruction)
        connexion.execute(VUES_SQL.read_text(encoding="utf-8"))
        print("Schémas, tables et vues créés (schema.sql, classes de barometre/modele/, vues.sql).")
