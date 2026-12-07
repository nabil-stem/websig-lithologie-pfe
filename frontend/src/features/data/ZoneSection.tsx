import { useMemo } from "react";
import type { Polygon } from "geojson";
import type { Bbox, Site } from "../../api/client";
import { bboxSizeKm, fmt, fmtBbox, MAX_ROI_VERTICES, polygonAreaKm2 } from "./dataUtils";

const LARGE_AREA_KM2 = 10_000;

export type DrawMode = "rect" | "polygon";

/** 1. Zone: catalogue site (grouped by basin), a rectangle or a polygon drawn on the map. */
export function ZoneSection({
  sites, sitesError, siteId, bbox, roi, drawing, polygonProgress, disabled,
  onSelectSite, onToggleDraw, onFinishPolygon, onUndoVertex,
}: {
  sites: Site[];
  sitesError: string | null;
  siteId: string;
  bbox: Bbox | null;
  roi: Polygon | null;
  drawing: DrawMode | null;
  polygonProgress: { vertices: number; error: string | null };
  disabled: boolean;
  onSelectSite: (site: Site | null) => void;
  onToggleDraw: (mode: DrawMode) => void;
  onFinishPolygon: () => void;
  onUndoVertex: () => void;
}) {
  const basins = useMemo(() => {
    const groups = new Map<string, Site[]>();
    for (const site of sites) groups.set(site.basin, [...(groups.get(site.basin) ?? []), site]);
    return [...groups.entries()];
  }, [sites]);
  const size = bbox ? bboxSizeKm(bbox) : null;
  const site = sites.find((s) => s.id === siteId);
  const vertices = roi ? roi.coordinates[0].length - 1 : 0;
  const area = roi ? polygonAreaKm2(roi) : size?.area_km2;

  return (
    <fieldset className="data-section" disabled={disabled}>
      <legend>1. Zone d'étude</legend>
      <label className="field">
        Site
        <select value={siteId} onChange={(e) => onSelectSite(sites.find((s) => s.id === e.target.value) ?? null)}>
          <option value="">{bbox && !siteId ? "— emprise dessinée —" : "— choisir un site —"}</option>
          {basins.map(([basin, list]) => (
            <optgroup key={basin} label={basin}>
              {list.map((s) => (
                <option key={s.id} value={s.id}>{s.name}{s.status === "provisional" ? " (provisoire)" : ""}</option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
      {site?.status === "provisional" && (
        <p className="data-hint small">Vérifiez que cette emprise provisoire couvre votre zone d’étude.</p>
      )}
      {site?.geology && <p className="small">{site.geology}</p>}
      {site?.note && <p className="muted small">{site.note}</p>}
      {sitesError && <p className="error small" role="alert">{sitesError}</p>}

      <div className="data-row">
        <span className="muted small">ou dessiner</span>
        <button type="button" className={`btn btn--ghost ${drawing === "rect" ? "data-btn--active" : ""}`}
          aria-pressed={drawing === "rect"} aria-keyshortcuts="R" onClick={() => onToggleDraw("rect")}>
          {drawing === "rect" ? "Annuler le rectangle" : "Rectangle"} <kbd aria-hidden="true">R</kbd>
        </button>
        <button type="button" className={`btn btn--ghost ${drawing === "polygon" ? "data-btn--active" : ""}`}
          aria-pressed={drawing === "polygon"} aria-keyshortcuts="P" onClick={() => onToggleDraw("polygon")}>
          {drawing === "polygon" ? "Annuler le polygone" : "Polygone"} <kbd aria-hidden="true">P</kbd>
        </button>
      </div>
      {drawing === "rect" && (
        <p className="data-hint small" role="status">
          Cliquez-glissez sur la carte pour tracer le rectangle. <kbd>Échap</kbd> annule. Le déplacement de la
          carte est suspendu pendant le dessin.
        </p>
      )}
      {drawing === "polygon" && (
        <div className="data-polygon-draw">
          <p className="data-hint small" role="status">
            Cliquez (ou touchez) chaque sommet ; la carte reste déplaçable en glissant. Pour fermer : clic sur le
            premier sommet, double-clic, <kbd>Échap</kbd> ou <kbd>Entrée</kbd>. <kbd>Ctrl</kbd>+<kbd>Z</kbd> retire
            le dernier sommet, <kbd>Suppr</kbd> annule le dessin.
            {" "}<strong>{polygonProgress.vertices} sommet(s)</strong> (max. {MAX_ROI_VERTICES}).
          </p>
          {polygonProgress.error && <p className="error small" role="alert">{polygonProgress.error}</p>}
          <div className="data-row">
            <button type="button" className="btn" disabled={polygonProgress.vertices < 3} onClick={onFinishPolygon}
              aria-keyshortcuts="Escape Enter">
              Terminer le polygone <kbd aria-hidden="true">Échap</kbd>
            </button>
            <button type="button" className="btn btn--ghost" disabled={polygonProgress.vertices === 0}
              onClick={onUndoVertex} aria-keyshortcuts="Control+Z Backspace">
              Retirer le dernier sommet <kbd aria-hidden="true">Ctrl+Z</kbd>
            </button>
          </div>
        </div>
      )}

      {bbox && size ? (
        <dl className="kv data-kv">
          <dt>Forme</dt>
          <dd>{roi ? `polygone, ${vertices} sommets — découpage strict (hors polygone = nodata)` : "rectangle"}</dd>
          <dt>{roi ? "Emprise englobante (O, S, E, N)" : "Emprise (O, S, E, N)"}</dt>
          <dd className="mono">{fmtBbox(bbox)}</dd>
          <dt>Taille approx.</dt>
          <dd>
            {fmt(size.width_km, 1)} × {fmt(size.height_km, 1)} km (≈ {fmt(area ?? 0, area !== undefined && area < 10 ? 1 : 0)} km²
            {roi ? " dans le polygone" : ""})
          </dd>
        </dl>
      ) : (
        <p className="muted small">Aucune emprise : choisissez un site, ou dessinez un rectangle ou un polygone.</p>
      )}
      {roi && (
        <p className="muted small">
          La recherche porte sur l'emprise englobante ; à l'acquisition, les pixels hors du polygone deviennent
          « sans donnée » et ne sont jamais utilisés par le recalage ni la segmentation.
        </p>
      )}
      {size && size.area_km2 > LARGE_AREA_KM2 && (
        <p className="data-hint small">
          Emprise étendue : la recherche reste rapide, mais l'acquisition et la préparation seront longues.
        </p>
      )}
    </fieldset>
  );
}
