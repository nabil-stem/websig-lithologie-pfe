import { ApiError, type LithologyPreset } from "../../api/client";

export function classColor(name: string, presets: LithologyPreset[]): string {
  const preset = presets.find((p) => p.name === name);
  if (preset && /^#[0-9a-f]{6}$/i.test(preset.color)) return preset.color;
  let hash = 0;
  for (const char of name) hash = (hash * 31 + char.charCodeAt(0)) | 0;
  return `hsl(${((hash % 360) + 360) % 360}, 65%, 60%)`;
}

/** Only human-readable server details belong in the UI. Never render a traceback or JSON. */
export function readableDetail(value: string | null | undefined, fallback: string): string {
  return value && value.length < 600 && !/Traceback|Error:|Exception|\{|\}|<html|\n\s*File |Unprocessable (Entity|Content)|Bad Request|Internal Server Error|Failed to fetch|NetworkError/i.test(value)
    ? value : fallback;
}

export function annotationError(error: unknown, fallback: string): string {
  if (error instanceof ApiError) {
    if (error.status === 422 || error.status === 400) return readableDetail(error.message, "Vérifiez les paramètres et les graines.");
    if (error.status === 404) return "La ressource demandée est indisponible. Vérifiez que le cube existe encore.";
  }
  return fallback;
}

export const formatNumber = (value: number, decimals = 0) =>
  value.toLocaleString("fr-FR", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
