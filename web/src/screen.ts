import type { Tool } from "./MapView";

/**
 * What the game screen is showing: which panel, how high the phone sheet sits, which map tool is
 * armed, the thermometer arrow being aimed, and which full-screen overlay is up.
 *
 * These change together (opening a panel drops the tool; a tool that ends drops its arrow), so
 * they live in one reducer: every way in goes through the same rules instead of each button
 * remembering which other pieces to reset.
 */
export type Heading = { start: number[]; end: number[]; radius: number; rev: number } | null;
export type Overlay = "times" | "results" | "cork" | "intro" | null;
export type Role = "hider" | "seeker" | "spectator";

export type ScreenState = {
  panel: string | null;
  sheetLow: boolean;
  tool: Tool;
  heading: Heading;
  overlay: Overlay;
  menuEpoch: number;      // bumped to close every open menu (a map tap, Escape)
};

export type ScreenAction =
  | { type: "openPanel"; panel: string | null }
  | { type: "togglePanel"; panel: string }
  | { type: "sheet"; low: boolean }
  | { type: "toggleSheet" }
  | { type: "setTool"; tool: Tool }
  | { type: "pickTool"; tool: Tool }
  | { type: "exitTool" }
  | { type: "heading"; heading: Heading }
  | { type: "aim"; end: number[] }
  | { type: "toggleOverlay"; overlay: Exclude<Overlay, null> }
  | { type: "showOverlay"; overlay: Exclude<Overlay, null> }
  | { type: "closeOverlay"; overlay?: Overlay }
  | { type: "dismissMenus" }
  | { type: "escape" }
  | { type: "seatChanged"; role: Role; seeking: boolean }
  | { type: "moveStarted"; freeAnchor: boolean; narrow: boolean };

export const initialScreen: ScreenState = { panel: "team", sheetLow: false, tool: null, heading: null, overlay: null, menuEpoch: 0 };

/** The panel a player lands on when their seat or the round phase changes. */
export function homePanel(role: Role, seeking: boolean): string {
  if (role === "seeker" && seeking) return "ask";
  if (role === "hider" && seeking) return "answer";
  return "team";
}

const withoutTool = (s: ScreenState): ScreenState => ({ ...s, tool: null, heading: null });

export function screenReducer(s: ScreenState, a: ScreenAction): ScreenState {
  switch (a.type) {
    case "openPanel":
      return { ...withoutTool(s), panel: a.panel, sheetLow: false };
    case "togglePanel":
      return screenReducer({ ...s, overlay: null }, { type: "openPanel", panel: s.panel === a.panel ? null : a.panel });
    case "sheet":
      return { ...s, sheetLow: a.low };
    case "toggleSheet":
      return { ...s, sheetLow: !s.sheetLow };
    case "setTool":
      // the arrow belongs to the thermometer aim; any other tool (or none) retires it
      return a.tool === "thermo-aim" ? { ...s, tool: a.tool } : { ...s, tool: a.tool, heading: s.tool === "thermo-aim" ? null : s.heading };
    case "pickTool":
      return screenReducer(s, { type: "setTool", tool: s.tool === a.tool ? null : a.tool });
    case "exitTool":
      return withoutTool(s);
    case "heading":
      return { ...s, heading: a.heading };
    case "aim":
      return s.heading ? { ...s, heading: { ...s.heading, end: a.end } } : s;
    case "toggleOverlay":
      return { ...s, overlay: s.overlay === a.overlay ? null : a.overlay };
    case "showOverlay":
      return { ...s, overlay: a.overlay };
    case "closeOverlay":
      return a.overlay === undefined || s.overlay === a.overlay ? { ...s, overlay: null } : s;
    case "dismissMenus":
      return { ...s, menuEpoch: s.menuEpoch + 1 };
    case "escape":
      // the topmost layer first: overlay, then the armed tool, then any open menu
      if (s.overlay) return { ...s, overlay: null };
      if (s.tool) return withoutTool(s);
      return { ...s, menuEpoch: s.menuEpoch + 1 };
    case "seatChanged":
      return { ...withoutTool(s), panel: homePanel(a.role, a.seeking), sheetLow: false };
    case "moveStarted":
      // a Move only ends when the hider commits a new zone: go straight to picking one, map visible
      return { ...s, panel: "team", tool: a.freeAnchor ? "anchor" : "station", heading: null, sheetLow: a.narrow };
  }
}
