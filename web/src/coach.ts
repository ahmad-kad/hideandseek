/** One plain sentence for what this player should do right now, and the button that does it. */
export type Move = { text: string; go?: { label: string; panel?: "ask" | "answer" | "team" | "curses" | "cards"; tool?: "position"; gps?: boolean; results?: boolean } };

const ASK = { label: "Ask a question", panel: "ask" } as const;
const MOVE = { label: "Tap where I am", tool: "position" } as const;

export function nextMove(view: any, role: string, myPos: number[] | null): Move {
  const r = view.round;
  if (view.phase === "finished") return { text: "The game is over. Longest time hidden wins.", go: { label: "See results", results: true } };
  if (!r) return { text: "The next round is about to start." };
  if (r.state === "over") return { text: "That round is over. The teams swap roles and the next one starts soon." };
  if (role === "hider") return hiderMove(view, r);
  if (role === "seeker") return seekerMove(view, r, myPos);
  return { text: "You're watching. The shaded part of the map is where the hider can't be." };
}

function hiderMove(view: any, r: any): Move {
  const zone = view.free_anchor ? "spot" : "station";
  if (r.state === "hiding") return r.commit
    ? { text: `Good. Now go there, and find a hiding place inside your circle before the time runs out.` }
    : { text: `You're hiding. Pick the ${zone} you'll hide near.`, go: { label: `Pick a ${zone}`, panel: "team" } };
  if (r.asks.some((a: any) => a.status === "open")) return { text: "The seekers asked you something.", go: { label: "Answer it", panel: "answer" } };
  if (r.endgame) return { text: "They're in your zone. Stay exactly where you are. When someone spots you, tell the game.", go: { label: "They found me", panel: "team" } };
  return { text: "Stay inside your circle and wait for questions. Each answer earns you cards.", go: { label: "My cards", panel: "cards" } };
}

function seekerMove(view: any, r: any, myPos: number[] | null): Move {
  if (r.state === "hiding") return { text: "The hider is getting away. Wait for the timer to end, then start asking questions." };
  if (r.clock?.[view.me?.team]?.ended) return { text: "Your hunt is over. Wait for the next round." };
  if (r.paused) return { text: "The clock is paused. Wait for it to start again." };
  if (r.endgame) return { text: view.sandbox ? "You're in the hider's zone! Stay here a moment while you look around." : "You're in the hider's zone! Look around: they can't move now." };
  if (r.lock_open) return { text: "Question sent. The answer is on its way." };
  if (r.blocked) return { text: "The hider played a curse on you. Do what it says to ask again.", go: { label: "See the curse", panel: "curses" } };
  if (!myPos) return { text: "First, show the game where you are.", go: MOVE };
  const region = Object.values<any>(r.regions || {})[0];
  if (region && region.area_km2 <= SMALL_ZONES * Math.PI * (view.zone_radius / 1000) ** 2) return {
    text: `Almost there! The hider is in the small area left on the map. ${view.sandbox ? "Go there by tapping it on the map." : "Go there and look for them."}`, go: MOVE };
  if (!r.asks.some((a: any) => a.status === "answered")) return { text: "Ask your first question. Radar is a good start: “Is the hider within 5 miles of me?”", go: ASK };
  return { text: "The shaded part of the map is ruled out. Move towards what's left, then ask again.", go: view.sandbox ? MOVE : ASK };
}

const SMALL_ZONES = 3;      // hiding circles' worth of map left; the bots go and search at the same point
