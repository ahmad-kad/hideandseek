import { expect, it } from "vitest";
import { gpsLine, gpsMove } from "./gps";

const NOW = 1_000_000;
const gps = (extra = {}) => ({ sentAt: NOW - 8000, accuracy: 12, problem: null, ...extra });

it("asks for GPS first, then stays out of the way while it works", () => {
  expect(gpsMove(false, gps(), NOW)?.go?.gps).toBe(true);
  expect(gpsMove(true, gps(), NOW)).toBeNull();
  expect(gpsMove(true, gps({ sentAt: null }), NOW)).toBeNull();
});
it("says when the position is old or can't be found", () => {
  expect(gpsMove(true, gps({ sentAt: NOW - 180_000, problem: "GPS signal is weak." }), NOW)?.text).toMatch(/out of date.*weak.*3 minutes ago/);
  expect(gpsMove(true, gps({ sentAt: null, problem: "Location is blocked." }), NOW)?.text).toMatch(/blocked/);
});
it("tells how fresh and how exact the last fix is", () => {
  expect(gpsLine(gps(), NOW)).toBe("On the map 8 seconds ago, within 12 m.");
});
