import { useCallback, useEffect, useState } from "react";
import type { Seed } from "../../api/client";

const STORAGE_KEY = "websig.seeds";

function isSeed(value: unknown): value is Seed {
  if (!value || typeof value !== "object") return false;
  const seed = value as Partial<Seed>;
  return typeof seed.lon === "number" && Number.isFinite(seed.lon) && Math.abs(seed.lon) <= 180
    && typeof seed.lat === "number" && Number.isFinite(seed.lat) && Math.abs(seed.lat) <= 90
    && typeof seed.class_name === "string" && seed.class_name.trim().length > 0
    && (seed.source === "click" || seed.source === "csv")
    && (seed.id == null || typeof seed.id === "string");
}

export function useSeeds() {
  const [seeds, setSeeds] = useState<Seed[]>(() => {
    try {
      const saved: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
      return Array.isArray(saved) ? saved.filter(isSeed) : [];
    } catch { return []; }
  });
  const [storageError, setStorageError] = useState<string | null>(null);
  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(seeds));
      setStorageError(null);
    } catch {
      setStorageError("Sauvegarde locale indisponible : exportez vos graines en CSV avant de fermer cette page.");
    }
  }, [seeds]);
  const append = useCallback((added: Seed[]) => setSeeds((current) => [...current, ...added]), []);
  const remove = useCallback((index: number) => setSeeds((current) => current.filter((_, i) => i !== index)), []);
  const clear = useCallback(() => setSeeds([]), []);
  return { seeds, append, remove, clear, storageError };
}
