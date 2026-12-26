import { CSSProperties, ReactNode, useEffect, useMemo, useRef, useState } from "react";

// Show-night flourishes shared by every screen. Each one is decoration only: it never blocks a tap
// for long and collapses to a static frame when the system asks for reduced motion.

export const FX_COLORS = ["#d93855", "#4a9cc4", "#8fcbe8", "#e2b445", "#ffffff"];
const COUNTDOWN_STEP_MS = 800;
const SPARK_LIFE_MS = 700;
const SPARKS = 12;

export const reducedMotion = () => typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** Paper confetti falling across the parent; remount (new `key`) to throw it again. */
export function Confetti({ count = 90, colors = FX_COLORS, durationMs = 2800 }: { count?: number; colors?: string[]; durationMs?: number }) {
  const pieces = useMemo(() => Array.from({ length: count }, (_, i) => ({
    x: Math.random() * 100, dx: (Math.random() - 0.5) * 30, delay: Math.random() * 0.7,
    rot: Math.random() * 900 - 450, c: colors[i % colors.length], w: 6 + Math.random() * 7, shape: i % 3,
  })), [count]);
  if (reducedMotion()) return null;
  return (
    <div className="fx-confetti" aria-hidden="true">
      {pieces.map((p, i) => (
        <i key={i} className={`s${p.shape}`} style={{ "--x": `${p.x}%`, "--dx": `${p.dx}vw`, "--d": `${p.delay}s`, "--r": `${p.rot}deg`,
          "--c": p.c, "--w": `${p.w}px`, "--t": `${durationMs}ms` } as CSSProperties} />
      ))}
    </div>
  );
}

/** A number that rolls up to `to` (ease-out), e.g. a hiding time on the results board. */
export function CountUp({ to, format = (n) => String(Math.round(n)), ms = 1400, delay = 0 }:
  { to: number; format?: (n: number) => string; ms?: number; delay?: number }) {
  const [v, setV] = useState(() => (reducedMotion() ? to : 0));
  useEffect(() => {
    if (reducedMotion()) { setV(to); return; }
    let raf = 0;
    const start = performance.now() + delay;
    const step = (now: number) => {
      const k = Math.min(1, Math.max(0, (now - start) / ms));
      setV(to * (1 - Math.pow(1 - k, 3)));
      if (k < 1) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [to, ms, delay]);
  return <>{format(v)}</>;
}

/** A card that leans toward the pointer, with a glare that follows it. */
export function Tilt({ children, className = "", max = 14, style, onClick }:
  { children: ReactNode; className?: string; max?: number; style?: CSSProperties; onClick?: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  const move = (e: React.PointerEvent) => {
    const el = ref.current;
    if (!el || reducedMotion()) return;
    const b = el.getBoundingClientRect();
    const px = (e.clientX - b.left) / b.width, py = (e.clientY - b.top) / b.height;
    el.style.setProperty("--rx", `${(0.5 - py) * max}deg`);
    el.style.setProperty("--ry", `${(px - 0.5) * max}deg`);
    el.style.setProperty("--mx", `${px * 100}%`);
    el.style.setProperty("--my", `${py * 100}%`);
  };
  const leave = () => {
    ref.current?.style.setProperty("--rx", "0deg");
    ref.current?.style.setProperty("--ry", "0deg");
  };
  return (
    <div ref={ref} className={`fx-tilt ${className}`} style={style} onPointerMove={move} onPointerLeave={leave} onClick={onClick}>
      {children}<i className="fx-tilt-shine" aria-hidden="true" />
    </div>
  );
}

/** Slowly turning light rays behind a hero element. */
export function Rays({ className = "" }: { className?: string }) {
  return <div className={`fx-rays ${className}`} aria-hidden="true" />;
}

export type Stamp = { id: number; text: string; tone: "red" | "blue" | "gold" | "ink"; sub?: string };

/** Rubber-stamp words that slam onto the screen and fade; taps pass straight through. */
export function StampLayer({ stamps }: { stamps: Stamp[] }) {
  return (
    <div className="fx-stamps" aria-live="polite">
      {stamps.map((s) => <div key={s.id} className={`fx-stamp tone-${s.tone}`}><b>{s.text}</b>{s.sub && <span>{s.sub}</span>}</div>)}
    </div>
  );
}

export function useStamps(lifeMs = 1800) {
  const [stamps, setStamps] = useState<Stamp[]>([]);
  const next = useRef(0);
  const push = (s: Omit<Stamp, "id">) => {
    const id = ++next.current;
    setStamps((cur) => [...cur.slice(-2), { ...s, id }]);
    window.setTimeout(() => setStamps((cur) => cur.filter((x) => x.id !== id)), lifeMs);
  };
  return { stamps, push };
}

/** A ring of sparks bursting from an element, e.g. the button just pressed. */
export function sparkAt(el: Element | null, color = "#e2b445") {
  if (!el || reducedMotion()) return;
  const b = el.getBoundingClientRect();
  const host = document.createElement("div");
  host.className = "fx-spark";
  host.style.left = `${b.left + b.width / 2}px`;
  host.style.top = `${b.top + b.height / 2}px`;
  host.style.setProperty("--c", color);
  for (let i = 0; i < SPARKS; i++) {
    const s = document.createElement("i");
    s.style.setProperty("--a", `${(360 / SPARKS) * i}deg`);
    host.appendChild(s);
  }
  document.body.appendChild(host);
  window.setTimeout(() => host.remove(), SPARK_LIFE_MS);
}

/** 3, 2, 1, GO. */
export function Countdown({ from = 3, onDone }: { from?: number; onDone?: () => void }) {
  const [n, setN] = useState(from);
  useEffect(() => {
    if (n < 0) { onDone?.(); return; }
    const t = window.setTimeout(() => setN(n - 1), COUNTDOWN_STEP_MS);
    return () => clearTimeout(t);
  }, [n]);
  if (n < 0) return null;
  return <div className="fx-countdown" aria-live="assertive"><b key={n}>{n === 0 ? "GO" : n}</b></div>;
}

/** Letters that drop in one after another. */
export function DropLetters({ text, className = "", step = 0.05 }: { text: string; className?: string; step?: number }) {
  return (
    <span className={`fx-drop ${className}`} aria-label={text}>
      {[...text].map((ch, i) => <span key={i} aria-hidden="true" style={{ animationDelay: `${i * step}s` }}>{ch === " " ? "\u00a0" : ch}</span>)}
    </span>
  );
}
