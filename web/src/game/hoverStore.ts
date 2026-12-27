import { useSyncExternalStore } from "react";

// Pointer readouts live outside React state: the map reports every mouse move, and routing that
// through the game screen's state would re-render the whole screen at pointer rate.

export type TractHover = { name: string; value: number } | null;
type Hover = { pos: [number, number] | null; tract: TractHover };

let state: Hover = { pos: null, tract: null };
let pending: Partial<Hover> | null = null;
let frame = 0;
const subs = new Set<() => void>();

function flush() {
  frame = 0;
  if (!pending) return;
  state = { ...state, ...pending };
  pending = null;
  subs.forEach((f) => f());
}

/** Coalesced to one update per animation frame. */
export function setHover(patch: Partial<Hover>) {
  pending = { ...pending, ...patch };
  if (!frame) frame = requestAnimationFrame(flush);
}

export const setHoverPos = (pos: [number, number] | null) => setHover({ pos });
export const setHoverTract = (tract: TractHover) => setHover({ tract });

function subscribe(f: () => void) {
  subs.add(f);
  return () => { subs.delete(f); };
}

/** `pick` must return a value already held in the store, never a fresh object. */
export function useHover<T>(pick: (h: Hover) => T): T {
  return useSyncExternalStore(subscribe, () => pick(state));
}
