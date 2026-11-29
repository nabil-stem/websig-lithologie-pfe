import type { SearchSensor } from "../../api/client";

export interface SearchCriteria {
  date_from: string;
  date_to: string;
  max_cloud: number;
  sensors: SearchSensor[];
  max_pair_gap_days: number;
}

export const DEFAULT_CRITERIA: SearchCriteria = {
  date_from: "2022-08-01",
  date_to: "2023-12-31",
  max_cloud: 20,
  sensors: ["EMIT", "SENTINEL2"],
  max_pair_gap_days: 3,
};

const SENSORS: { id: SearchSensor; label: string }[] = [
  { id: "EMIT", label: "EMIT (hyperspectral, NASA)" },
  { id: "SENTINEL2", label: "Sentinel-2 L2A (Copernicus)" },
];

export function criteriaError(c: SearchCriteria): string | null {
  if (!c.date_from || !c.date_to) return "Renseignez les deux dates de la période.";
  if (c.date_from > c.date_to) return "La date de début doit précéder la date de fin.";
  if (c.sensors.length === 0) return "Cochez au moins un capteur.";
  if (!Number.isFinite(c.max_pair_gap_days) || c.max_pair_gap_days < 0 || c.max_pair_gap_days > 30) {
    return "L'écart maximal doit être compris entre 0 et 30 jours.";
  }
  return null;
}

/** 2. Period, cloud limit, sensors and maximum EMIT ↔ S2 gap, then « Rechercher ». */
export function SearchForm({ criteria, onChange, canSearch, searching, blockedReason, onSearch, onAbort }: {
  criteria: SearchCriteria;
  onChange: (c: SearchCriteria) => void;
  canSearch: boolean;
  searching: boolean;
  blockedReason: string | null;
  onSearch: () => void;
  onAbort: () => void;
}) {
  const set = <K extends keyof SearchCriteria>(key: K, value: SearchCriteria[K]) => onChange({ ...criteria, [key]: value });
  const toggleSensor = (id: SearchSensor, on: boolean) =>
    set("sensors", on ? [...new Set([...criteria.sensors, id])] : criteria.sensors.filter((s) => s !== id));

  return (
    <form className="data-section" onSubmit={(e) => { e.preventDefault(); if (canSearch && !searching) onSearch(); }}>
      <fieldset className="data-fieldset" disabled={searching}>
        <legend>2. Période et critères</legend>
        <div className="grid2">
          <label className="field">
            Du
            <input type="date" value={criteria.date_from} max={criteria.date_to || undefined} required
              onChange={(e) => set("date_from", e.target.value)} />
          </label>
          <label className="field">
            Au
            <input type="date" value={criteria.date_to} min={criteria.date_from || undefined} required
              onChange={(e) => set("date_to", e.target.value)} />
          </label>
        </div>
        <label className="field">
          Nuages max : {criteria.max_cloud} %
          <input type="range" min={0} max={100} step={1} value={criteria.max_cloud}
            aria-valuetext={`${criteria.max_cloud} %`}
            onChange={(e) => set("max_cloud", Number(e.target.value))} />
        </label>
        <div className="data-row" role="group" aria-label="Capteurs">
          {SENSORS.map((s) => (
            <label key={s.id} className="field check">
              <input type="checkbox" checked={criteria.sensors.includes(s.id)}
                onChange={(e) => toggleSensor(s.id, e.target.checked)} />
              {s.label}
            </label>
          ))}
        </div>
        <label className="field">
          Écart max EMIT ↔ Sentinel-2 (jours)
          <input type="number" min={0} max={30} step={1}
            value={Number.isNaN(criteria.max_pair_gap_days) ? "" : criteria.max_pair_gap_days}
            onChange={(e) => set("max_pair_gap_days", e.target.value === "" ? Number.NaN : Number(e.target.value))} />
        </label>
      </fieldset>
      <div className="data-row">
        <button type="submit" className="btn" disabled={!canSearch || searching}>
          {searching ? <><span className="data-spinner" aria-hidden="true" /> Recherche…</> : "Rechercher"}
        </button>
        {searching && <button type="button" className="btn btn--ghost" onClick={onAbort}>Annuler la recherche</button>}
      </div>
      {searching && (
        <p className="muted small" role="status">
          Interrogation des catalogues NASA CMR et Earth Search (5 à 20 s)…
        </p>
      )}
      {!searching && blockedReason && <p className="muted small">{blockedReason}</p>}
    </form>
  );
}
