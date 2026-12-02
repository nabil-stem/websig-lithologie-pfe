import { useEffect, useRef } from "react";

/** True while the user types in a field: shortcuts must never steal those keys. */
export const isTyping = (target: EventTarget | null) =>
  target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));

/** Digit 1–9 from the physical key (e.code), so it works on AZERTY without Shift. */
export function digitOf(e: KeyboardEvent): number | null {
  const m = /^(?:Digit|Numpad)([1-9])$/.exec(e.code);
  return m ? Number(m[1]) : null;
}

export const isPrimary = (e: KeyboardEvent) => e.ctrlKey || e.metaKey;

/**
 * Document-level keydown listener that always calls the latest handler and ignores keys typed
 * in form fields. The handler returns true when it consumed the key (default action prevented).
 */
export function useKeydown(handler: (e: KeyboardEvent) => boolean | void, enabled = true) {
  const latest = useRef(handler);
  latest.current = handler;
  useEffect(() => {
    if (!enabled) return;
    const listener = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.repeat || isTyping(e.target)) return;
      if (latest.current(e) === true) e.preventDefault();
    };
    document.addEventListener("keydown", listener);
    return () => document.removeEventListener("keydown", listener);
  }, [enabled]);
}

/** Reference list shown by the « ? » help dialog (single source for the documentation). */
export const SHORTCUTS: { section: string; items: [string[], string][] }[] = [
  { section: "Partout", items: [
    [["Alt", "1"], "Onglet Données"],
    [["Alt", "2"], "Onglet Recalage"],
    [["Alt", "3"], "Onglet Annotation"],
    [["Alt", "4"], "Onglet Démélange"],
    [["?"], "Afficher ou masquer cette aide"],
  ] },
  { section: "Données : emprise", items: [
    [["R"], "Dessiner un rectangle (Échap annule)"],
    [["P"], "Dessiner un polygone"],
    [["Échap"], "Polygone : terminer (annuler s'il a moins de 3 sommets)"],
    [["Entrée"], "Polygone : terminer"],
    [["Ctrl", "Z"], "Polygone : retirer le dernier sommet (ou Retour arrière)"],
    [["Suppr"], "Polygone : annuler le dessin"],
  ] },
  { section: "Recalage", items: [
    [["Ctrl", "Entrée"], "Lancer le recalage ou préparer le cube EMIT seul"],
  ] },
  { section: "Annotation", items: [
    [["I"], "Mode Inspecter (spectre du pixel cliqué)"],
    [["G"], "Mode Placer des graines"],
    [["1", "…", "9"], "Choisir la classe active (ordre de la palette)"],
    [["Ctrl", "Z"], "Retirer la dernière graine"],
    [["Ctrl", "Entrée"], "Lancer la propagation"],
  ] },
  { section: "Démélange", items: [
    [["Ctrl", "Entrée"], "Lancer le démélange sur le cube actif"],
  ] },
];
