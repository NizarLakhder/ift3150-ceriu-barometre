"""Tests des lectures de l'API (barometre/bd/requetes/depot.py), avec de vraies requêtes sur une BD de test.

Commande : python -B -m unittest -v tests.test_depot

Sans PostgreSQL : les requêtes s'exécutent sur la petite BD SQLite de tests/bd_de_test.py. Ce qui est propre à
PostgreSQL (unaccent, décimaux exacts) se vérifie dans tests/test_postgresql.py.
"""

import unittest
from datetime import date, datetime
from decimal import Decimal

from sqlmodel import Session

from barometre.bd.requetes.depot import Depot
from barometre.bd.requetes.donnees_chargees import periodes
from barometre.bd.requetes.etat_pga_eau import ETATS
from tests.bd_de_test import nouvelle_bd, remplir_contrats_et_sources, remplir_exemple, taire_les_decimaux_de_sqlite

APOSTROPHE_COURBE = chr(0x2019)


class AvecLeRepertoireDExemple(unittest.TestCase):
    """Un Depot sur le petit répertoire de tests/bd_de_test.py."""

    def setUp(self):
        taire_les_decimaux_de_sqlite(self)
        self.moteur = nouvelle_bd()
        remplir_exemple(self.moteur)
        self.session = Session(self.moteur)
        self.depot = Depot(self.session)

    def tearDown(self):
        self.session.close()
        self.moteur.dispose()  # ferme la connexion SQLite

    def codes(self, **filtres):
        total, lignes = self.depot.municipalites(**filtres)
        self.assertEqual(total, len(lignes))
        return [m["code_geographique"] for m in lignes]


class FicheTests(AvecLeRepertoireDExemple):
    def test_la_fiche_donne_le_territoire_l_etat_et_seulement_ses_demarches(self):
        fiche = self.depot.municipalite("60013")
        self.assertEqual((fiche["nom"], fiche["region"], fiche["mrc"], fiche["etat"], fiche["etat_libelle"]),
                         ("Repentigny", "Lanaudière", "L'Assomption", "liee", ETATS["liee"]))
        self.assertEqual(fiche["superficie_km2"], Decimal("69.25"))
        self.assertEqual([d["demarche_id"] for d in fiche["demarches"]], [3, 4])
        self.assertEqual({d["organisme"] for d in fiche["demarches"]}, {"Ville de Repentigny"})

    def test_une_municipalite_hors_mrc_a_une_mrc_vide(self):
        fiche = self.depot.municipalite("66142")
        self.assertEqual((fiche["region"], fiche["mrc_code"], fiche["mrc"]), ("Montréal", None, None))

    def test_la_demarche_garde_son_montant_exact_et_son_dossier(self):
        demarche = self.depot.municipalite("66142")["demarches"][0]
        self.assertEqual((demarche["classement"], demarche["etat"], demarche["date_attribution"], demarche["ocid"]),
                         ("elaboration", "mandat_attribue", date(2025, 9, 30), "ocds-ec9k95-1"))
        self.assertEqual(demarche["montant"], Decimal("22995.00"))

    def test_une_municipalite_sans_demarche_a_une_liste_vide(self):
        fiche = self.depot.municipalite("64015")
        self.assertEqual((fiche["etat"], fiche["demarches"]), ("aucune", []))

    def test_un_code_inconnu_rend_none(self):
        self.assertIsNone(self.depot.municipalite("99999"))


class DemarchesTests(AvecLeRepertoireDExemple):
    def test_toutes_les_demarches_dans_l_ordre_de_leur_numero(self):
        self.assertEqual([d["demarche_id"] for d in self.depot.demarches()], [3, 4, 5, 7, 9])

    def test_chaque_filtre(self):
        for filtre, attendu in (({"classement": "outil"}, [4, 7]), ({"etat": "appel_offres_en_cours"}, [9]),
                                ({"code_geographique": "66023"}, [7]), ({"code_geographique": "64015"}, []),
                                ({"classement": "outil", "code_geographique": "60013"}, [4])):
            with self.subTest(filtre=filtre):
                self.assertEqual([d["demarche_id"] for d in self.depot.demarches(**filtre)], attendu)

    def test_la_demarche_d_une_regie_sans_dossier(self):
        demarche = [d for d in self.depot.demarches() if d["demarche_id"] == 9][0]
        self.assertEqual((demarche["organisme"], demarche["code_geographique"], demarche["ocid"]),
                         ("Régie d'aqueduc de Grand Pré", None, None))


class ListeTests(AvecLeRepertoireDExemple):
    def test_les_filtres_le_total_et_l_ordre_des_codes(self):
        self.assertEqual(self.codes(region="14"), ["60013", "60028", "64015"])
        self.assertEqual(self.codes(mrc="AR600", etat="aucune"), ["60028"])
        self.assertEqual(self.codes(etat="pga"), ["66142"])

    def test_la_pagination_garde_le_total(self):
        total, lignes = self.depot.municipalites(limite=2, decalage=1)
        self.assertEqual((total, [m["code_geographique"] for m in lignes]), (12, ["46040", "53050"]))
        self.assertEqual(self.depot.municipalites(limite=2, decalage=20), (12, []))

    def test_chaque_resultat_donne_les_noms_de_la_region_et_de_la_mrc(self):
        _, lignes = self.depot.municipalites(nom="bedford")
        self.assertEqual([(m["code_geographique"], m["designation"], m["region"], m["mrc"]) for m in lignes],
                         [("46035", "Ville", "Estrie", "Brome-Missisquoi"),
                          ("46040", "Canton", "Estrie", "Brome-Missisquoi")])

    def test_le_nom_sans_tenir_compte_de_la_casse_ni_des_accents(self):
        for texte, attendu in (("MONTREAL", ["66023"]), ("montréal", ["66023"]), ("CHATEAUGUAY", ["67050"]),
                               ("Châteauguay", ["67050"]), ("  mascouche  ", ["64015"])):
            with self.subTest(texte=texte):
                self.assertEqual(self.codes(nom=texte), attendu)

    def test_le_nom_peut_etre_une_partie_et_trouver_plusieurs_municipalites(self):
        self.assertEqual(self.codes(nom="saint"), ["53050"])
        self.assertEqual(self.codes(nom="-des-"), ["66142", "82015"])

    def test_l_apostrophe_courbe_trouve_l_apostrophe_droite(self):
        self.assertEqual(self.codes(nom=f"l{APOSTROPHE_COURBE}assomption"), ["60028"])

    def test_les_caracteres_speciaux_sont_pris_tels_quels(self):
        for texte in ("%", "_", "!", "m_scouche", "ma%"):
            with self.subTest(texte=texte):
                self.assertEqual(self.codes(nom=texte), [])

    def test_les_bornes_de_population_sont_comprises(self):
        self.assertEqual(self.codes(population_min=50216, population_max=56649), ["64015", "66142", "67050"])
        self.assertEqual(self.codes(population_max=0), ["99055"])
        self.assertEqual(self.codes(population_min=1000000), ["66023"])

    def test_les_filtres_se_combinent(self):
        self.assertEqual(self.codes(nom="bedford", population_min=1000), ["46035"])
        self.assertEqual(self.codes(region="06", etat="outil"), ["66023"])


class EtatsTests(AvecLeRepertoireDExemple):
    def test_les_quatre_etats_meme_nuls(self):
        self.assertEqual([(e["etat"], e["nombre"]) for e in self.depot.etats()],
                         [("pga", 1), ("liee", 1), ("outil", 1), ("aucune", 9)])

    def test_les_filtres_region_et_mrc(self):
        self.assertEqual([(e["etat"], e["nombre"]) for e in self.depot.etats(region="06")],
                         [("pga", 1), ("liee", 0), ("outil", 1), ("aucune", 0)])
        self.assertEqual([(e["etat"], e["nombre"]) for e in self.depot.etats(mrc="AR600")],
                         [("pga", 0), ("liee", 1), ("outil", 0), ("aucune", 1)])
        self.assertEqual(sum(e["nombre"] for e in self.depot.etats(region="99")), 0)

    def test_la_demarche_d_une_regie_ne_change_aucune_municipalite(self):
        # La régie de Grand Pré a une démarche d'élaboration, mais aucune municipalité : un seul « pga ».
        self.assertEqual(self.depot.etats()[0]["nombre"], 1)


class NomsExactsTests(AvecLeRepertoireDExemple):
    def test_le_nom_exact_sans_tenir_compte_de_la_casse_des_accents_ni_des_espaces_autour(self):
        for nom, attendu in (("Dollard-des-Ormeaux", ["66142"]), ("DOLLARD-DES-ORMEAUX", ["66142"]),
                             ("chateauguay", ["67050"]), (" Mascouche ", ["64015"]),
                             (f"L{APOSTROPHE_COURBE}Assomption", ["60028"])):
            with self.subTest(nom=nom):
                self.assertEqual([m["code_geographique"] for m in self.depot.municipalites_nommees(nom)], attendu)

    def test_les_homonymes_sont_tous_rendus(self):
        self.assertEqual([(m["code_geographique"], m["designation"]) for m in self.depot.municipalites_nommees("bedford")],
                         [("46035", "Ville"), ("46040", "Canton")])

    def test_un_nom_partiel_ou_inconnu_ne_trouve_rien(self):
        for nom in ("Mascou", "Mascouches", "Dollard des Ormeaux", "%"):
            with self.subTest(nom=nom):
                self.assertEqual(self.depot.municipalites_nommees(nom), [])


class DonneesDeComparaisonTests(AvecLeRepertoireDExemple):
    def test_toutes_les_municipalites_avec_leurs_lignes_d_eau_telles_que_publiees(self):
        donnees = self.depot.donnees_de_comparaison(2024)
        self.assertEqual(len(donnees), 12)
        self.assertEqual([(l["code_source"], l["population_desservie"]) for l in donnees["88057"]["eau"]],
                         [("88055", 11801), ("88060", 539)])
        self.assertEqual([l["population_desservie"] for l in donnees["82015"]["eau"]], [None])
        self.assertEqual(donnees["99055"]["eau"], [])
        self.assertEqual((donnees["66142"]["region"], donnees["66142"]["etat"], donnees["66142"]["nb_dossiers_pga_eau"]),
                         ("Montréal", "pga", 1))

    def test_seulement_l_annee_demandee(self):
        self.assertEqual([l["population_desservie"] for l in self.depot.donnees_de_comparaison(2024)["64015"]["eau"]],
                         [54540])
        self.assertEqual([l["population_desservie"] for l in self.depot.donnees_de_comparaison(2023)["64015"]["eau"]],
                         [50000])

    def test_une_ligne_sans_municipalite_actuelle_est_ignoree(self):
        donnees = self.depot.donnees_de_comparaison(2024)
        self.assertNotIn("99999", {l["code_source"] for m in donnees.values() for l in m["eau"]})



class AvecDesContratsEtDesExports(AvecLeRepertoireDExemple):
    def setUp(self):
        super().setUp()
        remplir_contrats_et_sources(self.moteur)


class ContratsTests(AvecDesContratsEtDesExports):
    def numeros(self, code="60013", **options):
        return [c["numero"] for c in self.depot.contrats(code, **options)["contrats"]]

    def test_les_plus_recemment_signes_d_abord_sans_date_a_la_fin(self):
        page = self.depot.contrats("60013")
        self.assertEqual(page["total"], 4)
        self.assertEqual([(c["numero"], c["date_signature"]) for c in page["contrats"]],
                         [("C1", datetime(2026, 8, 20)), ("C3", datetime(2026, 6, 15)), ("C4", datetime(2026, 6, 15)),
                          ("C2", None)])

    def test_seule_la_derniere_version_d_un_contrat_compte(self):
        c1 = self.depot.contrats("60013")["contrats"][0]
        self.assertEqual((c1["release_id"], c1["montant"], c1["titre"], c1["lie_eau"]),
                         ("20260815090000", Decimal("42000.75"), "Plan d'intervention des conduites d'eau", True))

    def test_chaque_contrat_donne_son_dossier_son_fournisseur_et_son_avis(self):
        c3 = self.depot.contrats("60013")["contrats"][1]
        self.assertEqual((c3["ocid"], c3["organisme"], c3["acheteur_id"], c3["fournisseur"], c3["neq"],
                          c3["identifiant_fournisseur"], c3["devise"], c3["url_avis"]),
                         ("ocds-ec9k95-5", "Ville de Repentigny", "OP-2", "Entreprise B", None, "FO-2", "CAD",
                          "https://seao.example/avis/13"))

    def test_le_filtre_eau(self):
        self.assertEqual(self.numeros(eau=True), ["C1", "C2"])
        self.assertEqual(self.numeros(eau=False), ["C3", "C4"])

    def test_la_pagination_garde_le_total(self):
        page = self.depot.contrats("60013", limite=2, decalage=1)
        self.assertEqual((page["total"], [c["numero"] for c in page["contrats"]]), (4, ["C3", "C4"]))

    def test_seulement_les_organismes_de_la_municipalite(self):
        self.assertEqual(self.numeros("66023"), ["C5"])
        self.assertEqual(self.numeros("64015"), [])   # aucun organisme : aucun contrat, sans erreur
        self.assertNotIn("C6", self.numeros() + self.numeros("66023"))  # celui de la régie, sans municipalité

    def test_un_code_inconnu_rend_none(self):
        self.assertIsNone(self.depot.contrats("00000"))

    def test_la_municipalite_est_reconnaissable(self):
        municipalite = self.depot.contrats("60013")["municipalite"]
        self.assertEqual((municipalite["nom"], municipalite["region"], municipalite["mrc"]),
                         ("Repentigny", "Lanaudière", "L'Assomption"))


class SourcesTests(AvecDesContratsEtDesExports):
    def test_chaque_export_avec_sa_periode_et_les_dates_de_ses_fiches(self):
        exports = self.depot.sources()["exports"]
        self.assertEqual([e["nom"][:16] for e in exports], ["mensuel_20260501", "mensuel_20260801", "hebdo_20260831_2",
                                                            "hebdo_20260907_2", "hebdo_20261005_2", "hebdo_20261012_2"])
        aout = exports[1]
        # Un export d'août 2026 peut publier la mise à jour d'un avis ouvert en 2012.
        self.assertEqual((aout["periode_debut"], aout["periode_fin"], aout["nb_fiches"], aout["nb_fiches_municipales"],
                          aout["premiere_date_fiche"], aout["derniere_date_fiche"]),
                         (date(2026, 8, 1), date(2026, 8, 31), 80, 2, datetime(2012, 3, 29), datetime(2026, 5, 20)))
        self.assertEqual((exports[-1]["nb_fiches_municipales"], exports[-1]["premiere_date_fiche"]), (0, None))

    def test_les_periodes_couvertes_et_manquantes(self):
        sources = self.depot.sources()
        self.assertEqual([(p["debut"], p["fin"]) for p in sources["periodes_couvertes"]],
                         [(date(2026, 5, 1), date(2026, 5, 31)), (date(2026, 8, 1), date(2026, 9, 13)),
                          (date(2026, 10, 5), date(2026, 10, 18))])
        self.assertEqual([(p["debut"], p["fin"]) for p in sources["periodes_manquantes"]],
                         [(date(2026, 6, 1), date(2026, 7, 31)), (date(2026, 9, 14), date(2026, 10, 4))])

    def test_les_fichiers_de_reference(self):
        self.assertEqual([(f["nom"], f["date_fichier"]) for f in self.depot.sources()["fichiers_de_reference"]],
                         [("demarches.csv", date(2026, 11, 11)), ("MUN.csv", date(2026, 9, 29))])

    def test_la_fusion_des_periodes(self):
        def export(debut, fin):
            return {"periode_debut": date.fromisoformat(debut), "periode_fin": date.fromisoformat(fin)}

        self.assertEqual(periodes([]), ([], []))
        couvertes, manquantes = periodes([export("2026-09-01", "2026-09-30"), export("2026-09-07", "2026-09-13"),
                                          export("2026-05-01", "2026-05-31"), export("2026-06-01", "2026-06-07")])
        self.assertEqual(couvertes, [{"debut": date(2026, 5, 1), "fin": date(2026, 6, 7)},     # se suivent
                                     {"debut": date(2026, 9, 1), "fin": date(2026, 9, 30)}])   # l'une contient l'autre
        self.assertEqual(manquantes, [{"debut": date(2026, 6, 8), "fin": date(2026, 8, 31)}])


if __name__ == "__main__":
    unittest.main()
