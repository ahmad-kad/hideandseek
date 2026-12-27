import { expect, it } from "vitest";
import { applyPatch } from "./api";

it("changes what a patch names and leaves the rest untouched", () => {
  const view = { phase: "playing", catalog: [1], round: { state: "hiding", regions: { a: { area: 1 }, b: { area: 2 } } } };
  const next = applyPatch(view, { view: { phase: "finished" }, round: { state: "seeking" }, regions: { a: { area: 9 } } });
  expect(next).toEqual({ phase: "finished", catalog: [1], round: { state: "seeking", regions: { a: { area: 9 }, b: { area: 2 } } } });
  expect(next.catalog).toBe(view.catalog);
  expect(next.round.regions.b).toBe(view.round.regions.b);
  expect(view.phase).toBe("playing");
});

it("keeps the same regions object when no map changed", () => {
  const view = { round: { regions: { a: {} } } };
  expect(applyPatch(view, { view: {}, round: {}, regions: {} }).round.regions).toBe(view.round.regions);
});

it("survives a patch with no round", () => {
  expect(applyPatch({ phase: "lobby", round: null }, { view: { phase: "lobby" }, round: {}, regions: {} })).toEqual({ phase: "lobby", round: null });
});
