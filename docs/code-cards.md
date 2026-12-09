# Lecture des fiches CIM-10

Depuis la version 0.1.2, les livraisons récentes sont lues à partir des réponses du
résolveur officiel `recode_icd.couverture.resoudre_code`. GenPatientProfile ne
réécrit ni les fiches ni les codes DP/DR/DAS du scénario. Il conserve les extensions
(`R53+1`), les notations particulières (`O0490` → fiche `O04.-0.9`) et les précisions
des codes composés (`W0009` → tronc W00, domicile, activité non précisée).

## Préparer l'export officiel

Le paquet `recode-icd` n'est pas publié sur PyPI à la date de cette adaptation.
Son résolveur utilise aussi des tables absentes de l'archive de fiches. Pour ne pas
imposer son environnement de construction aux utilisateurs, le responsable des
référentiels produit une fois l'export JSON avec le dépôt recode-icd et son Python :

```bash
/path/to/recode-icd/.venv/bin/python scripts/export_code_card_resolutions.py \
  --recode-root /path/to/recode-icd \
  --bundle /path/to/recode-icd_fiches_generation_7984ba9_atih-2025 \
  --output /path/to/code_card_resolutions_7984ba9.json \
  --extra-code W0005
```

Installer préalablement l'environnement du dépôt recode-icd suivant ses propres
instructions. L'exporteur vérifie que le kit, les notations et les statuts MCO
correspondent à `codes.csv` livré ; il appelle le résolveur sur les codes du kit,
les nœuds du maître et les écritures compacte, pointée et maître. `--extra-code`
est répétable pour exporter le motif officiel d'une saisie hors référentiel.
Aucun appel LLM n'est effectué.

L'export contient les réponses, les alias, le commit et les empreintes des sources
et tables du résolveur, la version des fiches et les empreintes de `codes.csv` et
des deux index. Le commit du résolveur et celui des fiches sont tracés séparément ;
les fiches sont lues dans la bibliothèque explicitement fournie. L'exporteur refuse
de remplacer un fichier existant.

## Configurer le pipeline

```yaml
data:
  referentials: data/profile_generation/referentials
  cards_library: data/profile_generation/fiches_codes_new/LIVRAISON/cards_library
  cards_library_categories: data/profile_generation/fiches_codes_new/LIVRAISON/cards_library_categories
  code_card_resolutions: data/profile_generation/code_card_resolutions_7984ba9.json
```

Sans chemin explicite, le lecteur cherche `code_card_resolutions.json` dans le
dossier parent de `cards_library`. Les empreintes de l'export doivent correspondre
aux fichiers livrés. Une bibliothèque récente sans export provoque une erreur
explicite avant l'enrichissement des prompts.

Une réponse `fiche` ou `compose` n'enrichit le prompt que si `codable_mco=True`.
Un tronc non codable seul n'est jamais validé comme code du scénario. Pour un code
composé valide, le prompt contient sa décomposition et la fiche du tronc.
Les réponses négatives (`pere_interdit`, `inconnu_atih`, composition invalide…)
ne sont pas remplacées par une catégorie ou un descendant. Une écriture non
exportée est signalée `absent_export` : ce statut signifie seulement qu'il faut
compléter l'export, et ne constitue pas un jugement de validité CIM-10.

Colonnes ajoutées aux scénarios :

- `code_cards_codes` : écritures d'entrée conservées ;
- `code_cards_found_codes` : codes résolus avec fiche utilisable ;
- `code_cards_missing_codes` : codes sans fiche utilisable ;
- `code_cards_resolutions` : JSON avec statut, motif, décomposition et alternatives
  éventuelles (informatives, jamais choisies automatiquement) ;
- `code_cards_version` et `code_cards_text`.

Les colonnes cliniques d'origine ne changent pas. Une absence de fiche produit
un avertissement et un diagnostic enregistré ; elle ne bloque pas la génération.
La résolution ne contrôle pas à elle seule toutes les règles PMSI (notamment la
position DP/DR/DAS). Les catégories restent du contexte, jamais un vivier de codes
à tirer.

## Compatibilité et distribution

Les bibliothèques historiques Zenodo restent lisibles sans export. Leur résolution
est signalée `fiche_legacy` (statut MCO non vérifié). Un repli historique sur une
catégorie porte le statut `contexte_categorie` et reste dans les codes sans fiche
exacte ; le prompt explicite cette limite.

Pour le prochain Zenodo, placer l'export sous le nom `code_card_resolutions.json`
à la racine commune avec `codes.csv`, `cards_library/` et
`cards_library_categories/`. Conserver les autres référentiels du pipeline et
recalculer les sommes de contrôle des archives. Cette modification de code ne
publie pas de nouveaux référentiels.

La release GenPatientProfile 0.1.2 est nécessaire pour diffuser ce lecteur sur
PyPI. Un push sur `main` exécute la CI ; la publication d'une release GitHub
exécute `.github/workflows/publish.yml`. Après publication, actualiser le verrou
GenReports avec `uv lock --upgrade-package GenPatientProfile`, puis le commiter.
