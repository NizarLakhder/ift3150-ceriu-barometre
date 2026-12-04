"""Tests du calcul de l'état du PGA-Eau (barometre/requetes/etat_pga_eau.py) et des lectures de l'API qui s'en servent.

Commande : python -B -m unittest -v tests.test_etat_pga_eau

Sans PostgreSQL : la requête s'exécute sur une petite BD SQLite en mémoire, qui a les trois tables lues (avec
seulement les colonnes utiles) dans des schémas du même nom. LEFT JOIN, COUNT ... FILTER, CASE et MAX/COALESCE y
fonctionnent comme dans PostgreSQL. Le calcul sur les vraies données se vérifie contre une BD chargée, hors des tests.
"""

import unittest
from datetime import date

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.pool import StaticPool
from sqlmodel import Session

import api
from barometre.requetes.etat_pga_eau import ETAT_PGA_EAU, ETATS

TABLES = ("CREATE TABLE territoire.municipalite (code_geographique TEXT PRIMARY KEY, nom TEXT NOT NULL, "
          "designation TEXT NOT NULL, population INTEGER, region_code TEXT NOT NULL, mrc_code TEXT)",
          "CREATE TABLE organismes.organisme (organisme_id INTEGER PRIMARY KEY, nom TEXT NOT NULL, code_geographique TEXT)",
          "CREATE TABLE analyses.demarche (demarche_id INTEGER PRIMARY KEY, organisme_id INTEGER NOT NULL, plan TEXT NOT NULL, "
          "classement TEXT NOT NULL, date_attribution DATE, date_publication DATE)")


def base_de_test():
    """Une BD SQLite en mémoire, avec les schémas territoire, organismes et analyses, et leurs trois tables."""
    moteur = create_engine("sqlite://", poolclass=StaticPool)  # une seule connexion : les schémas attachés restent

    @event.listens_for(moteur, "connect")
    def attacher(connexion, _):
        for schema in ("territoire", "organismes", "analyses"):
            connexion.execute(f"ATTACH DATABASE ':memory:' AS {schema}")

    with moteur.begin() as connexion:
        for instruction in TABLES:
            connexion.execute(text(instruction))
    return moteur


class EtatPgaEauTests(unittest.TestCase):
    """L'état d'une municipalité selon ses démarches, avec l'ordre de priorité des quatre états."""

    def setUp(self):
        self.moteur = base_de_test()
        self.numero = 0

    def municipalite(self, code, region="05", mrc="AR450", population=1000):
        with self.moteur.begin() as connexion:
            connexion.execute(text("INSERT INTO territoire.municipalite VALUES (:code, :nom, 'Ville', :pop, :region, :mrc)"),
                              {"code": code, "nom": f"Ville {code}", "pop": population, "region": region, "mrc": mrc})

    def organisme(self, numero, code_geographique):
        with self.moteur.begin() as connexion:
            connexion.execute(text("INSERT INTO organismes.organisme VALUES (:n, :nom, :code)"),
                              {"n": numero, "nom": f"Organisme {numero}", "code": code_geographique})

    def demarche(self, organisme, classement, attribution=None, publication=None, plan="pga_eau"):
        self.numero += 1
        with self.moteur.begin() as connexion:
            connexion.execute(text("INSERT INTO analyses.demarche VALUES (:n, :o, :plan, :classement, :a, :p)"),
                              {"n": self.numero, "o": organisme, "plan": plan, "classement": classement,
                               "a": attribution, "p": publication})

    def ligne(self, code):
        with self.moteur.connect() as connexion:
            return connexion.execute(select(ETAT_PGA_EAU).where(ETAT_PGA_EAU.c.code_geographique == code)).one()._asdict()

    def ville_avec(self, *classements):
        """La municipalité 00001, son organisme 1 et une démarche par classement donné."""
        self.municipalite("00001")
        self.organisme(1, "00001")
        for classement in classements:
            self.demarche(1, classement)
        return self.ligne("00001")

    def test_sans_demarche_aucune_trace(self):
        ligne = self.ville_avec()
        self.assertEqual((ligne["etat"], ligne["nb_dossiers_pga_eau"], ligne["nb_dossiers_lies"], ligne["nb_outils"],
                          ligne["derniere_date"]), (ETATS["aucune"], 0, 0, 0, None))

    def test_une_municipalite_sans_organisme_garde_sa_ligne(self):
        self.municipalite("00002")
        self.assertEqual(self.ligne("00002")["etat"], ETATS["aucune"])

    def test_un_outil_seul_donne_outil_seulement(self):
        self.assertEqual(self.ville_avec("outil")["etat"], ETATS["outil"])

    def test_chaque_demarche_liee_donne_demarche_liee(self):
        for classement in ("plan_intervention", "plan_gestion_actifs", "demarche_voisine"):
            with self.subTest(classement=classement):
                self.setUp()
                ligne = self.ville_avec(classement)
                self.assertEqual((ligne["etat"], ligne["nb_dossiers_lies"]), (ETATS["liee"], 1))

    def test_une_etape_suffit_pour_pga_eau(self):
        self.assertEqual(self.ville_avec("etape")["etat"], ETATS["pga"])

    def test_un_outil_et_un_plan_d_intervention_donnent_demarche_liee(self):
        ligne = self.ville_avec("outil", "plan_intervention")
        self.assertEqual((ligne["etat"], ligne["nb_dossiers_pga_eau"], ligne["nb_dossiers_lies"], ligne["nb_outils"]),
                         (ETATS["liee"], 0, 1, 1))

    def test_l_elaboration_l_emporte_sur_toutes_les_autres_categories(self):
        ligne = self.ville_avec("outil", "plan_intervention", "demarche_voisine", "elaboration", "outil")
        self.assertEqual((ligne["etat"], ligne["nb_dossiers_pga_eau"], ligne["nb_dossiers_lies"], ligne["nb_outils"]),
                         (ETATS["pga"], 1, 2, 2))

    def test_la_derniere_date_prend_l_attribution_a_defaut_la_publication(self):
        self.municipalite("00001")
        self.organisme(1, "00001")
        self.demarche(1, "elaboration", attribution=date(2025, 1, 10), publication=date(2024, 12, 1))
        self.demarche(1, "outil", publication=date(2026, 3, 1))  # sans attribution : sa publication compte
        self.assertEqual(self.ligne("00001")["derniere_date"], date(2026, 3, 1))

    def test_les_demarches_d_un_autre_plan_ne_comptent_pas(self):
        # Le type plan de PostgreSQL n'a encore que pga_eau ; SQLite permet d'essayer un autre plan.
        self.municipalite("00001")
        self.organisme(1, "00001")
        self.demarche(1, "elaboration", plan="plan_climat")
        ligne = self.ligne("00001")
        self.assertEqual((ligne["etat"], ligne["nb_dossiers_pga_eau"]), (ETATS["aucune"], 0))

    def test_une_regie_sans_code_geographique_ne_change_aucune_municipalite(self):
        self.municipalite("00001")
        self.organisme(1, None)  # une régie : pas de municipalité
        self.demarche(1, "elaboration")
        self.assertEqual(self.ligne("00001")["etat"], ETATS["aucune"])

    def test_deux_organismes_d_une_meme_municipalite_comptent_ensemble(self):
        self.municipalite("00001")
        self.organisme(1, "00001")
        self.organisme(2, "00001")
        self.demarche(1, "outil")
        self.demarche(2, "plan_intervention")
        ligne = self.ligne("00001")
        self.assertEqual((ligne["etat"], ligne["nb_dossiers_lies"], ligne["nb_outils"]), (ETATS["liee"], 1, 1))

    def test_les_quatre_etats_du_plus_fort_au_plus_faible(self):
        self.assertEqual(list(ETATS), ["pga", "liee", "outil", "aucune"])

    def test_la_requete_lit_les_tables_et_plus_la_vue(self):
        sql = str(select(ETAT_PGA_EAU).compile(dialect=postgresql.dialect()))
        self.assertNotIn("analyses.etat_pga_eau", sql)
        self.assertIn("FROM territoire.municipalite LEFT OUTER JOIN organismes.organisme", sql)
        self.assertIn("count(analyses.demarche.demarche_id) FILTER (WHERE", sql)


class LecturesDeLApiTests(unittest.TestCase):
    """Depot.municipalites et Depot.etats lisent ETAT_PGA_EAU comme ils lisaient la vue."""

    def setUp(self):
        self.moteur = base_de_test()
        with self.moteur.begin() as connexion:
            for code, region, mrc in (("00003", "05", "AR450"), ("00001", "05", "AR450"), ("00002", "05", None),
                                      ("00004", "06", None)):
                connexion.execute(text("INSERT INTO territoire.municipalite VALUES (:c, :n, 'Ville', 100, :r, :m)"),
                                  {"c": code, "n": f"Ville {code}", "r": region, "m": mrc})
            connexion.execute(text("INSERT INTO organismes.organisme VALUES (1, 'Ville 00001', '00001'), "
                                   "(2, 'Ville 00002', '00002')"))
            connexion.execute(text("INSERT INTO analyses.demarche VALUES (1, 1, 'pga_eau', 'elaboration', NULL, NULL), "
                                   "(2, 2, 'pga_eau', 'outil', NULL, NULL)"))
        self.session = Session(self.moteur)
        self.depot = api.Depot(self.session)

    def tearDown(self):
        self.session.close()

    def test_les_filtres_le_total_et_l_ordre_des_codes(self):
        total, lignes = self.depot.municipalites(region="05")
        self.assertEqual((total, [m["code_geographique"] for m in lignes]), (3, ["00001", "00002", "00003"]))
        total, lignes = self.depot.municipalites(mrc="AR450", etat="aucune")
        self.assertEqual((total, [m["code_geographique"] for m in lignes]), (1, ["00003"]))
        self.assertEqual(lignes[0]["etat_libelle"], ETATS["aucune"])

    def test_la_pagination_garde_le_total(self):
        total, lignes = self.depot.municipalites(limite=2, decalage=1)
        self.assertEqual((total, [m["code_geographique"] for m in lignes]), (4, ["00002", "00003"]))
        self.assertEqual(self.depot.municipalites(limite=2, decalage=10), (4, []))

    def test_les_quatre_etats_meme_nuls(self):
        self.assertEqual([(e["etat"], e["nombre"]) for e in self.depot.etats()],
                         [("pga", 1), ("liee", 0), ("outil", 1), ("aucune", 2)])


if __name__ == "__main__":
    unittest.main()
