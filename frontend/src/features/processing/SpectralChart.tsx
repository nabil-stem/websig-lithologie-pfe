import Plotly from "plotly.js-dist-min";
import { useEffect, useRef } from "react";
import { ABSORPTION_WINDOWS, ATMOSPHERIC_GAPS_NM } from "./absorptionFeatures";

export interface SpectrumSeries {
  name: string;
  wavelengthsNm: number[];
  reflectance: (number | null)[]; // null = bad band → gap in the curve
  mode?: "lines" | "markers" | "lines+markers";
  color?: string;
  dash?: Plotly.Dash;
  hoverNote?: string; // replaces the reflectance in the tooltip (e.g. schematic reference)
}

// Constant: Plotly keeps the user's zoom/pan across re-renders as long as this value is unchanged
// (otherwise every new pixel resets the axes to the full 380–2500 nm range).
const UI_REVISION = "spectral-inspector";

/** VNIR/SWIR reflectance chart with diagnostic absorption windows and atmospheric gaps shaded. */
export function SpectralChart({ series, height = 300 }: { series: SpectrumSeries[]; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const css = getComputedStyle(document.documentElement);
    const fg = css.getPropertyValue("--fg").trim() || "#ddd";
    const muted = css.getPropertyValue("--muted").trim() || "#888";

    const shapes: Partial<Plotly.Shape>[] = [
      ...ATMOSPHERIC_GAPS_NM.map(([x0, x1]) => ({
        type: "rect" as const, xref: "x" as const, yref: "paper" as const, x0, x1, y0: 0, y1: 1,
        fillcolor: muted, opacity: 0.18, line: { width: 0 }, layer: "below" as const,
      })),
      ...ABSORPTION_WINDOWS.map((w) => ({
        type: "line" as const, xref: "x" as const, yref: "paper" as const, x0: w.centerNm, x1: w.centerNm,
        y0: 0, y1: 1, line: { color: muted, width: 1, dash: (w.confidence === "low" ? "dot" : "dash") as Plotly.Dash },
      })),
    ];
    const annotations: Partial<Plotly.Annotations>[] = ABSORPTION_WINDOWS.map((w, i) => ({
      x: w.centerNm, y: 1 - (i % 2) * 0.07, xref: "x", yref: "paper", text: w.label,
      showarrow: false, font: { size: 9, color: muted }, textangle: "-90", xanchor: "right",
    }));

    void Plotly.react(
      el,
      series.map((s) => ({
        type: "scatter", mode: s.mode ?? "lines", name: s.name, x: s.wavelengthsNm, y: s.reflectance,
        connectgaps: false,
        ...(s.color || s.dash ? { line: { color: s.color, dash: s.dash }, marker: { color: s.color } } : {}),
        hovertemplate: s.hoverNote
          ? `%{x:.0f} nm<br>${s.hoverNote}<extra>%{fullData.name}</extra>`
          : "%{x:.0f} nm<br>ρ = %{y:.4f}<extra>%{fullData.name}</extra>",
      })),
      {
        uirevision: UI_REVISION,
        height, margin: { l: 48, r: 12, t: 12, b: 40 }, paper_bgcolor: "rgba(0,0,0,0)",
        plot_bgcolor: "rgba(0,0,0,0)", font: { color: fg, size: 11 },
        xaxis: { title: { text: "Longueur d'onde (nm)" }, range: [380, 2500], gridcolor: "rgba(128,128,128,.2)" },
        yaxis: { title: { text: "Réflectance" }, rangemode: "tozero", gridcolor: "rgba(128,128,128,.2)" },
        legend: { orientation: "h", y: -0.25 }, shapes, annotations,
      },
      { displaylogo: false, responsive: true },
    );
  }, [series, height]);

  useEffect(() => {
    const el = ref.current;
    return () => {
      if (el) Plotly.purge(el);
    };
  }, []);

  return <div ref={ref} className="chart" />;
}
