"""Ce que couvrent les données chargées : les exports du SEAO, avec leur période et les dates de leurs fiches, et
les fichiers de référence.

La période d'un export, lue dans son nom, est celle de ses publications. Ses fiches gardent leurs propres dates :
un export de mai 2026 peut publier la mise à jour d'un avis ouvert en 2012.
"""

from datetime import timedelta

from sqlalchemy import func
from sqlmodel import select

from barometre.bd.modele.seao import Fiche, FicheFichier, FichierSource
from barometre.bd.modele.territoire import FichierReference

UN_JOUR = timedelta(days=1)

# Chaque export, ses fiches municipales (les seules chargées) et la première et la dernière date de ces fiches
# (release.date : en pratique, l'ouverture de l'avis), dans l'ordre des périodes.
EXPORTS = (select(FichierSource.nom, FichierSource.type, FichierSource.periode_debut, FichierSource.periode_fin,
                  FichierSource.date_publication, FichierSource.nb_fiches,
                  func.count(FicheFichier.fiche_id).label("nb_fiches_municipales"),
                  func.min(Fiche.date_fiche).label("premiere_date_fiche"),
                  func.max(Fiche.date_fiche).label("derniere_date_fiche"))
           .select_from(FichierSource)
           .outerjoin(FicheFichier, FicheFichier.fichier_id == FichierSource.fichier_id)
           .outerjoin(Fiche, Fiche.fiche_id == FicheFichier.fiche_id)
           .group_by(FichierSource.fichier_id, FichierSource.nom, FichierSource.type, FichierSource.periode_debut,
                     FichierSource.periode_fin, FichierSource.date_publication, FichierSource.nb_fiches)
           .order_by(FichierSource.periode_debut, FichierSource.nom))

# Dans l'ordre des noms, sans tenir compte des majuscules : le même avec PostgreSQL et avec SQLite.
FICHIERS_DE_REFERENCE = (select(FichierReference.nom, FichierReference.description, FichierReference.date_fichier)
                         .order_by(func.lower(FichierReference.nom)))

# Ce que la couverture ne dit pas, repris dans la réponse de l'API.
REMARQUES = (
    "La période d'un export est celle de ses publications, lue dans son nom. Ses fiches gardent leurs propres dates : "
    "la date d'une fiche (release.date, en pratique l'ouverture de l'avis) peut être bien plus ancienne.",
    "Seules les fiches dont l'acheteur est marqué municipal par le SEAO sont chargées (le marqueur comprend aussi des "
    "MRC, des régies, des sociétés de transport et des offices d'habitation) : nb_fiches compte toutes les fiches de "
    "l'export, nb_fiches_municipales celles qui sont chargées.",
    "Les périodes manquantes sont comptées entre le premier et le dernier jour couverts : avant et après, rien n'est "
    "chargé non plus.",
    "date_fichier est la date du fichier de référence sur le disque : elle ne prouve ni sa publication, ni son "
    "téléchargement, ni la dernière modification de son contenu.")


def periodes(exports):
    """(périodes couvertes, périodes manquantes) : les jours couverts par au moins un export, en périodes fusionnées,
    et les trous entre elles. Deux exports qui se chevauchent ou se suivent font une seule période."""
    couvertes = []
    for debut, fin in sorted((export["periode_debut"], export["periode_fin"]) for export in exports):
        if couvertes and debut <= couvertes[-1]["fin"] + UN_JOUR:
            couvertes[-1]["fin"] = max(couvertes[-1]["fin"], fin)
        else:
            couvertes.append({"debut": debut, "fin": fin})
    manquantes = [{"debut": avant["fin"] + UN_JOUR, "fin": apres["debut"] - UN_JOUR}
                  for avant, apres in zip(couvertes, couvertes[1:])]
    return couvertes, manquantes
