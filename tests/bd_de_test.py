"""Une petite BD SQLite en mémoire, pour tester les lectures de l'API avec de vraies requêtes.

Elle a les tables lues par barometre/bd/requetes/depot.py, avec seulement les colonnes utiles, dans des schémas du
même nom que dans PostgreSQL. unaccent, une extension de PostgreSQL, y est remplacée par une fonction Python qui
retire les accents des noms. Ce qui est propre à PostgreSQL se vérifie dans tests/test_postgresql.py.

Ce module n'est pas un test : il ne commence pas par « test », et unittest ne le lance pas seul.
"""

import unicodedata
import warnings

from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import SAWarning
from sqlalchemy.pool import StaticPool

SCHEMAS = ("territoire", "organismes", "analyses", "seao")
TABLES = (
    "CREATE TABLE territoire.region (code TEXT PRIMARY KEY, nom TEXT NOT NULL)",
    "CREATE TABLE territoire.mrc (code TEXT PRIMARY KEY, nom TEXT NOT NULL)",
    "CREATE TABLE territoire.municipalite (code_geographique TEXT PRIMARY KEY, nom TEXT NOT NULL, designation TEXT NOT NULL, "
    "population INTEGER, superficie_km2 NUMERIC, region_code TEXT NOT NULL, mrc_code TEXT)",
    "CREATE TABLE territoire.indicateur_eau (code_source TEXT NOT NULL, annee INTEGER NOT NULL, nom_source TEXT, "
    "code_geographique TEXT, population_desservie INTEGER, longueur_reseau_km NUMERIC, PRIMARY KEY (code_source, annee))",
    "CREATE TABLE territoire.fichier_reference (nom TEXT PRIMARY KEY, description TEXT NOT NULL, date_fichier DATE NOT NULL)",
    "CREATE TABLE organismes.organisme (organisme_id INTEGER PRIMARY KEY, nom TEXT NOT NULL, code_geographique TEXT)",
    "CREATE TABLE organismes.acheteur (acheteur_id TEXT PRIMARY KEY, organisme_id INTEGER NOT NULL)",
    "CREATE TABLE analyses.demarche (demarche_id INTEGER PRIMARY KEY, organisme_id INTEGER NOT NULL, plan TEXT NOT NULL, "
    "classement TEXT NOT NULL, etat TEXT NOT NULL, date_attribution DATE, date_publication DATE, montant NUMERIC, "
    "dossier_id INTEGER, fournisseur_id INTEGER, lien TEXT, source TEXT NOT NULL, notes TEXT)",
    "CREATE TABLE analyses.fiche_classee (fiche_id INTEGER PRIMARY KEY, lie_eau BOOLEAN NOT NULL, pga_eau BOOLEAN NOT NULL)",
    "CREATE TABLE seao.dossier (dossier_id INTEGER PRIMARY KEY, ocid TEXT NOT NULL UNIQUE)",
    "CREATE TABLE seao.fiche (fiche_id INTEGER PRIMARY KEY, dossier_id INTEGER NOT NULL, release_id TEXT NOT NULL, "
    "acheteur_id TEXT NOT NULL, titre TEXT, url_avis TEXT, date_fiche TEXT)",
    "CREATE TABLE seao.fournisseur (fournisseur_id INTEGER PRIMARY KEY, nom TEXT NOT NULL, neq TEXT)",
    "CREATE TABLE seao.identifiant_fournisseur (identifiant TEXT PRIMARY KEY, fournisseur_id INTEGER NOT NULL)",
    "CREATE TABLE seao.attribution (attribution_id INTEGER PRIMARY KEY, fiche_id INTEGER NOT NULL, numero TEXT NOT NULL, "
    "identifiant_fournisseur TEXT NOT NULL, date_attribution TEXT)",
    "CREATE TABLE seao.contrat (contrat_id INTEGER PRIMARY KEY, attribution_id INTEGER NOT NULL UNIQUE, numero TEXT NOT NULL, "
    "statut TEXT, date_signature TEXT, date_fin TEXT, montant NUMERIC, devise TEXT)",
    "CREATE TABLE seao.fichier_source (fichier_id INTEGER PRIMARY KEY, nom TEXT NOT NULL, type TEXT NOT NULL, "
    "periode_debut DATE NOT NULL, periode_fin DATE NOT NULL, date_publication TEXT, nb_fiches INTEGER NOT NULL)",
    "CREATE TABLE seao.fiche_fichier (fiche_id INTEGER NOT NULL, fichier_id INTEGER NOT NULL, PRIMARY KEY (fiche_id, fichier_id))",
)


def sans_accents(texte):
    """Le texte sans ses accents, comme le fait unaccent pour les noms du répertoire : Montréal donne Montreal."""
    if texte is None:
        return None
    return "".join(c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c))


def nouvelle_bd():
    """Une BD SQLite en mémoire, avec les quatre schémas, leurs tables et la fonction unaccent."""
    # Une seule connexion, pour que les schémas attachés restent ; TestClient la sert depuis un autre fil d'exécution.
    moteur = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    @event.listens_for(moteur, "connect")
    def preparer(connexion, _):
        for schema in SCHEMAS:
            connexion.execute(f"ATTACH DATABASE ':memory:' AS {schema}")
        connexion.create_function("unaccent", 1, sans_accents, deterministic=True)

    with moteur.begin() as connexion:
        for instruction in TABLES:
            connexion.execute(text(instruction))
    return moteur


def inserer(moteur, table, *lignes):
    """Insère des lignes, des dictionnaires {colonne: valeur}, dans une table."""
    with moteur.begin() as connexion:
        for ligne in lignes:
            connexion.execute(text(f"INSERT INTO {table} ({', '.join(ligne)}) VALUES ({', '.join(':' + c for c in ligne)})"),
                              ligne)


def remplir_exemple(moteur):
    """Un petit répertoire pour les tests, avec des noms réels mais des valeurs choisies pour les cas à vérifier :
    homonymes (Bedford), noms accentués, municipalité regroupée à deux lignes d'eau (Amos), valeur non disponible
    (Val-des-Monts), zéros publiés (Chisasibi, Saint-Joseph-de-Sorel), sans ligne d'eau, hors MRC, et des démarches
    de chaque sorte, dont celle d'une régie sans municipalité et une sans dossier."""
    inserer(moteur, "territoire.region", *({"code": c, "nom": n} for c, n in (
        ("05", "Estrie"), ("06", "Montréal"), ("07", "Outaouais"), ("08", "Abitibi-Témiscamingue"), ("10", "Nord-du-Québec"),
        ("14", "Lanaudière"), ("16", "Montérégie"))))
    inserer(moteur, "territoire.mrc", *({"code": c, "nom": n} for c, n in (
        ("AR460", "Brome-Missisquoi"), ("AR530", "Pierre-De Saurel"), ("AR600", "L'Assomption"),
        ("AR640", "Les Moulins"), ("AR670", "Roussillon"), ("AR820", "Les Collines-de-l'Outaouais"), ("AR880", "Abitibi"))))
    inserer(moteur, "territoire.municipalite", *(
        {"code_geographique": code, "nom": nom, "designation": designation, "population": population,
         "superficie_km2": superficie, "region_code": region, "mrc_code": mrc}
        for code, nom, designation, population, superficie, region, mrc in (
            ("46035", "Bedford", "Ville", 2600, 4.5, "05", "AR460"),
            ("46040", "Bedford", "Canton", 700, 33.25, "05", "AR460"),
            ("53050", "Saint-Joseph-de-Sorel", "Ville", 1600, 1.5, "16", "AR530"),
            ("60013", "Repentigny", "Ville", 90815, 69.25, "14", "AR600"),
            ("60028", "L'Assomption", "Ville", 23000, 100.5, "14", "AR600"),
            ("64015", "Mascouche", "Ville", 56649, 107.5, "14", "AR640"),
            ("66023", "Montréal", "Ville", 1913561, 431.5, "06", None),
            ("66142", "Dollard-des-Ormeaux", "Ville", 50216, 15.25, "06", None),
            ("67050", "Châteauguay", "Ville", 53484, 46.75, "16", "AR670"),
            ("82015", "Val-des-Monts", "Municipalité", 14593, 487.5, "07", "AR820"),
            ("88057", "Amos", "Ville", 13849, 433.75, "08", "AR880"),
            ("99055", "Chisasibi", "Village cri", 0, 2.5, "10", None))))
    inserer(moteur, "territoire.indicateur_eau", *(
        {"code_source": source, "annee": annee, "nom_source": nom, "code_geographique": code,
         "population_desservie": desservie, "longueur_reseau_km": longueur}
        for source, annee, nom, code, desservie, longueur in (
            ("46035", 2024, "BEDFORD", "46035", 2400, 30),
            ("53050", 2024, "SAINT-JOSEPH-DE-SOREL", "53050", 0, 0),
            ("60013", 2024, "REPENTIGNY", "60013", 87980, 400.5),
            ("64015", 2023, "MASCOUCHE", "64015", 50000, 200),          # une autre année : jamais lue avec 2024
            ("64015", 2024, "MASCOUCHE", "64015", 54540, 222.93),
            ("66023", 2024, "MONTRÉAL", "66023", 1936615, 4425.4),
            ("66142", 2024, "DOLLARD-DES-ORMEAUX", "66142", 50699, 215.515),
            ("67050", 2024, "CHÂTEAUGUAY", "67050", 51835, 278.15),
            ("82015", 2024, "VAL-DES-MONTS", "82015", None, None),
            ("88055", 2024, "AMOS", "88057", 11801, 104.12),
            ("88060", 2024, "SAINT-FÉLIX-DE-DALQUIER", "88057", 539, 6.119),
            ("99999", 2024, "ANCIEN CODE", None, 100, 1))))                 # un code qui n'est plus au répertoire
    inserer(moteur, "organismes.organisme", *({"organisme_id": n, "nom": nom, "code_geographique": code} for n, nom, code in (
        (1, "Ville de Dollard-des-Ormeaux", "66142"), (2, "Ville de Montréal", "66023"),
        (3, "Régie d'aqueduc de Grand Pré", None), (4, "Ville de Repentigny", "60013"))))
    inserer(moteur, "seao.dossier", *({"dossier_id": n, "ocid": f"ocds-ec9k95-{n}"} for n in (1, 2, 3, 4)))
    inserer(moteur, "analyses.demarche", *(
        {"demarche_id": n, "organisme_id": organisme, "plan": "pga_eau", "classement": classement, "etat": etat,
         "date_attribution": attribution, "date_publication": publication, "montant": montant, "dossier_id": dossier,
         "source": "SEAO"}
        for n, organisme, classement, etat, attribution, publication, montant, dossier in (
            (3, 4, "plan_intervention", "mandat_attribue", "2026-06-02", None, 41000.5, 3),
            (4, 4, "outil", "mandat_attribue", None, "2026-08-10", None, 4),
            (5, 1, "elaboration", "mandat_attribue", "2025-09-30", "2025-10-01", 22995, 1),
            (7, 2, "outil", "mandat_attribue", "2025-04-17", None, 150000, 2),
            (9, 3, "elaboration", "appel_offres_en_cours", None, "2026-09-01", None, None))))


def remplir_contrats_et_sources(moteur):
    """Après remplir_exemple : des contrats et les exports où figurent leurs fiches. Repentigny a deux identifiants
    d'acheteur et quatre contrats, dont C1, publié deux fois dans son dossier (seule la dernière version compte),
    deux signés le même jour et un sans date ; Montréal et une régie en ont un chacun. Les exports se chevauchent,
    se suivent ou laissent un trou, et l'un n'a aucune fiche municipale."""
    inserer(moteur, "organismes.acheteur", *({"acheteur_id": a, "organisme_id": o} for a, o in (
        ("OP-1", 4), ("OP-2", 4), ("OP-3", 2), ("OP-4", 3))))
    inserer(moteur, "seao.dossier", *({"dossier_id": n, "ocid": f"ocds-ec9k95-{n}"} for n in (5, 6, 7)))
    inserer(moteur, "seao.fiche", *(
        {"fiche_id": f, "dossier_id": d, "release_id": r, "acheteur_id": a, "titre": titre,
         "url_avis": f"https://seao.example/avis/{f}", "date_fiche": date_fiche}
        for f, d, r, a, titre, date_fiche in (
            (10, 3, "20260601120000", "OP-1", "Plan d'intervention des conduites", "2026-05-20 00:00:00"),
            (11, 3, "20260815090000", "OP-1", "Plan d'intervention des conduites d'eau", "2026-05-20 00:00:00"),
            (12, 4, "20260810080000", "OP-1", "Logiciel de gestion des actifs de l'aqueduc", "2012-03-29 00:00:00"),
            (13, 5, "20260908100000", "OP-2", "Déneigement des rues", "2026-08-01 00:00:00"),
            (14, 6, "20260901100000", "OP-3", "Réfection d'aqueduc", "2026-07-15 00:00:00"),
            (15, 7, "20261006100000", "OP-4", "Entretien du réseau d'eau", "2026-09-30 00:00:00"))))
    inserer(moteur, "analyses.fiche_classee", *({"fiche_id": f, "lie_eau": eau, "pga_eau": False} for f, eau in (
        (10, False), (11, True), (12, True), (13, False), (14, True), (15, True))))
    inserer(moteur, "seao.fournisseur", {"fournisseur_id": 1, "nom": "Firme d'ingénierie A", "neq": "1100000001"},
            {"fournisseur_id": 2, "nom": "Entreprise B", "neq": None})
    inserer(moteur, "seao.identifiant_fournisseur", {"identifiant": "FO-1", "fournisseur_id": 1},
            {"identifiant": "FO-2", "fournisseur_id": 2})
    inserer(moteur, "seao.attribution", *({"attribution_id": a, "fiche_id": f, "numero": n, "identifiant_fournisseur": i}
                                         for a, f, n, i in ((100, 10, "A1", "FO-1"), (101, 11, "A1", "FO-1"),
                                                            (102, 12, "A2", "FO-1"), (103, 13, "A3", "FO-2"),
                                                            (104, 13, "A4", "FO-2"), (105, 14, "A5", "FO-1"),
                                                            (106, 15, "A6", "FO-2"))))
    inserer(moteur, "seao.contrat", *(
        {"contrat_id": c, "attribution_id": a, "numero": n, "statut": "active", "date_signature": signature,
         "date_fin": fin, "montant": montant, "devise": "CAD"}
        for c, a, n, signature, fin, montant in (
            (200, 100, "C1", "2026-05-25 00:00:00", "2027-05-25 00:00:00", 41000.5),   # version remplacée par la suivante
            (201, 101, "C1", "2026-08-20 00:00:00", "2027-08-20 00:00:00", 42000.75),
            (202, 102, "C2", None, None, 15000),
            (203, 103, "C3", "2026-06-15 00:00:00", None, 9999.99),
            (204, 104, "C4", "2026-06-15 00:00:00", None, 500),
            (205, 105, "C5", "2026-07-30 00:00:00", None, 250000),
            (206, 106, "C6", "2026-10-01 00:00:00", None, 7000))))
    inserer(moteur, "seao.fichier_source", *(
        {"fichier_id": n, "nom": nom, "type": "mensuel" if nom.startswith("mensuel") else "hebdomadaire",
         "periode_debut": debut, "periode_fin": fin, "date_publication": None, "nb_fiches": fiches}
        for n, nom, debut, fin, fiches in (
            (1, "mensuel_20260501_20260531.json", "2026-05-01", "2026-05-31", 100),
            (2, "mensuel_20260801_20260831.json", "2026-08-01", "2026-08-31", 80),
            (3, "hebdo_20260831_20260906.json", "2026-08-31", "2026-09-06", 20),     # chevauche août
            (4, "hebdo_20260907_20260913.json", "2026-09-07", "2026-09-13", 25),     # suit la précédente
            (5, "hebdo_20261005_20261011.json", "2026-10-05", "2026-10-11", 30),     # après un trou
            (6, "hebdo_20261012_20261018.json", "2026-10-12", "2026-10-18", 3))))    # aucune fiche municipale
    inserer(moteur, "seao.fiche_fichier", *({"fiche_id": f, "fichier_id": e} for f, e in (
        (10, 1), (11, 2), (12, 2), (14, 3), (13, 4), (15, 5))))
    inserer(moteur, "territoire.fichier_reference",
            {"nom": "MUN.csv", "description": "Répertoire des municipalités du Québec", "date_fichier": "2026-09-29"},
            {"nom": "demarches.csv", "description": "Démarches classées à la main", "date_fichier": "2026-11-11"})


def taire_les_decimaux_de_sqlite(test):
    """Tait, le temps d'un test, l'avertissement de SQLAlchemy sur les décimaux, que SQLite range en nombres à
    virgule : les tests comparent des valeurs exactes après conversion."""
    test.enterContext(warnings.catch_warnings())
    warnings.filterwarnings("ignore", message=".*does .not. support Decimal objects natively", category=SAWarning)
