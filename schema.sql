-- Schéma de la base du baromètre des pratiques de gestion d'actifs municipales.
--
-- Quatre groupes, un schéma PostgreSQL chacun :
--   territoire  le répertoire du ministère : régions, MRC, municipalités, eau potable;
--   organismes  les acheteurs du SEAO et leur territoire;
--   seao        les fiches publiées, découpées en tables;
--   analyses    ce que les programmes en déduisent, et les vues de consultation.
--
-- Les tables sont déclarées dans les classes de barometre/modele/ (SQLModel) : colonnes, types énumérés, clés,
-- contraintes et index. barometre/modele/structure.py en tire les instructions SQL. Ce fichier ne crée que ce
-- qui doit exister avant elles : les extensions, les quatre schémas et la configuration de recherche. Les vues,
-- créées après les tables, sont dans vues.sql.
--
-- Un code officiel (région, MRC, code géographique, nomenclature, UNSPSC) sert de
-- clé. Ailleurs, la base donne son propre numéro et l'identifiant publié devient
-- une colonne unique : un nom de fichier peut changer, une fiche ne s'identifie
-- qu'avec deux numéros, une entreprise a parfois plusieurs identifiants FO. Seules
-- les tables de correspondance organismes.acheteur et seao.identifiant_fournisseur
-- ont pour clé l'identifiant publié.
--
-- Une colonne aux valeurs connues a son type énuméré : les codes OCDS gardent leur
-- orthographe, nos catégories prennent un code court sans accent.
--
-- charger_base.py applique ce fichier, puis les classes, puis vues.sql, à une base vide. Après une
-- modification, « python charger_base.py --reinitialiser » efface les quatre schémas et recharge.

CREATE EXTENSION IF NOT EXISTS unaccent;   -- chercher sans tenir compte des accents
CREATE EXTENSION IF NOT EXISTS pg_trgm;    -- chercher des noms proches

CREATE SCHEMA territoire;
CREATE SCHEMA organismes;
CREATE SCHEMA seao;
CREATE SCHEMA analyses;   -- « analyse » est un mot réservé de PostgreSQL

-- Une configuration de recherche en français qui ignore les accents : une
-- recherche de « reseau eau » trouve « Réseau d'eau ». La colonne calculée
-- seao.fiche.titre_recherche s'en sert : elle doit exister avant les tables.
CREATE TEXT SEARCH CONFIGURATION analyses.fr_sans_accents (COPY = pg_catalog.french);
ALTER TEXT SEARCH CONFIGURATION analyses.fr_sans_accents
    ALTER MAPPING FOR hword, hword_part, word WITH unaccent, french_stem;
