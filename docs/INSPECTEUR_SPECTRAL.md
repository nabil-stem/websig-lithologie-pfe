# Lire l'inspecteur spectral

> Référence scientifique de l'onglet **Annotation → Inspecter**. Retour au [README](../README.md).

Dans l'onglet **Annotation**, mode **« Inspecter »**, un clic sur la carte lit le pixel dans le cube
fusionné et trace son spectre de réflectance : **EMIT en courbe** (bandes valides entre 381 et 2 493 nm,
pas d'environ 15 nm par défaut, 7,5 nm avec l'option « Bandes natives » du recalage) et **Sentinel-2 en points** (10 bandes larges). Les trois derniers pixels cliqués
sont superposés pour comparaison.

![Inspecteur spectral : spectres EMIT et Sentinel-2, repères d'absorption et bandes atmosphériques](figures/e2e/inspecteur-spectral.png)

## D'où viennent les creux

Un minéral absorbe la lumière à des longueurs d'onde fixées par sa chimie. Dans le visible et le proche
infrarouge (VNIR), ce sont surtout des **transitions électroniques du fer** ; dans l'infrarouge à ondes
courtes (SWIR, 2 000–2 500 nm), des **harmoniques et combinaisons de vibrations** des liaisons OH, Al-OH,
Si-OH et CO₃ (Hunt, 1977 ; Clark et al., 1990). La **position** d'un creux indique le minéral ; sa
**profondeur** dépend de son abondance, mais aussi de la taille des grains et du mélange avec d'autres
minéraux (Zaini et al., 2012).

Pour comparer des creux entre pixels, l'outil retire le **continuum** (Clark et Roush, 1984) : une droite
relie les deux épaulements du creux, et la **profondeur de bande** vaut
`BD = 1 − R_min / R_continuum`, où `R_min` est le minimum cherché à ± 20 nm du centre.
Une valeur positive signale une absorption.

## Repères affichés sur le graphique

| Repère | Centre (épaulements) | Minéraux | Confiance | Ce qu'il indique |
|---|---|---|---|---|
| Fe³⁺ ~900 | 900 nm (760–1 270) | hématite, goethite | haute | Croûtes et sols ferrugineux (Hunt et Ashley, 1979 ; El Mansour et al., 2026a) |
| CFA ~2150 *(pointillés)* | 2 150 nm (2 110–2 180) | carbonate-fluorapatite (francolite) | **faible** | Inflexion ténue signalée sur les stériles de Benguerir (El Mansour et al., 2026a, 2026b) ; recouvre le doublet de la kaolinite à 2 165 nm |
| Al-OH ~2205 | 2 205 nm (2 120–2 250) | kaolinite, illite, smectite | haute | Argiles et marnes : doublet 2 165 / 2 200 nm pour la kaolinite, 2 200–2 208 nm pour l'illite (El Mansour et al., 2026a) |
| Si-OH ~2250 | 2 250 nm (2 180–2 290) | opale, calcédoine (silex) | moyenne | Silice hydratée, absorptions Si-OH entre 2 210 et 2 260 nm (Rice et al., 2013) |
| CO₃ ~2330 | 2 330 nm (2 250–2 400) | dolomite, calcite | haute | Carbonates : minimum vers 2 312–2 326 nm pour la dolomite et 2 333–2 340 nm pour la calcite (Gaffey, 1986 ; Mezned, 2022 ; El Mansour et al., 2026b) |
| Bandes grisées | 1 340–1 450 et 1 790–1 960 nm | vapeur d'eau atmosphérique | — | Inutilisables depuis l'orbite ; masquées par EMIT, elles apparaissent comme des trous dans la courbe |

Les positions et fenêtres sont celles de `backend/geocore/m4_segmentation/spectral_features.py`
(copie d'affichage : `frontend/src/features/processing/absorptionFeatures.ts`). La justification
complète figure dans l'[ADR-001](decisions/ADR-001-swir-absorption-features.md).

## Le cas du phosphate

La **francolite n'a pas de creux diagnostique fort dans le VNIR-SWIR** : la fluorapatite est décrite comme
sans absorption entre 2 000 et 2 500 nm (Mezned, 2022). Les indices proposés dans la littérature sont
faibles et ne concordent pas : une inflexion vers 2 150 nm (El Mansour et al., 2026a, 2026b) ou un
léger coude vers 2 209 nm (Mezned, 2022), deux positions qui coïncident avec des bandes d'argiles.

Le phosphate se reconnaît donc **par contraste avec les roches qui l'accompagnent** :
- un creux **CO₃ faible** : l'enrichissement en phosphate réduit la profondeur des bandes carbonatées,
  et le phosphate reste relativement plat entre 2 230 et 2 400 nm là où la dolomite absorbe fortement
  (Mezned, 2022) ;
- un creux **Al-OH faible**, qui écarte les niveaux marneux et argileux ;
- l'inflexion à 2 150 nm, si elle est visible, n'est qu'un **indice de soutien**, jamais un critère seul.

Dans la segmentation, la règle principale ne fixe aucune minéralogie : un pixel est gardé si ses
profondeurs de bande restent proches de celles des graines de sa classe (médiane ± 3 MAD). Le préréglage
« phosphate » ajoute des seuils CO₃ < 0,08 et Al-OH < 0,05, **provisoires** tant que la vérité terrain OCP
manque (ADR-001, ADR-003).

## Limites de lecture

- **60 m par pixel.** Un pixel EMIT mélange plusieurs faciès ; les absorptions faibles peuvent
  disparaître dans le bruit. Une comparaison PRISMA / EnMAP / EMIT montre qu'EMIT et EnMAP restituent
  le mieux les absorptions SWIR, mais qu'aux résolutions de 30 à 60 m seules les absorptions fortes,
  comme celle de la calcite, restent nettes (Chakraborty et al., 2024).
- **Sentinel-2** (B11, B12) est trop large pour résoudre ces creux : ses points servent à vérifier la
  cohérence radiométrique et au calcul du NDVI, pas à identifier un minéral.
- Pour comparer un spectre à une référence de laboratoire, utiliser la bibliothèque spectrale USGS
  (Kokaly et al., 2017), en gardant à l'esprit qu'un minéral pur et un pixel de 60 m n'ont pas la même
  allure.
- Un spectre « compatible phosphate » reste une **hypothèse à valider sur le terrain**.

## Références

1. Chakraborty, R., Rachdi, I., Thiele, S., Booysen, R., Kirsch, M., Lorenz, S., Gloaguen, R. et Sebari, I. (2024). A spectral and spatial comparison of satellite-based hyperspectral data for geological mapping. *Remote Sensing*, 16(12), 2089. https://doi.org/10.3390/rs16122089
2. Clark, R. N. et Roush, T. L. (1984). Reflectance spectroscopy: Quantitative analysis techniques for remote sensing applications. *Journal of Geophysical Research*, 89(B7), 6329–6340. https://doi.org/10.1029/JB089iB07p06329
3. Clark, R. N., King, T. V. V., Klejwa, M., Swayze, G. A. et Vergo, N. (1990). High spectral resolution reflectance spectroscopy of minerals. *Journal of Geophysical Research*, 95(B8), 12653–12680. https://doi.org/10.1029/JB095iB08p12653
4. El Mansour, A., Najih, A., Ouzemou, J.-E., Laamrani, A., Elghali, A., Hakkou, R. et Benzaazoua, M. (2026a). Integrating VNIR–SWIR spectroscopy and handheld XRF for enhanced mineralogical characterization of phosphate mine waste rocks in Benguerir, Morocco. *Sensors*, 26(1), 2. https://doi.org/10.3390/s26010002
5. El Mansour, A., Ouzemou, J.-E., Elghali, A., Elmeknassi, M., Hakkou, R., Benzaazoua, M. et Laamrani, A. (2026b). Spatially constrained machine learning for PRISMA-based lithological mapping of phosphate mine waste rocks. *Minerals*, 16(6), 619. https://doi.org/10.3390/min16060619
6. Gaffey, S. J. (1986). Spectral reflectance of carbonate minerals in the visible and near infrared (0.35–2.55 µm): calcite, aragonite, and dolomite. *American Mineralogist*, 71, 151–162. https://msaweb.org/AmMin/AM71/AM71_151.pdf
7. Hunt, G. R. (1977). Spectral signatures of particulate minerals in the visible and near infrared. *Geophysics*, 42(3), 501–513. https://doi.org/10.1190/1.1440721
8. Hunt, G. R. et Ashley, R. P. (1979). Spectra of altered rocks in the visible and near infrared. *Economic Geology*, 74(7), 1613–1629. https://doi.org/10.2113/gsecongeo.74.7.1613
9. Kokaly, R. F., Clark, R. N., Swayze, G. A., Livo, K. E., Hoefen, T. M., Pearson, N. C., Wise, R. A., Benzel, W. M., Lowers, H. A., Driscoll, R. L. et Klein, A. J. (2017). *USGS Spectral Library Version 7*. U.S. Geological Survey Data Series 1035. https://doi.org/10.3133/ds1035
10. Mezned, N. (2022). Perspective chapter: Optical remote sensing for fluorapatite content estimation. In *Functional Phosphate Materials and Their Applications*. IntechOpen. https://doi.org/10.5772/intechopen.108701
11. Rice, M. S., Cloutis, E. A., Bell, J. F., Bish, D. L., Horgan, B. H., Mertzman, S. A., Craig, M. A., Renaut, R. W., Gautason, B. et Mountain, B. (2013). Reflectance spectra diversity of silica-rich materials: Sensitivity to environment and implications for detections on Mars. *Icarus*, 223(1), 499–533. https://doi.org/10.1016/j.icarus.2012.09.021
12. Zaini, N., van der Meer, F. et van der Werff, H. (2012). Effect of grain size and mineral mixing on carbonate absorption features in the SWIR and TIR wavelength regions. *Remote Sensing*, 4(4), 987–1003. https://doi.org/10.3390/rs4040987
