import { useEffect, useState } from 'react';
import { api } from './api';

/**
 * A tiny stale-while-revalidate cache for GET requests.
 *
 * Pages render a cached response straight away (no skeleton when you come back to a page) and refresh it in the
 * background once it is older than STALE_MS. Hovering a link calls prefetch(), so the data is usually there by the
 * time you click. After a write, call invalidateFetchCache() so no page shows what the write changed.
 */
const STALE_MS = 10_000;
const cache = new Map<string, { data: unknown; at: number }>();
const inflight = new Map<string, Promise<unknown>>();
let epoch = 0; // bumped by every invalidation, so a request that started before it never refills the cache

function load<T>(path: string): Promise<T> {
  const pending = inflight.get(path);
  if (pending) return pending as Promise<T>;
  const started = epoch;
  const promise = api<T>(path)
    .then((data) => {
      if (epoch === started) cache.set(path, { data, at: Date.now() });
      return data;
    })
    .finally(() => {
      if (inflight.get(path) === promise) inflight.delete(path);
    });
  inflight.set(path, promise);
  return promise;
}

const isFresh = (path: string) => {
  const hit = cache.get(path);
  return !!hit && Date.now() - hit.at < STALE_MS;
};

/** Warm the cache ahead of a navigation (link hover or focus). Best effort: errors are ignored. */
export function prefetch(path: string): void {
  if (!isFresh(path)) load(path).catch(() => undefined);
}

/** Forget cached responses whose path starts with one of the prefixes (everything when none is given). */
export function invalidateFetchCache(...prefixes: string[]): void {
  epoch += 1;
  for (const map of [cache, inflight]) {
    for (const key of [...map.keys()]) {
      if (prefixes.length === 0 || prefixes.some((p) => key.startsWith(p))) map.delete(key);
    }
  }
}

interface FetchState<T> {
  key: string | null;
  data: T | null;
  error: string | null;
}

/** Fetch JSON for a component. Re-fetches when `path` changes or `reload()` is called. */
export function useFetch<T>(path: string) {
  const [version, setVersion] = useState(0);
  const key = `${path}#${version}`;
  const [state, setState] = useState<FetchState<T>>({ key: null, data: null, error: null });

  useEffect(() => {
    let cancelled = false;
    if (!isFresh(path)) {
      load<T>(path).then(
        (data) => !cancelled && setState({ key, data, error: null }),
        (e: Error) => !cancelled && setState((s) => ({ key, data: s.data, error: e.message }))
      );
    }
    return () => {
      cancelled = true;
    };
  }, [path, key]);

  // A cached response for this exact path wins; otherwise keep showing the last data while the new one loads.
  const cached = cache.get(path);
  const settled = state.key === key;
  return {
    data: cached ? (cached.data as T) : state.data,
    error: settled ? state.error : null,
    loading: !settled && !cached,
    reload: () => {
      invalidateFetchCache(path);
      setVersion((v) => v + 1);
    },
  };
}
