import type { SegmentationParams } from "../../api/client";
import { ABSORPTION_WINDOWS } from "../processing/absorptionFeatures";

export const DEFAULT_PARAMS: SegmentationParams = {
  method: "region_growing", metric: "sam", sam_threshold_deg: 3, sam_auto_coverage: null, weighted_threshold: 0.05,
  connectivity: 8, spectral_range: "full", rw_components: 10, rw_beta: 130, rw_min_probability: 0,
  svm_radius_px: 1, svm_min_probability: 0.5,
  ndvi_exclusion: true, ndvi_max: 0.3, absorption_validation: true,
  absorption_keys: ["aloh_2205", "co3_2330", "fe3_900"], absorption_k_mad: 3,
  absorption_mad_floor: 0.01, phosphate_preset: false, opening_radius_px: 1, closing_radius_px: 1,
  min_area_ha: 1, simplify_m: 10, margin_m: 1500, max_pixels: 400_000,
};

type NumericKey = { [K in keyof SegmentationParams]: SegmentationParams[K] extends number ? K : never }[keyof SegmentationParams];

export function SegmentationForm({ params, onChange, classCount, disabled, running, onStart }: {
  params: SegmentationParams; onChange: (params: SegmentationParams) => void;
  classCount: number; disabled: boolean; running: boolean; onStart: () => void;
}) {
  const change = <K extends keyof SegmentationParams>(key: K, value: SegmentationParams[K]) => onChange({ ...params, [key]: value });
  const numberField = (key: NumericKey, label: string, min: number, max: number, step: number, inactive = false) => (
    <label className="field" key={key}>{label}
      <input type="number" required min={min} max={max} step={step} value={Number.isFinite(params[key]) ? params[key] : ""}
        disabled={inactive} onChange={(e) => change(key, e.target.valueAsNumber)} />
    </label>
  );
  return (
    <form className="annotation-stack" onSubmit={(e) => { e.preventDefault(); if (!disabled && !running) onStart(); }}>
      <h3>Propagation guidée</h3>
      <fieldset className="annotation-fieldset" disabled={running}>
        <legend>Méthode</legend>
        <label className="field check"><input type="radio" name="segmentation-method" checked={params.method === "region_growing"}
          onChange={() => change("method", "region_growing")} />Croissance de région</label>
        <label className="field check"><input type="radio" name="segmentation-method" checked={params.method === "random_walker"}
          disabled={classCount < 2} aria-describedby="random-walker-help" onChange={() => change("method", "random_walker")} />Random Walker</label>
        <label className="field check"><input type="radio" name="segmentation-method" checked={params.method === "svm"}
          disabled={classCount < 2} aria-describedby="svm-help" onChange={() => change("method", "svm")} />Classification SVM (apprentissage sur les graines)</label>
        {classCount < 2 && <p id="random-walker-help" className="muted small">Random Walker et SVM nécessitent au moins deux classes avec des graines.</p>}
        {params.method === "svm" && <p id="svm-help" className="muted small">
          Le SVM apprend chaque classe à partir des graines et de leurs voisins proches, puis classe toute la zone.
          Son exactitude est estimée en mettant de côté des graines entières : prévoyez au moins 2 graines par classe,
          idéalement 5 à 10, éloignées les unes des autres.</p>}
      </fieldset>
      <label className="field">Seuil SAM : {params.sam_threshold_deg.toLocaleString("fr-FR")}°
        <input type="range" min={1} max={15} step={0.5} value={params.sam_threshold_deg}
          disabled={running || params.sam_auto_coverage !== null}
          aria-valuetext={`${params.sam_threshold_deg} degrés`} onChange={(e) => change("sam_threshold_deg", Number(e.target.value))} />
        <span className="muted small">
          {__DEV_INFO__ ? <>Mesuré pour EMIT : Khouribga 2–4° (3° ≈ 49 % de la zone), Benguerir 1,5–2° (surfaces plus
          homogènes : 3° ≈ 80 %). À caler sur des affleurements connus, ou utiliser le seuil automatique.</> : "Calibrez le seuil sur des affleurements connus ou utilisez le seuil automatique."}
        </span>
      </label>
      <label className="field check">
        <input type="checkbox" checked={params.sam_auto_coverage !== null} disabled={running}
          onChange={(e) => change("sam_auto_coverage", e.target.checked ? 0.5 : null)} />
        Seuil automatique adapté au site
      </label>
      {params.sam_auto_coverage !== null && (
        <label className="field">Pixels proches d'une classe (avant connexité et filtres) : {Math.round(params.sam_auto_coverage * 100)} %
          <input type="range" min={0.2} max={0.8} step={0.05} value={params.sam_auto_coverage} disabled={running}
            onChange={(e) => change("sam_auto_coverage", Number(e.target.value))} />
          <span className="muted small">
            {__DEV_INFO__ ? <>Un seuil fixe ne se transpose pas d'un bassin à l'autre (3° : 49 % de la zone à Khouribga,
            80 % à Benguerir). Le seuil est déduit des données (50 % → 1,2° à Benguerir, 1,4° à Khouribga) ;
            la surface finale est plus faible car la connexité, la validation SWIR et la surface minimale
            s'appliquent ensuite. La valeur retenue figure dans le rapport.</> : "Le rapport indique le seuil calculé pour la zone."}
          </span>
        </label>
      )}
      <details>
        <summary>Paramètres avancés</summary>
        <fieldset className="annotation-fieldset annotation-stack" disabled={running}>
          <legend>Similarité et étendue</legend>
          <div className="grid2">
            <label className="field">Mesure de similarité
              <select value={params.metric} onChange={(e) => change("metric", e.target.value as SegmentationParams["metric"])}>
                <option value="sam">Angle spectral (SAM)</option><option value="weighted">Distance pondérée</option>
              </select>
            </label>
            {numberField("weighted_threshold", "Seuil de distance (réflectance)", 0.001, 1, 0.001, params.metric !== "weighted")}
            <label className="field">Plage spectrale HSI
              <select value={params.spectral_range} onChange={(e) => change("spectral_range", e.target.value as SegmentationParams["spectral_range"])}>
                <option value="full">VNIR + SWIR</option><option value="swir">SWIR (2000–2450 nm)</option>
              </select>
            </label>
            <label className="field">Connexité
              <select value={params.connectivity} onChange={(e) => change("connectivity", Number(e.target.value) as 4 | 8)}>
                <option value={4}>4 voisins</option><option value={8}>8 voisins</option>
              </select>
            </label>
            {numberField("margin_m", "Marge autour des graines (m)", 100, 20000, 100)}
            {numberField("max_pixels", "Budget de calcul (px)", 10000, 4000000, 10000)}
          </div>
          {params.method === "random_walker" && <div className="grid2">
            {numberField("rw_components", "Composantes spectrales", 2, 40, 1)}
            {numberField("rw_beta", "Pondération β", 0.1, 10000, 0.1)}
            {numberField("rw_min_probability", "Probabilité minimale", 0, 1, 0.01)}
          </div>}
          {params.method === "svm" && <div className="grid2">
            {numberField("svm_min_probability", "Probabilité minimale", 0, 1, 0.05)}
            {numberField("svm_radius_px", "Voisinage des graines (px)", 0, 3, 1)}
          </div>}
        </fieldset>
        <fieldset className="annotation-fieldset annotation-stack" disabled={running}>
          <legend>Filtres géologiques</legend>
          <p className="annotation-warning small">Seuils NDVI et SWIR à calibrer sur le terrain. Une zone compatible phosphate reste à valider sur le terrain.</p>
          <label className="field check"><input type="checkbox" checked={params.ndvi_exclusion}
            onChange={(e) => change("ndvi_exclusion", e.target.checked)} />Exclure la végétation (NDVI)</label>
          {numberField("ndvi_max", "NDVI maximal", -1, 1, 0.01, !params.ndvi_exclusion)}
          <label className="field check"><input type="checkbox" checked={params.absorption_validation}
            onChange={(e) => change("absorption_validation", e.target.checked)} />Valider les absorptions SWIR / Fe³⁺</label>
          <fieldset className="annotation-fieldset annotation-stack" disabled={!params.absorption_validation}>
            <legend>Absorptions à comparer aux graines</legend>
            {ABSORPTION_WINDOWS.map((feature) => {
              const key = feature.key as SegmentationParams["absorption_keys"][number];
              return <label className="field check" key={key}>
                <input type="checkbox" checked={params.absorption_keys.includes(key)} onChange={(e) => change("absorption_keys",
                  e.target.checked ? [...params.absorption_keys, key] : params.absorption_keys.filter((item) => item !== key))} />
                {feature.label.replace(" ~", " ").replace(" (faible)", "")} nm{feature.confidence === "low" ? " (faible)" : ""}
              </label>;
            })}
            <div className="grid2">
              {numberField("absorption_k_mad", "Tolérance k × MAD", 0.1, 20, 0.1)}
              {numberField("absorption_mad_floor", "Plancher MAD (profondeur de bande)", 0, 0.2, 0.001)}
            </div>
            <label className="field check"><input type="checkbox" checked={params.phosphate_preset}
              onChange={(e) => change("phosphate_preset", e.target.checked)} />Préréglage compatible phosphate (CO₃ / Al-OH faibles)</label>
          </fieldset>
        </fieldset>
        <fieldset className="annotation-fieldset" disabled={running}>
          <legend>Lissage et polygones</legend>
          <div className="grid2">
            {numberField("opening_radius_px", "Rayon d'ouverture (px)", 0, 5, 1)}
            {numberField("closing_radius_px", "Rayon de fermeture (px)", 0, 5, 1)}
            {numberField("min_area_ha", "Surface minimale (ha)", 0, 1000, 0.1)}
            {numberField("simplify_m", "Simplification des contours (m)", 0, 200, 1)}
          </div>
        </fieldset>
      </details>
      {params.metric === "weighted" && <p className="muted small">La distance pondérée utilise son propre seuil ; le seuil SAM est conservé pour un prochain calcul avec SAM.</p>}
      <button type="submit" className="btn" disabled={disabled || running}
        aria-keyshortcuts="Control+Enter" title="Ctrl+Entrée">{running ? "Propagation en cours…" : "Lancer la propagation"}</button>
    </form>
  );
}
