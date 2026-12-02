# C4 — Classification supervisée : RF, SVM, XGBoost (et un transformer spectral) avec validation croisée spatiale

Étude faite sur des jeux publics étiquetés, parce que nos sites marocains n'ont pas encore de
vérité terrain. Le but n'est pas de battre l'état de l'art sur ces jeux, mais de **fixer un
protocole honnête** que l'on appliquera tel quel à nos données EMIT / Sentinel-2 dès que le client
aura fourni des points de terrain, et de choisir le classifieur à intégrer dans l'application.

Tous les chiffres ci-dessous viennent des fichiers de `results/` produits par les scripts de ce
dossier (aucun chiffre recopié d'un article).

## 1. En bref

- **La validation croisée (CV) aléatoire surestime la précision.** Avec les mêmes modèles et les
  mêmes pixels, passer d'une CV aléatoire à une CV par blocs spatiaux fait perdre
  **8 à 11 points d'OA sur Indian Pines, 3 à 4 sur Pavia et 2 sur Salinas** (≤ 1000 px/classe). Si
  l'on retire en plus une bande tampon autour des blocs de test, la perte atteint **12 à 16 points**
  sur Indian Pines. Les chiffres « 95–99 % » publiés sur ces jeux sont presque tous obtenus avec des
  pixels de test voisins des pixels d'apprentissage.
- **Le SVM à noyau RBF est le meilleur des trois classifieurs** dans tous les cas évalués en CV
  spatiale (3 jeux × 4 tailles d'échantillon), et il reste rapide (quelques secondes). Le Random
  Forest est le plus simple à mettre en place (aucun réglage) mais reste en dessous de 2,5 à 9 points
  de kappa (≤ 1000 px/classe) ; XGBoost est entre les deux et 5 à 20 fois plus lent que le SVM.
- **Avec 10 à 30 pixels par classe** (notre situation : 20–30 points de terrain par lithologie),
  le kappa en CV spatiale tombe à 0,4–0,7 sur Indian Pines et Pavia ; passer de 30 à 100 pixels par
  classe rapporte +0,07 à +0,11 de kappa. Le nombre de points **et leur dispersion spatiale**
  comptent plus que le choix du classifieur.
- **Les 5 profondeurs de bande du géologue** (Fe³⁺ 900 nm, Al-OH 2205, CO₃ 2330…) ajoutées au
  spectre ne changent rien de mesurable sur ces scènes agricoles (|Δκ| ≤ 0,02, dans le bruit). Ce
  n'est pas une preuve d'inutilité sur des roches : voir § 7.
- **Modèles profonds** (CNN 1-D et transformer spectral compact de type SpectralFormer, sur les
  mêmes plis) : **toujours en dessous du SVM** en CV spatiale (kappa 0,72–0,83 pour le transformer
  et 0,75–0,85 pour le CNN à 1000 px/classe, contre 0,82–0,91 pour le SVM), 7 à 25 fois plus
  lents, et eux aussi surestimés par la CV aléatoire. Non justifiés avec 20–30 points par classe.

## 2. Pourquoi une validation croisée spatiale ?

Dans une image, deux pixels voisins se ressemblent : même parcelle, même affleurement, même
éclairement, et la fonction d'étalement du capteur mélange un peu chaque pixel avec ses voisins.
Si l'on tire les pixels de test **au hasard** parmi tous les pixels étiquetés, presque chaque pixel
de test a un voisin immédiat (ou un pixel de la même parcelle) dans l'apprentissage : le modèle est
évalué sur des quasi-copies de ce qu'il a appris. La précision mesurée est celle d'une « interpolation
à l'intérieur des polygones déjà connus », pas celle de la carte sur une zone nouvelle — or c'est
précisément ce que l'application fait : cartographier des zones où personne n'a fait de relevé.

La CV spatiale découpe l'image en **blocs carrés** et met des blocs entiers de côté pour le test.
Une option **tampon** retire en plus de l'apprentissage les pixels situés à moins de *b* pixels d'un
bloc de test, pour qu'aucun pixel d'apprentissage ne touche un pixel de test.

![Découpage aléatoire vs par blocs](results/fig_folds_indian_pines.png)

## 3. Protocole

### Jeux de données (chargés par `lab/common/datasets.py`)

| Jeu | Capteur | Taille | Bandes | Classes utilisées | Pixels étiquetés | Bloc (px) | Tampon (px) |
|---|---|---|---|---|---|---|---|
| Indian Pines | AVIRIS 400–2500 nm (avec SWIR), 20 m | 145 × 145 | 200 | 9 (classes ≥ 400 px) | 9 234 | 12 | 3 |
| Salinas | AVIRIS 400–2500 nm (avec SWIR), 3,7 m | 512 × 217 | 204 | 16 | 54 129 | 18 | 5 |
| Pavia University | ROSIS 430–860 nm, 1,3 m | 610 × 340 | 103 | 9 | 42 776 | 28 | 7 |

- Indian Pines : on garde les 9 classes « classiques » de plus de 400 pixels. Les classes Alfalfa
  (46 px), Grass-pasture-mowed (28 px) et Oats (20 px) tiennent dans un ou deux blocs : en CV
  spatiale, elles seraient testées sans aucun pixel d'apprentissage (vérifié avec
  `fold_diagnostics` : avec les 16 classes, deux plis testent une classe absente de l'apprentissage).
- Taille des blocs ≈ 1/12 du petit côté de l'image (109, 237 et 206 blocs contenant des pixels
  étiquetés) ; tampon ≈ 1/4 du bloc. Les blocs sont répartis en 5 plis par un algorithme glouton
  qui équilibre chaque classe entre les plis (`assign_blocks_to_folds`). Résultat
  (`results/folds.csv`) : aucun pli ne teste une classe absente de son apprentissage.

### Validation croisée

- **5 plis** pour chaque protocole : `random` (K-fold stratifié sur les pixels), `spatial` (blocs),
  `spatial_buffer` (blocs + tampon). Graine fixe (`SEED = 0`).
- **Régimes « peu d'échantillons »** : dans les plis d'apprentissage, on tire au hasard au plus
  *n* pixels par classe, *n* ∈ {10, 30, 100, 1000}, plus « tous » (Random Forest seulement). Le
  test reste le pli entier.
- **Sous-échantillonnage du test** : au plus 5 000 pixels de test par pli (tirage uniforme, graine
  fixe, le même pour tous les classifieurs). Cela concerne Salinas et Pavia (≈ 8 500–11 000 pixels
  par pli) ; Indian Pines est testé en entier.
- **Métriques** par pli : précision globale (OA), précision moyenne par classe (AA), kappa de
  Cohen, F1-macro, F1 par classe, matrice de confusion. Les tableaux donnent la moyenne ± l'écart-type
  sur les 5 plis.

### Classifieurs et règles anti-fuite

| Modèle | Réglages | Où sont-ils choisis ? |
|---|---|---|
| Random Forest | 300 arbres, `max_features = sqrt` | fixés a priori, pas de réglage |
| SVM RBF | standardisation + SVC ; C ∈ {1, 10, 100, 10³, 10⁴}, γ ∈ {0,1 ; 1 ; 10} / nb de variables | **CV interne à 3 plis dans les pixels d'apprentissage seulement** (groupée par bloc en CV spatiale), sur ≤ 1 500 pixels, puis réapprentissage sur tout l'apprentissage du pli |
| XGBoost | 300 arbres, profondeur 6, η = 0,1, sous-échantillonnage 0,8 / 0,5 | fixés a priori |

- La standardisation (moyenne, écart-type) est apprise dans le pipeline, donc sur l'apprentissage
  seulement. Aucune sélection de variables.
- Les **profondeurs de bande** (`spectral_features.band_depth`, profondeur après suppression du
  continuum) sont une transformation fixe de chaque spectre : rien n'est appris, donc pas de fuite.
  Variante `spectre+BD` = 200/204 bandes + 5 profondeurs (scènes AVIRIS uniquement, car il faut le SWIR).

## 4. Résultat principal : l'inflation de la CV aléatoire

![OA par protocole](results/fig_inflation.png)

**Tableau 1 — CV aléatoire vs spatiale (≤ 1000 px/classe, spectre seul).** OA = moyenne ± écart-type
sur 5 plis ; κ = kappa ; écart = OA aléatoire − OA spatiale, en points.

| Jeu | Classifieur | OA aléatoire | OA spatiale | OA spatiale + tampon | κ aléatoire | κ spatiale | F1-macro aléatoire | F1-macro spatiale | Écart OA (pts) |
|---|---|---|---|---|---|---|---|---|---|
| Indian Pines | Random Forest | 0.888 ± 0.010 | 0.782 ± 0.035 | 0.733 ± 0.048 | 0.869 | 0.745 | 0.898 | 0.785 | +10.6 |
| Indian Pines | SVM (RBF) | 0.922 ± 0.007 | 0.843 ± 0.024 | 0.801 ± 0.044 | 0.908 | 0.816 | 0.935 | 0.862 | +7.9 |
| Indian Pines | XGBoost | 0.917 ± 0.014 | 0.820 ± 0.029 | 0.762 ± 0.049 | 0.903 | 0.789 | 0.923 | 0.827 | +9.6 |
| Salinas | Random Forest | 0.917 ± 0.002 | 0.893 ± 0.013 | 0.877 ± 0.016 | 0.908 | 0.882 | 0.959 | 0.939 | +2.4 |
| Salinas | SVM (RBF) | 0.934 ± 0.004 | 0.917 ± 0.005 | 0.907 ± 0.011 | 0.926 | 0.907 | 0.971 | 0.960 | +1.7 |
| Salinas | XGBoost | 0.930 ± 0.003 | 0.907 ± 0.005 | 0.891 ± 0.007 | 0.922 | 0.897 | 0.965 | 0.949 | +2.2 |
| Pavia Univ. | Random Forest | 0.876 ± 0.005 | 0.833 ± 0.030 | 0.800 ± 0.041 | 0.840 | 0.787 | 0.876 | 0.842 | +4.4 |
| Pavia Univ. | SVM (RBF) | 0.932 ± 0.005 | 0.902 ± 0.023 | 0.887 ± 0.020 | 0.910 | 0.873 | 0.920 | 0.895 | +3.0 |
| Pavia Univ. | XGBoost | 0.910 ± 0.004 | 0.871 ± 0.032 | 0.847 ± 0.045 | 0.883 | 0.835 | 0.903 | 0.870 | +3.9 |

Avec **tous** les pixels d'apprentissage (Random Forest, la situation des articles) :

| Jeu | OA aléatoire | OA spatiale | OA spatiale + tampon | κ aléatoire → spatiale → tampon |
|---|---|---|---|---|
| Indian Pines | 0.893 ± 0.012 | 0.782 ± 0.039 | 0.732 ± 0.053 | 0.873 → 0.742 → 0.680 |
| Salinas | 0.953 ± 0.003 | 0.916 ± 0.006 | 0.896 ± 0.013 | 0.948 → 0.906 → 0.884 |
| Pavia Univ. | 0.934 ± 0.002 | 0.894 ± 0.022 | 0.859 ± 0.028 | 0.911 → 0.860 → 0.813 |

Ce qu'il faut retenir :

1. **L'inflation est systématique** : dans les 30 comparaisons avec au moins 30 px/classe
   (3 jeux × 3 classifieurs × 3 régimes, + Random Forest « tous »), l'OA aléatoire est au-dessus de
   l'OA spatiale.
2. **Son ampleur dépend du paysage** : forte sur Indian Pines (petites parcelles agricoles, une même
   culture varie beaucoup d'une parcelle à l'autre), faible sur Salinas (grandes parcelles très
   homogènes : une parcelle inconnue ressemble à une parcelle connue). Pour des lithologies, la
   variabilité entre affleurements (altération, couverture, humidité) ressemble plus au cas
   Indian Pines qu'au cas Salinas : il faut s'attendre à une inflation importante.
3. **Le tampon enlève encore 1 à 6 points** (4–6 sur Indian Pines). Il retire des pixels
   d'apprentissage (5–18 % au régime 1000 px/classe, 22–26 % avec tous les pixels), mais d'après
   les courbes du § 5, perdre 20 % des pixels ne coûte qu'environ 1 point : l'essentiel de la baisse
   vient de la fuite par les bords des blocs. La CV spatiale sans tampon est donc encore un peu
   optimiste.
4. **La variance entre plis est nettement plus grande en CV spatiale** (écart-type d'OA
   0,005–0,035 au lieu de 0,002–0,014) : c'est réaliste — selon la zone, la carte est plus ou moins bonne — et cela
   rappelle qu'un seul chiffre de précision ne suffit pas.
5. Le classement des classifieurs ne change pas (SVM > XGBoost > RF dans tout le Tableau 1), mais les écarts
   entre classifieurs (2–7 points) sont du même ordre que l'inflation : comparer des modèles avec une
   CV aléatoire, c'est comparer surtout leur capacité à mémoriser des voisins.

Les erreurs qui apparaissent en CV spatiale sont des confusions entre classes spectralement proches
(sur Indian Pines : les trois sojas et les deux maïs entre eux ; sur Salinas : `Grapes_untrained` /
`Vinyard_untrained`, F1 ≈ 0,7–0,8) :

![Matrices de confusion Indian Pines SVM](results/fig_confusion_indian_pines_svm.png)

## 5. Peu d'échantillons par classe

![Kappa selon le nombre de pixels par classe](results/fig_few_samples.png)

**Tableau 2 — kappa moyen sur 5 plis, CV aléatoire → CV spatiale (en gras).**

| Jeu | Classifieur | 10 px/cl. | 30 px/cl. | 100 px/cl. | 1000 px/cl. | tous les px |
|---|---|---|---|---|---|---|
| Indian Pines | Random Forest | 0.51 → **0.41** | 0.63 → **0.56** | 0.72 → **0.65** | 0.87 → **0.74** | 0.87 → **0.74** |
| Indian Pines | SVM (RBF) | 0.53 → **0.43** | 0.65 → **0.59** | 0.77 → **0.70** | 0.91 → **0.82** | — |
| Indian Pines | XGBoost | 0.48 → **0.38** | 0.61 → **0.54** | 0.73 → **0.65** | 0.90 → **0.79** | — |
| Salinas | Random Forest | 0.77 → **0.79** | 0.84 → **0.82** | 0.86 → **0.85** | 0.91 → **0.88** | 0.95 → **0.91** |
| Salinas | SVM (RBF) | 0.79 → **0.80** | 0.84 → **0.82** | 0.89 → **0.88** | 0.93 → **0.91** | — |
| Salinas | XGBoost | 0.74 → **0.76** | 0.83 → **0.81** | 0.87 → **0.85** | 0.92 → **0.90** | — |
| Pavia Univ. | Random Forest | 0.55 → **0.48** | 0.60 → **0.58** | 0.71 → **0.65** | 0.84 → **0.79** | 0.91 → **0.86** |
| Pavia Univ. | SVM (RBF) | 0.65 → **0.57** | 0.74 → **0.72** | 0.85 → **0.80** | 0.91 → **0.87** | — |
| Pavia Univ. | XGBoost | 0.52 → **0.44** | 0.60 → **0.59** | 0.74 → **0.67** | 0.88 → **0.83** | — |

(« tous les px » : Random Forest seulement ; Indian Pines a peu de pixels, d'où 1000 ≈ tous.)

Lecture :

- **10 → 30 → 100 pixels par classe** : en CV spatiale, le kappa gagne +0,10 à +0,17, puis +0,07 à
  +0,11 (Indian Pines, Pavia). Sur ces jeux, 30 pixels par classe donnent un kappa de 0,54–0,72 ;
  100 pixels, 0,65–0,88.
- **L'inflation existe même avec 10 pixels par classe** sur Indian Pines et Pavia (−0,07 à −0,10
  de kappa). Ce n'est donc pas seulement « le voisin immédiat » qui fuit : en CV aléatoire, les
  10 pixels d'apprentissage sont tirés dans toutes les parcelles, y compris celles du test ; en CV
  spatiale, certaines parcelles de test n'ont jamais été vues. Avec des points de terrain, c'est
  pareil : 30 points pris sur un seul affleurement valent beaucoup moins que 30 points répartis sur
  10 affleurements.
- Sur Salinas, avec 10 px/classe, la CV spatiale est même légèrement au-dessus (+0,01 à +0,02) :
  c'est dans le bruit (écart-type entre plis 0,02–0,045) ; les parcelles y sont si homogènes que
  la position du pixel importe peu.
- Le SVM est en tête à **tous** les régimes en CV spatiale ; son avance sur le Random Forest est la
  plus nette sur Pavia (+0,09 de kappa à 10 px/classe, +0,14 à 30).

## 6. Modèles profonds (CNN 1-D et transformer spectral)

Le « MHSU-Former » cité par l'encadrant n'a pas été retrouvé sous ce nom. Les modèles les plus
proches que nous ayons trouvés sont SpectralFormer (Hong et al., IEEE TGRS 2022, classification),
DeepTrans-HSU (démélange, « HSU » = hyperspectral unmixing) et MUFormer. Nous avons donc testé
une version compacte **de type SpectralFormer** et un **CNN 1-D** de référence (`run_deep.py`) :

- entrée = le spectre d'un pixel seulement (pas de voisinage : un patch spatial augmenterait
  encore la fuite en CV aléatoire, puisque les patchs de test et d'apprentissage se recouvrent) ;
- transformer : le spectre est découpé en groupes de 10 bandes adjacentes, chaque groupe est un
  jeton (« group-wise spectral embedding »), + jeton CLS et position apprise, 2 couches, dimension
  64, 4 têtes (≈ 70 000 paramètres). Les connexions « cross-layer adaptive fusion » du papier
  original ne sont pas implémentées ;
- CNN 1-D : 3 blocs convolution + normalisation + ReLU, puis 2 couches denses (≈ 90 000 paramètres) ;
- mêmes plis, mêmes pixels d'apprentissage et de test que les modèles classiques ; standardisation
  apprise sur l'apprentissage ; **pas d'arrêt précoce sur le test** : nombre fixe de 1 000
  itérations (lots de 128, AdamW, taux d'apprentissage 10⁻³ en cosinus) ; CPU uniquement.
- Budget de calcul : CV spatiale à 100 et 1000 px/classe, et CV aléatoire à 1000 px/classe.

**Tableau 4 — Modèles profonds vs classiques (spectre seul, kappa moyen ± écart-type sur 5 plis,
mêmes plis et mêmes pixels).**

| Jeu | Modèle | spatiale 100 px/cl. | spatiale 1000 px/cl. | aléatoire 1000 px/cl. |
|---|---|---|---|---|
| Indian Pines | Random Forest | 0.647 ± 0.040 | 0.745 ± 0.043 | 0.869 ± 0.012 |
| Indian Pines | SVM (RBF) | **0.700 ± 0.036** | **0.816 ± 0.029** | **0.908 ± 0.009** |
| Indian Pines | XGBoost | 0.649 ± 0.048 | 0.789 ± 0.035 | 0.903 ± 0.016 |
| Indian Pines | CNN 1-D | 0.684 ± 0.051 | 0.749 ± 0.053 | 0.840 ± 0.021 |
| Indian Pines | Transformer spectral | 0.598 ± 0.038 | 0.722 ± 0.033 | 0.820 ± 0.022 |
| Salinas | Random Forest | 0.850 ± 0.003 | 0.882 ± 0.014 | 0.908 ± 0.002 |
| Salinas | SVM (RBF) | **0.883 ± 0.004** | **0.907 ± 0.006** | **0.926 ± 0.004** |
| Salinas | XGBoost | 0.850 ± 0.005 | 0.897 ± 0.006 | 0.922 ± 0.003 |
| Salinas | CNN 1-D | 0.842 ± 0.015 | 0.850 ± 0.011 | 0.866 ± 0.006 |
| Salinas | Transformer spectral | 0.814 ± 0.010 | 0.826 ± 0.011 | 0.844 ± 0.011 |
| Pavia Univ. | Random Forest | 0.647 ± 0.059 | 0.787 ± 0.035 | 0.840 ± 0.007 |
| Pavia Univ. | SVM (RBF) | **0.805 ± 0.055** | **0.873 ± 0.029** | **0.910 ± 0.007** |
| Pavia Univ. | XGBoost | 0.670 ± 0.057 | 0.835 ± 0.038 | 0.883 ± 0.005 |
| Pavia Univ. | CNN 1-D | 0.757 ± 0.064 | 0.830 ± 0.052 | 0.876 ± 0.010 |
| Pavia Univ. | Transformer spectral | 0.741 ± 0.077 | 0.807 ± 0.057 | 0.844 ± 0.010 |

En OA (CV spatiale, 1000 px/classe) : CNN 1-D 0,785 / 0,864 / 0,867 et transformer 0,762 / 0,843 /
0,850 (Indian Pines / Salinas / Pavia), contre 0,843 / 0,917 / 0,902 pour le SVM.

Lecture :

- **Le SVM reste devant les deux modèles profonds dans les 9 cas** (3 jeux × 3 colonnes).
- **Le CNN 1-D égale ou dépasse le Random Forest** sur Indian Pines et Pavia en CV spatiale (par ex.
  Pavia 100 px/classe : 0,757 contre 0,647 ; Indian Pines 1000 px/classe : 0,749 contre 0,745),
  mais fait moins bien sur Salinas. Le **transformer** est en dessous du CNN partout : avec 9 à 16 classes, quelques centaines ou milliers de spectres et
  aucune information spatiale, le mécanisme d'attention n'apporte rien de plus qu'une convolution.
- **L'inflation de la CV aléatoire touche aussi les modèles profonds** : +0,09 (CNN) et +0,10
  (transformer) de kappa sur Indian Pines, +0,02 sur Salinas, +0,04 à +0,05 sur Pavia.
- Résultats à lire avec prudence : budget fixe de 1 000 itérations (≈ 8 passages sur les données à
  1000 px/classe sur Salinas), donc les modèles profonds sont probablement **sous-entraînés** au
  régime riche (sur Salinas, le kappa ne progresse presque pas de 100 à 1000 px/classe) ; pas de
  réglage d'architecture ni d'augmentation de données. Un entraînement plus long pourrait
  améliorer le régime 1000 px/classe ; il ne changerait pas la conclusion pour notre cas
  (20–30 points par classe), où, à 100 px/classe, le SVM est déjà devant de 0,02 à 0,05
  de kappa (CNN) et de 0,06 à 0,10 (transformer) (régimes 10 et 30 non testés pour les modèles profonds, faute de temps de calcul).
- Coût : ≈ 15–40 s par apprentissage pour le CNN et 50–80 s pour le transformer (CPU partagé),
  contre 2–4 s pour le SVM au même régime (7 à 25 fois plus lents) ; 22 min et 52 min de calcul
  cumulé pour les 45 apprentissages de chacun.

**Conclusion pour l'encadrant** : un modèle de type transformer (SpectralFormer, et a fortiori un
« MHSU-Former ») n'est pas justifié tant que nous n'avons que quelques dizaines de points de
terrain par lithologie. Il pourra être réévalué si le client fournit plusieurs centaines de points
par classe, avec le même protocole de CV spatiale.

## 7. Profondeurs de bande du géologue

**Tableau 3 — Δκ = κ(spectre + 5 profondeurs) − κ(spectre), CV spatiale.**

| Jeu | Classifieur | 10 px/cl. | 30 px/cl. | 100 px/cl. | 1000 px/cl. |
|---|---|---|---|---|---|
| Indian Pines | Random Forest | +0.013 | +0.005 | +0.002 | +0.004 |
| Indian Pines | SVM (RBF) | -0.014 | -0.005 | -0.005 | -0.002 |
| Indian Pines | XGBoost | +0.020 | +0.003 | +0.009 | +0.002 |
| Salinas | Random Forest | +0.001 | +0.002 | +0.002 | +0.001 |
| Salinas | SVM (RBF) | +0.000 | +0.009 | -0.015 | -0.003 |
| Salinas | XGBoost | +0.004 | +0.003 | +0.002 | +0.001 |

Aucun effet mesurable (|Δκ| ≤ 0,02, bien en dessous de l'écart-type entre plis). C'est attendu :
5 variables ajoutées à 200 bandes, sur des scènes de **végétation** où ces creux (conçus pour les
argiles, carbonates et oxydes de fer) n'ont pas de sens minéralogique — et l'information est de
toute façon déjà contenue dans les bandes. Sur nos sites, ces profondeurs restent utiles pour
**interpréter** et **valider** la carte (M4), et elles pourraient aider davantage avec très peu
de points ou avec un modèle qui n'utilise qu'elles ; à re-tester sur EMIT avec notre vérité terrain.

## 8. Recommandation pour l'application

**Classifieur à intégrer : SVM RBF** (scikit-learn `StandardScaler` + `SVC`), avec :

- C et γ choisis par une CV interne **groupée par blocs spatiaux** sur les points d'apprentissage
  (comme ici ; élargir la grille vers C = 10⁵ et γ = 0,03 / nb de variables, car C = 10⁴ avec
  γ = 0,1 a été choisi 33 fois sur 175 — bord de grille) ;
- `probability=True` (ou `decision_function`) pour fournir une carte de confiance et la classe
  « Non classé » sous un seuil.

Pourquoi : meilleur kappa en CV spatiale sur les 3 jeux et à tous les régimes (avance de 0 à
+0,14 sur le Random Forest, +0,07 à +0,09 à 1000 px/classe sur Indian Pines et Pavia), rapide (≈ 1–6 s par apprentissage sur ≤ 16 000 pixels), peu de
réglages. **Random Forest en solution de repli / de contrôle** : aucun réglage, importance des
variables, très robuste ; s'il fait aussi bien que le SVM sur nos données, le préférer pour sa
simplicité. XGBoost n'apporte rien ici et coûte 5 à 20 fois plus de temps. Les modèles profonds ne
se justifient pas avec 20–30 points par classe (voir § 6).

**Protocole à appliquer à nos sites** : CV spatiale par blocs (bloc de l'ordre de 1 km, soit
≈ 15 pixels EMIT de 60 m, à ajuster selon la taille des affleurements), 5 plis, tampon d'au moins
un pixel EMIT (≈ 60 m, l'incertitude de recalage EMIT/Sentinel-2 est ≈ 20 m), et rapporter
kappa + F1 par classe avec leur écart-type entre plis. Ne jamais publier une précision obtenue en
CV aléatoire sur des pixels d'un même polygone.

## 9. Ce qu'il faut demander au client (vérité terrain)

1. **Nombre** : viser **au moins 50, idéalement 100 points par lithologie** pour l'apprentissage.
   Sur ces jeux, passer de 30 à 100 pixels par classe rapporte environ +0,1 de kappa en CV spatiale ;
   avec 20–30 points, s'attendre à un kappa de l'ordre de 0,5–0,7 et à de fortes variations d'une
   zone à l'autre.
2. **Dispersion** : les points d'une même lithologie doivent venir de **plusieurs affleurements
   distincts** (au moins 5–10, idéalement dans des blocs différents d'environ 1 km), et non d'un seul
   polygone : un polygone de 50 pixels contigus vaut à peu près **un** échantillon indépendant.
   Au moins deux points sur le même affleurement doivent être distants de plus d'un pixel EMIT (60 m).
3. **Qualité** : position GPS (précision < 10 m), lithologie dominante dans un rayon de 30 m
   (taille d'un pixel EMIT), pourcentage de couverture (végétation, éboulis, sol), photo, date.
   Des polygones d'affleurements homogènes sont bienvenus mais doivent être nombreux.
4. **Points de validation séparés** : un jeu indépendant, tiré selon le plan d'échantillonnage
   stratifié aléatoire du module M4 (`field_validation.py`, Olofsson et al. 2014), jamais utilisé
   pour l'apprentissage.
5. **Toutes les classes de la légende** : même rares, avec au moins quelques points répartis ; une
   classe présente dans une seule zone ne peut pas être évaluée en CV spatiale (cas d'Alfalfa/Oats
   sur Indian Pines).

## 10. Limites

- Jeux agricoles/urbains, pas géologiques : les ordres de grandeur (inflation, effet du nombre de
  points) sont transposables, les précisions absolues ne le sont pas.
- Résolutions très différentes de l'EMIT (1,3 à 20 m contre 60 m) : la taille de bloc a été choisie
  en pixels (≈ 1/12 de l'image), pas en mètres ; l'inflation dépend de la taille des blocs.
- Une seule répartition des blocs (graine 0) et un seul tirage par régime et par pli ; les écarts
  inférieurs à ≈ 0,02 de kappa ne sont pas significatifs.
- Test sous-échantillonné à 5 000 pixels par pli sur Salinas et Pavia (≈ 50 % du pli).
- « tous les pixels » seulement pour le Random Forest (SVM ≈ 1 min et XGBoost ≈ 75 s par
  apprentissage sur 43 000 pixels).
- Hyper-paramètres RF/XGBoost non réglés (valeurs usuelles) ; un réglage pourrait réduire un peu
  l'écart avec le SVM.
- Modèles profonds : budget fixe de 1 000 itérations, pas de réglage, probablement sous-entraînés
  au régime 1000 px/classe ; seulement 3 réglages (spatiale 100 et 1000, aléatoire 1000 px/classe).
- Temps de calcul mesurés sur une machine partagée avec d'autres calculs (≈ 44 min de calcul cumulé
  pour la partie classique, 22 min pour le CNN, 52 min pour le transformer).
- Reproductibilité vérifiée : une relance partielle (Indian Pines, CV spatiale, 30 px/classe) redonne
  exactement les mêmes métriques pli par pli.

## 11. Reproduire

Depuis `lab/` (environnement `lab/.venv`) :

```bash
# tests des découpages (10 tests, ~3 s)
.venv/Scripts/python.exe -m pytest classification -q

# expériences classiques (~45 min ; reprend là où il s'est arrêté si on le relance)
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe classification/run_classifiers.py
#   sous-ensemble : --datasets indian_pines --classifiers svm --protocols spatial --regimes 30 100

# modèles profonds (optionnel ; installe torch CPU sans toucher aux autres paquets)
uv sync --extra dl --inexact
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe classification/run_deep.py --models cnn1d
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe classification/run_deep.py --models specformer

# tableaux et figures
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe classification/run_classifiers.py --summarise
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe classification/plot_results.py
```

Fichiers :

| Fichier | Contenu |
|---|---|
| `spatial_cv.py` | découpages : K-fold aléatoire stratifié, blocs spatiaux équilibrés, tampon, plafonnement par classe, diagnostics |
| `test_spatial_cv.py` | tests pytest (partition, pas de pixel en double, blocs entiers, tampon, plafonds, graine) |
| `run_classifiers.py` | RF / SVM / XGBoost × protocoles × régimes × variables |
| `run_deep.py` | CNN 1-D et transformer spectral sur les mêmes plis |
| `plot_results.py` | figures et `results/tables.md` |
| `results/metrics_folds.csv`, `results/metrics_deep_*.csv` | une ligne par pli (métriques, F1 par classe, matrice de confusion, temps, hyper-paramètres SVM) |
| `results/summary.csv` | moyennes et écarts-types sur les plis |
| `results/confusion_matrices.npz` | matrices de confusion cumulées sur les plis, clé `jeu\|variables\|protocole\|régime\|modèle` |
| `results/folds.csv` | taille des plis et classes de test absentes de l'apprentissage (aucune) |
