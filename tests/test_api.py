"""Tests de l'API (api.py) : routes, filtres, erreurs et lecture seule.

Commande : python -B -m unittest -v tests.test_api

Aucune base : un dépôt simulé remplace les lectures et note les demandes qu'il reçoit. Les lectures réelles
se vérifient contre une base chargée, hors des tests.
"""

import os
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient

import api

POINTE_CLAIRE = {"code_geographique": "66097", "nom": "Pointe-Claire", "designation": "Ville", "population": 31380,
                 "region_code": "06", "mrc_code": None, "etat": "pga", "etat_libelle": "PGA-Eau repéré dans le SEAO",
                 "nb_dossiers_pga_eau": 1, "nb_dossiers_lies": 0, "nb_outils": 0, "derniere_date": date(2026, 5, 21)}
DEMARCHE = {"demarche_id": 3, "organisme": "Ville de Pointe-Claire", "code_geographique": "66097", "plan": "pga_eau",
            "classement": "elaboration", "etat": "mandat_attribue", "date_attribution": date(2026, 5, 21),
            "date_publication": None, "montant": Decimal("22995.00"), "ocid": "ocds-ec9k95-20148578", "lien": None,
            "source": "SEAO"}


class DepotSimule:
    """Répond comme Depot, avec des données fixes, et note chaque demande."""

    def __init__(self):
        self.demandes = []

    def municipalite(self, code):
        self.demandes.append(("municipalite", code))
        if code != "66097":
            return None
        return {**POINTE_CLAIRE, "region": "Montréal", "mrc": None, "superficie_km2": Decimal("34.5"), "demarches": [DEMARCHE]}

    def municipalites(self, region, mrc, etat, limite, decalage):
        self.demandes.append(("municipalites", region, mrc, etat, limite, decalage))
        return 1, [POINTE_CLAIRE]

    def etats(self):
        self.demandes.append(("etats",))
        return [{"etat": code, "libelle": libelle, "nombre": n} for (code, libelle), n in zip(api.ETATS.items(), (10, 11, 5, 1255))]

    def demarches(self, classement=None, etat=None, code_geographique=None):
        self.demandes.append(("demarches", classement, etat, code_geographique))
        return [DEMARCHE]


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.depot = DepotSimule()
        api.app.dependency_overrides[api.obtenir_depot] = lambda: self.depot
        self.client = TestClient(api.app)

    def tearDown(self):
        api.app.dependency_overrides.clear()

    def test_une_municipalite_par_son_code(self):
        reponse = self.client.get("/municipalites/66097")
        self.assertEqual(reponse.status_code, 200)
        fiche = reponse.json()
        self.assertEqual((fiche["nom"], fiche["etat"], fiche["region"], fiche["superficie_km2"]),
                         ("Pointe-Claire", "pga", "Montréal", "34.5"))
        self.assertEqual(fiche["demarches"][0]["montant"], "22995.00")  # en texte : les cents restent exacts
        self.assertEqual(fiche["derniere_date"], "2026-05-21")

    def test_un_code_inconnu_rend_404(self):
        reponse = self.client.get("/municipalites/99999")
        self.assertEqual(reponse.status_code, 404)
        self.assertIn("99999", reponse.json()["detail"])

    def test_un_code_mal_forme_est_refuse_sans_lire_la_base(self):
        for code in ("6609", "66097a", "abcde"):
            with self.subTest(code=code):
                self.assertEqual(self.client.get(f"/municipalites/{code}").status_code, 422)
        self.assertEqual(self.depot.demandes, [])

    def test_la_liste_transmet_les_filtres_et_la_pagination(self):
        reponse = self.client.get("/municipalites", params={"region": "06", "etat": "pga", "limite": 2, "decalage": 1})
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.json()["total"], 1)
        self.assertEqual((reponse.json()["limite"], reponse.json()["decalage"]), (2, 1))
        self.assertEqual(self.depot.demandes, [("municipalites", "06", None, "pga", 2, 1)])
        self.client.get("/municipalites")
        self.assertEqual(self.depot.demandes[-1], ("municipalites", None, None, None, 50, 0))

    def test_un_filtre_invalide_est_refuse_sans_lire_la_base(self):
        for parametres in ({"etat": "inconnu"}, {"region": "6"}, {"limite": 0}, {"decalage": -1}, {"limite": 2001}):
            with self.subTest(parametres=parametres):
                self.assertEqual(self.client.get("/municipalites", params=parametres).status_code, 422)
        self.assertEqual(self.depot.demandes, [])

    def test_la_repartition_des_quatre_etats(self):
        reponse = self.client.get("/etats")
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual([(e["etat"], e["nombre"]) for e in reponse.json()],
                         [("pga", 10), ("liee", 11), ("outil", 5), ("aucune", 1255)])

    def test_les_demarches_filtrees(self):
        reponse = self.client.get("/demarches", params={"classement": "elaboration", "etat": "mandat_attribue"})
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.json()[0]["ocid"], "ocds-ec9k95-20148578")
        self.assertEqual(self.depot.demandes, [("demarches", "elaboration", "mandat_attribue", None)])
        self.assertEqual(self.client.get("/demarches", params={"classement": "inconnu"}).status_code, 422)

    def test_seule_la_lecture_est_permise(self):
        for methode, chemin in (("post", "/municipalites"), ("put", "/municipalites/66097"), ("delete", "/demarches"),
                                ("patch", "/etats")):
            with self.subTest(methode=methode, chemin=chemin):
                self.assertEqual(getattr(self.client, methode)(chemin).status_code, 405)

    def test_la_connexion_est_en_lecture_seule_et_sans_mot_de_passe(self):
        self.assertIn("-c default_transaction_read_only=on", api.OPTIONS_DE_CONNEXION["options"])
        variables = {"BAROMETRE_HOTE": "hote.exemple", "BAROMETRE_PORT": "6543", "BAROMETRE_BASE": "postgres",
                     "BAROMETRE_COMPTE": "lecteur"}
        with patch.dict(os.environ, variables):
            adresse = api.adresse_de_la_base()
        self.assertEqual((adresse.drivername, adresse.host, adresse.port, adresse.database, adresse.username, adresse.password),
                         ("postgresql+psycopg", "hote.exemple", 6543, "postgres", "lecteur", None))

    def test_chaque_etat_garde_son_mot_court_et_son_texte(self):
        # Ce que reçoivent les utilisateurs de l'API, mot pour mot : les changer changerait ses réponses.
        self.assertEqual(api.ETATS, {"pga": "PGA-Eau repéré dans le SEAO", "liee": "démarche liée repérée dans le SEAO",
                                     "outil": "outil seulement repéré dans le SEAO",
                                     "aucune": "aucune trace dans les exports chargés"})


if __name__ == "__main__":
    unittest.main()
