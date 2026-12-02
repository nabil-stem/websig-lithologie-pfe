# C3 — Démélange spectral : validation sur données de référence

*Chantier C3 du plan de travail (réunion du 1er décembre 2026) : le géologue doit pouvoir étudier
l'image hyperspectrale directement et obtenir des cartes d'abondance.*

## 1. Ce que fait la chaîne (module M5 de l'application)

Chaque pixel est vu comme un **mélange** de quelques matériaux purs (« endmembers ») :
spectre du pixel = Σ proportion × spectre pur, proportions ≥ 0 et de somme 1.

| Étape | Méthode | Question |
|---|---|---|
| 1 | **HySime** (Bioucas-Dias et Nascimento, 2008) | Combien de matériaux ? |
| 2 | **VCA** (Nascimento et Bioucas-Dias, 2005) | Quels spectres purs ? |
| 3 | **FCLS** (Heinz et Chang, 2001), résolu exactement (Lawson–Hanson) | Quelle proportion de chacun, pixel par pixel ? |
| 4 | **Position de l'absorption SWIR** puis comparaison à la bibliothèque USGS | De quel minéral s'agit-il ? |

Code : `backend/geocore/m5_unmixing/` (bibliothèque pure, testée), utilisé par l'onglet
**Démélange (Alt+4)**. Reproduire ces résultats, depuis `lab/` :

```bash
PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe unmixing/validate.py
```

Résultats bruts : `lab/unmixing/results/*.csv`.

## 2. Jeux de données

| Jeu | Nature | Vérité disponible |
|---|---|---|
| **DC1** (HySUPP) | Simulé, 75 × 75 px, 224 bandes, 5 minéraux USGS | Spectres et proportions exacts |
| **Samson** (MiSiCNet) | Réel, 95 × 95 px, 156 bandes (401–889 nm) | Spectres et proportions de référence (sol, arbre, eau) |
| **Cuprite** (HySUPP) | Réel AVIRIS, district minier du Nevada, 188 bandes | Minéralogie connue (alunite, kaolinite, micas, buddingtonite…) |

## 3. Résultats

### 3.1 Spectres et proportions (5 tirages aléatoires de VCA)

| Jeu | HySime | Angle moyen aux spectres de référence | Erreur sur les proportions (RMSE) | Avec les vrais spectres |
|---|---|---|---|---|
| DC1 | **5** (vrai : 5) | **0,00°** | **0,0001** | 0,0001 |
| Samson | 71 (vrai : 3) | **5,5° ± 0,3** | **0,12 ± 0,03** | 0,0000 |

- Sur DC1, la chaîne retrouve exactement les 5 minéraux et leurs proportions.
- Sur Samson, l'erreur vient de l'extraction des spectres (VCA), pas du calcul des proportions :
  avec les vrais spectres, l'erreur tombe à 0. Ces valeurs sont du même ordre que celles publiées
  pour VCA + FCLS sur Samson.
- **HySime surestime** le nombre de matériaux sur une scène réelle (71 sur Samson, qui est la
  version « sans bruit » : HySime ne peut alors pas séparer signal et bruit). L'application le
  **plafonne à 8** et laisse le géologue fixer le nombre.

### 3.2 Calcul des proportions (FCLS) : exact et rapide

Une première version itérative (ADMM) convergeait bien sur DC1 et Samson, mais **pas sur les vrais
pixels EMIT** : 99,5 % d'entre eux sont hors du « simplexe » formé par les spectres purs, et après
400 itérations les proportions avaient jusqu'à **0,09 d'erreur**. Elle a été remplacée par la
méthode exacte de Lawson–Hanson, vectorisée (les pixels qui partagent les mêmes matériaux actifs
sont résolus ensemble).

| Matériaux | Pixels | Temps | Écart max. à scipy (exact, pixel par pixel) | Pixels hors simplexe |
|---|---|---|---|---|
| 4 | 100 000 | 0,15 s | 2·10⁻⁶ | 6 % |
| 8 | 100 000 | 0,6 s | 3·10⁻⁶ | 30 % |
| 12 | 100 000 | 2,3 s | 2·10⁻⁶ | 61 % |

Sur le cube fusionné réel de Youssoufia (2461 × 1898 px à 10 m, 31 bandes SWIR) : **65 s** de bout
en bout, contre plus de 10 minutes avec l'ADMM.

### 3.3 Identification des minéraux

**Auto-identification.** Chaque spectre de la bibliothèque (577, dont 270 ajoutés de splib06a), convolué aux
bandes d'EMIT et bruité à 0,5 %, est reconnu : **100 %** au niveau du minéral.

Deux règles rendent ce résultat fiable :
1. **Absorption diagnostique.** Si le spectre n'a pas d'absorption SWIR d'au moins 4 % (quartz,
   hématite, ombre…), la comparaison des formes d'absorption n'a pas de sens : on compare alors le
   spectre entier. Sans cette règle, le quartz était pris pour de la galène.
2. **Lecture par position.** On donne d'abord la **famille** d'après la position de l'absorption
   principale (Al-OH ≈ 2160–2230 nm : argiles et micas ; Fe-OH / Si-OH ≈ 2240–2280 nm ;
   CO₃ / Mg-OH ≈ 2290–2360 nm : carbonates), puis les candidats de la bibliothèque. C'est ainsi que
   procède un géologue : la famille est robuste, le nom exact l'est moins.

**Cuprite (12 spectres purs).** Les absorptions trouvées correspondent à la minéralogie connue du
district :

| Absorption | Famille | Candidats | Interprétation |
|---|---|---|---|
| 2180 nm, 26 % | Al-OH | alunite, beidellite | alunite (connue à Cuprite) |
| 2208 nm, 19 % | Al-OH | lépidolite, muscovite | micas blancs / muscovite |
| 2180 nm, 18 % | Al-OH | beidellite, alunite | smectite / alunite |
| 2142 nm, 14 % | autre | (ulexite) | **buddingtonite (NH₄)**, absente de la bibliothèque |
| 4 spectres | — | — | sans absorption nette (fond, vernis désertique) : signalés comme tels |

Le cas de la buddingtonite est instructif. Faute de spectre de référence, l'outil ne la nomme pas,
mais il classe l'absorption « hors des familles connues » au lieu de lui imposer un faux nom.

## 4. Application aux sites marocains

Sur Youssoufia (cube fusionné à 10 m, domaine SWIR, 8 matériaux) :
- **carbonates** : absorptions à 2312 nm (type dolomite) et 2326–2341 nm (type calcite) ;
- **argiles** : absorption Al-OH à 2208 nm ;
- un matériau **sans absorption nette** (24 à 37 % de la scène) qui suit exactement la bande
  d'exploitation et les verses visibles sur Sentinel-2.

Le mode **EMIT seul** (sans Sentinel-2) donne les mêmes familles à 60 m, en 5 s.

## 5. Limites

- **Bibliothèque complétée** (577 spectres) : les 137 espèces absentes de splib07a, dont
  montmorillonite, illite, gypse, palygorskite, sépiolite et apatites, viennent de splib06a
  convolué AVIRIS. Seule la **francolite** manque encore : à ajouter à partir d'échantillons
  (`WEBSIG_SPECTRAL_LIBRARY_DIR`). Avec la bibliothèque complète, Cuprite fait apparaître la
  montmorillonite (2208 nm), la jarosite (2283 nm) et la buddingtonite (2142 nm, 2ᵉ candidat).
- À Youssoufia, la bibliothèque complète propose parfois des minéraux absents d'un bassin
  sédimentaire (cordiérite, riébeckite) ; l'option « bassins sédimentaires » les écarte et propose
  argiles, oxydes de fer et carbonates. La **famille** d'absorption reste la lecture fiable.
- Les minéraux proposés sont des **candidats**, pas des identifications : la confirmation demande un
  géologue et, idéalement, des échantillons de terrain.
- VCA suppose qu'il existe des pixels purs. À 60 m (et même à 10 m), un pixel de bassin phosphaté
  est presque toujours un mélange : les spectres « purs » extraits sont les plus extrêmes de la
  scène, pas nécessairement des minéraux purs.
