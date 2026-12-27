import { describe, expect, it } from "vitest";
import { classify, freshEntries } from "./alerts";

const line = (t: number, kind: string, text = kind) => ({ t, kind, text, vis: "all" });

describe("classify", () => {
  it("interrupts the hider for a new question but not the seekers who asked it", () => {
    expect(classify(line(1, "question"), "hider")).toBe("urgent");
    expect(classify(line(1, "question"), "seeker")).toBeNull();
  });

  it("interrupts seekers for answers and curses, not the hider who gave them", () => {
    expect(classify(line(1, "answer"), "seeker")).toBe("urgent");
    expect(classify(line(1, "answer"), "hider")).toBeNull();
    expect(classify(line(1, "curse"), "seeker")).toBe("urgent");
    expect(classify(line(1, "curse"), "hider")).toBeNull();
  });

  it("treats round outcomes as urgent for everyone and routine phases as gentle", () => {
    for (const role of ["hider", "seeker", "spectator"]) {
      expect(classify(line(1, "found"), role)).toBe("urgent");
      expect(classify(line(1, "phase"), role)).toBe("gentle");
      expect(classify(line(1, "info"), role)).toBeNull();
    }
  });
});

describe("freshEntries", () => {
  it("returns only lines after the mark, including later lines at the same time", () => {
    const log = [line(5, "a"), line(10, "b"), line(10, "c"), line(12, "d")];
    expect(freshEntries(log, { t: 10, n: 1 }).map((e) => e.text)).toEqual(["c", "d"]);
  });

  it("keeps working once the log window slides and old lines drop off the front", () => {
    const before = [line(1, "a"), line(2, "b"), line(3, "c")];
    const mark = { t: 3, n: 1 };
    const after = [...before.slice(2), line(4, "d"), line(4, "e")];
    expect(freshEntries(after, mark).map((e) => e.text)).toEqual(["d", "e"]);
  });

  it("finds nothing new when the log has not changed", () => {
    const log = [line(1, "a"), line(1, "b")];
    expect(freshEntries(log, { t: 1, n: 2 })).toEqual([]);
  });
});
