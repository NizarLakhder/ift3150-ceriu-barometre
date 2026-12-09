"""Tests de la structure de la BD : les instructions tirées du code et leur ordre.

Commande : python -B -m unittest -v tests.test_structure

Aucune connexion. Que la structure créée soit identique à celle de la BD de référence se vérifie hors des
tests, dans le catalogue de PostgreSQL.
"""

import re
import unittest
from unittest.mock import MagicMock, call, patch

from barometre.bd.chargement import base_de_donnees
from barometre.bd.modele.structure import TYPES, instructions, tables

INDEX = {"fiche_acheteur", "fiche_tags", "fiche_titre_recherche", "fiche_fichier_fichier", "identifiant_fournisseur_entreprise",
         "attribution_fournisseur", "soumissionnaire_fournisseur", "municipalite_nom_proche", "organisme_nom_proche"}
# Ce qui doit exister avant les types et les tables, mot pour mot ce que créait l'ancien schema.sql, dans son ordre.
AVANT_LES_TABLES = [
    "CREATE EXTENSION IF NOT EXISTS unaccent",
    "CREATE EXTENSION IF NOT EXISTS pg_trgm",
    "CREATE SCHEMA territoire",
    "CREATE SCHEMA organismes",
    "CREATE SCHEMA seao",
    "CREATE SCHEMA analyses",
    "CREATE TEXT SEARCH CONFIGURATION analyses.fr_sans_accents (COPY = pg_catalog.french)",
    "ALTER TEXT SEARCH CONFIGURATION analyses.fr_sans_accents ALTER MAPPING FOR hword, hword_part, word "
    "WITH unaccent, french_stem",
]
# La sorte d'une instruction, et le nom de l'objet qu'elle crée ou modifie.
SORTE = re.compile(r"(CREATE EXTENSION IF NOT EXISTS|CREATE SCHEMA|CREATE TEXT SEARCH CONFIGURATION|"
                   r"ALTER TEXT SEARCH CONFIGURATION|CREATE TYPE|CREATE TABLE|CREATE INDEX) (\S+)")


def besoins(instruction):
    """Le nom que l'instruction crée, et ce qui doit déjà exister pour qu'elle passe : le schéma de l'objet, les
    tables qu'il référence, les types énumérés qu'il utilise, la configuration de recherche (avec ses
    correspondances), l'extension d'un dictionnaire ou d'une classe d'opérateurs, et la table d'un index."""
    sorte, nom = SORTE.match(instruction).groups()
    requis = {nom.split(".")[0]} if "." in nom else set()
    requis |= set(re.findall(r"REFERENCES (\S+) \(", instruction))
    requis |= {f"{t.schema}.{t.name}" for t in TYPES if re.search(rf" {re.escape(t.schema)}\.{t.name}\b", instruction)}
    for configuration in re.findall(r"'(\S+)'::regconfig", instruction):
        requis |= {configuration, f"{configuration} (correspondances)"}
    if sorte == "ALTER TEXT SEARCH CONFIGURATION":
        requis.add(nom)
        nom = f"{nom} (correspondances)"
    # Les objets des extensions : le dictionnaire unaccent et la classe d'opérateurs gin_trgm_ops de pg_trgm.
    if re.search(r"\bWITH unaccent\b", instruction):
        requis.add("unaccent")
    if "gin_trgm_ops" in instruction:
        requis.add("pg_trgm")
    if sorte == "CREATE INDEX":
        requis.add(re.search(r" ON (\S+)", instruction).group(1))
    return nom, requis - {nom}


class InstructionsTests(unittest.TestCase):
    """Les instructions tirées du code : extensions, schémas, recherche, types énumérés, tables, puis index."""

    def setUp(self):
        self.sql = instructions()

    def test_les_sortes_d_instructions_dans_l_ordre(self):
        sortes = [SORTE.match(s).group(1) for s in self.sql]
        self.assertEqual(sortes, ["CREATE EXTENSION IF NOT EXISTS"] * 2 + ["CREATE SCHEMA"] * 4
                         + ["CREATE TEXT SEARCH CONFIGURATION", "ALTER TEXT SEARCH CONFIGURATION"]
                         + ["CREATE TYPE"] * 14 + ["CREATE TABLE"] * 21 + ["CREATE INDEX"] * 9)
        self.assertEqual(len(TYPES), 14)
        self.assertEqual({re.search(r"CREATE TABLE (\S+)", s).group(1) for s in self.sql if s.startswith("CREATE TABLE")},
                         {t.fullname for t in tables()})
        self.assertEqual({re.search(r"CREATE INDEX (\S+)", s).group(1) for s in self.sql if s.startswith("CREATE INDEX")}, INDEX)

    def test_extensions_schemas_et_recherche_comme_l_ancien_schema_sql(self):
        self.assertEqual(self.sql[:8], AVANT_LES_TABLES)

    def test_chaque_objet_vient_apres_ce_dont_il_a_besoin(self):
        crees, vus = set(), set()
        for instruction in self.sql:
            nom, requis = besoins(instruction)
            self.assertEqual(requis - crees, set(), f"{nom} est créé avant ce dont il a besoin")
            crees.add(nom)
            vus |= {(nom, r) for r in requis}
        # Le test lit bien chaque sorte de dépendance.
        self.assertLessEqual({("analyses.fr_sans_accents", "analyses"), ("analyses.fr_sans_accents (correspondances)", "unaccent"),
                              ("seao.fiche", "analyses.fr_sans_accents (correspondances)"), ("seao.fiche", "seao.tag"),
                              ("seao.fiche", "organismes.acheteur"), ("seao.contrat", "seao.attribution"),
                              ("municipalite_nom_proche", "pg_trgm"), ("municipalite_nom_proche", "territoire.municipalite")}, vus)

    def test_les_valeurs_d_un_type_enumere_gardent_leur_ordre(self):
        self.assertIn("CREATE TYPE analyses.etat_demarche AS ENUM ('mandat_attribue', 'appel_offres_en_cours', "
                      "'appel_offres_annule', 'plan_adopte', 'plan_publie')", self.sql)

    def test_les_contraintes_gardent_un_seul_pour_cent(self):
        texte = "\n".join(self.sql)
        self.assertIn("CHECK (acheteur_id LIKE 'OP-%')", texte)
        self.assertIn("CHECK (identifiant LIKE 'FO-%')", texte)
        self.assertNotIn("%%", texte)

    def test_identites_colonne_calculee_et_noms_des_contraintes(self):
        texte = "\n".join(self.sql)
        self.assertEqual(texte.count("GENERATED ALWAYS AS IDENTITY"), 9)
        self.assertIn("titre_recherche TSVECTOR GENERATED ALWAYS AS (to_tsvector('analyses.fr_sans_accents'::regconfig, "
                      "coalesce(titre, ''))) STORED", texte)
        self.assertIn("CONSTRAINT fiche_dossier_id_release_id_key UNIQUE (dossier_id, release_id)", texte)
        self.assertIn("CONSTRAINT fiche_fichier_fiche_id_fkey FOREIGN KEY(fiche_id) REFERENCES seao.fiche (fiche_id) "
                      "ON DELETE CASCADE", texte)
        self.assertIn("CREATE INDEX municipalite_nom_proche ON territoire.municipalite USING gin (nom gin_trgm_ops)", self.sql)


class PreparerSchemasTests(unittest.TestCase):
    """preparer_schemas : les instructions du code, sans jamais valider."""

    def connexion(self, schemas_presents):
        connexion = MagicMock()
        connexion.execute.return_value.fetchone.return_value = (1 if schemas_presents else None,)
        return connexion

    def test_une_base_vide_recoit_tout_dans_l_ordre(self):
        attendus = [call("SELECT to_regnamespace('seao')")] + [call(s) for s in instructions()]
        connexion = self.connexion(schemas_presents=False)
        with patch("builtins.print"):
            base_de_donnees.preparer_schemas(connexion, reinitialiser=False)
        self.assertEqual(connexion.execute.call_args_list, attendus)
        connexion.commit.assert_not_called()

    def test_une_base_deja_creee_n_est_pas_retouchee(self):
        connexion = self.connexion(schemas_presents=True)
        base_de_donnees.preparer_schemas(connexion, reinitialiser=False)
        self.assertEqual(connexion.execute.call_args_list, [call("SELECT to_regnamespace('seao')")])
        connexion.commit.assert_not_called()

    def test_reinitialiser_efface_d_abord_les_quatre_schemas(self):
        connexion = self.connexion(schemas_presents=True)
        with patch("builtins.print"):
            base_de_donnees.preparer_schemas(connexion, reinitialiser=True)
        self.assertEqual(connexion.execute.call_args_list[0],
                         call("DROP SCHEMA IF EXISTS analyses, seao, organismes, territoire CASCADE"))
        connexion.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
