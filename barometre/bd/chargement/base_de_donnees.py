"""La connexion à PostgreSQL, et la création des schémas et des tables dans une base de données déjà créée.

Rien n'est validé ici : charger_base.py décide des commits.
"""

import os

import psycopg

from barometre.bd.modele.structure import instructions


def connecter():
    """Ouvre la connexion. Le mot de passe vient du fichier pgpass.conf de PostgreSQL."""
    return psycopg.connect(
        host=os.environ.get("BAROMETRE_HOTE", "localhost"), port=int(os.environ.get("BAROMETRE_PORT", "5433")),
        dbname=os.environ.get("BAROMETRE_BASE", "barometre"), user=os.environ.get("BAROMETRE_COMPTE", "barometre"),
        connect_timeout=10)


def preparer_schemas(connexion, reinitialiser):
    """Efface les quatre schémas si on le demande, puis crée toute la structure si le schéma seao manque.

    Dans l'ordre, les instructions de barometre/bd/modele/structure.py : extensions, schémas, recherche, types
    énumérés, tables, index. La base de données elle-même existe déjà. Rien n'est validé ici :
    executer_chargement fait le commit.
    """
    if reinitialiser:
        connexion.execute("DROP SCHEMA IF EXISTS analyses, seao, organismes, territoire CASCADE")
        print("Schémas du projet effacés.")
    if connexion.execute("SELECT to_regnamespace('seao')").fetchone()[0] is None:
        for instruction in instructions():
            connexion.execute(instruction)
        print("Schémas et tables créés (barometre/bd/modele/structure.py).")
