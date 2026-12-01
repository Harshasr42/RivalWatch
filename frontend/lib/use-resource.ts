"use client";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Result } from "./api";

export type Resource<V> =
  | { state: "loading"; data?: undefined; error?: undefined; reload: () => void }
  | { state: "error"; data?: undefined; error: string; status?: number; reload: () => void }
  | { state: "ok"; data: V; error?: undefined; reload: () => void; setData: (fn: (v: V) => V) => void };

type Inner<V> = { state: "loading" } | { state: "error"; error: string; status?: number } | { state: "ok"; data: V };

/** Load a Result-returning call. Re-runs when `key` changes; `reload()` refetches without flashing the loading state. */
export function useResource<V>(fetcher: () => Promise<Result<V>>, key: unknown[] = []): Resource<V> {
  const [inner, setInner] = useState<Inner<V>>({ state: "loading" });
  const [tick, setTick] = useState(0);
  const f = useRef(fetcher);
  useLayoutEffect(() => { f.current = fetcher; });
  const k = JSON.stringify(key);
  const [lastKey, setLastKey] = useState(k);
  if (k !== lastKey) { // key changed: show loading during render (no effect setState)
    setLastKey(k);
    setInner({ state: "loading" });
  }

  useEffect(() => {
    let live = true;
    f.current().then((r) => {
      if (!live) return;
      setInner(r.ok ? { state: "ok", data: r.data } : { state: "error", error: r.error, status: r.status });
    });
    return () => { live = false; };
  }, [k, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const setData = useCallback((fn: (v: V) => V) => setInner((s) => (s.state === "ok" ? { state: "ok", data: fn(s.data) } : s)), []);
  if (inner.state === "ok") return { ...inner, reload, setData };
  return { ...inner, reload } as Resource<V>;
}
