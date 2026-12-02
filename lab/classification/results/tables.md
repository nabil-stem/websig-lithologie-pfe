### Tableau 1 — CV aléatoire vs spatiale (≤ 1000 px/classe, spectre seul)

| Jeu | Classifieur | OA aléatoire | OA spatiale | OA spatiale + tampon | κ aléatoire | κ spatiale | F1-macro aléatoire | F1-macro spatiale | Écart OA (pts) |
|---|---|---|---|---|---|---|---|---|---|
| Indian Pines (AVIRIS) | Random Forest | 0.888 ± 0.010 | 0.782 ± 0.035 | 0.733 ± 0.048 | 0.869 | 0.745 | 0.898 | 0.785 | +10.6 |
| Indian Pines (AVIRIS) | SVM (RBF) | 0.922 ± 0.007 | 0.843 ± 0.024 | 0.801 ± 0.044 | 0.908 | 0.816 | 0.935 | 0.862 | +7.9 |
| Indian Pines (AVIRIS) | XGBoost | 0.917 ± 0.014 | 0.820 ± 0.029 | 0.762 ± 0.049 | 0.903 | 0.789 | 0.923 | 0.827 | +9.6 |
| Salinas (AVIRIS) | Random Forest | 0.917 ± 0.002 | 0.893 ± 0.013 | 0.877 ± 0.016 | 0.908 | 0.882 | 0.959 | 0.939 | +2.4 |
| Salinas (AVIRIS) | SVM (RBF) | 0.934 ± 0.004 | 0.917 ± 0.005 | 0.907 ± 0.011 | 0.926 | 0.907 | 0.971 | 0.960 | +1.7 |
| Salinas (AVIRIS) | XGBoost | 0.930 ± 0.003 | 0.907 ± 0.005 | 0.891 ± 0.007 | 0.922 | 0.897 | 0.965 | 0.949 | +2.2 |
| Pavia Univ. (ROSIS) | Random Forest | 0.876 ± 0.005 | 0.833 ± 0.030 | 0.800 ± 0.041 | 0.840 | 0.787 | 0.876 | 0.842 | +4.4 |
| Pavia Univ. (ROSIS) | SVM (RBF) | 0.932 ± 0.005 | 0.902 ± 0.023 | 0.887 ± 0.020 | 0.910 | 0.873 | 0.920 | 0.895 | +3.0 |
| Pavia Univ. (ROSIS) | XGBoost | 0.910 ± 0.004 | 0.871 ± 0.032 | 0.847 ± 0.045 | 0.883 | 0.835 | 0.903 | 0.870 | +3.9 |

### Tableau 2 — Peu d'échantillons : kappa moyen (CV aléatoire → CV spatiale)

| Jeu | Classifieur | 10 px/cl. | 30 px/cl. | 100 px/cl. | 1000 px/cl. | tous les px |
|---|---|---|---|---|---|---|
| Indian Pines (AVIRIS) | Random Forest | 0.51 → **0.41** | 0.63 → **0.56** | 0.72 → **0.65** | 0.87 → **0.74** | 0.87 → **0.74** |
| Indian Pines (AVIRIS) | SVM (RBF) | 0.53 → **0.43** | 0.65 → **0.59** | 0.77 → **0.70** | 0.91 → **0.82** | — |
| Indian Pines (AVIRIS) | XGBoost | 0.48 → **0.38** | 0.61 → **0.54** | 0.73 → **0.65** | 0.90 → **0.79** | — |
| Salinas (AVIRIS) | Random Forest | 0.77 → **0.79** | 0.84 → **0.82** | 0.86 → **0.85** | 0.91 → **0.88** | 0.95 → **0.91** |
| Salinas (AVIRIS) | SVM (RBF) | 0.79 → **0.80** | 0.84 → **0.82** | 0.89 → **0.88** | 0.93 → **0.91** | — |
| Salinas (AVIRIS) | XGBoost | 0.74 → **0.76** | 0.83 → **0.81** | 0.87 → **0.85** | 0.92 → **0.90** | — |
| Pavia Univ. (ROSIS) | Random Forest | 0.55 → **0.48** | 0.60 → **0.58** | 0.71 → **0.65** | 0.84 → **0.79** | 0.91 → **0.86** |
| Pavia Univ. (ROSIS) | SVM (RBF) | 0.65 → **0.57** | 0.74 → **0.72** | 0.85 → **0.80** | 0.91 → **0.87** | — |
| Pavia Univ. (ROSIS) | XGBoost | 0.52 → **0.44** | 0.60 → **0.59** | 0.74 → **0.67** | 0.88 → **0.83** | — |

### Tableau 3 — Ajout des 5 profondeurs de bande (CV spatiale) : Δκ = κ(spectre + BD) − κ(spectre)

| Jeu | Classifieur | 10 px/cl. | 30 px/cl. | 100 px/cl. | 1000 px/cl. |
|---|---|---|---|---|---|
| Indian Pines (AVIRIS) | Random Forest | +0.013 | +0.005 | +0.002 | +0.004 |
| Indian Pines (AVIRIS) | SVM (RBF) | -0.014 | -0.005 | -0.005 | -0.002 |
| Indian Pines (AVIRIS) | XGBoost | +0.020 | +0.003 | +0.009 | +0.002 |
| Salinas (AVIRIS) | Random Forest | +0.001 | +0.002 | +0.002 | +0.001 |
| Salinas (AVIRIS) | SVM (RBF) | +0.000 | +0.009 | -0.015 | -0.003 |
| Salinas (AVIRIS) | XGBoost | +0.004 | +0.003 | +0.002 | +0.001 |

### Tableau 4 — Modèles profonds vs classiques (spectre seul, kappa moyen ± écart-type)

| Jeu | Modèle | spatiale 100 px/cl. | spatiale 1000 px/cl. | aléatoire 1000 px/cl. |
|---|---|---|---|---|
| Indian Pines (AVIRIS) | Random Forest | 0.647 ± 0.040 | 0.745 ± 0.043 | 0.869 ± 0.012 |
| Indian Pines (AVIRIS) | SVM (RBF) | 0.700 ± 0.036 | 0.816 ± 0.029 | 0.908 ± 0.009 |
| Indian Pines (AVIRIS) | XGBoost | 0.649 ± 0.048 | 0.789 ± 0.035 | 0.903 ± 0.016 |
| Indian Pines (AVIRIS) | CNN 1-D | 0.684 ± 0.051 | 0.749 ± 0.053 | 0.840 ± 0.021 |
| Indian Pines (AVIRIS) | Transformer spectral | 0.598 ± 0.038 | 0.722 ± 0.033 | 0.820 ± 0.022 |
| Salinas (AVIRIS) | Random Forest | 0.850 ± 0.003 | 0.882 ± 0.014 | 0.908 ± 0.002 |
| Salinas (AVIRIS) | SVM (RBF) | 0.883 ± 0.004 | 0.907 ± 0.006 | 0.926 ± 0.004 |
| Salinas (AVIRIS) | XGBoost | 0.850 ± 0.005 | 0.897 ± 0.006 | 0.922 ± 0.003 |
| Salinas (AVIRIS) | CNN 1-D | 0.842 ± 0.015 | 0.850 ± 0.011 | 0.866 ± 0.006 |
| Salinas (AVIRIS) | Transformer spectral | 0.814 ± 0.010 | 0.826 ± 0.011 | 0.844 ± 0.011 |
| Pavia Univ. (ROSIS) | Random Forest | 0.647 ± 0.059 | 0.787 ± 0.035 | 0.840 ± 0.007 |
| Pavia Univ. (ROSIS) | SVM (RBF) | 0.805 ± 0.055 | 0.873 ± 0.029 | 0.910 ± 0.007 |
| Pavia Univ. (ROSIS) | XGBoost | 0.670 ± 0.057 | 0.835 ± 0.038 | 0.883 ± 0.005 |
| Pavia Univ. (ROSIS) | CNN 1-D | 0.757 ± 0.064 | 0.830 ± 0.052 | 0.876 ± 0.010 |
| Pavia Univ. (ROSIS) | Transformer spectral | 0.741 ± 0.077 | 0.807 ± 0.057 | 0.844 ± 0.010 |
