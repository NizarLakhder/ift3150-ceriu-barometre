"""L'état du PGA-Eau de chaque municipalité, calculé à la lecture à partir des démarches classées à la main.

ETAT_PGA_EAU est une requête, pas une table : PostgreSQL l'exécute à chaque lecture. L'API la filtre, la compte et
la découpe en pages comme une table. Jamais « pas de plan » : une partie des mandats ne passe pas par le SEAO.

Elle remplace la vue analyses.etat_pga_eau, avec la même règle : la vue est partie avec la carte, quand on s'est
concentré sur le back-end (décision 20 de notes/decisions.md). La règle n'est donc plus écrite qu'ici.
"""

from sqlalchemy import and_, case, func
from sqlmodel import select

from barometre.bd.modele.analyses import Demarche
from barometre.bd.modele.organismes import Organisme
from barometre.bd.modele.territoire import Municipalite

# Les quatre états, du plus fort au plus faible : une municipalité prend le premier qui s'applique. La clé est le
# mot court que rend l'API ; le texte est celui de l'ancienne vue.
ETATS = {"pga": "PGA-Eau repéré dans le SEAO", "liee": "démarche liée repérée dans le SEAO",
         "outil": "outil seulement repéré dans le SEAO", "aucune": "aucune trace dans les exports chargés"}
# Ce que l'état « aucune » ne dit pas, repris dans les réponses de l'API.
RAPPEL = ("« aucune trace dans les exports chargés » ne veut pas dire « pas de plan » : seuls les exports chargés "
          "sont lus, et une partie des mandats ne passe pas par le SEAO.")
# Seul le plan PGA-Eau compte ici.
PLAN = "pga_eau"
# L'élaboration du plan, ou une étape faite pour lui, comme les inspections de Sherbrooke : « PGA-Eau repéré ».
CLASSEMENTS_PGA_EAU = ("elaboration", "etape")
# Un logiciel de gestion d'actifs n'est pas une démarche de plan : il a son propre état. Tout autre classement
# (plan d'intervention, plan de gestion des actifs, démarche voisine) est une démarche liée.
OUTIL = "outil"

# Les dossiers de chaque sorte. count() ne compte pas les cases vides : une municipalité sans démarche a 0 partout.
nb_dossiers_pga_eau = func.count(Demarche.demarche_id).filter(Demarche.classement.in_(CLASSEMENTS_PGA_EAU))
nb_dossiers_lies = func.count(Demarche.demarche_id).filter(Demarche.classement.not_in(CLASSEMENTS_PGA_EAU + (OUTIL,)))
nb_outils = func.count(Demarche.demarche_id).filter(Demarche.classement == OUTIL)

ETAT_PGA_EAU = (
    select(Municipalite.code_geographique, Municipalite.nom, Municipalite.designation, Municipalite.population,
           Municipalite.region_code, Municipalite.mrc_code,
           nb_dossiers_pga_eau.label("nb_dossiers_pga_eau"), nb_dossiers_lies.label("nb_dossiers_lies"),
           nb_outils.label("nb_outils"),
           # la dernière attribution, à défaut la dernière publication
           func.max(func.coalesce(Demarche.date_attribution, Demarche.date_publication)).label("derniere_date"),
           case((nb_dossiers_pga_eau > 0, ETATS["pga"]), (nb_dossiers_lies > 0, ETATS["liee"]),
                (nb_outils > 0, ETATS["outil"]), else_=ETATS["aucune"]).label("etat"))
    # Jointures externes : chaque municipalité du répertoire garde sa ligne, même sans organisme ni démarche. Le plan
    # est vérifié dans la jointure, pas dans un WHERE, qui retirerait les municipalités sans démarche.
    .select_from(Municipalite)
    .outerjoin(Organisme, Organisme.code_geographique == Municipalite.code_geographique)
    .outerjoin(Demarche, and_(Demarche.organisme_id == Organisme.organisme_id, Demarche.plan == PLAN))
    .group_by(Municipalite.code_geographique, Municipalite.nom, Municipalite.designation, Municipalite.population,
              Municipalite.region_code, Municipalite.mrc_code)
    .subquery("etat_pga_eau"))
