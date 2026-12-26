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

/** The link friends open, as a QR code and as text. The server knows the addresses; a guest reuses the one they came by. */
export function Invite({ code, lobbyName, toast }: { code: string; lobbyName: string; toast: any }) {
  const [links, setLinks] = useState<Link[]>([]);
  const [where, setWhere] = useState("");
  useEffect(() => {
    const load = () => api("/api/invite-links").then(setLinks).catch(() => {});
    load();
    const t = window.setInterval(load, 10000);       // a share link appears a few seconds after the server starts
    return () => window.clearInterval(t);
  }, []);
  const known = links.some((l) => l.url === location.origin) || isLoopback(location.hostname)
    ? links : [...links, { where: "This address", url: location.origin }];
  const link = known.find((l) => l.where === where) || known[0];
  if (!link) return <div className="panel small">Friends can't reach this address. Connect this computer to Wi-Fi, or restart with <code>python3 start.py --share</code>.</div>;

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
        {link.url.startsWith("http:") && <span className="small muted">Works on {link.where === "Tailscale" ? "your Tailscale network" : "the same network"} only. Live GPS and lock-screen alerts need the https link from <code>start.py --share</code>.</span>}
      </div>
    </div>
  );
}
