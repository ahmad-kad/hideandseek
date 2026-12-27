import { describe, expect, it } from "vitest";
import { stampFor } from "./moments";

const line = (kind: string, text: string) => ({ t: 1, kind, text });

describe("stampFor", () => {
  it("stamps a question with its prompt", () => {
    expect(stampFor(line("question", "Blue Line asks: Is it warmer where you are than where I am?")))
      .toEqual({ text: "Question!", tone: "blue", sub: "Is it warmer where you are than where I am?" });
  });

  it("ignores question-kind lines that are not asks", () => {
    expect(stampFor(line("question", "Blue Line started a thermometer."))).toBeNull();
  });

  it("names powerups by their shouted prefix before the line kind", () => {
    expect(stampFor(line("answer", "VETO! Red Line refused to answer."))?.text).toBe("Veto!");
    expect(stampFor(line("phase", "MOVE! The hider is relocating."))?.text).toBe("Move!");
  });

  it("stamps answers and curses, and skips quiet lines", () => {
    expect(stampFor(line("answer", "Answer to Blue Line: Warmer"))?.sub).toBe("Blue Line: Warmer");
    expect(stampFor(line("curse", "CURSE on Blue Line: Curse of the Cairn. Stack rocks."))?.tone).toBe("red");
    expect(stampFor(line("curse", "Curse of the Cairn cleared for Blue Line."))).toBeNull();
    expect(stampFor(line("info", "Note"))).toBeNull();
  });

  it("clips long subtitles", () => {
    const s = stampFor(line("question", `Blue asks: ${"x".repeat(200)}`));
    expect(s?.sub?.length).toBe(80);
  });
});
