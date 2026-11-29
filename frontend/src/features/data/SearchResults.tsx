import { useMemo } from "react";
import type { EmitGranule, S2Item, ScenePair, SearchRequest, SearchResponse } from "../../api/client";
import { fmt, fmtBytes, fmtDateTime, fmtPct } from "./dataUtils";

export const pairKey = (p: ScenePair) => `pair:${p.emit_id}:${p.s2_ids.join("+")}`;
export const itemKey = (sensor: "EMIT" | "SENTINEL2", id: string) => `${sensor}:${id}`;

const mgrsList = (ids: string[], s2: Map<string, S2Item>) =>
  [...new Set(ids.map((id) => s2.get(id)?.mgrs ?? id))].join(", ");

/** 3. Recommended pairs first, then the raw catalogue lists (collapsible). */
export function SearchResults({ result, request, shownKey, acquireDisabled, onShow, onAcquire }: {
  result: SearchResponse;
  request: SearchRequest;
  shownKey: string | null;
  acquireDisabled: boolean;
  onShow: (key: string, emitIds: string[], s2Ids: string[]) => void;
  onAcquire: (pair: ScenePair) => void;
}) {
  const emit = useMemo(() => new Map(result.emit.map((g) => [g.id, g])), [result.emit]);
  const s2 = useMemo(() => new Map(result.sentinel2.map((i) => [i.id, i])), [result.sentinel2]);
  const pairs = useMemo(() => [...result.pairs].sort((a, b) => a.score - b.score), [result.pairs]);
  const nothing = result.emit.length === 0 && result.sentinel2.length === 0;
  const bothSensors = request.sensors.includes("EMIT") && request.sensors.includes("SENTINEL2");

  return (
    <section className="data-section" aria-labelledby="data-results-title">
      <h3 id="data-results-title">3. Résultats</h3>
      <p className="muted small">
        {result.emit.length} granule(s) EMIT · {result.sentinel2.length} produit(s) Sentinel-2 ·{" "}
        {pairs.length} paire(s) recommandée(s)
      </p>

      {nothing ? (
        <div className="data-empty" role="status">
          <p>Aucune scène ne correspond aux critères.</p>
          <ul>
            <li>élargissez la période ;</li>
            <li>augmentez le seuil de nuages (actuellement {request.max_cloud} %) ;</li>
            <li>agrandissez ou déplacez l'emprise (EMIT a une fauchée d'environ 75 km et une revisite irrégulière).</li>
          </ul>
        </div>
      ) : (
        <>
          <h4 className="data-subtitle">Paires recommandées</h4>
          {pairs.length === 0 ? (
            <div className="data-empty" role="status">
              {bothSensors ? (
                <>
                  <p>Aucune paire EMIT × Sentinel-2 à moins de {request.max_pair_gap_days} jour(s) d'écart.</p>
                  <ul>
                    <li>augmentez l'écart max (jours) ;</li>
                    <li>élargissez la période ou le seuil de nuages.</li>
                  </ul>
                </>
              ) : (
                <p>Les paires nécessitent les deux capteurs : cochez EMIT et Sentinel-2.</p>
              )}
            </div>
          ) : (
            <ol className="data-cards">
              {pairs.map((p, rank) => {
                const g = emit.get(p.emit_id);
                const key = pairKey(p);
                const shown = shownKey === key;
                return (
                  <li key={key} className={`data-card ${shown ? "data-card--shown" : ""}`}>
                    <div className="data-card__head">
                      <strong>EMIT {g ? fmtDateTime(g.datetime) : p.emit_id}</strong>
                      {rank === 0 && <span className="data-tag">Meilleure paire</span>}
                    </div>
                    <dl className="kv data-kv">
                      <dt>Écart</dt><dd>{fmt(p.gap_hours, 1)} h</dd>
                      <dt>Nuages</dt><dd>EMIT {fmtPct(p.emit_cloud)} · S2 max {fmtPct(p.s2_cloud_max)}</dd>
                      <dt>Couverture</dt><dd>{fmtPct(p.coverage_pct)} de l'emprise</dd>
                      <dt>Tuiles S2 (MGRS)</dt><dd>{mgrsList(p.s2_ids, s2)}</dd>
                      <dt>Score</dt><dd>{fmt(p.score, 2)} <span className="muted small">(plus bas = meilleur)</span></dd>
                    </dl>
                    <div className="data-row">
                      <button type="button" className="btn btn--ghost" aria-pressed={shown}
                        aria-label={`Afficher les emprises de la paire EMIT ${g ? fmtDateTime(g.datetime) : p.emit_id}`}
                        onClick={() => onShow(key, [p.emit_id], p.s2_ids)}>
                        {shown ? "Masquer" : "Afficher"}
                      </button>
                      <button type="button" className="btn" disabled={acquireDisabled} onClick={() => onAcquire(p)}>
                        Acquérir et préparer
                      </button>
                    </div>
                  </li>
                );
              })}
            </ol>
          )}

          <details className="data-raw">
            <summary>Granules EMIT ({result.emit.length})</summary>
            <RawList items={result.emit} sensor="EMIT" shownKey={shownKey} onShow={onShow}
              describe={(g: EmitGranule) => `nuages ${fmtPct(g.cloud_cover)} · couverture ${fmtPct(g.coverage_pct)} · ${fmtBytes(g.size_bytes)}`} />
          </details>
          <details className="data-raw">
            <summary>Produits Sentinel-2 ({result.sentinel2.length})</summary>
            <RawList items={result.sentinel2} sensor="SENTINEL2" shownKey={shownKey} onShow={onShow}
              describe={(i: S2Item) => `tuile ${i.mgrs} · nuages ${fmtPct(i.cloud_cover)} · couverture ${fmtPct(i.coverage_pct)}`} />
          </details>
        </>
      )}
    </section>
  );
}

function RawList<T extends EmitGranule | S2Item>({ items, sensor, shownKey, onShow, describe }: {
  items: T[];
  sensor: "EMIT" | "SENTINEL2";
  shownKey: string | null;
  onShow: (key: string, emitIds: string[], s2Ids: string[]) => void;
  describe: (item: T) => string;
}) {
  if (items.length === 0) return <p className="muted small">Aucun résultat pour ce capteur.</p>;
  return (
    <ul className="list data-rawlist">
      {[...items].sort((a, b) => a.datetime.localeCompare(b.datetime)).map((item) => {
        const key = itemKey(sensor, item.id);
        const shown = shownKey === key;
        return (
          <li key={item.id}>
            <div className="data-row data-row--spread">
              <span>
                <strong>{fmtDateTime(item.datetime)}</strong>
                <span className="muted small"> · {describe(item)}</span>
              </span>
              <button type="button" className="btn btn--ghost data-btn--small" aria-pressed={shown}
                aria-label={`${shown ? "Masquer" : "Afficher"} l'emprise ${item.id}`}
                onClick={() => onShow(key, sensor === "EMIT" ? [item.id] : [], sensor === "SENTINEL2" ? [item.id] : [])}>
                {shown ? "Masquer" : "Afficher"}
              </button>
            </div>
            <div className="muted mono data-id">{item.id}</div>
          </li>
        );
      })}
    </ul>
  );
}
