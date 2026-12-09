"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : (detail as { message?: string })?.message ?? `Request failed (${status})`);
    this.status = status;
    this.detail = detail;
  }
}

export async function api<T = unknown>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, { cache: "no-store", ...init });
  const ct = res.headers.get("content-type") ?? "";
  const body = ct.includes("application/json") ? await res.json() : await res.text();
  if (!res.ok) throw new ApiError(res.status, (body as { detail?: unknown })?.detail ?? body);
  return body as T;
}

export const post = <T,>(path: string, data: unknown) =>
  api<T>(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(data) });

/** Minimal data hook: loading/error/reload and optional polling (used for live investigation state). */
export function useApi<T>(path: string | null, opts: { poll?: number | ((d: T | undefined) => number | false) } = {}) {
  const [state, setState] = useState<{ path: string | null; data?: T; error: Error | null }>({ path: null, error: null });
  const pollRef = useRef(opts.poll);
  useEffect(() => { pollRef.current = opts.poll; });

  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      setState({ path, data: d, error: null });
      return d;
    } catch (e) {
      setState((s) => ({ path, data: s.path === path ? s.data : undefined, error: e as Error }));
    }
  }, [path]);

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let cancelled = false;
    const tick = async () => {
      const d = await load();
      if (cancelled) return;
      const p = pollRef.current;
      const ms = typeof p === "function" ? p(d) : p;
      if (ms) timer = setTimeout(tick, ms);
    };
    tick();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [load]);

  const current = state.path === path;
  const setData = useCallback((d: T) => setState({ path, data: d, error: null }), [path]);
  return {
    data: current ? state.data : undefined,
    error: current ? state.error : null,
    loading: !!path && !current,
    reload: load,
    setData,
  };
}
