/** Small shared pieces: cards, tiles, callouts, tooltips, and the table-view toggle every chart
 * carries so identity is never conveyed by colour alone.
 */
import { useEffect, useState, type ReactNode } from "react";

export function Card({
  title,
  description,
  children,
}: {
  title: string;
  description?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="card">
      <header>
        <h2>{title}</h2>
        {description ? <p>{description}</p> : null}
      </header>
      {children}
    </section>
  );
}

export function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="tile">
      <div className="label">{label}</div>
      <div className="value">{value}</div>
      {note ? <div className="note">{note}</div> : null}
    </div>
  );
}

export function Callout({ kind = "warn", children }: { kind?: "warn" | "info"; children: ReactNode }) {
  return <p className={kind === "info" ? "callout info" : "callout"}>{children}</p>;
}

/** A chart's accompanying table. Collapsed by default, always present: the accessibility channel
 * for anyone who cannot read the marks, and the fastest way to check a number against the docs.
 */
export function TableView({ label = "table view", children }: { label?: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="toggle-table" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? `hide ${label}` : `show ${label}`}
      </button>
      {open ? <div className="scroll" style={{ marginTop: 8 }}>{children}</div> : null}
    </>
  );
}

export interface TooltipState {
  x: number;
  y: number;
  title: string;
  rows: string[];
}

export function Tooltip({ state }: { state: TooltipState | null }) {
  if (!state) return null;
  // Flip to the other side near the right or bottom edge so the tooltip never leaves the viewport.
  const flipX = state.x > window.innerWidth - 280;
  const flipY = state.y > window.innerHeight - 140;
  return (
    <div
      className="tooltip"
      style={{
        left: flipX ? state.x - 268 : state.x + 14,
        top: flipY ? state.y - 110 : state.y + 14,
      }}
    >
      <div className="t-title">{state.title}</div>
      {state.rows.map((row) => (
        <div className="t-row" key={row}>
          {row}
        </div>
      ))}
    </div>
  );
}

/** Light/dark toggle. Dark mode is a selected set of steps, not an inverted light mode. */
export function ThemeToggle() {
  const [theme, setTheme] = useState<"light" | "dark" | "system">("system");
  useEffect(() => {
    const root = document.documentElement;
    if (theme === "system") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
  }, [theme]);
  return (
    <label style={{ fontSize: 12, color: "var(--text-secondary)" }}>
      theme{" "}
      <select value={theme} onChange={(e) => setTheme(e.target.value as typeof theme)}>
        <option value="system">system</option>
        <option value="light">light</option>
        <option value="dark">dark</option>
      </select>
    </label>
  );
}
