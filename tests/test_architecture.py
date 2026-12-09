"""Tests de l'organisation du code : barometre/ n'importe ni un programme, ni aucun autre module du projet
posé à la racine, ni FastAPI ; dans barometre/bd/, modele/ déclare les tables et requetes/ les lit, sans dépendre
d'une étape, et barometre/api/ ne lit la BD que par requetes/. Les chemins calculés depuis l'emplacement d'un
fichier sont vérifiés aussi : un déplacement les casserait sans bruit.

Les programmes enchaînent les étapes et appellent barometre/ ; l'inverse créerait une dépendance circulaire.
Les bibliothèques de Python et les paquets installés restent permis. Seuls les vrais imports comptent, lus dans
l'arbre syntaxique : le nom d'un programme dans un commentaire ou une docstring n'en est pas un.
"""

import ast
import hashlib
import unittest
from pathlib import Path

from barometre.bd.chargement.analyses import version_des_regles
from barometre.reperage import configuration

RACINE = Path(__file__).resolve().parent.parent
PROGRAMMES = {"analyser_seao", "completer_contexte", "charger_base"}
SERVEUR = {"fastapi", "starlette", "uvicorn"}
# Les dossiers de barometre/ limités dans leurs imports du projet : modele/ déclare, requetes/ lit, chargement/
# écrit, et api/ ne lit la BD que par requetes/.
PERMIS = {
    "bd/modele": ("barometre.bd.modele",),
    "bd/requetes": ("barometre.bd.modele", "barometre.bd.requetes"),
    "api": ("barometre.api", "barometre.bd.requetes"),
}


def modules_importes(arbre):
    """Les modules importés : import x, from x import y, même à l'intérieur d'une fonction."""
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Import):
            yield from (alias.name for alias in noeud.names)
        elif isinstance(noeud, ast.ImportFrom) and noeud.module and noeud.level == 0:
            yield noeud.module


def modules_de_la_racine():
    """Les modules du projet posés à la racine : chaque fichier .py et chaque dossier avec un __init__.py."""
    paquets = {p.parent.name for p in RACINE.glob("*/__init__.py")}
    return ({p.stem for p in RACINE.glob("*.py")} | paquets) - {"barometre"}


class ArchitectureTests(unittest.TestCase):

    def test_barometre_n_importe_aucun_programme(self):
        self.assertTrue(all((RACINE / f"{p}.py").is_file() for p in PROGRAMMES))
        fichiers = sorted((RACINE / "barometre").rglob("*.py"))
        self.assertGreater(len(fichiers), 20)
        fautifs = {}
        for chemin in fichiers:
            importes = {m.split(".")[0] for m in modules_importes(ast.parse(chemin.read_text(encoding="utf-8")))}
            if importes & PROGRAMMES:
                fautifs[chemin.relative_to(RACINE).as_posix()] = sorted(importes & PROGRAMMES)
        self.assertEqual(fautifs, {})

    def test_barometre_n_importe_aucun_module_de_la_racine(self):
        # Seuls les modules du projet comptent : csv, psycopg et les autres bibliothèques restent permis.
        racine = modules_de_la_racine()
        self.assertTrue(PROGRAMMES <= racine)
        vus, fautifs = set(), {}
        for chemin in sorted((RACINE / "barometre").rglob("*.py")):
            importes = {m.split(".")[0] for m in modules_importes(ast.parse(chemin.read_text(encoding="utf-8")))}
            vus |= importes
            if importes & racine:
                fautifs[chemin.relative_to(RACINE).as_posix()] = sorted(importes & racine)
        self.assertIn("barometre", vus)  # les imports ont bien été lus
        self.assertEqual(fautifs, {})

    def test_chaque_dossier_limite_n_importe_que_ce_qui_lui_est_permis(self):
        # Une conversion remise dans modele/ ou une requête écrite dans api/ ferait échouer ce test.
        fautifs = {}
        for dossier, prefixes in PERMIS.items():
            lus = 0
            for chemin in sorted((RACINE / "barometre" / dossier).rglob("*.py")):
                projet = {m for m in modules_importes(ast.parse(chemin.read_text(encoding="utf-8")))
                          if m == "barometre" or m.startswith("barometre.")}
                lus += len(projet)
                hors = sorted(m for m in projet if not any(m == p or m.startswith(p + ".") for p in prefixes))
                if hors:
                    fautifs[chemin.relative_to(RACINE).as_posix()] = hors
            with self.subTest(dossier=dossier):
                self.assertGreater(lus, 0)  # le dossier existe et ses imports ont bien été lus
        self.assertEqual(fautifs, {})

    def test_barometre_n_importe_pas_fastapi(self):
        # Les règles de comparaison sont dans barometre/api/, mais seules les routes d'api.py, à la racine,
        # dépendent du serveur : les règles se testent sans lui.
        fichiers = sorted((RACINE / "barometre").rglob("*.py"))
        self.assertIn(RACINE / "barometre" / "api" / "comparaison.py", fichiers)
        fautifs = {}
        for chemin in fichiers:
            importes = {m.split(".")[0] for m in modules_importes(ast.parse(chemin.read_text(encoding="utf-8")))}
            if importes & SERVEUR:
                fautifs[chemin.relative_to(RACINE).as_posix()] = sorted(importes & SERVEUR)
        self.assertEqual(fautifs, {})

    def test_aucun_import_relatif_dans_barometre(self):
        # Un import relatif (from . import x) échapperait aux vérifications ci-dessus, qui lisent les noms complets.
        fautifs = {}
        for chemin in sorted((RACINE / "barometre").rglob("*.py")):
            lignes = [n.lineno for n in ast.walk(ast.parse(chemin.read_text(encoding="utf-8")))
                      if isinstance(n, ast.ImportFrom) and n.level > 0]
            if lignes:
                fautifs[chemin.relative_to(RACINE).as_posix()] = lignes
        self.assertEqual(fautifs, {})


class CheminsCalculesTests(unittest.TestCase):
    """Les chemins calculés depuis l'emplacement d'un fichier, avec Path(__file__) : ils changent si on le déplace."""

    def test_le_fichier_des_regles_est_lu_a_la_racine(self):
        self.assertEqual(configuration.FICHIER_REGLES, RACINE / "config" / "regles_reperage.toml")
        self.assertTrue(configuration.FICHIER_REGLES.is_file())

    def test_la_version_des_regles_couvre_les_fichiers_annonces(self):
        # analyser_seao.py, le TOML et tout barometre/, chacun précédé de son chemin (docstring de
        # version_des_regles), recalculé ici depuis la racine des tests.
        fichiers = [RACINE / "analyser_seao.py", RACINE / "config" / "regles_reperage.toml",
                    *(RACINE / "barometre").rglob("*.py")]
        empreinte = hashlib.sha256()
        for chemin in sorted(fichiers, key=lambda f: f.relative_to(RACINE).as_posix()):
            empreinte.update(chemin.relative_to(RACINE).as_posix().encode("utf-8") + b"\0")
            empreinte.update(chemin.read_bytes().replace(b"\r\n", b"\n") + b"\0")
        self.assertEqual(version_des_regles(), "regles " + empreinte.hexdigest()[:12])


if __name__ == "__main__":
    unittest.main()
