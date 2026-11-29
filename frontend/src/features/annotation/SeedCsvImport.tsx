import { useEffect, useRef, useState } from "react";
import { annotationApi, type Seed, type SeedCsvResult, type SegmentationPresets } from "../../api/client";
import { annotationError, readableDetail } from "./annotationUtils";

export function SeedCsvImport({ presets, classes, activeClass, onAppend }: {
  presets: SegmentationPresets | null; classes: string[]; activeClass: string; onAppend: (seeds: Seed[]) => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [crs, setCrs] = useState("");
  const [defaultClass, setDefaultClass] = useState(activeClass);
  const [result, setResult] = useState<SeedCsvResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [added, setAdded] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const generation = useRef(0);
  useEffect(() => {
    if (presets) setCrs((value) => value || ("EPSG:26191" in presets.csv_crs ? "EPSG:26191" : Object.keys(presets.csv_crs)[0] || ""));
  }, [presets]);
  useEffect(() => {
    if (classes.length && !classes.includes(defaultClass)) {
      setDefaultClass(classes.includes(activeClass) ? activeClass : classes[0]);
    }
  }, [classes, activeClass, defaultClass]);
  useEffect(() => {
    generation.current++;
    setResult(null);
    setAdded(false);
    setError(null);
  }, [defaultClass]);
  const invalidate = () => { generation.current++; setResult(null); setError(null); setAdded(false); };
  const validate = async () => {
    if (!file || !crs || !(defaultClass || activeClass)) return;
    invalidate();
    const requestGeneration = generation.current;
    setBusy(true);
    try {
      const response = await annotationApi.importSeeds(file, crs, defaultClass || activeClass);
      if (generation.current === requestGeneration) setResult(response);
    } catch (e) {
      if (generation.current === requestGeneration) setError(annotationError(e, "Import impossible. Vérifiez la connexion et le fichier CSV."));
    } finally { setBusy(false); }
  };
  return (
    <details>
      <summary>Importer des forages (CSV)</summary>
      <p className="muted small">Colonnes attendues : X/Y ou lon/lat, sondage/id, faciès/classe. Le référentiel choisi doit correspondre aux coordonnées du fichier.</p>
      <div className="annotation-stack">
        <label className="field">Fichier CSV
          <input type="file" accept=".csv,text/csv" disabled={busy} onChange={(e) => { setFile(e.target.files?.[0] ?? null); invalidate(); }} />
        </label>
        <label className="field">Référentiel des coordonnées
          <select value={crs} disabled={busy || !presets} onChange={(e) => { setCrs(e.target.value); invalidate(); }}>
            {!crs && <option value="">Chargement des référentiels…</option>}
            {Object.entries(presets?.csv_crs ?? {}).map(([code, label]) => <option key={code} value={code}>
              {label} ({code}){code === "EPSG:26191" ? " — référentiel OCP usuel" : ""}
            </option>)}
          </select>
        </label>
        <label className="field">Classe par défaut (si absente du CSV)
          <select value={defaultClass || activeClass} disabled={busy || !classes.length} onChange={(e) => { setDefaultClass(e.target.value); invalidate(); }}>
            {classes.map((name) => <option key={name}>{name}</option>)}
          </select>
        </label>
        <button type="button" className="btn btn--ghost" disabled={busy || !file || !crs || !(defaultClass || activeClass)} onClick={() => void validate()}>
          {busy ? "Validation…" : "Valider le CSV"}
        </button>
        {error && <p className="error" role="alert">{error}</p>}
        {result && <div className="annotation-stack" aria-live="polite">
          <p className="small">{result.rows_read} lignes lues · {result.seeds.length} graines acceptées · {result.errors.length} erreurs · {result.crs}</p>
          {result.errors.length > 0 && <ul className="annotation-warning small">{result.errors.map((item, index) =>
            <li key={index}>Ligne {item.line} : {readableDetail(item.error, "Ligne invalide : vérifiez les coordonnées et la classe.")}</li>)}</ul>}
          <button type="button" className="btn" disabled={!result.seeds.length || added} onClick={() => { onAppend(result.seeds); setAdded(true); }}>
            {added ? "Graines ajoutées" : `Ajouter ${result.seeds.length} graines`}
          </button>
        </div>}
      </div>
    </details>
  );
}
