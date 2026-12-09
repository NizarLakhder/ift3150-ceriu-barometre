"""Tests de la dernière version de chaque contrat (barometre/bd/requetes/contrat_courant.py) et de son compte en fin de
chargement.

Commande : python -B -m unittest -v tests.test_contrat_courant

Sans PostgreSQL : la requête s'exécute sur une petite BD SQLite en mémoire, qui a les cinq tables lues (avec
seulement les colonnes utiles) dans un schéma seao. row_number() OVER (...) y fonctionne comme dans PostgreSQL.
Le calcul sur les vraies données se vérifie contre une BD chargée, hors des tests.
"""

import unittest
from datetime import datetime
from decimal import Decimal
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.pool import StaticPool

import charger_base
from barometre.bd.requetes.contrat_courant import CONTRAT_COURANT, NOMBRE, requete_du_nombre

TABLES = ("CREATE TABLE seao.dossier (dossier_id INTEGER PRIMARY KEY, ocid TEXT NOT NULL UNIQUE)",
          "CREATE TABLE seao.fiche (fiche_id INTEGER PRIMARY KEY, dossier_id INTEGER NOT NULL, release_id TEXT NOT NULL, "
          "acheteur_id TEXT NOT NULL, UNIQUE (dossier_id, release_id))",
          "CREATE TABLE seao.identifiant_fournisseur (identifiant TEXT PRIMARY KEY, fournisseur_id INTEGER NOT NULL)",
          "CREATE TABLE seao.attribution (attribution_id INTEGER PRIMARY KEY, fiche_id INTEGER NOT NULL, numero TEXT NOT NULL, "
          "identifiant_fournisseur TEXT NOT NULL, UNIQUE (fiche_id, numero))",
          "CREATE TABLE seao.contrat (contrat_id INTEGER PRIMARY KEY, attribution_id INTEGER NOT NULL UNIQUE, numero TEXT NOT NULL, "
          "statut TEXT, date_signature TEXT, date_fin TEXT, montant NUMERIC, devise TEXT)")

# Les colonnes de l'ancienne vue analyses.contrat_courant, dans son ordre.
COLONNES_DE_LA_VUE = ["contrat_id", "dossier_id", "ocid", "numero", "fiche_id", "release_id", "statut", "date_signature",
                      "date_fin", "montant", "devise", "identifiant_fournisseur", "fournisseur_id", "acheteur_id"]


def base_de_test():
    """Une BD SQLite en mémoire, avec le schéma seao et ses cinq tables."""
    moteur = create_engine("sqlite://", poolclass=StaticPool)  # une seule connexion : le schéma attaché reste

    @event.listens_for(moteur, "connect")
    def attacher(connexion, _):
        connexion.execute("ATTACH DATABASE ':memory:' AS seao")

    with moteur.begin() as connexion:
        for instruction in TABLES:
            connexion.execute(text(instruction))
        connexion.execute(text("INSERT INTO seao.identifiant_fournisseur VALUES ('FO-1', 1), ('FO-2', 2)"))
    return moteur


class ContratCourantTests(unittest.TestCase):
    """La version gardée de chaque contrat : celle de la fiche la plus récente de son dossier."""

    def setUp(self):
        self.moteur = base_de_test()
        self.numero = 0

    def executer(self, instruction, valeurs):
        with self.moteur.begin() as connexion:
            connexion.execute(text(instruction), valeurs)

    def dossier(self, dossier_id):
        self.executer("INSERT INTO seao.dossier VALUES (:d, :ocid)", {"d": dossier_id, "ocid": f"ocds-ec9k95-{dossier_id}"})

    def fiche(self, fiche_id, dossier_id, release_id, acheteur="OP-1"):
        self.executer("INSERT INTO seao.fiche VALUES (:f, :d, :r, :a)",
                      {"f": fiche_id, "d": dossier_id, "r": release_id, "a": acheteur})

    def contrat(self, fiche_id, numero, montant, fournisseur="FO-1", statut="active"):
        """Une attribution de la fiche et son contrat ; rend le numéro interne du contrat."""
        self.numero += 1
        self.executer("INSERT INTO seao.attribution VALUES (:n, :f, :numero, :fo)",
                      {"n": self.numero, "f": fiche_id, "numero": f"A-{numero}", "fo": fournisseur})
        self.executer("INSERT INTO seao.contrat VALUES (:n, :n, :numero, :statut, '2026-09-01', NULL, :montant, 'CAD')",
                      {"n": self.numero, "numero": numero, "statut": statut, "montant": montant})
        return self.numero

    def lignes(self):
        with self.moteur.connect() as connexion:
            requete = select(CONTRAT_COURANT).order_by(CONTRAT_COURANT.c.dossier_id, CONTRAT_COURANT.c.numero)
            return [ligne._asdict() for ligne in connexion.execute(requete)]

    def nombre(self):
        with self.moteur.connect() as connexion:
            return connexion.execute(NOMBRE).scalar_one()

    def test_les_colonnes_sont_celles_de_l_ancienne_vue(self):
        self.assertEqual(list(CONTRAT_COURANT.c.keys()), COLONNES_DE_LA_VUE)

    def test_un_contrat_publie_une_fois(self):
        self.dossier(1)
        self.fiche(10, 1, "20260901120000", acheteur="OP-7")
        contrat = self.contrat(10, "C-1", 1500, fournisseur="FO-2")
        self.assertEqual(self.lignes(), [{
            "contrat_id": contrat, "dossier_id": 1, "ocid": "ocds-ec9k95-1", "numero": "C-1", "fiche_id": 10,
            "release_id": "20260901120000", "statut": "active", "date_signature": datetime(2026, 9, 1), "date_fin": None,
            "montant": Decimal(1500), "devise": "CAD", "identifiant_fournisseur": "FO-2", "fournisseur_id": 2, "acheteur_id": "OP-7"}])
        self.assertEqual(self.nombre(), 1)

    def test_la_version_de_la_fiche_la_plus_recente_est_gardee(self):
        # La fiche la plus récente est chargée d'abord et a le plus petit numéro interne : seul release_id compte.
        self.dossier(1)
        self.fiche(10, 1, "20260915080000")
        self.fiche(11, 1, "20260901120000")
        recent = self.contrat(10, "C-1", 2000, statut="terminated")
        self.contrat(11, "C-1", 1500)
        lignes = self.lignes()
        self.assertEqual([(l["contrat_id"], l["fiche_id"], l["montant"], l["statut"]) for l in lignes],
                         [(recent, 10, 2000, "terminated")])
        self.assertEqual(self.nombre(), 1)

    def test_le_numero_de_fiche_se_compare_comme_un_texte(self):
        # Même longueur, 14 chiffres : l'ordre alphabétique est celui du temps (décembre après septembre).
        self.dossier(1)
        self.fiche(10, 1, "20260930235959")
        self.fiche(11, 1, "20261201000000")
        self.contrat(10, "C-1", 100)
        decembre = self.contrat(11, "C-1", 300)
        self.assertEqual([l["contrat_id"] for l in self.lignes()], [decembre])

    def test_deux_contrats_du_meme_dossier_comptent_deux_fois(self):
        self.dossier(1)
        self.fiche(10, 1, "20260901120000")
        self.fiche(11, 1, "20260915080000")
        self.contrat(10, "C-1", 100)
        self.contrat(11, "C-1", 150)
        self.contrat(11, "C-2", 200)
        self.assertEqual([(l["numero"], l["montant"]) for l in self.lignes()], [("C-1", 150), ("C-2", 200)])
        self.assertEqual(self.nombre(), 2)

    def test_le_meme_numero_dans_deux_dossiers_compte_deux_fois(self):
        for dossier, fiche in ((1, 10), (2, 20)):
            self.dossier(dossier)
            self.fiche(fiche, dossier, "20260901120000")
            self.contrat(fiche, "C-1", 100 * dossier)
        self.assertEqual([(l["dossier_id"], l["montant"]) for l in self.lignes()], [(1, 100), (2, 200)])
        self.assertEqual(self.nombre(), 2)

    def test_une_base_sans_contrat_donne_zero(self):
        self.assertEqual(self.lignes(), [])
        self.assertEqual(self.nombre(), 0)


class CompteEnFinDeChargementTests(unittest.TestCase):
    """Le compte affiché par charger_base.py, sans la vue analyses.contrat_courant."""

    def test_la_requete_n_a_ni_vue_ni_parametre(self):
        sql = requete_du_nombre()
        self.assertIn("row_number() OVER (PARTITION BY seao.fiche.dossier_id, seao.contrat.numero "
                      "ORDER BY seao.fiche.release_id DESC)", sql)
        self.assertIn("WHERE versions.rang = 1", sql)
        self.assertNotIn("analyses.contrat_courant", sql)
        self.assertNotIn("%(", sql)
        self.assertNotIn(":rang", sql)

    def test_afficher_contenu_compte_les_contrats_courants_en_dernier(self):
        connexion = MagicMock()
        connexion.execute.return_value.fetchone.return_value = (7,)
        with patch("builtins.print") as afficher:
            charger_base.afficher_contenu(connexion)
        requetes = [appel.args[0] for appel in connexion.execute.call_args_list]
        self.assertEqual(len(requetes), 13)
        self.assertEqual(requetes[-1], requete_du_nombre())
        self.assertFalse(any("analyses." in r for r in requetes[:-1]))
        self.assertEqual(afficher.call_args_list[-1].args[0], f"  {'contrats courants':<28} {7:>7}")


if __name__ == "__main__":
    unittest.main()
