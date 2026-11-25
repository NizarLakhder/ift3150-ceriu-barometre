"""Tests de la structure de la base : les instructions tirées des classes, schema.sql, vues.sql et leur ordre.

Commande : python -B -m unittest -v tests.test_structure

Aucune connexion. Que la structure créée soit identique à celle de la base de référence se vérifie hors des
tests, dans le catalogue de PostgreSQL.
"""

import re
import unittest
from pathlib import Path
from unittest.mock import MagicMock, call, patch

from barometre.chargement import base_de_donnees
from barometre.modele.structure import TYPES, instructions, tables

RACINE = Path(__file__).resolve().parent.parent
INDEX = {"fiche_acheteur", "fiche_tags", "fiche_titre_recherche", "fiche_fichier_fichier", "identifiant_fournisseur_entreprise",
         "attribution_fournisseur", "soumissionnaire_fournisseur", "municipalite_nom_proche", "organisme_nom_proche"}


class InstructionsTests(unittest.TestCase):
    """Les instructions tirées des classes : types énumérés, puis tables, puis index."""

    def setUp(self):
        self.sql = instructions()

    def test_les_types_puis_les_tables_puis_les_index(self):
        sortes = [re.match(r"CREATE (TYPE|TABLE|INDEX)", s).group(1) for s in self.sql]
        self.assertEqual(sortes, ["TYPE"] * 14 + ["TABLE"] * 21 + ["INDEX"] * 9)
        self.assertEqual(len(TYPES), 14)
        self.assertEqual({re.search(r"CREATE TABLE (\S+)", s).group(1) for s in self.sql if s.startswith("CREATE TABLE")},
                         {t.fullname for t in tables()})
        self.assertEqual({re.search(r"CREATE INDEX (\S+)", s).group(1) for s in self.sql if s.startswith("CREATE INDEX")}, INDEX)

    def test_une_table_vient_apres_celles_qu_elle_reference(self):
        creees = []
        for instruction in (s for s in self.sql if s.startswith("CREATE TABLE")):
            for reference in re.findall(r"REFERENCES (\S+) \(", instruction):
                self.assertIn(reference, creees + [re.search(r"CREATE TABLE (\S+)", instruction).group(1)])
            creees.append(re.search(r"CREATE TABLE (\S+)", instruction).group(1))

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


class FichiersSqlTests(unittest.TestCase):
    """schema.sql ne crée plus que ce qui précède les tables ; vues.sql, les cinq vues."""

    def test_schema_sql_ne_declare_plus_ni_table_ni_type_ni_index(self):
        schema = (RACINE / "schema.sql").read_text(encoding="utf-8")
        for mot in ("CREATE TABLE", "CREATE TYPE", "CREATE INDEX", "CREATE VIEW"):
            self.assertNotIn(mot, schema)
        self.assertEqual(re.findall(r"CREATE SCHEMA (\w+);", schema), ["territoire", "organismes", "seao", "analyses"])
        self.assertIn("CREATE TEXT SEARCH CONFIGURATION analyses.fr_sans_accents", schema)

    def test_vues_sql_cree_les_cinq_vues(self):
        vues = (RACINE / "vues.sql").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"CREATE VIEW (\S+) AS", vues), ["analyses.derniere_fiche", "analyses.contrat_courant",
                                                                     "analyses.fiche_municipale", "analyses.contenu_fichier",
                                                                     "analyses.etat_pga_eau"])


class PreparerSchemasTests(unittest.TestCase):
    """preparer_schemas : schema.sql, puis les instructions des classes, puis vues.sql, sans jamais valider."""

    def connexion(self, schemas_presents):
        connexion = MagicMock()
        connexion.execute.return_value.fetchone.return_value = (1 if schemas_presents else None,)
        return connexion

    def test_une_base_vide_recoit_tout_dans_l_ordre(self):
        attendus = ([call("SELECT to_regnamespace('seao')"), call((RACINE / "schema.sql").read_text(encoding="utf-8"))]
                    + [call(s) for s in instructions()] + [call((RACINE / "vues.sql").read_text(encoding="utf-8"))])
        connexion = self.connexion(schemas_presents=False)
        with patch.object(base_de_donnees, "SCHEMA_SQL", RACINE / "schema.sql"), \
                patch.object(base_de_donnees, "VUES_SQL", RACINE / "vues.sql"), patch("builtins.print"):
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
