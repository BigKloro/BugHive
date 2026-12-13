"use client";

import { useCallback, useRef, useState } from "react";

interface HistoryState<T> {
  past: T[];
  present: T;
  future: T[];
}

export interface HistoryResult<T> {
  value: T;
  set: (next: T, coalesceKey?: string) => void;
  undo: () => T | null;
  redo: () => T | null;
  reset: (next: T, preserveHistory?: boolean) => void;
  canUndo: boolean;
  canRedo: boolean;
}

const DEFAULT_MAX_STEPS = 50;
const DEFAULT_COALESCE_MS = 800;

/**
 * 50-step Undo/Redo history with optional per-field coalescing (800ms window).
 * Rapid typing on the same `coalesceKey` updates `present` in place after pushing
 * the initial pre-edit snapshot onto `past`.
 */
export function useHistory<T>(
  initial: T | (() => T),
  options?: { maxSteps?: number; coalesceMs?: number },
): HistoryResult<T> {
  const maxSteps = options?.maxSteps ?? DEFAULT_MAX_STEPS;
  const coalesceMs = options?.coalesceMs ?? DEFAULT_COALESCE_MS;

  const [state, setState] = useState<HistoryState<T>>(() => {
    const start = typeof initial === "function" ? (initial as () => T)() : initial;
    return { past: [], present: start, future: [] };
  });

  const stateRef = useRef<HistoryState<T> | null>(null);
  const lastCoalesceRef = useRef<{ key: string; at: number } | null>(null);

  const getCurrent = useCallback((): HistoryState<T> => {
    if (stateRef.current) return stateRef.current;
    return state;
  }, [state]);

  const set = useCallback(
    (next: T, coalesceKey?: string) => {
      const now = Date.now();
      const cur = getCurrent();
      const last = lastCoalesceRef.current;
      const canCoalesce =
        Boolean(coalesceKey) &&
        last !== null &&
        last.key === coalesceKey &&
        now - last.at < coalesceMs &&
        cur.past.length > 0;

      const nextPast = canCoalesce ? cur.past : [...cur.past, cur.present].slice(-maxSteps);
      const nextState: HistoryState<T> = {
        past: nextPast,
        present: next,
        future: [],
      };
      lastCoalesceRef.current = coalesceKey ? { key: coalesceKey, at: now } : null;
      stateRef.current = nextState;
      setState(nextState);
    },
    [coalesceMs, getCurrent, maxSteps],
  );

  const undo = useCallback((): T | null => {
    const cur = getCurrent();
    if (cur.past.length === 0) return null;
    const prev = cur.past[cur.past.length - 1];
    const nextState: HistoryState<T> = {
      past: cur.past.slice(0, -1),
      present: prev,
      future: [cur.present, ...cur.future].slice(0, maxSteps),
    };
    lastCoalesceRef.current = null;
    stateRef.current = nextState;
    setState(nextState);
    return prev;
  }, [getCurrent, maxSteps]);

  const redo = useCallback((): T | null => {
    const cur = getCurrent();
    if (cur.future.length === 0) return null;
    const [next, ...rest] = cur.future;
    const nextState: HistoryState<T> = {
      past: [...cur.past, cur.present].slice(-maxSteps),
      present: next,
      future: rest,
    };
    lastCoalesceRef.current = null;
    stateRef.current = nextState;
    setState(nextState);
    return next;
  }, [getCurrent, maxSteps]);

  const reset = useCallback(
    (next: T, preserveHistory = false) => {
      const cur = getCurrent();
      const nextState: HistoryState<T> = preserveHistory
        ? { ...cur, present: next }
        : { past: [], present: next, future: [] };
      if (!preserveHistory) lastCoalesceRef.current = null;
      stateRef.current = nextState;
      setState(nextState);
    },
    [getCurrent],
  );

  return {
    value: state.present,
    set,
    undo,
    redo,
    reset,
    canUndo: state.past.length > 0,
    canRedo: state.future.length > 0,
  };
}
