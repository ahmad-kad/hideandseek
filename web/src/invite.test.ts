import { describe, expect, it } from "vitest";
import { codeFrom, inviteUrl, nextStep } from "./invite";

const team = (name: string, players: any[], approved = false) => ({ name, players, approved });
const view = (teams: any[], extra = {}) => ({ teams, me: { id: "me" }, sandbox: false, ...extra });

describe("codeFrom", () => {
  it("reads a link, a typed code and a spaced code", () => {
    expect(codeFrom(inviteUrl("https://x.example", "ABCD2345"))).toBe("ABCD2345");
    expect(codeFrom("abcd2345")).toBe("ABCD2345");
    expect(codeFrom(" ABCD 2345 ")).toBe("ABCD2345");
  });
});

describe("nextStep", () => {
  const me = (ready: boolean) => ({ id: "me", ready });
  it("walks a player from boarding to departure", () => {
    expect(nextStep(view([team("Red", []), team("Blue", [])]), true)).toMatch(/Join a team/);
    expect(nextStep(view([team("Red", [me(false)]), team("Blue", [])]), true)).toMatch(/I'm ready/);
    expect(nextStep(view([team("Red", [me(true)], true), team("Blue", [])]), true)).toMatch(/players on Blue.*fewer teams/);
    expect(nextStep(view([team("Red", [me(true)], true), team("Blue", [{ id: "b", ready: false }])]), false)).toMatch(/Waiting for Blue/);
    expect(nextStep(view([team("Red", [me(true)], true), team("Blue", [{ id: "b", ready: true }], true)]), true)).toMatch(/Start game/);
  });
  it("points a practice host at the bots", () => {
    expect(nextStep(view([team("Red", [])], { sandbox: true }), true)).toMatch(/bots/);
  });
});
