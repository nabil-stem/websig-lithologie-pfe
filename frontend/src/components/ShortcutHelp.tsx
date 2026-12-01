import { useEffect, useRef } from "react";
import { SHORTCUTS } from "../shortcuts";

/** Keyboard-shortcut reference, opened with « ? » or the top-bar button; Échap or a click outside closes it. */
export function ShortcutHelp({ onClose }: { onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    closeRef.current?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" || e.key === "?") { e.preventDefault(); e.stopPropagation(); onClose(); }
    };
    // Capture phase: Échap closes the help before reaching a drawing session underneath.
    document.addEventListener("keydown", key, true);
    return () => { document.removeEventListener("keydown", key, true); previous?.focus?.(); };
  }, [onClose]);

  return (
    <div className="shortcut-backdrop" onClick={onClose}>
      <div className="shortcut-dialog" role="dialog" aria-modal="true" aria-labelledby="shortcut-title"
        onClick={(e) => e.stopPropagation()}>
        <div className="shortcut-head">
          <h2 id="shortcut-title">Raccourcis clavier</h2>
          <button ref={closeRef} type="button" className="btn btn--ghost" onClick={onClose}>Fermer</button>
        </div>
        <p className="muted small">Inactifs pendant la saisie dans un champ. Sur Mac, <kbd>Ctrl</kbd> = <kbd>⌘</kbd>.</p>
        <div className="shortcut-grid">
          {SHORTCUTS.map((group) => (
            <section key={group.section}>
              <h3>{group.section}</h3>
              <dl>
                {group.items.map(([keys, label]) => (
                  <div key={label} className="shortcut-row">
                    <dt>{keys.map((k, i) => <span key={i}>{i > 0 && k !== "…" && keys[i - 1] !== "…" ? "+" : ""}<kbd>{k}</kbd></span>)}</dt>
                    <dd>{label}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
        </div>
      </div>
    </div>
  );
}
