# Questions à l'encadrant — calibration et validation du PFE 2

> **Pourquoi ces questions.** Le moteur de segmentation (Module 4) fonctionne de bout en bout sur les
> images réelles de Khouribga (EMIT + Sentinel-2 du 19/08/2022). Ses seuils (angle spectral SAM,
> creux d'absorption SWIR, NDVI) sont aujourd'hui réglés sur des graines **de démonstration**. Aucune
> vérité terrain lithologique publique n'existe pour Ouled Abdoun. La seule source identifiée est la
> carte géologique du service géologique de l'OCP Khouribga, non publique. L'outil de calibration est
> prêt (`backend/scripts/calibrate_m4.py`) : il ne lui manque que les données.

---

## Message prêt à envoyer (version courte)

> Bonjour,
>
> Le PFE 2 (recalage EMIT/Sentinel-2 et segmentation semi-automatique) fonctionne de bout en bout sur
> la zone de Khouribga (scène du 19/08/2022). Pour calibrer et valider honnêtement la segmentation,
> j'aurais besoin de votre aide sur trois points :
>
> 1. **Données de vérité terrain** : est-il possible d'obtenir, pour la zone de Khouribga, des points
>    (sondages ou observations d'affleurement) avec leurs coordonnées (Lambert Nord Maroc de préférence)
>    et le **faciès visible en surface**, valides vers **août 2022** ? Il en faudrait environ 20 à 30
>    par lithologie, répartis sur plusieurs sites. À défaut, un extrait de la carte géologique ou du plan
>    minier OCP de cette date (shapefile / PDF géoréférencé) me permettrait d'en tirer ces points.
> 2. **Classes attendues** : quelles lithologies souhaitez-vous voir cartographiées (je propose :
>    phosphate, calcaire/dolomie, marne/argile, silex, stériles/verses) ? À 60 m de résolution EMIT,
>    distinguer les couches C0 à C3 sur un front de taille n'est pas réaliste.
> 3. **Critère de réussite** : quelle métrique et quel niveau attendez-vous pour la soutenance
>    (par exemple F1 ≥ 0,7 sur la classe phosphate, ou une matrice de confusion par classe) ?
>
> Le détail et le modèle de fichier sont joints. Merci d'avance,

---

## En attendant la réponse

Des réponses provisoires, fondées sur la littérature et sur des mesures faites sur les données réelles,
sont appliquées et documentées dans
[`decisions/ADR-003-provisional-answers.md`](decisions/ADR-003-provisional-answers.md) :
- 4 classes de la littérature de Benguerir ;
- NDVI 0,30 avec une analyse de sensibilité ;
- unité minimale de 1 ha ;
- critère de réussite OA ≥ 0,85 avec intervalles de confiance ;
- précision absolue indicative du recalage d'environ 7 m ⊕ résidu hold-out.

## Questions détaillées (par priorité)

### A. Données de vérité terrain — **bloquant pour la calibration**

| # | Question | Pourquoi | Ce que nous faisons de la réponse | Si pas de réponse |
|---|---|---|---|---|
| A1 | Peut-on disposer de **points géolocalisés avec le faciès de surface** dans la zone de développement (lon −6,95 à −6,70 ; lat 32,66 à 32,86) ? | Le satellite ne voit que la **surface**. Un log de sondage décrit le sous-sol : il faut le faciès **à l'affleurement / au front** à l'emplacement du point. | Calibration du seuil SAM et des creux SWIR par validation croisée spatiale (macro-F1, précision, rappel, couverture). | Seuils laissés à 3° (ADR-002) et présentés comme « non calibrés ». |
| A2 | Format : **X ; Y en Lambert Nord Maroc (EPSG:26191)**, identifiant, faciès. Voir le modèle [`templates/verite_terrain_modele.csv`](templates/verite_terrain_modele.csv) (valeurs **fictives**, pour le format uniquement). Combien de points ? | La validation exige des sites **indépendants** (blocs ≥ 500 m) : un seul affleurement gonfle les scores. | Import direct, sans conversion manuelle. | — |
| A3 | Les points sont-ils **valables pour août 2022** (date des images) ? Sinon, à quelle date ? | Les fronts de taille et les verses évoluent vite : une vérité 2024 ne correspond pas à l'image 2022. | Choix de la scène EMIT/S2 la plus proche de la date des observations. | Hypothèse de stabilité, signalée comme limite. |
| A4 | À défaut de points : un extrait de la **carte géologique OCP** ou du **plan minier** de la zone (shapefile, GeoPackage ou PDF géoréférencé) est-il partageable, même sous confidentialité ? | Des points stratifiés peuvent être tirés de polygones cartographiés. | Échantillonnage stratifié dans les polygones, puis même calibration. | — |
| A5 | Existe-t-il des **spectres de laboratoire** (ASD FieldSpec, 350–2500 nm) d'échantillons OCP (phosphate, calcaire, marne, silex) ? | Ce serait une bibliothèque spectrale locale : comparaison directe aux pixels et validation physique des creux d'absorption. | Ajout d'une correspondance « bibliothèque spectrale » en plus des graines. | Validation relative aux graines seulement (ADR-001). |
| A6 | Y a-t-il des **points de contrôle levés au GPS** (bâtiments, carrefours, angles de bassins) dans la zone ? | Le RMSE du recalage mesure aujourd'hui une **cohérence interne** (dispersion des fenêtres), pas une précision absolue. | Calcul d'une erreur absolue indépendante du recalage. | RMSE interne + hold-out, présentés comme tels. |

### B. Définitions scientifiques

| # | Question | Notre proposition par défaut |
|---|---|---|
| B1 | Quelles **classes lithologiques** attendez-vous ? Faut-il distinguer les couches phosphatées (C0–C3) ? | Phosphate, Calcaire / dolomie, Marne / argile, Silex, Stériles / verses. C0–C3 non séparables à 60 m. |
| B2 | Validez-vous le **critère SWIR** de l'ADR-001 ? La francolite n'a pas de bande SWIR diagnostique forte ; on valide par ressemblance aux graines et par contraste (creux CO₃ 2330 nm et Al-OH 2205 nm faibles). | Oui, avec seuils à calibrer (A1). |
| B3 | **Seuil NDVI** d'exclusion de la végétation ? | 0,30 |
| B4 | **Unité minimale de cartographie** ? | 0,5 ha |
| B5 | **Métrique de réussite** et niveau attendu pour la soutenance ? | Macro-F1 et F1 « phosphate » sur validation spatiale par blocs, avec la couverture. |

### C. Périmètre et livraison

| # | Question | Situation actuelle |
|---|---|---|
| C1 | Faut-il traiter **toute l'AOI** Ouled Abdoun (≈ 47 × 39 km) pour la soutenance, ou la zone de développement suffit-elle ? | Les deux sont faisables (voir le rapport de performances). |
| C2 | Des images **PRISMA ou EnMAP** sont-elles attendues, ou EMIT suffit-il ? | EMIT seul ; le contrat de scène accepte déjà PRISMA et EnMAP. |
| C3 | **Déploiement** : poste local (Docker) ou serveur OCP/école ? Plusieurs utilisateurs, authentification ? | Docker local, mono-utilisateur, sans authentification. |
| C4 | **Dépôt commun** avec le PFE 1 : où l'héberger (GitHub de l'école, organisation) ? Qui valide les fusions ? | Dépôt Git local prêt ; contrat d'interface publié (`docs/INTERFACE_PFE1.md`). |
| C5 | Le **cahier des charges** accepte-t-il que les graines soient stockées côté navigateur et archivées avec chaque traitement (`job.json`), plutôt qu'en base de données ? | Oui dans l'implémentation actuelle : chaque résultat reste reproductible. |

---

## Dès réception des données

```powershell
cd backend
.venv\Scripts\python.exe scripts/calibrate_m4.py --cube-dir <dossier du recalage> `
    --truth verite_terrain.csv --crs EPSG:26191 --block-m 500 --out calibration.json
```
Sortie : tableau seuil SAM × validation SWIR → macro-F1, exactitude, couverture ; seuil recommandé ;
matrice de confusion par classe (`calibration.json`). Le seuil retenu devient le défaut de l'interface
et l'ADR-002 est mis à jour avec ces chiffres.
