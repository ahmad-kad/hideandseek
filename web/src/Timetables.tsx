import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { Icon } from "./icons";

const MODE_LABEL: Record<string, string> = { light_rail: "Light rail", train: "Train", subway: "Metro", bus: "Bus", ferry: "Ferry", other: "Other" };

function todayISO() { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10); }
function nowHM() { const d = new Date(); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; }

/** Full-page timetables: a departure board per station and a stop list per line. */
export default function Timetables({ mapId, onClose, initialStation }: { mapId: string; onClose?: () => void; initialStation?: string }) {
  const [info, setInfo] = useState<any>(null);
  const [q, setQ] = useState("");
  const [modes, setModes] = useState<string[]>([]);
  const [station, setStation] = useState<string | null>(initialStation || null);
  const [route, setRoute] = useState<string | null>(null);
  const [date, setDate] = useState(todayISO());
  const [at, setAt] = useState(nowHM());
  const [deps, setDeps] = useState<any[] | null>(null);
  const [table, setTable] = useState<any>(null);
  const [tab, setTab] = useState<"board" | "lines">("board");

  useEffect(() => { api(`/api/maps/${mapId}/transit`).then(setInfo).catch(() => setInfo({ available: false })); }, [mapId]);
  const allModes = useMemo(() => [...new Set<string>((info?.stations || []).flatMap((s: any) => s.modes))], [info]);
  useEffect(() => { if (info?.available && !modes.length) setModes(allModes.filter((m) => m !== "bus").length ? allModes.filter((m) => m !== "bus") : allModes); }, [info]);
  const byId = useMemo(() => Object.fromEntries((info?.stations || []).map((s: any) => [s.id, s])), [info]);
  const stations = (info?.stations || []).filter((s: any) => s.modes.some((m: string) => modes.includes(m)) && s.name.toLowerCase().includes(q.toLowerCase()))
    .sort((a: any, b: any) => a.name.localeCompare(b.name));
  const routes = (info?.routes || []).filter((r: any) => modes.includes(r.mode));

  useEffect(() => {
    if (!station) return;
    setDeps(null);
    api(`/api/maps/${mapId}/departures?station=${encodeURIComponent(station)}&date=${date}&at=${at}&limit=30`).then(setDeps).catch(() => setDeps([]));
  }, [station, date, at]);
  useEffect(() => {
    if (!route) return;
    setTable(null);
    api(`/api/maps/${mapId}/routes/${encodeURIComponent(route)}?date=${date}`).then(setTable).catch(() => setTable(null));
  }, [route, date]);

  if (!info) return <div className="tt"><p className="muted">Loading timetables…</p></div>;
  if (!info.available) return (
    <div className="tt"><TTHead onClose={onClose} /><p className="muted">This map has no timetables. Maps built from official GTFS feeds (like Silicon Valley) include them.</p></div>
  );
  return (
    <div className="tt">
      <TTHead onClose={onClose} />
      <div className="row tt-controls">
        <div className="seg">{[["board", "Departures"], ["lines", "Lines"]].map(([k, l]) => <button key={k} className={tab === k ? "on" : ""} onClick={() => setTab(k as any)}>{l}</button>)}</div>
        <div className="btn-grid">{allModes.map((m) => (
          <button key={m} className={`chip ${modes.includes(m) ? "on" : ""}`} onClick={() => setModes(modes.includes(m) ? modes.filter((x) => x !== m) : [...modes, m])}>{MODE_LABEL[m] || m}</button>))}</div>
        <label className="field inline">Date<input type="date" value={date} onChange={(e) => setDate(e.target.value)} /></label>
        {tab === "board" && <label className="field inline">From<input type="time" value={at} onChange={(e) => setAt(e.target.value)} /></label>}
        <button className="chip" onClick={() => { setDate(todayISO()); setAt(nowHM()); }}>Now</button>
      </div>
      <div className="small muted">Service in this data: {fmtYmd(info.service_from)} to {fmtYmd(info.service_to)}. Scheduled times only; no live delays.</div>

      {tab === "board" ? (
        <div className="tt-grid">
          <div className="tt-list">
            <input placeholder="Search stations" value={q} onChange={(e) => setQ(e.target.value)} />
            <div className="tt-scroll">
              {stations.map((s: any) => (
                <button key={s.id} className={`tt-item ${station === s.id ? "on" : ""}`} onClick={() => setStation(s.id)}>
                  <span className="grow">{s.name}</span><span className="small muted">{s.modes.map((m: string) => MODE_LABEL[m]?.[0] || "?").join("")}</span>
                </button>
              ))}
              {!stations.length && <div className="small muted">No stations match.</div>}
            </div>
          </div>
          <div className="board tt-board">
            <div className="board-head"><span>{station ? byId[station]?.name : "Pick a station"}</span><span>{date} · from {at}</span></div>
            {station && deps === null && <div className="board-row"><span /><span className="who">Loading…</span><span /><span /></div>}
            {station && deps?.length === 0 && <div className="board-row"><span /><span className="who">No more departures scheduled</span><span /><span /></div>}
            {deps?.map((d, i) => (
              <div className="board-row tt-row" key={i}>
                <span className="flap">{d.time}</span>
                <span><span className="tt-line" style={{ background: d.color || "#555" }}>{d.line}</span></span>
                <span className="who">to {d.headsign || "—"}</span>
                <span className="small" style={{ color: "rgba(209, 220, 232, .6)" }}>{MODE_LABEL[d.mode] || d.mode}</span>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="tt-grid">
          <div className="tt-list">
            <div className="tt-scroll">
              {routes.map((r: any) => (
                <button key={r.id} className={`tt-item ${route === r.id ? "on" : ""}`} onClick={() => setRoute(r.id)}>
                  <span className="tt-line" style={{ background: r.color || "#555" }}>{r.name}</span>
                  <span className="grow small">{r.long_name}</span><span className="small muted">{MODE_LABEL[r.mode]}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="panel tt-table">
            {!table && <span className="muted">Pick a line.</span>}
            {table && (
              <>
                <h3><span className="tt-line" style={{ background: table.color || "#555" }}>{table.name}</span> {table.long_name}</h3>
                <table className="tt-t">
                  <thead><tr><th>Stop</th><th>First</th><th>Last</th><th>Trips</th><th>Every</th></tr></thead>
                  <tbody>
                    {table.stops.map((s: any, i: number) => (
                      <tr key={i} onClick={() => { setStation(s.station); setTab("board"); }} className="click">
                        <td><span className="tt-dot" style={{ borderColor: table.color || "#555" }} />{byId[s.station]?.name || s.station}</td>
                        <td className="mono">{s.first || "—"}</td><td className="mono">{s.last || "—"}</td><td className="mono">{s.trips}</td>
                        <td className="mono">{s.typical_gap_min ? `${s.typical_gap_min} min` : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <div className="small muted">Tap a stop to see its departure board. Times are for both directions combined.</div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function TTHead({ onClose }: { onClose?: () => void }) {
  return (
    <div className="row" style={{ alignItems: "center" }}>
      <h1 className="page-title grow">Timetables</h1>
      {onClose && <button className="icon-btn" onClick={onClose} aria-label="Close">{Icon.close}</button>}
    </div>
  );
}
function fmtYmd(s: string) { return s ? `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}` : "?"; }
