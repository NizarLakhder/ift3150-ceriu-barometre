"""Les règles de comparaison des municipalités, sans BD : les chiffres clés, le statut de chaque valeur, la
résolution des noms et la règle des municipalités comparables.

Les données viennent du Depot (barometre/bd/requetes/depot.py), passé en paramètre : comparer, comparables et
resoudre_noms sont les services qu'appellent les routes d'api.py. Une erreur de la demande devient une exception
d'ici, qu'api.py traduit en code HTTP.

Les choix faits ici, les trois chiffres clés et la règle « de la moitié au double », sont provisoires : le CERIU
doit les valider. La comparaison est descriptive : aucun classement, aucun score.
"""

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from barometre.bd.requetes.etat_pga_eau import RAPPEL

# L'année des données sur l'eau chargées, celle des fichiers *_classe_2024.csv de la Stratégie. Leur dictionnaire
# dit pourtant « Année de la stratégie (2023) » : on garde l'année des fichiers, et le désaccord est signalé.
ANNEE_EAU = 2024
STRATEGIE = "MAMH, Stratégie québécoise d'économie d'eau potable 2019-2025"

# Les cinq statuts d'une valeur, et ce que chacun veut dire.
SENS_DES_STATUTS = {
    "presente": "une valeur publiée, plus grande que 0",
    "zero_publie": "la source publie 0 : la valeur est rendue telle quelle, ce n'est pas une absence",
    "non_disponible": "la ligne existe, mais la valeur est vide ; pour la Stratégie, la municipalité est exemptée "
                      "de la transmission du bilan, ou son bilan n'a pas été approuvé, sans dire lequel",
    "aucune_ligne": "la municipalité n'a aucune ligne dans le fichier de la source",
    "plusieurs_lignes": "plusieurs lignes publiées sous les codes d'avant un regroupement municipal : elles sont "
                        "données une à une, jamais additionnées",
}
STATUTS = tuple(SENS_DES_STATUTS)
NOMBRE_MIN, NOMBRE_MAX = 2, 4          # municipalités comparées à la fois
FACTEUR_PAR_DEFAUT, FACTEUR_MAX = 2.0, 10.0
LIMITE_MAX = 100                       # municipalités comparables rendues au plus


@dataclass(frozen=True)
class ChiffreCle:
    """Un chiffre comparé : ce qu'il veut dire, son unité, son année si elle est connue, sa source et la colonne
    lue (population, dans le répertoire, ou une colonne des lignes d'eau de la Stratégie)."""

    cle: str
    libelle: str
    definition: str
    unite: str
    annee: int | None
    source: str
    colonne: str
    note: str | None = None

    @property
    def dans_eau(self):
        return self.colonne != "population"

    def description(self):
        return {"cle": self.cle, "libelle": self.libelle, "definition": self.definition, "unite": self.unite,
                "annee": self.annee, "source": self.source, "note": self.note}


POPULATION_MUNICIPALE = ChiffreCle(
    "population_municipale", "Population municipale", "« Population décrétée » (MPOPUL)", "habitants", None,
    "MAMH, Répertoire des municipalités du Québec, MUN.csv", "population",
    "L'année du décret n'est pas chargée : elle est dans un autre fichier du répertoire.")
POPULATION_DESSERVIE = ChiffreCle(
    "population_desservie", "Population desservie", "« Taille de la population desservie »", "personnes", ANNEE_EAU,
    f"{STRATEGIE}, validite_classe_2024.csv", "population_desservie",
    "La population desservie par le réseau de distribution d'eau potable, pas la population municipale : elle "
    "peut être plus petite ou plus grande.")
LONGUEUR_RESEAU = ChiffreCle(
    "longueur_reseau_km", "Longueur du réseau", "« Longueur du réseau en km »", "km", ANNEE_EAU,
    f"{STRATEGIE}, fuites_classe_2024.csv", "longueur_reseau_km",
    "La longueur publiée avec l'indice de fuite ; le dictionnaire n'en dit pas plus.")

# Les chiffres comparés, dans l'ordre des lignes du tableau. Le CERIU pourra en changer ici.
CHIFFRES_CLES = (POPULATION_MUNICIPALE, POPULATION_DESSERVIE, LONGUEUR_RESEAU)
# Les critères des municipalités comparables : une population ou l'autre, jamais l'une à la place de l'autre.
CRITERES = {chiffre.cle: chiffre for chiffre in (POPULATION_MUNICIPALE, POPULATION_DESSERVIE)}
REGLE = ("Une municipalité est retenue si sa valeur, pour le critère choisi, est comprise entre la valeur de départ "
         "divisée par le facteur et la valeur de départ multipliée par le facteur : de la moitié au double avec le "
         "facteur 2. Les municipalités retenues sont triées de la plus proche à la moins proche, selon le rapport "
         "entre la plus grande et la plus petite des deux valeurs, puis par code. C'est un choix provisoire, à "
         "valider avec le CERIU.")


class DemandeInvalide(ValueError):
    """Une demande incohérente : trop peu ou trop de municipalités, un doublon, un critère inconnu."""


class MunicipalitesIntrouvables(LookupError):
    """Des codes absents du répertoire."""

    def __init__(self, codes):
        self.codes = list(codes)
        super().__init__(f"Aucune municipalité de code {', '.join(self.codes)} dans le répertoire.")


class NomsNonResolus(LookupError):
    """Des noms inconnus, ou portés par plusieurs municipalités : on ne choisit jamais à la place de l'utilisateur."""

    def __init__(self, inconnus, ambigus):
        self.inconnus, self.ambigus = inconnus, ambigus
        parties = []
        if inconnus:
            parties.append("aucune municipalité ne s'appelle " + ", ".join(f"« {n} »" for n in inconnus))
        if ambigus:
            parties.append("plusieurs municipalités s'appellent " + ", ".join(f"« {a['nom']} »" for a in ambigus)
                           + " : choisissez par code parmi les candidates")
        message = " ; ".join(parties)
        super().__init__(message[:1].upper() + message[1:] + ".")  # capitalize() mettrait les noms en minuscules

    def detail(self):
        return {"message": str(self), "inconnus": self.inconnus, "ambigus": self.ambigus}


def decimal_simple(valeur):
    """Un Decimal sans zéros inutiles ni exposant : 4425.40000000 donne 4425.4, et 100.00000000 donne 100, pas 1E+2."""
    return Decimal(format(valeur.normalize(), "f"))


def nombre(valeur):
    """Un nombre lu dans la BD : un entier tel quel, un décimal sans zéros inutiles."""
    return decimal_simple(valeur) if isinstance(valeur, Decimal) else valeur


def accorder(nombre, singulier, pluriel):
    return f"{nombre} {singulier if nombre == 1 else pluriel}"


def statut_de(valeur):
    if valeur is None:
        return "non_disponible"
    return "zero_publie" if valeur == 0 else "presente"


def valeur_de(municipalite, chiffre):
    """La valeur d'un chiffre clé pour une municipalité, avec son statut. Les lignes d'une municipalité regroupée
    sont rendues une à une : les additionner donnerait un chiffre que personne n'a publié."""
    if not chiffre.dans_eau:
        valeur = municipalite["population"]
        return {"statut": statut_de(valeur), "valeur": valeur, "lignes": None}
    lignes = municipalite["eau"]
    if not lignes:
        return {"statut": "aucune_ligne", "valeur": None, "lignes": None}
    if len(lignes) > 1:
        return {"statut": "plusieurs_lignes", "valeur": None,
                "lignes": [{"code_source": ligne["code_source"], "nom_source": ligne["nom_source"],
                            "valeur": nombre(ligne[chiffre.colonne])} for ligne in lignes]}
    valeur = nombre(lignes[0][chiffre.colonne])
    return {"statut": statut_de(valeur), "valeur": valeur, "lignes": None}


def couverture(municipalites, chiffre):
    """Le nombre de municipalités du répertoire dans chaque statut, pour un chiffre clé."""
    comptes = Counter(valeur_de(m, chiffre)["statut"] for m in municipalites.values())
    return {**{statut: comptes.get(statut, 0) for statut in STATUTS}, "total": len(municipalites)}


def resume(municipalite):
    """De quoi reconnaître une municipalité, même parmi des homonymes."""
    return {cle: municipalite[cle] for cle in ("code_geographique", "nom", "designation", "region_code", "region",
                                               "mrc_code", "mrc")}


def contexte(municipalite):
    """Le contexte d'une municipalité comparée : son territoire, l'état de son repérage et ses démarches."""
    nombres = ("nb_dossiers_pga_eau", "nb_dossiers_lies", "nb_outils")
    return {**resume(municipalite), "etat": municipalite["etat"], "etat_libelle": municipalite["etat_libelle"],
            "nb_demarches": sum(municipalite[n] for n in nombres), **{n: municipalite[n] for n in nombres},
            "derniere_date": municipalite["derniere_date"]}


def verifier_nombre(demandes):
    """De deux à quatre municipalités demandées ; sinon DemandeInvalide."""
    if not NOMBRE_MIN <= len(demandes) <= NOMBRE_MAX:
        raise DemandeInvalide(f"Comparer de {NOMBRE_MIN} à {NOMBRE_MAX} municipalités : "
                              f"{accorder(len(demandes), 'demandée', 'demandées')}.")


def verifier_codes(codes):
    """De deux à quatre codes, sans doublon ; sinon DemandeInvalide."""
    verifier_nombre(codes)
    doublons = sorted({code for code in codes if codes.count(code) > 1})
    if doublons:
        raise DemandeInvalide(f"Municipalité demandée deux fois : {', '.join(doublons)}.")


def resoudre_noms(depot, noms):
    """Les codes des municipalités nommées, dans l'ordre des noms. Un nom correspond s'il est identique au nom
    du répertoire, sans tenir compte de la casse, des accents ni de l'apostrophe courbe. Un nom inconnu ou
    porté par plusieurs municipalités arrête tout (NomsNonResolus, avec les candidates), comme deux noms qui
    désignent la même municipalité (DemandeInvalide)."""
    verifier_nombre(noms)
    trouvees, inconnus, ambigus = [], [], []
    for nom in noms:
        candidates = depot.municipalites_nommees(nom)
        if not candidates:
            inconnus.append(nom)
        elif len(candidates) > 1:
            ambigus.append({"nom": nom, "candidates": [resume(c) for c in candidates]})
        else:
            trouvees.append((nom, candidates[0]))
    if inconnus or ambigus:
        raise NomsNonResolus(inconnus, ambigus)
    codes = [m["code_geographique"] for _, m in trouvees]
    for code in sorted({c for c in codes if codes.count(c) > 1}):
        memes = [f"« {nom} »" for nom, m in trouvees if m["code_geographique"] == code]
        raise DemandeInvalide(f"{' et '.join(memes)} désignent la même municipalité ({code}).")
    return codes


def remarques_sur_les_annees(chiffres):
    """Une remarque si les chiffres ne sont pas tous de la même année, ou si une année n'est pas connue."""
    annees = {chiffre.annee for chiffre in chiffres}
    if len(annees) == 1 and None not in annees:
        return []
    parties = [f"{c.libelle.lower()} : {c.annee if c.annee else 'année non chargée'}" for c in chiffres]
    return ["Les chiffres ne sont pas tous de la même année (" + " ; ".join(parties) + ") ; l'état du repérage vient "
            "des exports du SEAO chargés (voir /sources)."]


def comparer(depot, codes):
    """La comparaison de deux à quatre municipalités, dans l'ordre demandé : leur contexte, puis chaque chiffre
    clé avec sa définition, son unité, son année, sa source, sa couverture et le statut de chaque valeur."""
    verifier_codes(codes)
    donnees = depot.donnees_de_comparaison(ANNEE_EAU)
    absentes = [code for code in codes if code not in donnees]
    if absentes:
        raise MunicipalitesIntrouvables(absentes)
    choisies = [donnees[code] for code in codes]
    indicateurs = [{**chiffre.description(), "couverture": couverture(donnees, chiffre),
                    "valeurs": [{"code_geographique": m["code_geographique"], "nom": m["nom"], **valeur_de(m, chiffre)}
                                for m in choisies]}
                   for chiffre in CHIFFRES_CLES]
    vus = {valeur["statut"] for indicateur in indicateurs for valeur in indicateur["valeurs"]}
    return {"municipalites": [contexte(m) for m in choisies], "indicateurs": indicateurs,
            "statuts": {statut: sens for statut, sens in SENS_DES_STATUTS.items() if statut in vus},
            "remarques": ["Comparaison descriptive : aucun classement ni score."] + remarques_sur_les_annees(CHIFFRES_CLES),
            "rappel": RAPPEL}


def en_texte(valeur):
    """Un nombre écrit à la française, comme 54 540 ou 27 270,5."""
    entier, _, decimales = f"{valeur:,.2f}".rstrip("0").rstrip(".").partition(".")
    return entier.replace(",", " ") + ("," + decimales if decimales else "")


def comparables(depot, code, critere, facteur=FACTEUR_PAR_DEFAUT, limite=10, meme_region=False):
    """Les municipalités dont la valeur du critère est entre la valeur de départ divisée par le facteur et
    multipliée par lui (REGLE). Sans valeur de départ utilisable (absente, zéro ou plusieurs lignes), rien n'est
    calculé, et le critère n'est jamais remplacé par l'autre population. Les municipalités sans valeur
    utilisable sont écartées et comptées par statut."""
    if critere not in CRITERES:
        raise DemandeInvalide(f"Critère inconnu : {critere} ; permis : {', '.join(CRITERES)}.")
    if not 1 < facteur <= FACTEUR_MAX:
        raise DemandeInvalide(f"Le facteur doit être plus grand que 1 et au plus {FACTEUR_MAX:g}.")
    if not 1 <= limite <= LIMITE_MAX:
        raise DemandeInvalide(f"La limite doit être entre 1 et {LIMITE_MAX}.")
    chiffre = CRITERES[critere]
    donnees = depot.donnees_de_comparaison(ANNEE_EAU)
    if code not in donnees:
        raise MunicipalitesIntrouvables([code])
    depart = donnees[code]
    reference = valeur_de(depart, chiffre)
    remarques = ["Une population proche ne veut pas dire des réseaux ou des besoins identiques."]
    if chiffre.annee:
        remarques.append(f"Valeurs de {chiffre.annee} ; l'état du repérage vient des exports du SEAO chargés, d'une "
                         "autre période (voir /sources).")
    else:
        remarques.append(chiffre.note)
    reponse = {"reference": {**resume(depart), **reference}, "critere": chiffre.description(), "regle": REGLE,
               "facteur": facteur, "meme_region": meme_region, "remarques": remarques, "rappel": RAPPEL}
    if reference["statut"] != "presente":
        return {**reponse, "intervalle": None, "trouvees": 0, "exclues": {}, "municipalites": [],
                "explication": f"{depart['nom']} n'a pas de valeur utilisable pour ce critère "
                               f"({SENS_DES_STATUTS[reference['statut']]}) : aucune comparaison n'est calculée, et le "
                               "critère n'est pas remplacé par l'autre population."}
    valeur = reference["valeur"]
    rapport_max = Fraction(str(facteur))
    gardees, exclues = [], Counter()
    for autre in donnees.values():
        if autre["code_geographique"] == code or (meme_region and autre["region_code"] != depart["region_code"]):
            continue
        candidate = valeur_de(autre, chiffre)
        if candidate["statut"] != "presente":
            exclues[candidate["statut"]] += 1
            continue
        rapport = Fraction(max(candidate["valeur"], valeur)) / Fraction(min(candidate["valeur"], valeur))
        if rapport <= rapport_max:
            gardees.append((rapport, autre["code_geographique"], autre, candidate["valeur"]))
    gardees.sort(key=lambda g: (g[0], g[1]))
    bas, haut = Fraction(valeur) / rapport_max, Fraction(valeur) * rapport_max
    ecartees = sum(exclues.values())
    explication = (f"{accorder(len(gardees), 'municipalité a', 'municipalités ont')} une {chiffre.libelle.lower()} "
                   f"entre {en_texte(float(bas))} et {en_texte(float(haut))} {chiffre.unite}, soit de 1/{facteur:g} à "
                   f"{facteur:g} fois celle de {depart['nom']} ({en_texte(valeur)}).")
    if ecartees:
        explication += (f" {accorder(ecartees, 'autre est écartée', 'autres sont écartées')} faute de valeur "
                        "utilisable pour ce critère (voir exclues) ; l'autre population ne la remplace pas.")
    return {**reponse, "intervalle": {"min": round(float(bas), 2), "max": round(float(haut), 2)},
            "trouvees": len(gardees), "exclues": {statut: exclues[statut] for statut in STATUTS if exclues[statut]},
            "municipalites": [{**resume(autre), "valeur": valeur_autre, "rapport": round(float(rapport), 3),
                               "etat": autre["etat"], "etat_libelle": autre["etat_libelle"]}
                              for rapport, _, autre, valeur_autre in gardees[:limite]],
            "explication": explication}
