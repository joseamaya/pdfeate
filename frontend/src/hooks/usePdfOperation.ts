import { useState, useCallback, useRef } from "react";
import type { UploadResult } from "../api/client";

interface UsePdfOperationState {
  loading: boolean;
  error: string | null;
  result: UploadResult | null;
  progress: number;
}

export function usePdfOperation() {
  const [state, setState] = useState<UsePdfOperationState>({
    loading: false,
    error: null,
    result: null,
    progress: 0,
  });

  const lastFn = useRef<(() => Promise<unknown>) | null>(null);
  const lastOnSuccess = useRef<((data: unknown) => void) | null>(null);
  const lastErrorMsg = useRef("");

  const run = useCallback(
    async <T,>(
      fn: () => Promise<T>,
      onSuccess: (data: T) => void,
      errorMsg: string,
    ) => {
      setState({ loading: true, error: null, result: null, progress: 0 });
      try {
        const data = await fn();
        setState({ loading: false, error: null, result: null, progress: 100 });
        onSuccess(data);
      } catch (err) {
        setState({
          loading: false,
          error: err instanceof Error ? err.message : errorMsg,
          result: null,
          progress: 0,
        });
      }
    },
    [],
  );

  const execute = useCallback(
    <T,>(fn: () => Promise<T>, onSuccess: (data: T) => void, errorMsg: string) => {
      lastFn.current = fn;
      lastOnSuccess.current = onSuccess as (data: unknown) => void;
      lastErrorMsg.current = errorMsg;
      return run(fn, onSuccess, errorMsg);
    },
    [run],
  );

  const retry = useCallback(() => {
    const fn = lastFn.current;
    if (!fn) return;
    const onSuccess = lastOnSuccess.current;
    return run(fn, (data) => onSuccess?.(data), lastErrorMsg.current);
  }, [run]);

  const reset = useCallback(() => {
    setState({ loading: false, error: null, result: null, progress: 0 });
  }, []);

  return {
    ...state,
    execute,
    retry,
    reset,
    setResult: (result: UploadResult | null) =>
      setState((prev) => ({ ...prev, result })),
    setProgress: (progress: number) =>
      setState((prev) => ({ ...prev, progress })),
  };
}
