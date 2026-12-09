"""Tests des règles de comparaison (barometre/api/comparaison.py) : statuts des valeurs, résolution des noms,
comparaison de deux à quatre municipalités et municipalités comparables.

Commande : python -B -m unittest -v tests.test_comparaison

Les règles se testent d'abord seules, sur des dictionnaires. Les services (resoudre_noms, comparer, comparables)
se testent avec un vrai Depot, sur la petite BD SQLite de tests/bd_de_test.py.
"""

import unittest
from decimal import Decimal

from sqlmodel import Session

from barometre.api import comparaison
from barometre.api.comparaison import (CHIFFRES_CLES, LONGUEUR_RESEAU, POPULATION_DESSERVIE, POPULATION_MUNICIPALE,
                                   DemandeInvalide, MunicipalitesIntrouvables, NomsNonResolus, comparables, comparer,
                                   couverture, decimal_simple, resoudre_noms, valeur_de)
from barometre.bd.requetes.depot import Depot
from barometre.bd.requetes.etat_pga_eau import RAPPEL
from tests.bd_de_test import inserer, nouvelle_bd, remplir_exemple, taire_les_decimaux_de_sqlite


def municipalite(population=1000, *lignes):
    """Une municipalité réduite à ce que lisent les règles : sa population et ses lignes d'eau."""
    return {"population": population,
            "eau": [{"code_source": f"0000{n}", "nom_source": f"ANCIENNE {n}", "population_desservie": desservie,
                     "longueur_reseau_km": longueur} for n, (desservie, longueur) in enumerate(lignes, 1)]}


class DepotInterdit:
    """Un dépôt qui échoue s'il est lu : une demande incohérente doit être refusée avant toute lecture."""

    def __getattr__(self, nom):
        raise AssertionError(f"lecture inattendue : {nom}")


class StatutsTests(unittest.TestCase):
    def test_les_cinq_statuts(self):
        cas = ((municipalite(1000, (800, Decimal("12.5"))), POPULATION_DESSERVIE, "presente", 800),
               (municipalite(1000, (0, Decimal("0E-8"))), POPULATION_DESSERVIE, "zero_publie", 0),
               (municipalite(1000, (None, None)), POPULATION_DESSERVIE, "non_disponible", None),
               (municipalite(1000), POPULATION_DESSERVIE, "aucune_ligne", None),
               (municipalite(1000, (800, 1), (200, 2)), POPULATION_DESSERVIE, "plusieurs_lignes", None),
               (municipalite(0), POPULATION_MUNICIPALE, "zero_publie", 0),
               (municipalite(None), POPULATION_MUNICIPALE, "non_disponible", None),
               (municipalite(1000, (0, Decimal("0E-8"))), LONGUEUR_RESEAU, "zero_publie", 0))
        for donnees, chiffre, statut, valeur in cas:
            with self.subTest(chiffre=chiffre.cle, statut=statut):
                self.assertEqual((valeur_de(donnees, chiffre)["statut"], valeur_de(donnees, chiffre)["valeur"]),
                                 (statut, valeur))

    def test_plusieurs_lignes_sont_rendues_une_a_une_jamais_additionnees(self):
        resultat = valeur_de(municipalite(13849, (11801, Decimal("104.12000000")), (539, Decimal("6.11900000"))),
                             LONGUEUR_RESEAU)
        self.assertIsNone(resultat["valeur"])
        self.assertEqual([(l["code_source"], l["valeur"]) for l in resultat["lignes"]],
                         [("00001", Decimal("104.12")), ("00002", Decimal("6.119"))])

    def test_la_population_desservie_ne_prend_jamais_la_population_municipale(self):
        self.assertEqual(valeur_de(municipalite(14593, (None, None)), POPULATION_DESSERVIE)["valeur"], None)
        self.assertEqual(valeur_de(municipalite(14593), POPULATION_DESSERVIE)["statut"], "aucune_ligne")

    def test_les_decimaux_sans_zeros_inutiles_ni_exposant(self):
        for brut, attendu in (("4425.40000000", "4425.4"), ("100.00000000", "100"), ("0E-8", "0"), ("6.119", "6.119")):
            with self.subTest(brut=brut):
                self.assertEqual(str(decimal_simple(Decimal(brut))), attendu)

    def test_la_couverture_fait_le_total_des_municipalites(self):
        donnees = {"1": municipalite(10, (5, 1)), "2": municipalite(0), "3": municipalite(10, (None, None)),
                   "4": municipalite(10, (1, 1), (2, 2))}
        self.assertEqual(couverture(donnees, POPULATION_DESSERVIE),
                         {"presente": 1, "zero_publie": 0, "non_disponible": 1, "aucune_ligne": 1, "plusieurs_lignes": 1,
                          "total": 4})
        self.assertEqual(couverture(donnees, POPULATION_MUNICIPALE)["zero_publie"], 1)

    def test_une_remarque_quand_les_annees_different_ou_sont_inconnues(self):
        self.assertIn("année non chargée", comparaison.remarques_sur_les_annees(CHIFFRES_CLES)[0])
        self.assertEqual(comparaison.remarques_sur_les_annees((POPULATION_DESSERVIE, LONGUEUR_RESEAU)), [])


class AvecLeRepertoireDExemple(unittest.TestCase):
    def setUp(self):
        taire_les_decimaux_de_sqlite(self)
        self.moteur = nouvelle_bd()
        remplir_exemple(self.moteur)
        self.session = Session(self.moteur)
        self.depot = Depot(self.session)

    def tearDown(self):
        self.session.close()
        self.moteur.dispose()  # ferme la connexion SQLite


class ResolutionDesNomsTests(AvecLeRepertoireDExemple):
    def test_les_noms_avec_ou_sans_accents_ni_majuscules_dans_l_ordre(self):
        self.assertEqual(resoudre_noms(self.depot, ["CHATEAUGUAY", "dollard-des-ormeaux", "Montreal", "Mascouche"]),
                         ["67050", "66142", "66023", "64015"])

    def test_un_nom_ambigu_donne_les_candidates_sans_en_choisir_une(self):
        with self.assertRaises(NomsNonResolus) as erreur:
            resoudre_noms(self.depot, ["Bedford", "Mascouche"])
        ambigu = erreur.exception.ambigus[0]
        self.assertEqual(ambigu["nom"], "Bedford")
        self.assertEqual([(c["code_geographique"], c["designation"], c["region"]) for c in ambigu["candidates"]],
                         [("46035", "Ville", "Estrie"), ("46040", "Canton", "Estrie")])
        self.assertEqual(erreur.exception.inconnus, [])

    def test_un_nom_inconnu_est_nomme_tel_qu_il_a_ete_tape(self):
        with self.assertRaises(NomsNonResolus) as erreur:
            resoudre_noms(self.depot, ["Mascouche", "Mascouch", "bedford"])
        self.assertEqual(erreur.exception.inconnus, ["Mascouch"])
        self.assertEqual(erreur.exception.ambigus[0]["nom"], "bedford")
        self.assertIn("« Mascouch »", str(erreur.exception))

    def test_deux_noms_pour_la_meme_municipalite_sont_un_doublon(self):
        with self.assertRaises(DemandeInvalide) as erreur:
            resoudre_noms(self.depot, ["Mascouche", "MASCOUCHE"])
        self.assertIn("64015", str(erreur.exception))

    def test_de_deux_a_quatre_noms(self):
        for noms in (["Mascouche"], ["Mascouche", "Amos", "Bedford", "Montréal", "Repentigny"]):
            with self.subTest(nombre=len(noms)):
                with self.assertRaises(DemandeInvalide):
                    resoudre_noms(DepotInterdit(), noms)


class ComparaisonTests(AvecLeRepertoireDExemple):
    def test_deux_trois_et_quatre_municipalites_dans_l_ordre_demande(self):
        for codes in (["66142", "64015"], ["64015", "88057", "66142"], ["99055", "82015", "53050", "64015"]):
            with self.subTest(codes=codes):
                resultat = comparer(self.depot, codes)
                self.assertEqual([m["code_geographique"] for m in resultat["municipalites"]], codes)
                for indicateur in resultat["indicateurs"]:
                    self.assertEqual([v["code_geographique"] for v in indicateur["valeurs"]], codes)

    def test_les_noms_et_les_codes_sont_toujours_presents(self):
        resultat = comparer(self.depot, ["64015", "66142"])
        self.assertEqual([(m["code_geographique"], m["nom"]) for m in resultat["municipalites"]],
                         [("64015", "Mascouche"), ("66142", "Dollard-des-Ormeaux")])
        self.assertEqual([v["nom"] for v in resultat["indicateurs"][1]["valeurs"]], ["Mascouche", "Dollard-des-Ormeaux"])

    def test_le_contexte_region_mrc_etat_et_demarches(self):
        repentigny, ddo = comparer(self.depot, ["60013", "66142"])["municipalites"]
        self.assertEqual((repentigny["region"], repentigny["mrc"], repentigny["etat"], repentigny["nb_demarches"],
                          repentigny["nb_dossiers_lies"], repentigny["nb_outils"]),
                         ("Lanaudière", "L'Assomption", "liee", 2, 1, 1))
        self.assertEqual((ddo["mrc"], ddo["etat"], ddo["nb_demarches"], str(ddo["derniere_date"])),
                         (None, "pga", 1, "2025-09-30"))

    def test_chaque_chiffre_a_sa_definition_son_unite_son_annee_et_sa_source(self):
        population, desservie, longueur = comparer(self.depot, ["64015", "66142"])["indicateurs"]
        self.assertEqual((population["cle"], population["unite"], population["annee"]), ("population_municipale", "habitants", None))
        self.assertIn("décret", population["note"])
        self.assertEqual((desservie["unite"], desservie["annee"]), ("personnes", 2024))
        self.assertIn("validite_classe_2024.csv", desservie["source"])
        self.assertEqual((longueur["unite"], longueur["annee"], longueur["definition"]),
                         ("km", 2024, "« Longueur du réseau en km »"))
        self.assertEqual([v["valeur"] for v in longueur["valeurs"]], [Decimal("222.93"), Decimal("215.515")])

    def test_les_statuts_des_valeurs_manquantes_des_zeros_et_des_lignes_multiples(self):
        resultat = comparer(self.depot, ["88057", "82015", "99055", "53050"])
        population, desservie, _ = resultat["indicateurs"]
        self.assertEqual([v["statut"] for v in desservie["valeurs"]],
                         ["plusieurs_lignes", "non_disponible", "aucune_ligne", "zero_publie"])
        self.assertEqual([v["valeur"] for v in desservie["valeurs"]], [None, None, None, 0])
        self.assertEqual([l["valeur"] for l in desservie["valeurs"][0]["lignes"]], [11801, 539])
        self.assertEqual([v["statut"] for v in population["valeurs"]], ["presente", "presente", "zero_publie", "presente"])
        self.assertEqual(set(resultat["statuts"]), {"presente", "plusieurs_lignes", "non_disponible", "aucune_ligne",
                                                    "zero_publie"})

    def test_la_couverture_porte_sur_tout_le_repertoire(self):
        desservie = comparer(self.depot, ["64015", "66142"])["indicateurs"][1]
        self.assertEqual(desservie["couverture"], {"presente": 6, "zero_publie": 1, "non_disponible": 1, "aucune_ligne": 3,
                                                   "plusieurs_lignes": 1, "total": 12})
        self.assertEqual(comparer(self.depot, ["64015", "66142"])["statuts"].keys(), {"presente"})

    def test_une_comparaison_descriptive_avec_le_rappel(self):
        resultat = comparer(self.depot, ["66142", "64015"])
        self.assertIn("aucun classement", resultat["remarques"][0])
        self.assertEqual(resultat["rappel"], RAPPEL)

    def test_un_code_absent_du_repertoire_est_nomme(self):
        with self.assertRaises(MunicipalitesIntrouvables) as erreur:
            comparer(self.depot, ["64015", "99999", "00000"])
        self.assertEqual(erreur.exception.codes, ["99999", "00000"])

    def test_un_doublon_ou_un_mauvais_nombre_est_refuse_avant_toute_lecture(self):
        for codes in (["64015", "64015"], ["64015"], ["1", "2", "3", "4", "5"]):
            with self.subTest(codes=codes):
                with self.assertRaises(DemandeInvalide):
                    comparer(DepotInterdit(), codes)


class ComparablesTests(unittest.TestCase):
    """La règle de la moitié au double, sur des valeurs choisies pour ses bornes, ses égalités et ses exclusions."""

    def setUp(self):
        taire_les_decimaux_de_sqlite(self)
        self.moteur = nouvelle_bd()
        inserer(self.moteur, "territoire.region", {"code": "01", "nom": "Région 1"}, {"code": "02", "nom": "Région 2"})
        population = {"00001": 1000, "00002": 2000, "00003": 2001, "00004": 500, "00005": 499, "00006": 1100,
                      "00007": 909, "00008": 1100, "00009": 0, "00010": 1050}
        for code, valeur in population.items():
            inserer(self.moteur, "territoire.municipalite",
                    {"code_geographique": code, "nom": f"Ville {code}", "designation": "Ville", "population": valeur,
                     "region_code": "02" if code == "00006" else "01"})
        for source, code, desservie in (("00001", "00001", 800), ("00002", "00002", None), ("00003", "00003", 1500),
                                        ("00004", "00004", 400), ("00006", "00006", 880), ("00008", "00008", 1600),
                                        ("90001", "00010", 500), ("90002", "00010", 300)):
            inserer(self.moteur, "territoire.indicateur_eau", {"code_source": source, "annee": 2024, "nom_source": source,
                                                               "code_geographique": code, "population_desservie": desservie})
        self.session = Session(self.moteur)
        self.depot = Depot(self.session)

    def tearDown(self):
        self.session.close()
        self.moteur.dispose()  # ferme la connexion SQLite

    def codes(self, **options):
        return [m["code_geographique"] for m in comparables(self.depot, "00001", **options)["municipalites"]]

    def test_de_la_moitie_au_double_bornes_comprises_trie_par_proximite_puis_par_code(self):
        resultat = comparables(self.depot, "00001", "population_municipale")
        self.assertEqual([(m["code_geographique"], m["rapport"]) for m in resultat["municipalites"]],
                         [("00010", 1.05), ("00006", 1.1), ("00008", 1.1), ("00007", 1.1), ("00002", 2.0), ("00004", 2.0)])
        self.assertEqual(resultat["intervalle"], {"min": 500.0, "max": 2000.0})
        self.assertEqual(resultat["trouvees"], 6)

    def test_le_facteur_est_exact_sans_arrondi(self):
        # 1000/909 vaut 1,1001... : juste au-dessus de 1,1, donc écarté ; 1100/1000 vaut exactement 1,1.
        self.assertEqual(self.codes(critere="population_municipale", facteur=1.1), ["00010", "00006", "00008"])

    def test_la_municipalite_de_depart_n_est_jamais_dans_sa_liste(self):
        self.assertNotIn("00001", self.codes(critere="population_municipale", facteur=10))

    def test_les_exclusions_sont_comptees_par_statut(self):
        self.assertEqual(comparables(self.depot, "00001", "population_municipale")["exclues"], {"zero_publie": 1})
        self.assertEqual(comparables(self.depot, "00001", "population_desservie")["exclues"],
                         {"non_disponible": 1, "aucune_ligne": 3, "plusieurs_lignes": 1})

    def test_le_critere_n_est_jamais_remplace_par_l_autre_population(self):
        resultat = comparables(self.depot, "00001", "population_desservie")
        # 00003, écarté par sa population municipale (2001), est retenu par sa population desservie ; 00002 a
        # 2000 habitants, mais pas de population desservie : il n'est pas retenu.
        self.assertEqual([(m["code_geographique"], m["valeur"]) for m in resultat["municipalites"]],
                         [("00006", 880), ("00003", 1500), ("00004", 400), ("00008", 1600)])
        self.assertEqual((resultat["critere"]["cle"], resultat["reference"]["valeur"]), ("population_desservie", 800))

    def test_la_meme_region_seulement(self):
        self.assertNotIn("00006", self.codes(critere="population_municipale", meme_region=True))
        self.assertEqual(comparables(self.depot, "00001", "population_municipale", meme_region=True)["trouvees"], 5)

    def test_la_limite_garde_le_nombre_trouve(self):
        resultat = comparables(self.depot, "00001", "population_municipale", limite=2)
        self.assertEqual(([m["code_geographique"] for m in resultat["municipalites"]], resultat["trouvees"]),
                         (["00010", "00006"], 6))

    def test_l_explication_donne_l_intervalle_et_les_exclusions(self):
        explication = comparables(self.depot, "00001", "population_municipale")["explication"]
        self.assertIn("6 municipalités ont une population municipale entre 500 et 2 000 habitants", explication)
        self.assertIn("1 autre est écartée", explication)

    def test_sans_valeur_de_depart_utilisable_rien_n_est_calcule(self):
        for code, critere, statut in (("00009", "population_municipale", "zero_publie"),
                                      ("00010", "population_desservie", "plusieurs_lignes"),
                                      ("00005", "population_desservie", "aucune_ligne"),
                                      ("00002", "population_desservie", "non_disponible")):
            with self.subTest(code=code, critere=critere):
                resultat = comparables(self.depot, code, critere)
                self.assertEqual((resultat["reference"]["statut"], resultat["municipalites"], resultat["intervalle"],
                                  resultat["trouvees"]), (statut, [], None, 0))
                self.assertIn("aucune comparaison n'est calculée", resultat["explication"])
        self.assertEqual(len(comparables(self.depot, "00010", "population_desservie")["reference"]["lignes"]), 2)

    def test_les_remarques_sur_la_portee_et_les_annees(self):
        remarques = comparables(self.depot, "00001", "population_desservie")["remarques"]
        self.assertIn("ne veut pas dire des réseaux ou des besoins identiques", remarques[0])
        self.assertIn("2024", remarques[1])

    def test_une_demande_incoherente_est_refusee(self):
        for options in ({"critere": "superficie"}, {"critere": "population_municipale", "facteur": 1},
                        {"critere": "population_municipale", "facteur": 10.5},
                        {"critere": "population_municipale", "limite": 0}):
            with self.subTest(options=options):
                with self.assertRaises(DemandeInvalide):
                    comparables(DepotInterdit(), "00001", **options)

    def test_un_code_absent_du_repertoire(self):
        with self.assertRaises(MunicipalitesIntrouvables):
            comparables(self.depot, "99999", "population_municipale")


if __name__ == "__main__":
    unittest.main()
