import { describe, expect, it } from "vitest";
import { ScreenAction, ScreenState, homePanel, initialScreen, screenReducer } from "./screen";

const run = (...actions: ScreenAction[]) => actions.reduce(screenReducer, initialScreen);
const arrow = { start: [0, 0], end: [1, 1], radius: 100, rev: 1 };

describe("panels", () => {
  it("opening a panel drops the tool and arrow and raises the sheet", () => {
    const s = run({ type: "setTool", tool: "thermo-aim" }, { type: "heading", heading: arrow }, { type: "sheet", low: true },
      { type: "openPanel", panel: "draw" });
    expect(s).toMatchObject({ panel: "draw", tool: null, heading: null, sheetLow: false });
  });

  it("the rail toggles a panel closed and closes any overlay", () => {
    const s = run({ type: "showOverlay", overlay: "results" }, { type: "togglePanel", panel: "team" });
    expect(s).toMatchObject({ panel: null, overlay: null });
  });

  it("lands each role on its home panel when the seat or phase changes", () => {
    expect(homePanel("seeker", true)).toBe("ask");
    expect(homePanel("hider", true)).toBe("answer");
    expect(homePanel("hider", false)).toBe("team");
    const s = run({ type: "pickTool", tool: "line" }, { type: "seatChanged", role: "seeker", seeking: true });
    expect(s).toMatchObject({ panel: "ask", tool: null });
  });
});

describe("tools", () => {
  it("picking the armed tool again disarms it", () => {
    expect(run({ type: "pickTool", tool: "measure" }).tool).toBe("measure");
    expect(run({ type: "pickTool", tool: "measure" }, { type: "pickTool", tool: "measure" }).tool).toBeNull();
  });

  it("the thermometer arrow goes when its aim tool is replaced or exited, and only then", () => {
    const aiming = run({ type: "setTool", tool: "thermo-aim" }, { type: "heading", heading: arrow });
    expect(screenReducer(aiming, { type: "setTool", tool: "preview-point" }).heading).toBeNull();
    expect(screenReducer(aiming, { type: "exitTool" }).heading).toBeNull();
    const kept = run({ type: "heading", heading: arrow }, { type: "setTool", tool: "pin" });
    expect(kept.heading).toEqual(arrow);
  });

  it("dragging the aim moves the arrow's end, and does nothing without an arrow", () => {
    const s = run({ type: "heading", heading: arrow }, { type: "aim", end: [5, 5] });
    expect(s.heading?.end).toEqual([5, 5]);
    expect(run({ type: "aim", end: [5, 5] }).heading).toBeNull();
  });

  it("a Move arms the pick tool for the zone type with the sheet lowered on phones", () => {
    expect(run({ type: "moveStarted", freeAnchor: false, narrow: true })).toMatchObject({ panel: "team", tool: "station", sheetLow: true });
    expect(run({ type: "moveStarted", freeAnchor: true, narrow: false })).toMatchObject({ tool: "anchor", sheetLow: false });
  });
});

describe("overlays and Escape", () => {
  it("only one overlay is ever up", () => {
    const s = run({ type: "toggleOverlay", overlay: "times" }, { type: "toggleOverlay", overlay: "cork" });
    expect(s.overlay).toBe("cork");
  });

  it("a timed close only closes the overlay it was set for", () => {
    const s = run({ type: "showOverlay", overlay: "intro" }, { type: "showOverlay", overlay: "results" },
      { type: "closeOverlay", overlay: "intro" });
    expect(s.overlay).toBe("results");
  });

  it("Escape peels layers from the top: overlay, then tool, then menus", () => {
    let s: ScreenState = run({ type: "pickTool", tool: "line" }, { type: "showOverlay", overlay: "times" });
    s = screenReducer(s, { type: "escape" });
    expect(s).toMatchObject({ overlay: null, tool: "line" });
    s = screenReducer(s, { type: "escape" });
    expect(s.tool).toBeNull();
    const epoch = s.menuEpoch;
    expect(screenReducer(s, { type: "escape" }).menuEpoch).toBe(epoch + 1);
  });
});
