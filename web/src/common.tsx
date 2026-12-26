import { useEffect, useState } from "react";

export function LineBadge({ team, size = 26 }: { team: any; size?: number }) {
  if (!team) return null;
  return (
    <span className={`line-badge ${team.shape}`} style={{ ["--c" as any]: team.color, width: size, height: size }}
          title={team.name} aria-label={team.name}>
      <span>{team.letter}</span>
    </span>
  );
}

export function Wordmark({ size = 44 }: { size?: number }) {
  return <span className="hs-mark" style={{ fontSize: size }} aria-label="Hide X Hunt">HIDE<span className="hxh-x" aria-hidden="true">×</span>HUNT</span>;
}

/** Big title cards in the style of the show's leaderboard and round intros. */
export function ShowBoard({ sub, onClose, children }: { sub: string; onClose: () => void; children: React.ReactNode }) {
  return (
    <div className="showboard" role="dialog" aria-label={sub} onClick={onClose}>
      <header className="sb-head"><Wordmark /><div className="sb-sub">{sub}</div></header>
      <div className="sb-body" onClick={(e) => e.stopPropagation()}>{children}</div>
      <span className="sb-hint">Tap anywhere to close</span>
    </div>
  );
}

export function TeamFace({ team, size = 84 }: { team: any; size?: number }) {
  if (!team) return null;
  return <span className="team-face" style={{ ["--c" as any]: team.color, width: size, height: size }}><span>{team.letter}</span></span>;
}

export function useToast() {
  const [msg, setMsg] = useState<{ text: string; ok?: boolean } | null>(null);
  useEffect(() => { if (!msg) return; const t = setTimeout(() => setMsg(null), 3600); return () => clearTimeout(t); }, [msg]);
  const node = msg ? <div className={`toast ${msg.ok ? "ok" : ""}`} role="status">{msg.text}</div> : null;
  return { node, error: (e: unknown) => setMsg({ text: e instanceof Error ? e.message : String(e) }), ok: (text: string) => setMsg({ text, ok: true }) };
}

export function Compass() {
  return (
    <svg className="compass" viewBox="0 0 64 64" aria-hidden="true">
      <circle cx="32" cy="32" r="29" fill="rgba(226, 232, 238, .85)" stroke="#1e2a3a" strokeWidth="1.5" />
      <circle cx="32" cy="32" r="24" fill="none" stroke="#1e2a3a" strokeWidth=".6" strokeDasharray="1.5 2.5" />
      <path d="M32 6 L37 32 L32 58 L27 32 Z" fill="#1e2a3a" />
      <path d="M32 6 L37 32 L27 32 Z" fill="#b02e4a" />
      <path d="M6 32 L32 28 L58 32 L32 36 Z" fill="#74859a" />
      <text x="32" y="15" textAnchor="middle" fontSize="7" fontWeight="700" fill="#e2e8ee" fontFamily="Overpass">N</text>
    </svg>
  );
}

export function Modal({ children, onClose, className = "" }: { children: React.ReactNode; onClose: () => void; className?: string }) {
  useEffect(() => { const k = (e: KeyboardEvent) => e.key === "Escape" && onClose(); window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k); }, [onClose]);
  return <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}><div className={`modal ${className}`} role="dialog">{children}</div></div>;
}
