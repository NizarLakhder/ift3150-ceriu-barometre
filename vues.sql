-- Les vues de consultation du baromètre. charger_base.py les crée après les tables, déclarées dans les
-- classes de barometre/modele/. Une vue ordinaire enregistre une requête, pas son résultat : la requête
-- s'exécute à chaque lecture.

-- La fiche la plus récente de chaque dossier. Le numéro de fiche est un
-- horodatage à 14 chiffres : l'ordre alphabétique est aussi l'ordre du temps.
CREATE VIEW analyses.derniere_fiche AS
SELECT DISTINCT ON (f.dossier_id)
       f.fiche_id, f.dossier_id, d.ocid, f.release_id, f.date_deduite_numero, f.acheteur_id, f.numero_avis,
       f.titre, f.statut, f.methode, f.categorie_principale, f.type_contrat, f.url_avis
FROM seao.fiche f
JOIN seao.dossier d ON d.dossier_id = f.dossier_id
ORDER BY f.dossier_id, f.release_id DESC;

-- La dernière version de chaque contrat, celle de sa fiche la plus récente :
-- c'est elle qu'on compte quand on additionne plusieurs exports.
CREATE VIEW analyses.contrat_courant AS
SELECT DISTINCT ON (f.dossier_id, c.numero)
       c.contrat_id, f.dossier_id, d.ocid, c.numero, f.fiche_id, f.release_id, c.statut, c.date_signature,
       c.date_fin, c.montant, c.devise, a.identifiant_fournisseur, i.fournisseur_id, f.acheteur_id
FROM seao.contrat c
JOIN seao.attribution a ON a.attribution_id = c.attribution_id
JOIN seao.fiche f ON f.fiche_id = a.fiche_id
JOIN seao.dossier d ON d.dossier_id = f.dossier_id
JOIN seao.identifiant_fournisseur i ON i.identifiant = a.identifiant_fournisseur
ORDER BY f.dossier_id, c.numero, f.release_id DESC;

-- Une ligne par fiche, avec son organisme, son territoire et son classement :
-- le point de départ de la plupart des questions.
CREATE VIEW analyses.fiche_municipale AS
SELECT f.fiche_id, d.ocid, f.release_id, f.date_deduite_numero, f.titre, f.statut, f.methode,
       o.nom AS organisme, o.type AS type_organisme,
       coalesce(m.nom, mr.nom) AS territoire,
       coalesce(m.population, mr.population) AS population,
       coalesce(m.region_code, mr.region_code) AS region_code,
       c.nature_transaction, c.lie_eau, c.pga_eau, c.gestion_actifs_eau, f.url_avis
FROM seao.fiche f
JOIN seao.dossier d ON d.dossier_id = f.dossier_id
JOIN organismes.acheteur a ON a.acheteur_id = f.acheteur_id
JOIN organismes.organisme o ON o.organisme_id = a.organisme_id
LEFT JOIN territoire.municipalite m ON m.code_geographique = o.code_geographique
LEFT JOIN territoire.mrc mr ON mr.code = o.mrc_code
LEFT JOIN analyses.fiche_classee c ON c.fiche_id = f.fiche_id;

-- Ce que contient chaque export : les fiches qu'il partage avec un autre export,
-- et celles qu'on ne trouve que chez lui. Ce compte ne dépend pas de l'ordre de
-- chargement.
CREATE VIEW analyses.contenu_fichier AS
SELECT s.fichier_id, s.nom, s.type, s.periode_debut, s.periode_fin, s.nb_fiches,
       count(ff.fiche_id) AS nb_fiches_municipales,  -- les fiches municipales de l'export, toutes chargées
       count(ff.fiche_id) FILTER (WHERE EXISTS (SELECT 1 FROM seao.fiche_fichier autre
                                                WHERE autre.fiche_id = ff.fiche_id AND autre.fichier_id <> ff.fichier_id))
           AS nb_fiches_partagees,  -- celles qui figurent aussi dans un autre export
       count(ff.fiche_id) FILTER (WHERE NOT EXISTS (SELECT 1 FROM seao.fiche_fichier autre
                                                    WHERE autre.fiche_id = ff.fiche_id AND autre.fichier_id <> ff.fichier_id))
           AS nb_fiches_propres,  -- celles qu'on ne trouve que dans cet export
       count(ff.version_publiee) AS nb_fiches_publiees_autrement  -- celles qu'il publie autrement que la version gardée
FROM seao.fichier_source s
LEFT JOIN seao.fiche_fichier ff ON ff.fichier_id = s.fichier_id
GROUP BY s.fichier_id;

-- L'état du PGA-Eau de chaque municipalité, d'après les démarches classées à la
-- main : PGA-Eau repéré (élaboration ou étape), démarche liée repérée (plan
-- d'intervention, démarche voisine...), outil seulement, ou aucune trace dans les
-- exports chargés. Un logiciel de gestion d'actifs n'est pas une démarche de plan :
-- il a son propre état. Jamais « pas de plan » : une partie des mandats ne passe
-- pas par le SEAO.
CREATE VIEW analyses.etat_pga_eau AS
SELECT m.code_geographique, m.nom, m.designation, m.population, m.region_code, m.mrc_code,
       count(d.demarche_id) FILTER (WHERE d.classement IN ('elaboration', 'etape')) AS nb_dossiers_pga_eau,
       count(d.demarche_id) FILTER (WHERE d.classement NOT IN ('elaboration', 'etape', 'outil')) AS nb_dossiers_lies,
       count(d.demarche_id) FILTER (WHERE d.classement = 'outil') AS nb_outils,
       max(coalesce(d.date_attribution, d.date_publication)) AS derniere_date,  -- l'attribution, à défaut la publication
       CASE WHEN count(d.demarche_id) FILTER (WHERE d.classement IN ('elaboration', 'etape')) > 0
                THEN 'PGA-Eau repéré dans le SEAO'
            WHEN count(d.demarche_id) FILTER (WHERE d.classement <> 'outil') > 0
                THEN 'démarche liée repérée dans le SEAO'
            WHEN count(d.demarche_id) > 0 THEN 'outil seulement repéré dans le SEAO'
            ELSE 'aucune trace dans les exports chargés' END AS etat
FROM territoire.municipalite m
LEFT JOIN organismes.organisme o ON o.code_geographique = m.code_geographique
LEFT JOIN analyses.demarche d ON d.organisme_id = o.organisme_id AND d.plan = 'pga_eau'
GROUP BY m.code_geographique, m.nom, m.designation, m.population, m.region_code, m.mrc_code;
