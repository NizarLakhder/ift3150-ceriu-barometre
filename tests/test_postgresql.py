"""Tests propres à PostgreSQL, sur une BD déjà chargée : lecture seule, unaccent, décimaux exacts, dates avec leur
fuseau.

Commande, avec Git Bash (désactivés sans BAROMETRE_TEST_PG=1) :

    BAROMETRE_TEST_PG=1 BAROMETRE_BASE=barometre_verification python -B -m unittest -v tests.test_postgresql

Ils lisent la BD des variables BAROMETRE_* (les mêmes que l'API), par la connexion en lecture seule d'api.py, et
n'écrivent rien. Les tests SQLite remplacent unaccent par une fonction Python : on vérifie ici que PostgreSQL
donne les mêmes noms, puis ce que SQLite ne sait pas faire, comme garder les décimaux exacts.
"""

import os
import unittest
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session

import api
from barometre.api.comparaison import (ANNEE_EAU, CHIFFRES_CLES, LONGUEUR_RESEAU, POPULATION_DESSERVIE, NomsNonResolus,
                                   comparables, comparer, couverture, resoudre_noms, valeur_de)
from barometre.bd.requetes.depot import Depot
from tests.bd_de_test import sans_accents

# Les lignes de la Stratégie de chaque municipalité, pour l'année des données sur l'eau.
LIGNES_EAU = ("SELECT m.code_geographique, count(e.code_source) AS n, max(e.population_desservie) AS v "
              "FROM territoire.municipalite m LEFT JOIN territoire.indicateur_eau e "
              "ON e.code_geographique = m.code_geographique AND e.annee = :annee GROUP BY m.code_geographique")


@unittest.skipUnless(os.environ.get("BAROMETRE_TEST_PG") == "1", "BAROMETRE_TEST_PG=1 pour lire une BD PostgreSQL chargée")
class PostgresqlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.session = Session(api.moteur())
        cls.depot = Depot(cls.session)

    @classmethod
    def tearDownClass(cls):
        cls.session.close()
        api.moteur().dispose()

    def setUp(self):
        self.session.rollback()  # chaque test part d'une transaction neuve, même après une erreur voulue

    def sql(self, requete, **parametres):
        return self.session.exec(text(requete), params=parametres).all()

    def test_la_connexion_refuse_toute_ecriture(self):
        self.assertEqual(self.sql("SHOW default_transaction_read_only")[0][0], "on")
        with self.assertRaises(DBAPIError) as erreur:
            self.sql("UPDATE territoire.region SET nom = nom WHERE false")  # ne changerait rien, même permise
        self.assertEqual(erreur.exception.orig.sqlstate, "25006")  # read_only_sql_transaction

    def test_unaccent_donne_les_memes_noms_que_la_fonction_des_tests_sqlite(self):
        lignes = self.sql("SELECT nom, lower(unaccent(nom)) FROM territoire.municipalite")
        self.assertGreater(len(lignes), 1000)
        self.assertEqual([nom for nom, normalise in lignes if normalise != sans_accents(nom).lower()], [])

    def test_la_recherche_par_nom_sans_casse_ni_accents(self):
        noms = [nom for (nom,) in self.sql("SELECT nom FROM territoire.municipalite")]
        for texte in ("MONTREAL", "chateauguay", "Saint-Jerome", "l'assomption", "-des-", "%", "_"):
            with self.subTest(texte=texte):
                total, lignes = self.depot.municipalites(nom=texte, limite=2000)
                attendus = sorted(n for n in noms if sans_accents(texte).lower() in sans_accents(n).lower())
                self.assertEqual((total, sorted(m["nom"] for m in lignes)), (len(attendus), attendus))

    def test_les_noms_exacts_et_les_homonymes(self):
        self.assertEqual([m["code_geographique"] for m in self.depot.municipalites_nommees("MONTREAL")], ["66023"])
        self.assertEqual(resoudre_noms(self.depot, ["Mascouche", "dollard-des-ormeaux"]), ["64015", "66142"])
        with self.assertRaises(NomsNonResolus) as erreur:
            resoudre_noms(self.depot, ["Bedford", "Mascouche"])
        self.assertEqual([c["code_geographique"] for c in erreur.exception.ambigus[0]["candidates"]], ["46035", "46040"])

    def test_les_decimaux_restent_exacts(self):
        population, desservie, longueur = comparer(self.depot, ["64015", "66142"])["indicateurs"]
        self.assertTrue(all(type(v["valeur"]) is int for v in population["valeurs"] + desservie["valeurs"]))
        self.assertTrue(all(type(v["valeur"]) is Decimal for v in longueur["valeurs"]))
        textes = dict(self.sql("SELECT code_source, longueur_reseau_km::text FROM territoire.indicateur_eau "
                               "WHERE annee = :annee AND longueur_reseau_km IS NOT NULL", annee=ANNEE_EAU))
        for municipalite in self.depot.donnees_de_comparaison(ANNEE_EAU).values():
            if len(municipalite["eau"]) == 1 and municipalite["eau"][0]["longueur_reseau_km"] is not None:
                valeur = valeur_de(municipalite, LONGUEUR_RESEAU)["valeur"]
                self.assertEqual(valeur, Decimal(textes[municipalite["eau"][0]["code_source"]]))
                self.assertNotIn("E", str(valeur))  # 100, jamais 1E+2

    def test_les_montants_des_demarches_gardent_leurs_cents(self):
        textes = dict(self.sql("SELECT demarche_id, montant::text FROM analyses.demarche WHERE montant IS NOT NULL"))
        lus = {d["demarche_id"]: d["montant"] for d in self.depot.demarches() if d["montant"] is not None}
        self.assertEqual({n: str(m) for n, m in lus.items()}, textes)

    def test_la_couverture_compte_toutes_les_municipalites(self):
        donnees = self.depot.donnees_de_comparaison(ANNEE_EAU)
        total = self.sql("SELECT count(*) FROM territoire.municipalite")[0][0]
        for chiffre in CHIFFRES_CLES:
            with self.subTest(chiffre=chiffre.cle):
                comptes = couverture(donnees, chiffre)
                self.assertEqual((comptes.pop("total"), sum(comptes.values())), (total, total))
        lignes = self.sql(LIGNES_EAU, annee=ANNEE_EAU)
        attendu = {"presente": sum(n == 1 and v is not None and v > 0 for _, n, v in lignes),
                   "zero_publie": sum(n == 1 and v == 0 for _, n, v in lignes),
                   "non_disponible": sum(n == 1 and v is None for _, n, v in lignes),
                   "aucune_ligne": sum(n == 0 for _, n, v in lignes),
                   "plusieurs_lignes": sum(n > 1 for _, n, v in lignes), "total": total}
        self.assertEqual(couverture(donnees, POPULATION_DESSERVIE), attendu)

    def test_les_comparables_suivent_la_regle_sur_les_vraies_donnees(self):
        for critere, requete in (
                ("population_municipale", "SELECT count(*) FROM territoire.municipalite WHERE code_geographique <> :code "
                                          "AND population > 0 AND 2 * population >= :ref AND population <= 2 * :ref"),
                ("population_desservie", f"SELECT count(*) FROM ({LIGNES_EAU}) x WHERE code_geographique <> :code "
                                         "AND n = 1 AND v > 0 AND 2 * v >= :ref AND v <= 2 * :ref")):
            with self.subTest(critere=critere):
                resultat = comparables(self.depot, "64015", critere, limite=100)
                reference = resultat["reference"]["valeur"]
                cles = [(Fraction(max(m["valeur"], reference), min(m["valeur"], reference)), m["code_geographique"])
                        for m in resultat["municipalites"]]
                self.assertEqual(cles, sorted(cles))  # de la plus proche à la moins proche, puis par code
                self.assertTrue(all(rapport <= 2 for rapport, _ in cles))
                self.assertNotIn("64015", [code for _, code in cles])
                attendu = self.sql(requete, code="64015", ref=reference, annee=ANNEE_EAU)[0][0]
                self.assertEqual((resultat["trouvees"], len(cles)), (attendu, attendu))

    def test_les_demarches_d_une_municipalite(self):
        comptes = self.sql("SELECT o.code_geographique, count(*) FROM analyses.demarche d JOIN organismes.organisme o "
                           "ON o.organisme_id = d.organisme_id WHERE o.code_geographique IS NOT NULL GROUP BY 1")
        self.assertTrue(comptes)
        for code, nombre in comptes:
            with self.subTest(code=code):
                demarches = self.depot.demarches(code_geographique=code)
                self.assertEqual(([d["code_geographique"] for d in demarches]), [code] * nombre)


    def test_les_contrats_d_une_municipalite(self):
        # Témoin : la règle de l'ancienne vue, avec DISTINCT ON, propre à PostgreSQL ; l'API utilise row_number().
        attendus = self.sql(
            "SELECT c.contrat_id, c.montant::text FROM (SELECT DISTINCT ON (f.dossier_id, k.numero) k.contrat_id, k.montant, "
            "f.acheteur_id FROM seao.contrat k JOIN seao.attribution a USING (attribution_id) JOIN seao.fiche f USING (fiche_id) "
            "JOIN seao.identifiant_fournisseur i ON i.identifiant = a.identifiant_fournisseur "
            "ORDER BY f.dossier_id, k.numero, f.release_id DESC) c JOIN organismes.acheteur USING (acheteur_id) "
            "JOIN organismes.organisme o USING (organisme_id) WHERE o.code_geographique = :code", code="64015")
        page = self.depot.contrats("64015", limite=500)
        contrats = page["contrats"]
        self.assertEqual((page["total"], len(contrats)), (len(attendus), len(attendus)))
        self.assertEqual(sorted(str(c["montant"]) for c in contrats if c["montant"] is not None),
                         sorted(m for _, m in attendus if m is not None))  # montants exacts, tels que publiés
        self.assertTrue(all(c["date_signature"].tzinfo is not None for c in contrats if c["date_signature"]))
        signes = [c for c in contrats if c["date_signature"]]
        self.assertEqual(contrats[:len(signes)], signes)  # sans date à la fin
        cles = [(-c["date_signature"].timestamp(), c["ocid"], c["numero"]) for c in signes]
        self.assertEqual(cles, sorted(cles))
        avec_eau, sans_eau = (self.depot.contrats("64015", eau=eau, limite=1)["total"] for eau in (True, False))
        self.assertEqual(avec_eau + sans_eau, page["total"])  # chaque fiche est classée : le filtre partage tout

    def test_les_sources_couvrent_chaque_jour_des_exports(self):
        sources = self.depot.sources()
        exports = self.sql("SELECT s.nom, s.periode_debut, s.periode_fin, count(ff.fiche_id) FROM seao.fichier_source s "
                           "LEFT JOIN seao.fiche_fichier ff USING (fichier_id) GROUP BY s.fichier_id")
        self.assertEqual(sorted((e["nom"], e["nb_fiches_municipales"]) for e in sources["exports"]),
                         sorted((nom, n) for nom, _, _, n in exports))

        def jours(debut, fin):
            return {debut + timedelta(days=n) for n in range((fin - debut).days + 1)}

        couverts = set().union(*(jours(debut, fin) for _, debut, fin, _ in exports))
        self.assertEqual(set().union(*(jours(p["debut"], p["fin"]) for p in sources["periodes_couvertes"])), couverts)
        manquants = set().union(*(jours(p["debut"], p["fin"]) for p in sources["periodes_manquantes"]))
        self.assertEqual(manquants, jours(min(couverts), max(couverts)) - couverts)


if __name__ == "__main__":
    unittest.main()
