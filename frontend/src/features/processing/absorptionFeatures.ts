// Mirror of backend/geocore/m4_segmentation/spectral_features.py (ADR-001). Display only.

export interface AbsorptionWindow {
  key: string;
  label: string;
  centerNm: number;
  fromNm: number;
  toNm: number;
  confidence: "high" | "medium" | "low";
}

export const ABSORPTION_WINDOWS: AbsorptionWindow[] = [
  { key: "fe3_900", label: "Fe³⁺ ~900", centerNm: 900, fromNm: 760, toNm: 1270, confidence: "high" },
  { key: "cfa_2150", label: "CFA ~2150 (faible)", centerNm: 2150, fromNm: 2110, toNm: 2180, confidence: "low" },
  { key: "aloh_2205", label: "Al-OH ~2205", centerNm: 2205, fromNm: 2120, toNm: 2250, confidence: "high" },
  { key: "sioh_2250", label: "Si-OH ~2250", centerNm: 2250, fromNm: 2180, toNm: 2290, confidence: "medium" },
  { key: "co3_2330", label: "CO₃ ~2330", centerNm: 2330, fromNm: 2250, toNm: 2400, confidence: "high" },
];

export const ATMOSPHERIC_GAPS_NM: [number, number][] = [
  [1340, 1450],
  [1790, 1960],
];
