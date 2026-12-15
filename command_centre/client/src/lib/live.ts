import { useEffect, useRef, useState } from 'react';
import type { Frame, Meta, TileName, TileResult } from '../../../shared/frame';

export interface LiveState {
  connected: boolean;
  status: Frame['status'];
  message: string | null;
  warehouseState: string | null;
  tiles: Partial<Record<TileName, TileResult>>;
  freshness: Frame['freshness'] | null;
  meta: Meta | null;
  viewers: number;
  /** Server clock minus browser clock (ms), so ages are computed on the server's clock. */
  skewMs: number;
  /** Browser time the last frame arrived. */
  lastFrameAt: number;
  frames: number;
}

const INITIAL: LiveState = {
  connected: false,
  status: 'starting',
  message: 'Connecting…',
  warehouseState: null,
  tiles: {},
  freshness: null,
  meta: null,
  viewers: 0,
  skewMs: 0,
  lastFrameAt: 0,
  frames: 0,
};

/** Subscribes to the shared SSE stream and merges partial frames (each frame carries only refreshed tiles). */
export function useLive(): LiveState {
  const [state, setState] = useState<LiveState>(INITIAL);
  const skew = useRef<number[]>([]);

  useEffect(() => {
    const es = new EventSource('/api/live/stream');
    es.onopen = () => setState((s) => ({ ...s, connected: true }));
    es.onerror = () => setState((s) => ({ ...s, connected: false }));
    es.onmessage = (ev: MessageEvent<string>) => {
      const f = JSON.parse(ev.data) as Frame;
      const now = Date.now();
      skew.current = [...skew.current.slice(-19), f.sentAt - now];
      const sorted = [...skew.current].sort((a, b) => a - b);
      const skewMs = sorted[Math.floor(sorted.length / 2)] ?? 0;
      setState((s) => ({
        connected: true,
        status: f.status,
        message: f.message,
        warehouseState: f.warehouseState,
        tiles: { ...s.tiles, ...f.tiles },
        freshness: f.freshness,
        meta: f.meta,
        viewers: f.viewers,
        skewMs,
        lastFrameAt: now,
        frames: s.frames + 1,
      }));
    };
    return () => es.close();
  }, []);

  return state;
}

/** Re-render every `ms` (for ticking ages and countdowns). */
export function useNow(ms = 200): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

export function useMe(): string | null {
  const [email, setEmail] = useState<string | null>(null);
  useEffect(() => {
    fetch('/api/me')
      .then((r) => r.json() as Promise<{ email: string | null }>)
      .then(
        (d) => setEmail(d.email),
        () => undefined
      );
  }, []);
  return email;
}
