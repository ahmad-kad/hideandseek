/** An invite is a link whose hash carries the lobby code, so the code never reaches a server log. */
export const inviteUrl = (base: string, code: string) => `${base}/#/join/${code}`;

/** The code in an invite link, or in whatever someone typed or pasted into the code box. */
export function codeFrom(text: string): string {
  const linked = text.match(/#\/join\/([a-z0-9]+)/i);
  return (linked ? linked[1] : text.replace(/[^a-z0-9]/gi, "")).slice(0, 8).toUpperCase();
}

export const isLoopback = (host: string) => ["localhost", "127.0.0.1", "[::1]"].includes(host);

/** What the lobby is waiting for, from this player's seat. */
export function nextStep(view: any, isHost: boolean): string {
  const empty = view.teams.filter((t: any) => !t.players.length);
  const myTeam = view.teams.find((t: any) => t.players.some((p: any) => p.id === view.me?.id));
  const isReady = (t: any) => t.approved && t.players.every((p: any) => p.ready);
  if (view.sandbox) {
    if (!isHost) return "Waiting for the host to start.";
    return empty.length ? "Press “Fill empty teams with bots”, then Start game." : "Ready. Press Start game.";
  }
  if (!myTeam) return "Join a team to begin.";
  if (!isReady(myTeam) && !myTeam.players.find((p: any) => p.id === view.me.id).ready) return "Press “I'm ready” when you are.";
  if (empty.length) return `Waiting for players on ${names(empty)}.${isHost ? " Or choose fewer teams." : ""}`;
  const waiting = view.teams.filter((t: any) => !isReady(t));
  if (waiting.length) return `Waiting for ${names(waiting)} to get ready.`;
  return isHost ? "Everyone is ready. Press Start game." : "Everyone is ready. Waiting for the host to start.";
}

const names = (teams: any[]) => teams.map((t) => t.name).join(", ");
