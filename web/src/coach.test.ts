import { describe, expect, it } from "vitest";
import { nextMove } from "./coach";

const view = (round: any, extra = {}) => ({ phase: "playing", me: { team: "r" }, zone_radius: 400, sandbox: true, ...extra,
  round: round && { state: "seeking", asks: [], regions: { a: { area_km2: 500 } }, clock: { r: {} }, ...round } });
const here = [0, 0];

describe("nextMove", () => {
  it("walks a seeker from the wait to the find", () => {
    expect(nextMove(view({ state: "hiding" }), "seeker", here).text).toMatch(/Wait for the timer/);
    expect(nextMove(view({}), "seeker", null).go?.tool).toBe("position");
    expect(nextMove(view({}), "seeker", here)).toMatchObject({ text: expect.stringMatching(/first question/), go: { panel: "ask" } });
    expect(nextMove(view({ lock_open: true }), "seeker", here).text).toMatch(/on its way/);
    expect(nextMove(view({ asks: [{ status: "answered" }] }), "seeker", here).text).toMatch(/shaded/);
    expect(nextMove(view({ regions: { a: { area_km2: 1 } } }), "seeker", here).text).toMatch(/Almost there/);
    expect(nextMove(view({ endgame: true }), "seeker", here).text).toMatch(/hider's zone/);
  });
  it("sends a cursed seeker to the curse", () => {
    expect(nextMove(view({ blocked: "Curse" }), "seeker", here).go?.panel).toBe("curses");
  });
  it("walks a hider from picking a station to being found", () => {
    expect(nextMove(view({ state: "hiding" }), "hider", here).go?.panel).toBe("team");
    expect(nextMove(view({ state: "hiding", commit: {} }), "hider", here).text).toMatch(/hiding place/);
    expect(nextMove(view({ asks: [{ status: "open" }] }), "hider", here).go?.panel).toBe("answer");
    expect(nextMove(view({ endgame: true }), "hider", here).go?.label).toMatch(/found me/);
  });
  it("has something to say between rounds, to watchers and at the end", () => {
    for (const v of [view(null), view({ state: "over" })]) expect(nextMove(v, "seeker", here).text).toBeTruthy();
    expect(nextMove(view({}), "spectator", null).text).toMatch(/watching/);
    expect(nextMove(view({}, { phase: "finished" }), "seeker", here).go?.results).toBe(true);
  });
});
