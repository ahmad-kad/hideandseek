import { useEffect, useMemo, useState } from "react";
import qrcode from "qrcode-generator";
import { api } from "../api";
import { inviteUrl, isLoopback } from "../invite";
import { Seg } from "./ui";

type Link = { where: string; url: string };
const QUIET_ZONE = 2;      // blank modules a scanner needs around the code

function QrCode({ text }: { text: string }) {
  const { path, size } = useMemo(() => {
    const qr = qrcode(0, "M");
    qr.addData(text);
    qr.make();
    const n = qr.getModuleCount();
    let d = "";
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (qr.isDark(y, x)) d += `M${x} ${y}h1v1h-1z`;
    return { path: d, size: n };
  }, [text]);
  return (
    <svg className="qr" role="img" aria-label="QR code for the invite link" shapeRendering="crispEdges"
         viewBox={`${-QUIET_ZONE} ${-QUIET_ZONE} ${size + 2 * QUIET_ZONE} ${size + 2 * QUIET_ZONE}`}><path d={path} /></svg>
  );
}

type Share = { available: boolean; state: "off" | "starting" | "on" | "failed"; error: string | null };

/** Host computer only: a link that works from anywhere, on or off. */
function ShareAnywhere({ onChange }: { onChange: () => void }) {
  const [share, setShare] = useState<Share | null>(null);
  const state = share?.state;
  useEffect(() => { api("/api/share").then(setShare).catch(() => { /* not the host computer */ }); }, []);
  useEffect(() => {
    onChange();
    if (state !== "starting") return;
    const t = window.setInterval(() => api("/api/share").then(setShare).catch(() => {}), 1500);
    return () => window.clearInterval(t);
  }, [state]);
  if (!share?.available) return null;
  const set = (method: string) => api("/api/share", undefined, method).then(setShare).catch(() => {});
  if (state === "on") return <div className="row"><span className="small">The “Anywhere” link works until you close the game.</span><button className="chip" onClick={() => set("DELETE")}>Stop sharing</button></div>;
  return (
    <div className="stack">
      <div><button className="primary" disabled={state === "starting"} onClick={() => set("POST")}>
        {state === "starting" ? "Making your link…" : "Let friends join from anywhere"}</button></div>
      <span className="small muted">{state === "starting" ? "The first time takes up to a minute." : state === "failed" ? share.error
        : "Makes a free link through Cloudflare, so friends don't need your Wi-Fi. Anyone with the link can open the game."}</span>
    </div>
  );
}

/** The link friends open, as a QR code and as text. The server knows the addresses; a guest reuses the one they came by. */
export function Invite({ code, lobbyName, toast }: { code: string; lobbyName: string; toast: any }) {
  const [links, setLinks] = useState<Link[]>([]);
  const [where, setWhere] = useState("");
  const load = () => { api("/api/invite-links").then(setLinks).catch(() => {}); };
  useEffect(() => {
    load();
    const t = window.setInterval(load, 10000);       // a share link comes and goes while the game runs
    return () => window.clearInterval(t);
  }, []);
  const known = links.some((l) => l.url === location.origin) || isLoopback(location.hostname)
    ? links : [...links, { where: "This address", url: location.origin }];
  const link = known.find((l) => l.where === where) || known[0];
  if (!link) return <div className="panel stack"><span className="eyebrow">Invite friends</span><span className="small">This computer isn't on a network friends can reach.</span><ShareAnywhere onChange={load} /></div>;

  const url = inviteUrl(link.url, code);
  const copy = () => navigator.clipboard ? navigator.clipboard.writeText(url).then(() => toast.ok("Invite link copied"), toast.error)
    : toast.error("This browser can't copy here. Press and hold the link instead.");
  const share = () => navigator.share({ title: lobbyName, text: `Join ${lobbyName}`, url }).catch(() => { /* closed the sheet */ });
  return (
    <div className="panel invite">
      <QrCode text={url} />
      <div className="stack">
        <span className="eyebrow">Invite friends</span>
        {known.length > 1 && <Seg value={link.where} options={known.map((l) => [l.where, l.where])} onChange={setWhere} />}
        <a className="invite-url" href={url}>{url}</a>
        <div className="row">
          <button onClick={copy}>Copy link</button>
          {"share" in navigator && <button onClick={share}>Share…</button>}
        </div>
        <span className="small muted">Friends scan the square with their phone camera, or open the link.{link.url.startsWith("http:") && ` This one only works on ${link.where === "Tailscale" ? "your Tailscale network" : "the same Wi-Fi"}, and can't use live GPS or lock-screen alerts.`}</span>
        <ShareAnywhere onChange={load} />
      </div>
    </div>
  );
}
