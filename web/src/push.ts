import { Session, api } from "./api";

/**
 * "on": this device gets lock-screen notifications for the lobby. "install": an iPhone or iPad,
 * where Safari only allows push for an app added to the Home Screen. "denied": blocked in the
 * browser's site settings. "unsupported": no push in this browser.
 */
export type PushState = "on" | "off" | "install" | "denied" | "unsupported";

const isIos = () => /iPhone|iPad|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const installed = () => matchMedia("(display-mode: standalone)").matches || (navigator as any).standalone === true;

function keyBytes(b64url: string): ArrayBuffer {
  const raw = atob(b64url.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (b64url.length % 4)) % 4));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0)).buffer;
}

async function registration(): Promise<ServiceWorkerRegistration | null> {
  if (!("serviceWorker" in navigator)) return null;
  return (await navigator.serviceWorker.getRegistration()) || null;
}

export async function pushState(): Promise<PushState> {
  if (isIos() && !installed()) return "install";
  if (!("PushManager" in window) || !("Notification" in window) || !("serviceWorker" in navigator)) return "unsupported";
  if (Notification.permission === "denied") return "denied";
  const reg = await registration();
  return (await reg?.pushManager.getSubscription()) ? "on" : "off";
}

/** Must run from a tap: browsers only show the permission prompt for a user gesture. */
export async function enablePush(session: Session): Promise<PushState> {
  if ((await Notification.requestPermission()) !== "granted") return "denied";
  const reg = await navigator.serviceWorker.ready;
  const { key } = await api("/api/push/key");
  const sub = await reg.pushManager.getSubscription()
    || await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(key) });
  const json = sub.toJSON();
  await api(`/api/lobbies/${session.lobby}/push`, { token: session.token, endpoint: sub.endpoint, p256dh: json.keys?.p256dh, auth: json.keys?.auth });
  return "on";
}

export async function disablePush(session: Session): Promise<PushState> {
  const sub = await (await registration())?.pushManager.getSubscription();
  if (sub) {
    await api(`/api/lobbies/${session.lobby}/push/remove`, { token: session.token, endpoint: sub.endpoint }).catch(() => {});
    await sub.unsubscribe();
  }
  return "off";
}
