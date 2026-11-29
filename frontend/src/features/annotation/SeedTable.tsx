import { useState } from "react";
import type { Seed } from "../../api/client";

function exportCsv(seeds: Seed[]) {
  const quote = (value: string | number) => `"${String(value).replaceAll('"', '""')}"`;
  const rows = ["lon,lat,classe,id,source", ...seeds.map((s) =>
    [s.lon, s.lat, s.class_name, s.id ?? "", s.source].map(quote).join(","))];
  const url = URL.createObjectURL(new Blob(["\uFEFF", rows.join("\r\n")], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "graines-wgs84.csv";
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function SeedTable({ seeds, onRemove, onClear }: {
  seeds: Seed[]; onRemove: (index: number) => void; onClear: () => void;
}) {
  const [confirmClear, setConfirmClear] = useState(false);
  return (
    <details open>
      <summary>Graines ({seeds.length})</summary>
      {seeds.length === 0 ? <p className="muted small">Placez des graines sur la carte ou importez un CSV.</p> : <>
        <div className="annotation-table-wrap" tabIndex={0} role="region" aria-label="Table des graines">
          <table className="annotation-table">
            <caption className="muted small">Coordonnées WGS84 en degrés</caption>
            <thead><tr><th scope="col">Classe</th><th scope="col">Identifiant</th><th scope="col">Source</th><th scope="col">Longitude / latitude (°)</th><th scope="col">Action</th></tr></thead>
            <tbody>{seeds.map((s, index) => <tr key={index}>
              <td>{s.class_name}</td><td>{s.id || "—"}</td><td>{s.source === "csv" ? "CSV" : "Clic"}</td>
              <td className="mono">{s.lon.toFixed(5)} / {s.lat.toFixed(5)}</td>
              <td><button type="button" className="btn btn--ghost" aria-label={`Supprimer la graine ${s.id || index + 1} (${s.class_name})`} onClick={() => onRemove(index)}>Supprimer</button></td>
            </tr>)}</tbody>
          </table>
        </div>
        <div className="annotation-actions">
          <button type="button" className="btn btn--ghost" onClick={() => exportCsv(seeds)}>Exporter les graines (CSV)</button>
          <button type="button" className="btn btn--ghost" onClick={() => setConfirmClear(true)}>Tout effacer</button>
        </div>
        {confirmClear && <div className="annotation-warning" role="group" aria-label="Confirmer la suppression">
          <p>Effacer les {seeds.length} graines ?</p>
          <div className="annotation-actions">
            <button type="button" className="btn" onClick={() => { onClear(); setConfirmClear(false); }}>Oui, tout effacer</button>
            <button type="button" className="btn btn--ghost" onClick={() => setConfirmClear(false)}>Conserver</button>
          </div>
        </div>}
      </>}
    </details>
  );
}
