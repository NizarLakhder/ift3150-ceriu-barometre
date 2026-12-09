"""Tests de l'API (api.py) : routes, paramètres, erreurs et lecture seule.

Commande : python -B -m unittest -v tests.test_api

Deux sortes de tests. ApiTests remplace les lectures par un dépôt simulé, qui note les demandes reçues : il vérifie
les paramètres, les codes d'erreur et ce qui est refusé avant toute lecture. ApiSurUneBdDeTestTests passe par le
vrai Depot, sur la petite BD SQLite de tests/bd_de_test.py : il vérifie les réponses de bout en bout.
"""

import os
import unittest
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlmodel import Session

import api
from barometre.bd.requetes.depot import Depot
from tests.bd_de_test import nouvelle_bd, remplir_contrats_et_sources, remplir_exemple, taire_les_decimaux_de_sqlite

POINTE_CLAIRE = {"code_geographique": "66097", "nom": "Pointe-Claire", "designation": "Ville", "population": 31380,
                 "region_code": "06", "region": "Montréal", "mrc_code": None, "mrc": None, "etat": "pga",
                 "etat_libelle": "PGA-Eau repéré dans le SEAO", "nb_dossiers_pga_eau": 1, "nb_dossiers_lies": 0,
                 "nb_outils": 0, "derniere_date": date(2026, 5, 21)}
DEMARCHE = {"demarche_id": 3, "organisme": "Ville de Pointe-Claire", "code_geographique": "66097", "plan": "pga_eau",
            "classement": "elaboration", "etat": "mandat_attribue", "date_attribution": date(2026, 5, 21),
            "date_publication": None, "montant": Decimal("22995.00"), "ocid": "ocds-ec9k95-20148578", "lien": None,
            "source": "SEAO"}
CONTRAT = {"ocid": "ocds-ec9k95-20148578", "numero": "C1", "release_id": "20260521120000", "titre": "Plan de gestion des actifs",
           "url_avis": None, "organisme": "Ville de Pointe-Claire", "acheteur_id": "OP-1", "statut": "active",
           "date_signature": datetime(2026, 5, 21), "date_fin": None, "montant": Decimal("42000.75"), "devise": "CAD",
           "fournisseur": "Firme A", "neq": None, "identifiant_fournisseur": "FO-1", "lie_eau": True, "pga_eau": True}
EXPORT = {"nom": "mensuel_20260501_20260531.json", "type": "mensuel", "periode_debut": date(2026, 5, 1),
          "periode_fin": date(2026, 5, 31), "date_publication": None, "nb_fiches": 100, "nb_fiches_municipales": 40,
          "premiere_date_fiche": datetime(2012, 3, 29), "derniere_date_fiche": datetime(2026, 5, 30)}


class DepotSimule:
    """Répond comme Depot, avec des données fixes, et note chaque demande avec ses paramètres."""

    def __init__(self):
        self.demandes = []

    def noter(self, lecture, **parametres):
        self.demandes.append((lecture, parametres))

    def municipalite(self, code):
        self.noter("municipalite", code=code)
        if code != "66097":
            return None
        return {**POINTE_CLAIRE, "superficie_km2": Decimal("34.5"), "demarches": [DEMARCHE]}

    def municipalites(self, region=None, mrc=None, etat=None, nom=None, population_min=None, population_max=None,
                      limite=50, decalage=0):
        self.noter("municipalites", region=region, mrc=mrc, etat=etat, nom=nom, population_min=population_min,
                   population_max=population_max, limite=limite, decalage=decalage)
        return 1, [POINTE_CLAIRE]

    def etats(self, region=None, mrc=None):
        self.noter("etats", region=region, mrc=mrc)
        return [{"etat": code, "libelle": libelle, "nombre": n} for (code, libelle), n in zip(api.ETATS.items(), (10, 11, 5, 1255))]

    def demarches(self, classement=None, etat=None, code_geographique=None):
        self.noter("demarches", classement=classement, etat=etat, code_geographique=code_geographique)
        return [DEMARCHE]

    def contrats(self, code, eau=None, limite=50, decalage=0):
        self.noter("contrats", code=code, eau=eau, limite=limite, decalage=decalage)
        if code != "66097":
            return None
        return {"municipalite": POINTE_CLAIRE, "total": 1, "contrats": [CONTRAT]}

    def sources(self):
        self.noter("sources")
        return {"exports": [EXPORT], "periodes_couvertes": [{"debut": date(2026, 5, 1), "fin": date(2026, 5, 31)}],
                "periodes_manquantes": [], "fichiers_de_reference": []}

    def municipalites_nommees(self, nom):
        self.noter("municipalites_nommees", nom=nom)
        return []

    def donnees_de_comparaison(self, annee_eau):
        self.noter("donnees_de_comparaison", annee_eau=annee_eau)
        return {}


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.depot = DepotSimule()
        api.app.dependency_overrides[api.obtenir_depot] = lambda: self.depot
        self.client = TestClient(api.app)

    def tearDown(self):
        api.app.dependency_overrides.clear()

    def refusees_sans_lire(self, chemin, *demandes):
        """Chaque demande est refusée (422) avant toute lecture de la BD."""
        for parametres in demandes:
            with self.subTest(chemin=chemin, parametres=parametres):
                self.assertEqual(self.client.get(chemin, params=parametres).status_code, 422)
        self.assertEqual(self.depot.demandes, [])

    def test_l_accueil_donne_les_routes(self):
        self.assertEqual(self.client.get("/").json()["routes"],
                         ["/municipalites", "/municipalites/{code}", "/municipalites/{code}/comparables",
                          "/municipalites/{code}/contrats", "/comparaison", "/etats", "/demarches", "/sources"])

    def test_une_municipalite_par_son_code(self):
        reponse = self.client.get("/municipalites/66097")
        self.assertEqual(reponse.status_code, 200)
        fiche = reponse.json()
        self.assertEqual((fiche["nom"], fiche["etat"], fiche["region"], fiche["superficie_km2"]),
                         ("Pointe-Claire", "pga", "Montréal", "34.5"))
        self.assertEqual(fiche["demarches"][0]["montant"], "22995.00")  # en texte : les cents restent exacts
        self.assertEqual(fiche["derniere_date"], "2026-05-21")
        self.assertEqual(fiche["rappel"], api.RAPPEL)

    def test_un_code_inconnu_rend_404(self):
        reponse = self.client.get("/municipalites/99999")
        self.assertEqual(reponse.status_code, 404)
        self.assertIn("99999", reponse.json()["detail"])

    def test_un_code_mal_forme_est_refuse_sans_lire_la_bd(self):
        for chemin in ("/municipalites/6609", "/municipalites/66097a", "/municipalites/abcde",
                       "/municipalites/6609/comparables"):
            with self.subTest(chemin=chemin):
                self.assertEqual(self.client.get(chemin, params={"critere": "population_municipale"}).status_code, 422)
        self.assertEqual(self.depot.demandes, [])

    def test_la_liste_transmet_les_filtres_et_la_pagination(self):
        reponse = self.client.get("/municipalites", params={"region": "06", "etat": "pga", "limite": 2, "decalage": 1})
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual((reponse.json()["total"], reponse.json()["limite"], reponse.json()["decalage"]), (1, 2, 1))
        self.assertEqual(reponse.json()["rappel"], api.RAPPEL)
        self.assertEqual(self.depot.demandes[-1][1], {"region": "06", "mrc": None, "etat": "pga", "nom": None,
                                                      "population_min": None, "population_max": None, "limite": 2,
                                                      "decalage": 1})
        self.client.get("/municipalites")
        self.assertEqual(self.depot.demandes[-1][1], {"region": None, "mrc": None, "etat": None, "nom": None,
                                                      "population_min": None, "population_max": None, "limite": 50,
                                                      "decalage": 0})

    def test_la_liste_transmet_le_nom_et_les_bornes_de_population(self):
        self.client.get("/municipalites", params={"nom": "mascouche", "population_min": 0, "population_max": 60000})
        self.assertEqual({cle: self.depot.demandes[-1][1][cle] for cle in ("nom", "population_min", "population_max")},
                         {"nom": "mascouche", "population_min": 0, "population_max": 60000})
        self.assertEqual(self.client.get("/municipalites", params={"population_min": 5, "population_max": 5}).status_code, 200)

    def test_un_filtre_invalide_est_refuse_sans_lire_la_bd(self):
        self.refusees_sans_lire("/municipalites", {"etat": "inconnu"}, {"region": "6"}, {"limite": 0}, {"decalage": -1},
                                {"limite": 2001}, {"population_min": -1}, {"population_max": -5}, {"nom": ""},
                                {"nom": "   "}, {"nom": "x" * 101}, {"population_min": "beaucoup"})

    def test_des_bornes_de_population_incoherentes_sont_refusees(self):
        reponse = self.client.get("/municipalites", params={"population_min": 60000, "population_max": 50000})
        self.assertEqual(reponse.status_code, 422)
        self.assertIn("population_min (60000) est plus grande que population_max (50000)", reponse.json()["detail"])
        self.assertEqual(self.depot.demandes, [])

    def test_la_repartition_des_quatre_etats(self):
        reponse = self.client.get("/etats")
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual([(e["etat"], e["nombre"]) for e in reponse.json()],
                         [("pga", 10), ("liee", 11), ("outil", 5), ("aucune", 1255)])
        self.assertEqual([e["remarque"] for e in reponse.json()], [None, None, None, api.RAPPEL])

    def test_les_etats_d_une_region_ou_d_une_mrc(self):
        self.client.get("/etats", params={"region": "14", "mrc": "AR640"})
        self.assertEqual(self.depot.demandes, [("etats", {"region": "14", "mrc": "AR640"})])
        self.depot.demandes.clear()
        self.refusees_sans_lire("/etats", {"region": "1"}, {"region": "abc"}, {"mrc": "x" * 11})

    def test_les_demarches_filtrees(self):
        reponse = self.client.get("/demarches", params={"classement": "elaboration", "etat": "mandat_attribue"})
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(reponse.json()[0]["ocid"], "ocds-ec9k95-20148578")
        self.assertEqual(self.depot.demandes, [("demarches", {"classement": "elaboration", "etat": "mandat_attribue",
                                                              "code_geographique": None})])

    def test_les_demarches_d_une_municipalite(self):
        self.client.get("/demarches", params={"code_geographique": "66097"})
        self.assertEqual(self.depot.demandes[-1][1]["code_geographique"], "66097")
        self.depot.demandes.clear()
        # etat est l'état d'une démarche : un état de repérage comme pga y est refusé.
        self.refusees_sans_lire("/demarches", {"classement": "inconnu"}, {"etat": "pga"}, {"code_geographique": "6609"})

    def test_une_comparaison_mal_formee_est_refusee_sans_lire_la_bd(self):
        self.refusees_sans_lire(
            "/comparaison", {}, {"codes": ["64015"]}, {"codes": ["64015", "66142", "66023", "60013", "88057"]},
            {"noms": ["Mascouche"]}, {"codes": ["64015", "66142"], "noms": ["Mascouche", "Amos"]},
            {"codes": ["64015", "6614"]}, {"codes": ["64015", "abcde"]}, {"codes": ["64015", ""]},
            {"noms": ["Mascouche", "  "]}, {"codes": ["64015", "64015"]})

    def test_la_raison_du_refus_est_donnee(self):
        for parametres, raison in (({}, "soit des codes, soit des noms"),
                                   ({"codes": ["64015"]}, "de 2 à 4 municipalités : 1 demandée"),
                                   ({"codes": ["64015", "6614"]}, "mal formé (cinq chiffres) : 6614"),
                                   ({"codes": ["64015", "64015"]}, "demandée deux fois : 64015")):
            with self.subTest(parametres=parametres):
                self.assertIn(raison, self.client.get("/comparaison", params=parametres).json()["detail"])

    def test_des_comparables_mal_demandes_sont_refuses_sans_lire_la_bd(self):
        self.refusees_sans_lire("/municipalites/66097/comparables", {}, {"critere": "superficie"},
                                {"critere": "population_municipale", "facteur": 1},
                                {"critere": "population_municipale", "facteur": 11},
                                {"critere": "population_municipale", "facteur": "nan"},
                                {"critere": "population_municipale", "facteur": "inf"},
                                {"critere": "population_municipale", "limite": 0},
                                {"critere": "population_municipale", "limite": 101})

    def test_les_contrats_d_une_municipalite(self):
        page = self.client.get("/municipalites/66097/contrats", params={"eau": "true", "limite": 2, "decalage": 1}).json()
        self.assertEqual(self.depot.demandes, [("contrats", {"code": "66097", "eau": True, "limite": 2, "decalage": 1})])
        self.assertEqual((page["total"], page["limite"], page["decalage"], page["eau"]), (1, 2, 1, True))
        self.assertEqual((page["municipalite"]["nom"], page["contrats"][0]["montant"], page["contrats"][0]["date_signature"]),
                         ("Pointe-Claire", "42000.75", "2026-05-21T00:00:00"))
        self.assertIn("trop large", page["filtre_eau"])
        self.assertTrue(any("pas une dépense payée" in r for r in page["remarques"]))
        self.assertTrue(any("pas un PGA-Eau" in r for r in page["remarques"]))
        self.assertEqual(page["rappel"], api.RAPPEL)
        self.client.get("/municipalites/66097/contrats")
        self.assertEqual(self.depot.demandes[-1][1], {"code": "66097", "eau": None, "limite": 50, "decalage": 0})

    def test_les_contrats_d_un_code_inconnu_rendent_404(self):
        self.assertEqual(self.client.get("/municipalites/99999/contrats").status_code, 404)

    def test_des_contrats_mal_demandes_sont_refuses_sans_lire_la_bd(self):
        self.refusees_sans_lire("/municipalites/66097/contrats", {"eau": "peut-etre"}, {"limite": 0}, {"limite": 501},
                                {"decalage": -1})
        self.assertEqual(self.client.get("/municipalites/6609/contrats").status_code, 422)
        self.assertEqual(self.depot.demandes, [])

    def test_les_sources(self):
        sources = self.client.get("/sources").json()
        self.assertEqual((sources["exports"][0]["nb_fiches_municipales"], sources["periodes_couvertes"]),
                         (40, [{"debut": "2026-05-01", "fin": "2026-05-31"}]))
        self.assertTrue(any("date_fichier" in r for r in sources["remarques"]))
        self.assertEqual(sources["rappel"], api.RAPPEL)

    def test_seule_la_lecture_est_permise(self):
        for methode, chemin in (("post", "/municipalites"), ("put", "/municipalites/66097"), ("delete", "/demarches"),
                                ("patch", "/etats"), ("post", "/comparaison"), ("put", "/municipalites/66097/comparables"),
                                ("delete", "/municipalites/66097/contrats"), ("post", "/sources")):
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


class ApiSurUneBdDeTestTests(unittest.TestCase):
    """Les routes de bout en bout, avec le vrai Depot sur la petite BD SQLite de tests/bd_de_test.py."""

    def setUp(self):
        taire_les_decimaux_de_sqlite(self)
        self.moteur = nouvelle_bd()
        remplir_exemple(self.moteur)
        remplir_contrats_et_sources(self.moteur)

        def depot_de_test():
            with Session(self.moteur) as session:
                yield Depot(session)

        api.app.dependency_overrides[api.obtenir_depot] = depot_de_test
        self.client = TestClient(api.app)

    def tearDown(self):
        api.app.dependency_overrides.clear()
        self.moteur.dispose()

    def lire(self, chemin, statut=200, **parametres):
        reponse = self.client.get(chemin, params=parametres)
        self.assertEqual(reponse.status_code, statut, reponse.text)
        return reponse.json()

    def test_trouver_une_municipalite_par_son_nom(self):
        page = self.lire("/municipalites", nom="MASCOUCHE")
        self.assertEqual(page["total"], 1)
        self.assertEqual({cle: page["municipalites"][0][cle] for cle in ("code_geographique", "nom", "region", "mrc")},
                         {"code_geographique": "64015", "nom": "Mascouche", "region": "Lanaudière", "mrc": "Les Moulins"})

    def test_les_homonymes_se_distinguent_par_leur_code_et_leur_designation(self):
        page = self.lire("/municipalites", nom="bedford")
        self.assertEqual([(m["code_geographique"], m["designation"]) for m in page["municipalites"]],
                         [("46035", "Ville"), ("46040", "Canton")])

    def test_comparer_par_codes_ou_par_noms_donne_la_meme_reponse(self):
        par_codes = self.lire("/comparaison", codes=["64015", "66142"])
        par_noms = self.lire("/comparaison", noms=["Mascouche", "dollard-des-ormeaux"])
        self.assertEqual(par_codes, par_noms)
        self.assertEqual([(m["code_geographique"], m["nom"]) for m in par_noms["municipalites"]],
                         [("64015", "Mascouche"), ("66142", "Dollard-des-Ormeaux")])

    def test_les_valeurs_gardent_leur_type_et_leurs_chiffres(self):
        population, desservie, longueur = self.lire("/comparaison", codes=["64015", "53050"])["indicateurs"]
        self.assertEqual([v["valeur"] for v in population["valeurs"]], [56649, 1600])
        self.assertEqual([(v["statut"], v["valeur"]) for v in desservie["valeurs"]], [("presente", 54540), ("zero_publie", 0)])
        self.assertEqual([v["valeur"] for v in longueur["valeurs"]], ["222.93", "0"])  # décimaux en texte, exacts

    def test_une_municipalite_regroupee_donne_ses_lignes_une_a_une(self):
        desservie = self.lire("/comparaison", codes=["88057", "82015"])["indicateurs"][1]
        amos, val_des_monts = desservie["valeurs"]
        self.assertEqual((amos["statut"], amos["valeur"], [l["valeur"] for l in amos["lignes"]]),
                         ("plusieurs_lignes", None, [11801, 539]))
        self.assertEqual((val_des_monts["statut"], val_des_monts["valeur"], val_des_monts["lignes"]),
                         ("non_disponible", None, None))

    def test_un_nom_ambigu_donne_422_avec_les_candidates(self):
        detail = self.lire("/comparaison", 422, noms=["Bedford", "Mascouche"])["detail"]
        self.assertEqual([c["code_geographique"] for c in detail["ambigus"][0]["candidates"]], ["46035", "46040"])
        self.assertIn("choisissez par code", detail["message"])

    def test_un_nom_inconnu_donne_404_et_le_nomme(self):
        detail = self.lire("/comparaison", 404, noms=["Mascouche", "Atlantis"])["detail"]
        self.assertEqual((detail["inconnus"], detail["ambigus"]), (["Atlantis"], []))

    def test_un_nom_inconnu_et_un_nom_ambigu_donnent_422_avec_les_deux(self):
        detail = self.lire("/comparaison", 422, noms=["Atlantis", "Bedford"])["detail"]
        self.assertEqual((detail["inconnus"], detail["ambigus"][0]["nom"]), (["Atlantis"], "Bedford"))

    def test_deux_noms_pour_la_meme_municipalite_donnent_422(self):
        self.assertIn("64015", self.lire("/comparaison", 422, noms=["Mascouche", "MASCOUCHE"])["detail"])

    def test_un_code_absent_du_repertoire_donne_404(self):
        self.assertIn("00000", self.lire("/comparaison", 404, codes=["64015", "00000"])["detail"])
        self.assertIn("00000", self.lire("/municipalites/00000/comparables", 404, critere="population_municipale")["detail"])

    def test_les_comparables_de_mascouche_par_population_desservie(self):
        resultat = self.lire("/municipalites/64015/comparables", critere="population_desservie")
        self.assertEqual([(m["code_geographique"], m["valeur"], m["rapport"]) for m in resultat["municipalites"]],
                         [("67050", 51835, 1.052), ("66142", 50699, 1.076), ("60013", 87980, 1.613)])
        self.assertEqual((resultat["intervalle"], resultat["trouvees"]), ({"min": 27270.0, "max": 109080.0}, 3))
        self.assertEqual(resultat["exclues"], {"zero_publie": 1, "non_disponible": 1, "aucune_ligne": 3,
                                               "plusieurs_lignes": 1})
        self.assertIn("entre 27 270 et 109 080 personnes", resultat["explication"])

    def test_les_comparables_d_une_municipalite_sans_valeur_utilisable(self):
        resultat = self.lire("/municipalites/88057/comparables", critere="population_desservie")
        self.assertEqual((resultat["reference"]["statut"], resultat["municipalites"], resultat["intervalle"]),
                         ("plusieurs_lignes", [], None))
        self.assertEqual(len(resultat["reference"]["lignes"]), 2)

    def test_les_comparables_dans_la_meme_region(self):
        resultat = self.lire("/municipalites/64015/comparables", critere="population_municipale", meme_region="true")
        self.assertEqual({m["region"] for m in resultat["municipalites"]}, {"Lanaudière"})

    def test_les_etats_d_une_region_et_les_demarches_d_une_municipalite(self):
        self.assertEqual([(e["etat"], e["nombre"]) for e in self.lire("/etats", region="14")],
                         [("pga", 0), ("liee", 1), ("outil", 0), ("aucune", 2)])
        self.assertEqual([d["demarche_id"] for d in self.lire("/demarches", code_geographique="60013")], [3, 4])

    def test_les_contrats_lies_a_l_eau_de_repentigny(self):
        page = self.lire("/municipalites/60013/contrats", eau="true")
        self.assertEqual([(c["numero"], c["date_signature"]) for c in page["contrats"]],
                         [("C1", "2026-08-20T00:00:00"), ("C2", None)])
        self.assertEqual((page["total"], Decimal(page["contrats"][0]["montant"])), (2, Decimal("42000.75")))
        self.assertEqual(self.lire("/municipalites/64015/contrats")["total"], 0)
        self.lire("/municipalites/00000/contrats", 404)

    def test_les_sources_et_leurs_trous(self):
        sources = self.lire("/sources")
        self.assertEqual(sources["periodes_manquantes"], [{"debut": "2026-06-01", "fin": "2026-07-31"},
                                                          {"debut": "2026-09-14", "fin": "2026-10-04"}])
        self.assertEqual(sources["exports"][1]["premiere_date_fiche"], "2012-03-29T00:00:00")

    def test_la_fiche_garde_ses_champs(self):
        fiche = self.lire("/municipalites/60013")
        self.assertEqual((fiche["etat"], fiche["region"], fiche["mrc"], [d["demarche_id"] for d in fiche["demarches"]]),
                         ("liee", "Lanaudière", "L'Assomption", [3, 4]))


if __name__ == "__main__":
    unittest.main()
