import { useMemo } from "react";
import type { Bbox, Site } from "../../api/client";
import { bboxSizeKm, fmt, fmtBbox } from "./dataUtils";

const LARGE_AREA_KM2 = 10_000;

/** 1. Zone: catalogue site (grouped by basin) or a rectangle drawn on the map. */
export function ZoneSection({ sites, sitesError, siteId, bbox, drawing, disabled, onSelectSite, onToggleDraw }: {
  sites: Site[];
  sitesError: string | null;
  siteId: string;
  bbox: Bbox | null;
  drawing: boolean;
  disabled: boolean;
  onSelectSite: (site: Site | null) => void;
  onToggleDraw: () => void;
}) {
  const basins = useMemo(() => {
    const groups = new Map<string, Site[]>();
    for (const site of sites) groups.set(site.basin, [...(groups.get(site.basin) ?? []), site]);
    return [...groups.entries()];
  }, [sites]);
  const size = bbox ? bboxSizeKm(bbox) : null;
  const site = sites.find((s) => s.id === siteId);

  return (
    <fieldset className="data-section" disabled={disabled}>
      <legend>1. Zone d'étude</legend>
      <label className="field">
        Site
        <select value={siteId} onChange={(e) => onSelectSite(sites.find((s) => s.id === e.target.value) ?? null)}>
          <option value="">{bbox && !siteId ? "— emprise dessinée —" : "— choisir un site —"}</option>
          {basins.map(([basin, list]) => (
            <optgroup key={basin} label={basin}>
              {list.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </optgroup>
          ))}
        </select>
      </label>
      {site?.note && <p className="muted small">{site.note}</p>}
      {sitesError && <p className="error small" role="alert">{sitesError}</p>}

      <div className="data-row">
        <span className="muted small">ou</span>
        <button type="button" className={`btn btn--ghost ${drawing ? "data-btn--active" : ""}`}
          aria-pressed={drawing} onClick={onToggleDraw}>
          {drawing ? "Annuler le dessin" : "Dessiner une emprise"}
        </button>
      </div>
      {drawing && (
        <p className="data-hint small" role="status">
          Cliquez-glissez sur la carte pour tracer le rectangle. Échap annule. Le déplacement de la carte est
          suspendu pendant le dessin.
        </p>
      )}

      {bbox && size ? (
        <dl className="kv data-kv">
          <dt>Emprise (O, S, E, N)</dt>
          <dd className="mono">{fmtBbox(bbox)}</dd>
          <dt>Taille approx.</dt>
          <dd>
            {fmt(size.width_km, 1)} × {fmt(size.height_km, 1)} km (≈ {fmt(size.area_km2, 0)} km²)
          </dd>
        </dl>
      ) : (
        <p className="muted small">Aucune emprise : choisissez un site ou dessinez un rectangle.</p>
      )}
      {size && size.area_km2 > LARGE_AREA_KM2 && (
        <p className="data-hint small">
          Emprise étendue : la recherche reste rapide, mais l'acquisition et la préparation seront longues.
        </p>
      )}
    </fieldset>
  );
}
