// Schematic phosphate (carbonate-fluorapatite rock) reference spectrum — DISPLAY ONLY.
//
// This is NOT a measured laboratory spectrum: no public lab spectrum of Ouled Abdoun / Gantour
// phosphate is available to the project (ADR-003 A5). The curve encodes the shape described in the
// literature (ADR-001) so the geologist can compare a pixel against it:
//   - bright, light-coloured rock: high reflectance, steep visible rise, weak Fe³⁺ dip near 900 nm;
//   - francolite itself is almost featureless between 2000 and 2500 nm;
//   - only a weak inflection near 2150 nm (CFA, supporting evidence only);
//   - a weak Al-OH dip at 2205 nm (no clay-rich marl);
//   - a weak CO₃ dip at 2330 nm: rock phosphate is flatter than dolomite across ≈ 2230–2400 nm.
// Sources: see docs/decisions/ADR-001-swir-absorption-features.md.

import { ATMOSPHERIC_GAPS_NM } from "./absorptionFeatures";

interface Dip {
  centerNm: number;
  sigmaNm: number;
  depth: number; // fraction of the continuum removed at the centre
}

const DIPS: Dip[] = [
  { centerNm: 900, sigmaNm: 75, depth: 0.03 }, // weak Fe³⁺ (thin ferruginous coating)
  { centerNm: 2150, sigmaNm: 15, depth: 0.015 }, // weak CFA inflection
  { centerNm: 2205, sigmaNm: 16, depth: 0.02 }, // weak Al-OH (little clay)
  { centerNm: 2330, sigmaNm: 28, depth: 0.025 }, // weak CO₃ (much shallower than dolomite)
];

/** Continuum of a bright phosphorite: visible rise, NIR plateau, gentle SWIR decline. */
function continuum(nm: number): number {
  if (nm <= 800) return 0.17 + (0.38 - 0.17) * ((nm - 400) / 400) ** 0.8;
  if (nm <= 1300) return 0.38 + 0.06 * ((nm - 800) / 500);
  if (nm <= 1700) return 0.44 + 0.01 * ((nm - 1300) / 400);
  return 0.45 - 0.05 * ((nm - 1700) / 800);
}

function reflectanceAt(nm: number): number {
  const loss = DIPS.reduce(
    (acc, d) => acc + d.depth * Math.exp(-((nm - d.centerNm) ** 2) / (2 * d.sigmaNm ** 2)),
    0,
  );
  return continuum(nm) * (1 - loss);
}

const inGap = (nm: number) => ATMOSPHERIC_GAPS_NM.some(([a, b]) => nm >= a && nm <= b);

const STEP_NM = 10;
const BASE: { x: number[]; y: (number | null)[] } = (() => {
  const x: number[] = [];
  const y: (number | null)[] = [];
  for (let nm = 400; nm <= 2500; nm += STEP_NM) {
    x.push(nm);
    y.push(inGap(nm) ? null : reflectanceAt(nm));
  }
  return { x, y };
})();

/** Range used to match the reference brightness to a pixel (outside any diagnostic dip). */
const SCALE_RANGE_NM: [number, number] = [1000, 1300];

function meanIn(x: number[], y: (number | null)[], [a, b]: [number, number]): number | null {
  let sum = 0;
  let n = 0;
  x.forEach((nm, i) => {
    const v = y[i];
    if (nm >= a && nm <= b && v !== null && Number.isFinite(v)) {
      sum += v;
      n += 1;
    }
  });
  return n ? sum / n : null;
}

/**
 * The schematic reference, optionally rescaled so its mean over 1000–1300 nm equals that of
 * `pixel`. Brightness varies with grain size, moisture and illumination; SAM ignores it, so the
 * comparison that matters is the SHAPE (depth of the dips), not the absolute level.
 */
export function phosphateReference(pixel?: { x: number[]; y: (number | null)[] }) {
  const target = pixel ? meanIn(pixel.x, pixel.y, SCALE_RANGE_NM) : null;
  const own = meanIn(BASE.x, BASE.y, SCALE_RANGE_NM);
  const k = target !== null && own ? target / own : 1;
  return { x: BASE.x, y: BASE.y.map((v) => (v === null ? null : v * k)), scaled: k !== 1 };
}
