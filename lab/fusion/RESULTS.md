# C2 — Quelle méthode de fusion EMIT × Sentinel-2 garder ? Benchmark sur données de référence

> **Question.** L'application WebSIG Lithologie fusionne EMIT (hyperspectral, 60 m, 285 bandes)
> et Sentinel-2 (multispectral, 10 m, 10 bandes) pour cartographier la lithologie des bassins
> phosphatés. Le temps de calcul et le stockage ne suffisent pas à juger une fusion : il faut
> **mesurer la qualité** du résultat, **comparer plusieurs méthodes** et **valider sur des jeux
> publics de référence**. C'est l'objet de ce dossier.

## 1. En bref

- **10 méthodes** (+ 1 variante de labo) comparées sur **4 jeux publics** (Indian Pines, Salinas,
  Pavia University, Cuprite) et sur **la vraie paire EMIT/Sentinel-2 de Khouribga**, avec
  **9 métriques de qualité** + temps et mémoire.
- **Recommandation : garder la méthode « hybride » de l'application** comme méthode par défaut.
  Ce n'est pas la meilleure partout, mais :
  - sur **données réelles** (Khouribga) elle a le meilleur SAM avec la dégradation « box »
    (0,600°, PSNR 31,1 dB, contre 0,893° / 28,4 dB pour la bilinéaire) et est à 0,04° de la
    meilleure avec la dégradation gaussienne ;
  - c'est la seule, avec la bilinéaire, qui **ne dégrade jamais les profondeurs de bande SWIR**
    (argiles Al-OH 2205 nm, carbonates CO₃ 2330 nm…) sur données réelles, alors que toutes les
    méthodes qui injectent du détail bande par bande dans le SWIR les dégradent ;
  - elle est **parmi les plus rapides** (< 1 s ici, comme la bilinéaire) et tourne déjà par blocs
    et sur GPU dans l'application.
- **Point faible identifié** : sur les simulations à flou gaussien (le cas le plus « réaliste »
  pour un capteur), elle est en milieu de classement (SAM 0,82–3,59° contre 0,73–2,78° pour
  SFIM). La cause est connue et mesurée : elle calcule le passe-bas 60 m de Sentinel-2 par une
  **moyenne de blocs**, qui ne correspond pas à la réponse spatiale (PSF) d'EMIT. Une variante
  de labo avec passe-bas gaussien (« Hybride-gauss ») remonte à la **2ᵉ place du rang moyen**.
  **Piste d'amélioration** : estimer la PSF réelle d'EMIT puis choisir le passe-bas en conséquence
  (voir §8).
- **À ne pas retenir** pour l'application : HySure (323 s sur Salinas, > 10 min sur Pavia), FUSE,
  CNMF et MAP-SMM (lents et/ou destructeurs des profondeurs de bande SWIR sur données réelles),
  GLP générique (dernier des méthodes non triviales).

## 2. Protocole de Wald (comment on note une fusion quand on a la vérité)

On part d'un cube hyperspectral **de référence** (la « vérité » à 10 m), on **fabrique** à partir
de lui les deux images que l'on aurait en vrai, on les fusionne, puis on compare le résultat à la
référence. Implémenté dans [`protocol.py`](protocol.py).

1. **Recadrage** à un multiple de R = 6 (60 m / 10 m).
2. **Image « EMIT » basse résolution** : flou gaussien puis décimation par 6. Le flou imite la
   fonction de transfert (MTF) du capteur : σ = R·√(−2 ln 0,25)/π = **3,18 pixels de 10 m**, soit un
   gain de MTF de 0,25 à la fréquence de Nyquist de l'image 60 m (choix standard en pansharpening,
   Vivone et al. 2015). Le pixel 60 m n° q est centré sur ses 6 × 6 pixels 10 m (même convention
   que l'application). Variante « box » : simple moyenne des 6 × 6 pixels (test de sensibilité).
3. **Image « Sentinel-2 » haute résolution** : chaque spectre de référence est intégré avec une
   réponse spectrale gaussienne (centre et largeur à mi-hauteur de `S2_BANDS`). On ne simule une
   bande que si toute sa largeur est couverte par le capteur :
   - AVIRIS (Indian Pines, Salinas, Cuprite, 400–2500 nm) : **les 10 bandes** B02, B03, B04, B05,
     B06, B07, B08, B8A, **B11, B12** ;
   - ROSIS (Pavia, 430–860 nm) : **6 bandes seulement**, B02, B03, B04, B05, B06, B07 (B08 et B8A
     dépassent 860 nm ; B11/B12 sont dans le SWIR).
4. **Bruit optionnel** (`--snr`) : bruit blanc gaussien, écart-type = moyenne de la bande / 10^(SNR/20),
   ajouté aux deux images simulées. Testé à 30 dB.

## 3. Jeux de données

| Jeu | Capteur | Taille utilisée (10 m) | Bandes | SWIR ? | Bandes S2 simulées | Intérêt |
|---|---|---|---|---|---|---|
| Indian Pines | AVIRIS | 144 × 144 | 200 | oui | 10 | agricole, petite image |
| Salinas | AVIRIS | 510 × 216 | 204 | oui | 10 | agricole, grande image |
| Pavia University | ROSIS | 606 × 336 | 103 (430–860 nm) | **non** | 6 | urbain, détails fins |
| Cuprite | AVIRIS | 246 × 186 | 188 | oui | 10 | **district minier (argiles, alunite, kaolinite…)**, le plus proche de notre géologie |
| Khouribga (réel) | EMIT + S2 | 240 × 240 (à 60 m) | 248 | oui | 10 (vraies) | **notre zone, vrais capteurs** |

**Pavia n'a pas de SWIR** : il ne teste que la partie VNIR (< 1300 nm) de la méthode hybride, pas
sa partie SWIR (facteur B11/B12) ni les profondeurs de bande minérales.

**Khouribga** (données réelles, optionnel, [`real_emit.py`](real_emit.py)) : la tuile EMIT
recalée sur la grille Sentinel-2 sert de référence à 60 m ; on la dégrade à 360 m et on dégrade la
vraie image Sentinel-2 de 10 à 60 m (moyenne, comme l'application). Mêmes capteurs, même date
(≈ 3 h d'écart), vraies réponses spectrales — mais à une échelle 6 fois plus grossière que dans
l'application. La tuile reconstruite est identique bit à bit à celle de notre premier benchmark.
On teste aussi la fusion à pleine résolution (10 m, sans référence) avec le QNR.

## 4. Méthodes comparées ([`methods.py`](methods.py))

| Méthode | Principe en une ligne | Source |
|---|---|---|
| Bilinéaire | interpolation de l'image 60 m, aucun détail S2 (référence basse) | application |
| **Hybride (app)** | VNIR : rapport « pan » NNLS 10 m / 60 m ; SWIR : un seul facteur B11 (1300–1900 nm) ou B12 (> 1900 nm) pour toutes les bandes de la région, borné à [0,25 ; 4] | `geocore/.../sharpen.py`, appelé comme `fuse_to_cog` |
| Hybride-gauss (labo) | idem, mais passe-bas 60 m de S2 gaussien (FWHM = 6 pixels) au lieu de la moyenne de blocs — **pas dans l'application** | ce dossier |
| SFIM | modulation par rapport d'un pan NNLS, **bande par bande y compris SWIR** | bibliothèque HIF (MIT) |
| GSA | substitution de composante Gram-Schmidt adaptative | HIF |
| GLP | pyramide laplacienne, passe-bas générique (moyenne 6 × 6) | ce dossier (code HIF, filtre changé) |
| MTF-GLP | pyramide laplacienne, passe-bas gaussien adapté à la MTF | HIF (`glp`) |
| CNMF | factorisation non négative couplée (démélange) | HIF |
| HySure | optimisation convexe dans un sous-espace, 200 itérations | HIF |
| MAP-SMM | estimation bayésienne, modèle de mélange stochastique | HIF |
| FUSE | fusion rapide par équation de Sylvester | HIF |

Note technique : la VCA de la bibliothèque HIF (utilisée par CNMF, HySure, MAP-SMM) plante avec
NumPy 2.5 (`float()` sur un tableau 1 × 1). Le fichier vendored n'est pas modifié : l'expression est
corrigée en mémoire au chargement (`float(x)` → `float(x.item())`, même valeur), voir `methods.py`.

## 5. Métriques ([`metrics.py`](metrics.py), testées par [`test_metrics.py`](test_metrics.py))

| Métrique | Ce qu'elle mesure | Idéal |
|---|---|---|
| **SAM** (°) | angle moyen entre spectres fusionné et vrai : fidélité de la **forme** spectrale | 0 |
| **ERGAS** | erreur relative globale, normalisée par bande et par le rapport de résolution | 0 |
| RMSE | erreur quadratique moyenne en réflectance | 0 |
| **PSNR** (dB) | rapport signal/erreur, moyenné sur les bandes | grand |
| SSIM | similarité de structure locale (fenêtre 7 × 7), moyennée sur les bandes | 1 |
| Q (UIQI) | indice de Wang-Bovik (corrélation, biais, contraste) sur fenêtres 32 × 32, moyenné sur les bandes | 1 |
| CC | corrélation de Pearson bande par bande, moyennée | 1 |
| **sCC** | corrélation des images filtrées passe-haut (laplacien) : **le détail spatial ajouté est-il le bon ?** | 1 |
| **r profondeur de bande** | corrélation entre la carte de profondeur de bande (continuum retiré, `band_depth` de M4) vraie et fusionnée, pour Fe³⁺ 900 nm et la moyenne des 4 bandes SWIR (2150, 2205, 2250, 2330 nm) : **le géologue verra-t-il les bons minéraux ?** | 1 |
| QNR (Dλ, Ds) | qualité **sans référence** (Alparone 2008) : conservation des relations entre bandes (Dλ) et avec S2 (Ds) | 1 |
| Temps, mémoire | durée du seul appel de fusion ; pic de mémoire au-dessus du niveau de départ | petit |

**Q2n** (version hypercomplexe de Q4) **n'est pas implémenté** : avec ~200 bandes il faut une algèbre
de Cayley-Dickson à 256 dimensions et nous n'avions pas d'implémentation de référence pour le
valider. Le Q moyen par bande est donné à la place ; il ignore la distorsion spectrale, que le SAM
couvre.

**Le QNR n'est pas fiable pour classer les méthodes** : sur les jeux simulés, la vérité terrain
elle-même obtient un QNR (0,909 sur Indian Pines, 0,885 sur Pavia) *inférieur* à celui de
plusieurs fusions. Il est donné à titre indicatif seulement.

## 6. Résultats — protocole principal (flou gaussien, sans bruit)

Commande : `.venv/Scripts/python.exe fusion/run_benchmark.py` (tous les chiffres viennent de
[`results/fusion_results.csv`](results/fusion_results.csv) ; tableaux complets, avec RMSE, CC,
QNR et mémoire, dans [`results/tables.md`](results/tables.md)).

### 6.1 Rang moyen sur les 4 jeux publics (1 = meilleur)

Rang calculé dans chaque jeu sur SAM, ERGAS, PSNR, SSIM, Q et sCC, puis moyenné.

| Méthode | SAM | ERGAS | PSNR | SSIM | Q | sCC | **Rang moyen** | Jeux terminés |
|---|---|---|---|---|---|---|---|---|
| SFIM | 1.8 | 2.0 | 3.2 | 2.2 | 2.2 | 5.2 | **2.79** | 4/4 |
| Hybride-gauss (labo) | 3.2 | 3.0 | 2.8 | 3.2 | 3.8 | 1.5 | **2.92** | 4/4 |
| GSA | 4.8 | 1.8 | 1.0 | 3.5 | 3.2 | 4.5 | **3.12** | 4/4 |
| FUSE | 4.8 | 6.5 | 5.2 | 5.5 | 5.0 | 4.8 | **5.29** | 4/4 |
| HySure | 4.7 | 6.3 | 5.0 | 4.3 | 5.3 | 6.3 | **5.33** | 3/4 |
| MTF-GLP | 6.0 | 4.5 | 5.5 | 6.0 | 5.5 | 5.5 | **5.50** | 4/4 |
| CNMF | 5.5 | 6.2 | 5.8 | 5.0 | 5.2 | 7.5 | **5.88** | 4/4 |
| Hybride (app) | 8.0 | 7.8 | 7.8 | 7.8 | 8.0 | 2.5 | **6.96** | 4/4 |
| MAP-SMM | 5.5 | 7.5 | 8.2 | 7.8 | 6.5 | 9.5 | **7.50** | 4/4 |
| GLP | 9.5 | 8.8 | 9.2 | 8.2 | 9.0 | 6.8 | **8.58** | 4/4 |
| Bilinéaire | 10.8 | 10.5 | 10.8 | 10.8 | 10.8 | 10.8 | **10.71** | 4/4 |

HySure n'est classé que sur les 3 jeux où il a terminé (pas Pavia, > 10 min) : son rang est donc
un peu flatteur.

![Métriques par jeu](results/fig_metrics_by_dataset.png)

### 6.2 Tableaux par jeu (« r SWIR » = moyenne des r de profondeur de bande 2150/2205/2250/2330 nm)

#### Indian Pines

| Méthode | SAM (°) ↓ | ERGAS ↓ | PSNR (dB) ↑ | SSIM ↑ | Q ↑ | sCC ↑ | r Fe³⁺ 900 ↑ | r SWIR ↑ | Temps (s) | Mém. (Mio) |
|---|---|---|---|---|---|---|---|---|---|---|
| Bilinéaire | 3.271 | 1.140 | 29.11 | 0.442 | 0.638 | 0.051 | 0.624 | 0.451 | 0.1 | 32 |
| Hybride (app) | 2.012 | 0.616 | 35.01 | 0.827 | 0.864 | 0.817 | 0.698 | 0.451 | 0.1 | 34 |
| Hybride-gauss (labo) | 1.866 | 0.573 | 37.11 | 0.840 | 0.874 | 0.817 | 0.697 | 0.451 | 0.1 | 40 |
| SFIM | 1.808 | 0.501 | 39.05 | 0.881 | 0.917 | 0.816 | 0.698 | 0.474 | 0.2 | 41 |
| GSA | 1.843 | 0.508 | 40.29 | 0.873 | 0.909 | 0.813 | 0.703 | 0.471 | 0.5 | 91 |
| GLP | 2.049 | 0.602 | 35.64 | 0.841 | 0.884 | 0.810 | 0.710 | 0.478 | 0.9 | 40 |
| MTF-GLP | 1.896 | 0.536 | 37.83 | 0.863 | 0.904 | 0.811 | 0.712 | 0.479 | 2.1 | 43 |
| CNMF | 2.029 | 0.599 | 34.87 | 0.824 | 0.874 | 0.751 | 0.680 | 0.408 | 5.9 | 62 |
| HySure | 1.944 | 0.566 | 36.27 | 0.839 | 0.885 | 0.751 | 0.649 | 0.389 | 47.9 | 273 |
| MAP-SMM | 2.002 | 0.584 | 35.77 | 0.830 | 0.891 | 0.728 | 0.700 | 0.463 | 16.6 | 129 |
| FUSE | 1.803 | 0.523 | 37.67 | 0.863 | 0.904 | 0.802 | 0.693 | 0.438 | 3.2 | 235 |

#### Salinas

| Méthode | SAM (°) ↓ | ERGAS ↓ | PSNR (dB) ↑ | SSIM ↑ | Q ↑ | sCC ↑ | r Fe³⁺ 900 ↑ | r SWIR ↑ | Temps (s) | Mém. (Mio) |
|---|---|---|---|---|---|---|---|---|---|---|
| Bilinéaire | 2.128 | 2.142 | 30.30 | 0.794 | 0.640 | 0.059 | 0.957 | 0.736 | 0.7 | 233 |
| Hybride (app) | 1.000 | 1.029 | 40.32 | 0.967 | 0.934 | 0.903 | 0.989 | 0.736 | 0.8 | 242 |
| Hybride-gauss (labo) | 0.874 | 0.965 | 43.56 | 0.971 | 0.942 | 0.904 | 0.991 | 0.736 | 0.8 | 223 |
| SFIM | 0.737 | 0.929 | 42.77 | 0.977 | 0.951 | 0.903 | 0.990 | 0.754 | 0.9 | 192 |
| GSA | 0.919 | 0.949 | 44.64 | 0.970 | 0.938 | 0.892 | 0.967 | 0.750 | 1.9 | 456 |
| GLP | 1.168 | 1.086 | 38.50 | 0.957 | 0.921 | 0.891 | 0.968 | 0.753 | 4.1 | 186 |
| MTF-GLP | 0.989 | 0.987 | 41.26 | 0.966 | 0.936 | 0.892 | 0.969 | 0.758 | 9.8 | 198 |
| CNMF | 0.712 | 1.031 | 42.21 | 0.974 | 0.939 | 0.887 | 0.991 | 0.759 | 29.7 | 271 |
| HySure | 0.863 | 1.104 | 41.45 | 0.970 | 0.930 | 0.890 | 0.989 | 0.194 | 323.1 | 1428 |
| MAP-SMM | 0.866 | 1.017 | 39.82 | 0.968 | 0.939 | 0.882 | 0.988 | 0.626 | 87.1 | 806 |
| FUSE | 0.828 | 2.301 | 42.47 | 0.974 | 0.945 | 0.904 | 0.989 | 0.598 | 13.4 | 1288 |

#### Pavia University

| Méthode | SAM (°) ↓ | ERGAS ↓ | PSNR (dB) ↑ | SSIM ↑ | Q ↑ | sCC ↑ | r Fe³⁺ 900 ↑ | r SWIR ↑ | Temps (s) | Mém. (Mio) |
|---|---|---|---|---|---|---|---|---|---|---|
| Bilinéaire | 7.653 | 6.037 | 25.03 | 0.567 | 0.556 | 0.066 | — | — | 0.7 | 190 |
| Hybride (app) | 3.588 | 1.963 | 35.02 | 0.958 | 0.956 | 0.951 | — | — | 0.9 | 250 |
| Hybride-gauss (labo) | 2.714 | 1.268 | 39.99 | 0.978 | 0.978 | 0.953 | — | — | 0.8 | 207 |
| SFIM | 2.778 | 1.360 | 39.05 | 0.975 | 0.976 | 0.948 | — | — | 1.0 | 187 |
| GSA | 3.012 | 1.237 | 40.69 | 0.977 | 0.978 | 0.949 | — | — | 1.9 | 426 |
| GLP | 4.023 | 2.254 | 33.78 | 0.947 | 0.947 | 0.948 | — | — | 3.8 | 177 |
| MTF-GLP | 3.277 | 1.540 | 37.65 | 0.970 | 0.972 | 0.949 | — | — | 9.5 | 192 |
| CNMF | 3.015 | 1.391 | 39.40 | 0.975 | 0.976 | 0.945 | — | — | 39.8 | 306 |
| HySure | *timeout (> 600 s)* | | | | | | | | | |
| MAP-SMM | 3.520 | 2.146 | 34.44 | 0.951 | 0.954 | 0.922 | — | — | 71.8 | 816 |
| FUSE | 3.199 | 1.502 | 37.92 | 0.972 | 0.972 | 0.958 | — | — | 10.2 | 1302 |

#### Cuprite

| Méthode | SAM (°) ↓ | ERGAS ↓ | PSNR (dB) ↑ | SSIM ↑ | Q ↑ | sCC ↑ | r Fe³⁺ 900 ↑ | r SWIR ↑ | Temps (s) | Mém. (Mio) |
|---|---|---|---|---|---|---|---|---|---|---|
| Bilinéaire | 1.446 | 1.409 | 29.73 | 0.604 | 0.619 | 0.063 | 0.886 | 0.750 | 0.3 | 66 |
| Hybride (app) | 0.823 | 0.555 | 40.26 | 0.968 | 0.968 | 0.948 | 0.951 | 0.750 | 0.3 | 82 |
| Hybride-gauss (labo) | 0.758 | 0.465 | 44.53 | 0.976 | 0.978 | 0.949 | 0.971 | 0.750 | 0.4 | 88 |
| SFIM | 0.728 | 0.479 | 43.20 | 0.974 | 0.977 | 0.941 | 0.970 | 0.783 | 1.1 | 79 |
| GSA | 0.820 | 0.476 | 45.32 | 0.974 | 0.978 | 0.946 | 0.961 | 0.761 | 1.0 | 166 |
| GLP | 0.882 | 0.614 | 38.52 | 0.957 | 0.955 | 0.945 | 0.960 | 0.773 | 1.7 | 75 |
| MTF-GLP | 0.817 | 0.507 | 41.91 | 0.970 | 0.974 | 0.945 | 0.966 | 0.774 | 4.3 | 82 |
| CNMF | 0.860 | 0.553 | 42.49 | 0.973 | 0.977 | 0.946 | 0.929 | 0.765 | 13.7 | 113 |
| HySure | 0.814 | 0.551 | 43.97 | 0.978 | 0.980 | 0.947 | 0.936 | 0.761 | 185.8 | 618 |
| MAP-SMM | 0.781 | 0.616 | 38.83 | 0.957 | 0.962 | 0.895 | 0.941 | 0.786 | 36.2 | 287 |
| FUSE | 0.963 | 0.553 | 39.74 | 0.946 | 0.959 | 0.830 | 0.873 | 0.661 | 5.6 | 490 |

### 6.3 Qualité vs temps

![SAM vs temps](results/fig_sam_vs_time.png)

Temps mesurés sur un portable Windows (16 cœurs logiques) partagé avec d'autres processus : ils
sont **indicatifs**. Une première passe, faite pendant que la machine était chargée, donnait des
temps 2 à 5 fois plus longs ; les jeux Indian Pines, Salinas et Pavia ont donc été relancés à vide
(mêmes résultats de qualité, au chiffre près : tout est déterministe). HySure a dépassé la limite
de 10 min sur Pavia (2 essais, dont un à vide) ; sur Salinas, il l'avait dépassée au premier essai
(machine chargée) mais termine en 323 s à vide.

### 6.4 Profondeurs de bande SWIR sur Cuprite (le jeu minéralogique)

![Cuprite — cartes de profondeur de bande](results/fig_cuprite_band_depth.png)

Par construction, l'hybride donne dans le SWIR **exactement les mêmes profondeurs de bande que
la bilinéaire** (un seul facteur par région spectrale ⇒ les rapports entre bandes, donc les
profondeurs de bande, sont ceux de l'image 60 m). Sur les jeux **simulés**, les méthodes qui
injectent du détail bande par bande dans le SWIR (SFIM, CNMF, HySure, MAP-SMM) **améliorent**
ces cartes (Al-OH 2205 nm sur Cuprite : r = 0,93–0,96 contre 0,89). Les cartes montrent aussi que
SFIM produit des **artefacts en blocs 6 × 6** (interpolation au plus proche voisin dans la
bibliothèque). HySure sur Salinas donne une carte de profondeur de bande SWIR très dégradée
(r SWIR 0,19 ; erreur sur CO₃ 2330 nm 0,37 contre ≈ 0,03 pour les autres) alors que son SAM est
bon : cas observé, non analysé plus loin. Mais voir §7 : sur données réelles, la conclusion
s'inverse.

## 7. Données réelles : Khouribga (EMIT + Sentinel-2, 19 août 2022)

### 7.1 Wald à 360 m → 60 m, dégradation « box » (comme notre premier benchmark)

| Méthode | SAM (°) ↓ | ERGAS ↓ | PSNR (dB) ↑ | SSIM ↑ | Q ↑ | sCC ↑ | r Fe³⁺ 900 ↑ | r SWIR ↑ | Temps (s) | Mém. (Mio) |
|---|---|---|---|---|---|---|---|---|---|---|
| Bilinéaire | 0.893 | 1.024 | 28.36 | 0.571 | 0.622 | 0.090 | 0.835 | 0.848 | 0.4 | 155 |
| Hybride (app) | 0.600 | 0.756 | 31.10 | 0.828 | 0.873 | 0.508 | 0.909 | 0.848 | 0.5 | 117 |
| Hybride-gauss (labo) | 0.629 | 0.793 | 30.74 | 0.824 | 0.871 | 0.508 | 0.907 | 0.848 | 0.5 | 138 |
| SFIM | 0.629 | 0.809 | 30.56 | 0.821 | 0.869 | 0.507 | 0.907 | 0.836 | 0.6 | 123 |
| GSA | 0.773 | 0.846 | 30.23 | 0.815 | 0.858 | 0.506 | 0.757 | 0.679 | 1.2 | 280 |
| GLP | 0.667 | 0.750 | 31.21 | 0.829 | 0.875 | 0.506 | 0.790 | 0.799 | 2.5 | 121 |
| MTF-GLP | 0.704 | 0.789 | 30.80 | 0.825 | 0.872 | 0.506 | 0.786 | 0.767 | 6.2 | 128 |
| CNMF | 0.676 | 0.852 | 30.09 | 0.811 | 0.850 | 0.502 | 0.784 | 0.556 | 18.0 | 169 |
| FUSE | 0.751 | 0.871 | 30.57 | 0.817 | 0.865 | 0.498 | 0.856 | 0.321 | 10.1 | 792 |

Ces chiffres **reproduisent exactement** notre premier benchmark sur la même tuile (hybride
31,1 dB / 0,60°, bilinéaire 28,4 / 0,89°, SFIM 30,6 / 0,63°, GSA 30,2 / 0,77°, CNMF 30,1 / 0,68°,
FUSE 30,6 / 0,75°), ce qui valide le nouveau code.

### 7.2 Même chose, dégradation gaussienne

| Méthode | SAM (°) ↓ | ERGAS ↓ | PSNR (dB) ↑ | SSIM ↑ | Q ↑ | sCC ↑ | r Fe³⁺ 900 ↑ | r SWIR ↑ | Temps (s) | Mém. (Mio) |
|---|---|---|---|---|---|---|---|---|---|---|
| Bilinéaire | 0.982 | 1.112 | 27.65 | 0.521 | 0.535 | 0.070 | 0.811 | 0.826 | 0.4 | 134 |
| Hybride (app) | 0.647 | 0.761 | 30.99 | 0.821 | 0.858 | 0.507 | 0.896 | 0.826 | 0.5 | 155 |
| Hybride-gauss (labo) | 0.623 | 0.760 | 31.04 | 0.824 | 0.866 | 0.507 | 0.904 | 0.826 | 0.5 | 137 |
| SFIM | 0.608 | 0.755 | 31.12 | 0.823 | 0.865 | 0.504 | 0.903 | 0.704 | 0.6 | 124 |
| GSA | 0.732 | 0.795 | 30.73 | 0.821 | 0.858 | 0.505 | 0.840 | 0.720 | 1.2 | 291 |
| GLP | 0.701 | 0.769 | 30.93 | 0.815 | 0.849 | 0.503 | 0.888 | 0.790 | 2.5 | 120 |
| MTF-GLP | 0.684 | 0.753 | 31.15 | 0.824 | 0.864 | 0.504 | 0.891 | 0.777 | 6.6 | 128 |
| CNMF | 0.668 | 0.787 | 30.73 | 0.824 | 0.857 | 0.501 | 0.791 | 0.622 | 18.3 | 169 |
| FUSE | 0.702 | 0.748 | 31.37 | 0.826 | 0.866 | 0.496 | 0.469 | 0.443 | 9.3 | 794 |

### 7.3 Pleine résolution (10 m), sans référence : QNR

| Méthode | Dλ ↓ | Ds ↓ | QNR ↑ | Temps (s) |
|---|---|---|---|---|
| Bilinéaire | 0.001 | 0.109 | 0.890 | 0.6 |
| Hybride (app) | 0.010 | 0.044 | 0.946 | 0.7 |
| Hybride-gauss (labo) | 0.012 | 0.060 | 0.930 | 0.7 |
| SFIM | 0.010 | 0.044 | 0.946 | 0.8 |
| GSA | 0.023 | 0.083 | 0.896 | 1.9 |
| GLP | 0.014 | 0.029 | 0.957 | 3.9 |
| MTF-GLP | 0.016 | 0.043 | 0.942 | 9.2 |
| CNMF | 0.032 | 0.085 | 0.886 | 25.1 |
| FUSE | 0.048 | 0.143 | 0.815 | 13.7 |

**Lecture.** Sur données réelles :
- en SAM, l'hybride est 1ᵉʳ avec la dégradation « box » (2ᵉ en PSNR, à 0,1 dB de GLP) et 3ᵉ
  (à 0,04° de SFIM) avec la dégradation gaussienne ; les écarts entre les bonnes méthodes sont
  faibles (PSNR 30,1–31,4 dB) ;
- **aucune méthode ne fait mieux que l'hybride sur les profondeurs de bande SWIR** (r SWIR 0,848
  / 0,826) ; toutes celles qui injectent du détail bande par bande dans le SWIR les dégradent :
  SFIM 0,836 / 0,704, GLP 0,799 / 0,790, GSA 0,679 / 0,720, CNMF 0,556 / 0,622, FUSE 0,321 /
  0,443. C'est l'inverse des simulations : dans une simulation, la « Sentinel-2 » est calculée à
  partir de la vérité elle-même (même scène, même instant, réponse spectrale exacte, aucun défaut
  de recalage), si bien que le détail SWIR qu'elle apporte est parfaitement cohérent. En vrai,
  EMIT et Sentinel-2 diffèrent (heure, atmosphère, géométrie, résidu de recalage) et ce détail
  « invente » des variations minérales ;
- au QNR pleine résolution, hybride et SFIM sont à égalité (0,946), derrière GLP (0,957) ; FUSE
  est dernier (0,815). Rappel : le QNR classe mal (§5).

## 8. Sensibilité et recommandation raisonnée

### 8.1 Le classement dépend du flou supposé du capteur

SAM (°) selon le protocole (`gauss` = principal, `box` = moyenne 6 × 6, `snr30` = gauss + bruit 30 dB) :

| Méthode | Indian Pines (gauss / box / snr30) | Salinas (gauss / box / snr30) | Pavia University (gauss / box / snr30) | Cuprite (gauss / box / snr30) |
|---|---|---|---|---|
| Bilinéaire | 3.271 / 2.975 / 3.536 | 2.128 / 1.842 / 2.695 | 7.653 / 6.795 / 7.808 | 1.446 / 1.315 / 1.972 |
| Hybride (app) | 2.012 / 1.772 / 2.618 | 1.000 / 0.755 / 2.107 | 3.588 / 2.343 / 3.996 | 0.823 / 0.698 / 1.958 |
| Hybride-gauss (labo) | 1.866 / 1.860 / 2.548 | 0.874 / 0.837 / 2.056 | 2.714 / 2.601 / 3.289 | 0.758 / 0.737 / 1.951 |
| SFIM | 1.808 / 1.839 / 2.805 | 0.737 / 0.753 / 2.380 | 2.778 / 2.856 / 3.652 | 0.728 / 0.714 / 2.289 |
| GSA | 1.843 / 1.835 / 2.639 | 0.919 / 0.913 / 2.216 | 3.012 / 3.633 / 3.635 | 0.820 / 0.806 / 2.108 |
| GLP | 2.049 / 1.738 / 2.916 | 1.168 / 0.815 / 2.604 | 4.023 / 2.663 / 4.618 | 0.882 / 0.741 / 2.336 |
| MTF-GLP | 1.896 / 1.830 / 2.837 | 0.989 / 0.960 / 2.507 | 3.277 / 3.587 / 4.018 | 0.817 / 0.788 / 2.338 |
| CNMF | 2.029 / 1.883 / 2.163 | 0.712 / 0.624 / 1.250 | 3.015 / 2.674 / 3.265 | 0.860 / 0.754 / 1.261 |
| HySure | 1.944 / — / — | 0.863 / — / — | — / — / — | 0.814 / — / — |
| MAP-SMM | 2.002 / — / — | 0.866 / — / — | 3.520 / — / — | 0.781 / — / — |
| FUSE | 1.803 / 1.811 / 3.544 | 0.828 / 0.846 / 2.962 | 3.199 / 3.576 / 4.391 | 0.963 / 0.975 / 3.973 |

- Avec la dégradation « box » (celle qui correspond au passe-bas de l'hybride), **l'hybride est
  1ᵉʳ sur Pavia (2,34° contre 2,60° pour le suivant) et Cuprite (0,70°), 2ᵉ sur Indian Pines
  (derrière GLP) et 3ᵉ sur Salinas (derrière CNMF et SFIM, à 0,002° de SFIM)**.
- Avec la dégradation gaussienne, il recule (moyenne de blocs ≠ PSF gaussienne) ;
  **Hybride-gauss et SFIM sont les plus stables** d'un protocole à l'autre.
- Avec du bruit (30 dB), **CNMF** (qui débruite par sa factorisation de rang faible) passe en tête ;
  Hybride-gauss est 2ᵉ sur les 4 jeux, l'hybride 3ᵉ sur trois jeux (5ᵉ sur Pavia) ; SFIM et
  surtout FUSE se dégradent. Sur Cuprite bruité, tous les gains sont faibles (bilinéaire 1,97°,
  hybride 1,96°) sauf CNMF (1,26°).

### 8.2 Recommandation

| Critère | Hybride (app) | Hybride-gauss | SFIM | GSA | CNMF | HySure |
|---|---|---|---|---|---|---|
| Qualité, simulations (rang moyen) | moyen | **très bon** | **très bon** | très bon | moyen | moyen (3 jeux sur 4) |
| Qualité, données réelles Khouribga | **très bon** | très bon | très bon | moyen | moyen | non testé (trop lent) |
| Profondeurs de bande SWIR réelles | **conservées** | **conservées** | légèrement à nettement dégradées | dégradées | très dégradées | — |
| Temps (≈ 100 k pixels) | **< 1 s** | **< 1 s** | ~1 s | ~2 s | ~30 s | ~5 min (Salinas) |
| Déjà industrialisé (blocs, GPU, COG) | **oui** | presque (changer le passe-bas 60 m) | non | non | non | non |

**Garder l'hybride.** Pour un outil de cartographie lithologique, la propriété la plus importante
est de **ne pas fabriquer de faux minéraux** : la profondeur des bandes SWIR (argiles, carbonates,
silice) doit rester celle mesurée par EMIT. L'hybride le garantit par construction et c'est
confirmé sur données réelles, où toutes les méthodes « plus fines » dans le SWIR dégradent ces
profondeurs. Il est aussi parmi les plus rapides et déjà intégré (blocs, GPU). Les meilleurs scores de
SFIM/GSA/CNMF en simulation viennent en grande partie d'une Sentinel-2 simulée parfaitement
cohérente avec la vérité, ce qui n'existe pas en vrai.

**Amélioration conseillée (à valider avant de l'activer)** : remplacer la moyenne de blocs par un
passe-bas gaussien adapté à la PSF réelle d'EMIT. La variante Hybride-gauss (FWHM = 1 pixel 60 m)
passe du 8ᵉ au 2ᵉ rang moyen sur les simulations gaussiennes (Pavia : 3,59° → 2,71°) sans
rien perdre sur les profondeurs SWIR, mais elle est un peu moins bonne si la vraie PSF ressemble à une moyenne de blocs (Khouribga « box » : 0,629° contre 0,600°). Il faut
donc d'abord **estimer la PSF d'EMIT** (par exemple : chercher le σ qui rend Sentinel-2 flouté
puis moyenné à 60 m le plus corrélé à EMIT), puis choisir.

## 9. Limites honnêtes

- **Longueurs d'onde approchées** : les fichiers AVIRIS « corrected » ne contiennent pas les
  longueurs d'onde ; elles sont reconstruites sur une grille régulière 400–2500 nm (erreur < 10 nm,
  `common/datasets.py`). Les profondeurs de bande (fenêtre ± 20 nm) restent valables, mais les
  positions exactes de minimum sont approximatives.
- **Sentinel-2 simulée** : réponses spectrales gaussiennes (et non les vraies courbes ESA), aucune
  erreur de recalage, aucun écart temporel ni atmosphérique ⇒ les simulations **favorisent** les
  méthodes qui exploitent fortement S2 dans le SWIR (voir §7).
- **Échelle** : les jeux publics ont une résolution de 1,3 à 20 m ; on les traite « comme si »
  c'était 10 m. Le rapport R = 6 est respecté, pas la physique exacte d'EMIT.
- **Indian Pines** est petit (24 × 24 pixels à « 60 m ») : estimations plus bruitées.
- **Indian Pines et Salinas** sont des scènes agricoles : leurs profondeurs de bande SWIR
  « minérales » mesurent surtout de la végétation/des sols ; seul **Cuprite** est vraiment
  minéralogique.
- **Bug trouvé dans le chargeur partagé** `common/datasets.py::cuprite()` : il reconstruit l'image
  colonne par colonne alors que les pixels sont rangés ligne par ligne, ce qui mélange les colonnes
  (corrélation entre pixels voisins en colonne 0,10 au lieu de 0,96). Le chargeur partagé n'a pas
  été modifié ; le benchmark utilise un chargeur corrigé (`run_benchmark.cuprite_scene`, test
  `test_cuprite_cube_used_by_the_benchmark_is_spatially_coherent`). **À corriger dans
  `common/datasets.py`** (`dc1()` utilise la même convention ; image carrée 75 × 75, le test
d'autocorrélation ne permet pas de trancher : à vérifier contre ses abondances de référence).
- **Paramètres par défaut** des méthodes HIF (pas de réglage fin) ; HySure limité à 10 min.
- **Temps** mesurés sur une machine partagée (§6.3).
- **Données réelles** : une seule tuile, une seule date, à 6 fois l'échelle de l'application.

## 10. Reproduire

Depuis `lab/` (Windows, environnement `uv`) :

```bash
# tests des métriques et du protocole (13 tests)
.venv/Scripts/python.exe -m pytest fusion/test_metrics.py -q

# protocole principal : 4 jeux × 11 méthodes (+ vérité pour le QNR), ~35 min, dont ~5 min de HySure sur Salinas et 10 min de timeout sur Pavia
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe fusion/run_benchmark.py

# sensibilité (méthodes rapides)
FAST="bilinear hybrid hybrid_gauss sfim gsa glp mtf_glp cnmf fuse"
.venv/Scripts/python.exe fusion/run_benchmark.py --blur box --methods $FAST reference --timeout 300
.venv/Scripts/python.exe fusion/run_benchmark.py --snr 30   --methods $FAST reference --timeout 300

# données réelles Khouribga (construit puis met en cache la tuile dans fusion/.cache/)
.venv/Scripts/python.exe fusion/run_benchmark.py --datasets khouribga_wald --blur box --methods $FAST reference
.venv/Scripts/python.exe fusion/run_benchmark.py --datasets khouribga_wald            --methods $FAST reference
.venv/Scripts/python.exe fusion/run_benchmark.py --datasets khouribga_qnr  --blur box --methods $FAST

# régénérer figures et tableaux à partir du CSV
.venv/Scripts/python.exe fusion/run_benchmark.py --figures-only
```

Fichiers : `protocol.py` (protocole de Wald), `metrics.py` (métriques), `methods.py` (méthodes),
`run_benchmark.py` (exécution, CSV, figures), `real_emit.py` (tuile Khouribga), `test_metrics.py`,
`results/` (CSV, `tables.md`, figures, cartes Cuprite, journaux d'exécution).
