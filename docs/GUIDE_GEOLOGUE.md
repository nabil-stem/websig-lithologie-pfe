# Guide d'utilisation — géologue (Modules 3 et 4)

WebSIG : **http://localhost:8080** (pile Docker démarrée par `docker compose up -d`).

## 0. Choisir la zone et acquérir les images (onglet « Données »)
1. Choisir un **site** du catalogue, ou dessiner l'emprise sur la carte : **Rectangle** (cliquer-glisser)
   ou **Polygone** pour suivre un contour de gisement (touches *R* et *P*). Polygone : un clic par
   sommet (la carte reste déplaçable en glissant), puis fermer par **Échap**, *Entrée*, un double-clic
   ou un clic sur le premier sommet. *Ctrl+Z* (ou *Retour arrière*) retire le dernier sommet, *Suppr*
   annule le dessin ; avec moins de 3 sommets, *Échap* annule aussi. Sur tablette, utiliser les
   boutons « Terminer le polygone » et « Retirer le dernier sommet ». Un contour qui se recoupe est refusé.
2. **Rechercher** : les catalogues sont interrogés sur le rectangle englobant ; les paires EMIT ×
   Sentinel-2 du même jour sont proposées en premier.
3. **Acquérir et préparer** : avec un polygone, le découpage est strict — les pixels hors du polygone
   deviennent « sans donnée » et ne sont jamais utilisés par le recalage, la segmentation ni la
   validation de terrain.

> **Raccourcis clavier** : *?* affiche la liste ; *Alt+1/2/3* change d'onglet ; *Ctrl+Entrée* lance
> le recalage ou la propagation ; en Annotation, *I* / *G* choisissent le mode et *1…9* la classe
> active, *Ctrl+Z* retire la dernière graine. Inactifs pendant la saisie dans un champ.

## 1. Recaler et fusionner (onglet « Recalage »)
1. Choisir l'image hyperspectrale (EMIT) et la référence Sentinel-2 de la même zone.
2. **Lancer le recalage**. La barre de progression suit la tâche ; une notification signale la fin
   (≈ 1 min 30 pour 23 × 22 km).
3. Lire le **rapport de calage** :
   - *Décalage mesuré* et *modèle retenu* (translation ou affine).
   - *RMSE avant → après* : dispersion des décalages mesurés par fenêtre, **pas** une précision sur
     points de contrôle.
   - *Résidu hold-out* : erreur sur des fenêtres non utilisées pour l'ajustement (le chiffre à citer).
4. Télécharger le **tenseur fusionné (COG)** : bandes Sentinel-2 + bandes EMIT valides, à 10 m,
   lisible directement dans QGIS. Le cube s'affiche aussi sur la carte en couleurs naturelles.

> L'EMIT a une résolution native de 60 m. Par défaut, le passage à 10 m est **hybride** : les contours
> à 10 m viennent de Sentinel-2, mais les creux d'absorption SWIR restent ceux de la mesure EMIT à 60 m
> (aucun creux n'est inventé). Les bandes EMIT voisines sont moyennées deux à deux (pas ≈ 15 nm).
> *Paramètres avancés* : « Bilinéaire » et « Bandes natives » pour revenir au cube d'origine (ADR-004).

## 2. Inspecter les spectres (onglet « Annotation », mode « Inspecter »)
Cliquer sur la carte affiche le spectre VNIR/SWIR du pixel (EMIT en courbe, Sentinel-2 en points).
Les trois derniers pixels sont superposés pour comparaison.
- **Tirets** : creux diagnostiques — Fe³⁺ 900 nm, Al-OH 2205 nm (argiles), Si-OH 2250 nm (silex),
  CO₃ 2330 nm (dolomite ≈ 2320, calcite ≈ 2340).
- **Pointillés** : inflexion faible de la carbonate-fluorapatite vers 2150 nm (indice, jamais une preuve).
- **Bandes grisées** : vapeur d'eau atmosphérique, inutilisables.

## 3. Placer des graines
- Mode **« Placer des graines »** : choisir la lithologie active (Phosphate, Calcaire / dolomie,
  Marne / argile, Silex, Stériles / verses, ou une autre classe), puis cliquer sur la carte.
- **Import CSV de sondages** : colonnes `X;Y` (ou `lon;lat`), `sondage` (identifiant) et `faciès`
  (classe). Choisir le système : **Lambert Nord Maroc (EPSG:26191)** est le référentiel OCP usuel.
  Séparateur `;` ou `,` et virgule décimale acceptés. Les lignes en erreur sont listées avec leur numéro.
- Classes proposées : les 4 faciès de la littérature de Benguerir et d'Ouled Abdoun (riche en phosphate,
  carbonaté, argileux/marneux, siliceux). « Stériles / verses » est une classe d'occupation.
- Placer **au moins 5 graines par lithologie**, sur des pixels homogènes (centre d'un banc, pas une bordure).

## 4. Propager et valider
- **Croissance de région** (par défaut) : ne s'étend qu'aux pixels connexes aux graines. Seuil SAM
  recommandé **2–4°** (défaut 3°). Au-delà, la propagation envahit les surfaces voisines.
- **Random Walker** : partage toute la zone entre les classes (≥ 2 classes nécessaires).
- Choix provisoires en attendant l'encadrant : voir `decisions/ADR-003-provisional-answers.md`.
- Contraintes géologiques actives par défaut :
  - **Exclusion NDVI** > 0,30 : la végétation n'est jamais annexée.
  - **Validation des creux SWIR** : un pixel est gardé si ses profondeurs de bande (Al-OH, CO₃, Fe³⁺)
    ressemblent à celles des graines de sa classe. C'est ce qui sépare un phosphate propre d'un banc
    phosphaté carbonaté.
  - **Surface minimale** (1 ha ≈ 3 pixels EMIT natifs) et lissage morphologique.

## 5. Lire et exporter le résultat
- Polygones colorés par lithologie. Un clic donne la classe, la surface (ha) et le SAM moyen (°).
- Tableau par classe : graines utilisées, pixels propagés → après validation SWIR → final, surface.
  Les **avertissements** (orange) sont à lire : graines rejetées avec leur motif, classes trop peu
  documentées, calcul dégradé à 20 m quand la zone est grande.
- Exports : **GeoPackage** (recommandé), **Shapefile .zip** (champs `classe`, `surf_ha`, `sam_deg`),
  GeoJSON, masque GeoTIFF, graines, rapport JSON.

> Les polygones sont **« compatibles » avec les graines**. Ce n'est pas une carte géologique validée :
> à confronter aux sondages et aux levés de terrain avant tout usage minier.

## 6. Vérifier la carte sur le terrain
Sous le résultat, bloc **« Validation de terrain »** (bonnes pratiques d'Olofsson et al., 2014) :
1. Régler le plan : points par classe (10 par défaut), distance minimale entre points et aux graines
   (120 m, soit deux pixels EMIT natifs), distance aux limites de classe (30 m, au-delà de
   l'incertitude de recalage). « Non classé » est aussi échantillonné pour mesurer les omissions ;
   les zones sans donnée (hors polygone d'emprise, trous EMIT) ne le sont jamais.
2. **Préparer le plan** : les points s'affichent sur la carte (cercles blancs, identifiant `V-001`…).
   Télécharger la **fiche de terrain CSV** (coordonnées WGS 84 et Lambert Nord Maroc) et/ou le
   **GPX** pour le GPS. La graine aléatoire rend le plan reproductible.
3. Sur le terrain, remplir la colonne `classe_observee` (les autres sont facultatives). Un point non
   visité se laisse vide : il est compté à part, pas comme une erreur.
4. **Importer la fiche remplie** : matrice d'erreur (lignes = carte, colonnes = terrain), précision
   globale, précisions utilisateur/producteur et surfaces estimées, pondérées par les surfaces
   cartographiées, avec intervalles de confiance à 95 %. Objectif : précision globale ≥ 0,85
   (ADR-003). Le résultat est repris dans la section 7 du rapport géologique.

> Une précision n'a de sens qu'avec des points tirés **au hasard** dans le plan : n'y ajoutez pas
> d'affleurements choisis à la main (ils iraient dans les graines, pas dans la validation).

## 7. Rédiger le rapport géologique
Sous le résultat de propagation, bloc **« Rapport géologique »** :
1. Renseigner le titre, l'auteur et l'organisme (retenus pour les rapports suivants).
2. Écrire l'**interprétation** : observations de terrain, faciès reconnus, comparaison avec la carte
   géologique et les sondages. Mise en forme simple : ligne vide = paragraphe, `- ` = liste,
   `# ` = intertitre. Le brouillon est conservé dans le navigateur.
3. **Générer le rapport** (≈ 10 s). Deux produits :
   - **Rapport HTML** à ouvrir dans le navigateur, puis *Imprimer → Enregistrer au format PDF* (A4).
     Il contient : synthèse chiffrée générée automatiquement, votre interprétation, schéma de la
     chaîne de traitement, recalage (vecteurs de décalage par fenêtre, dispersion, RMSE, hold-out),
     carte lithologique (fond couleurs naturelles, graines, échelle, nord, coordonnées UTM), surfaces
     et effet de chaque contrainte, spectres moyens par classe (enveloppe 10–90 %) et SWIR après
     suppression du continuum, profondeurs de bande diagnostiques, sensibilité NDVI, graines rejetées,
     limites, paramètres complets pour la reproductibilité.
   - **Dossier ZIP** : figures en **PNG 300 dpi et SVG** (à coller dans Word ou retoucher dans
     Inkscape), **tableaux CSV** (`;` et virgule décimale, s'ouvrent directement dans Excel en
     français : classes, spectres moyens, profondeurs de bande, graines, fenêtres de recalage) et
     couches SIG (GeoPackage, Shapefile, GeoJSON, masque GeoTIFF).
4. Modifier le texte et **Régénérer** autant de fois que nécessaire : chaque version est une tâche
   distincte (conservée 30 jours).

> La synthèse automatique reste prudente (« compatible avec ») : elle décrit les chiffres, c'est votre
> interprétation qui leur donne un sens géologique.
