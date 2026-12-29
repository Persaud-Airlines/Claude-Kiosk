import { useCallback, useEffect, useRef, useState } from "react";
import { errorText } from "./api";

/** Loads data, keeps it fresh, and says so when it cannot. Old data stays visible while a refresh fails. */
export function useLoad<T>(fetcher: () => Promise<T>, deps: unknown[], pollMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(fetcher);
  latest.current = fetcher;
  const run = useRef(0);

  const reload = useCallback(async () => {
    const mine = ++run.current;
    try {
      const value = await latest.current();
      if (mine === run.current) {
        setData(value);
        setError(null);
      }
    } catch (e) {
      if (mine === run.current) setError(errorText(e));
    }
  }, []);

  useEffect(() => {
    setData(null);
    void reload();
    return () => {
      run.current++; // answers for an earlier page are ignored
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    if (!pollMs) return;
    const t = setInterval(() => document.visibilityState === "visible" && void reload(), pollMs);
    return () => clearInterval(t);
  }, [pollMs, reload]);

  return { data, error, reload, setData };
}
