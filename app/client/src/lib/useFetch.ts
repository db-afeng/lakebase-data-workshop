import { useEffect, useState } from 'react';
import { api } from './api';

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
    api<T>(path).then(
      (data) => !cancelled && setState({ key, data, error: null }),
      (e: Error) => !cancelled && setState((s) => ({ key, data: s.data, error: e.message }))
    );
    return () => {
      cancelled = true;
    };
  }, [path, key]);

  return {
    data: state.data,
    error: state.error,
    loading: state.key !== key,
    reload: () => setVersion((v) => v + 1),
  };
}
