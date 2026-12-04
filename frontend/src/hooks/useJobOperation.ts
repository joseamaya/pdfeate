import { useCallback, useEffect, useRef, useState } from "react";

import {
  ApiError,
  createJob,
  getJob,
  type JobResultPayload,
  type JobSnapshot,
} from "../api/client";

const POLL_INTERVAL_MS = 1000;
const MAX_WAIT_MS = 15 * 60 * 1000;
const MAX_POLL_FAILURES = 4;
const MAX_RETRY_DELAY_MS = 15_000;

interface JobOperationState {
  loading: boolean;
  error: string | null;
  stage: string;
  progress: number;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function isAbort(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

function retryDelay(err: unknown, failures: number): number {
  if (err instanceof ApiError && err.retryAfter) {
    return Math.min(err.retryAfter * 1000, MAX_RETRY_DELAY_MS);
  }
  return Math.min(1000 * 2 ** failures, MAX_RETRY_DELAY_MS);
}

export function useJobOperation() {
  const [state, setState] = useState<JobOperationState>({
    loading: false,
    error: null,
    stage: "",
    progress: 0,
  });

  // Incremented on every run/reset so stale polling loops stop silently.
  const runRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(
    () => () => {
      runRef.current += 1;
      abortRef.current?.abort();
    },
    [],
  );

  const reset = useCallback(() => {
    runRef.current += 1;
    abortRef.current?.abort();
    setState({ loading: false, error: null, stage: "", progress: 0 });
  }, []);

  const execute = useCallback(
    async (
      formData: FormData,
      onSuccess: (data: JobResultPayload) => void,
      errorMsg: string,
    ) => {
      runRef.current += 1;
      const run = runRef.current;
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      const isCurrent = () => run === runRef.current;

      setState({ loading: true, error: null, stage: "Subiendo…", progress: 0 });

      try {
        const jobId = await createJob(formData, (pct) => {
          if (!isCurrent()) return;
          setState({
            loading: true,
            error: null,
            stage: "Subiendo…",
            progress: Math.round(pct * 0.2),
          });
        });

        const startedAt = Date.now();
        let failures = 0;

        while (isCurrent()) {
          let job: JobSnapshot;
          try {
            job = await getJob(jobId, controller.signal);
            failures = 0;
          } catch (err) {
            if (!isCurrent()) return;

            // A lost job can never recover; everything else (429, 5xx,
            // network, per-request timeout) is retried with backoff.
            if (err instanceof ApiError && err.status === 404) throw err;

            failures += 1;
            if (failures > MAX_POLL_FAILURES) throw err;
            await sleep(isAbort(err) ? retryDelay(null, failures) : retryDelay(err, failures));
            continue;
          }

          if (!isCurrent()) return;

          setState({
            loading: true,
            error: null,
            stage: job.stage,
            progress: 20 + Math.round(job.progress * 0.8),
          });

          if (job.status === "done") {
            setState({ loading: false, error: null, stage: "", progress: 100 });
            if (job.result) onSuccess(job.result);
            return;
          }
          if (job.status === "error") {
            throw new Error(job.error || errorMsg);
          }
          if (Date.now() - startedAt > MAX_WAIT_MS) {
            throw new Error("La operación tardó demasiado. Inténtalo de nuevo.");
          }

          await sleep(POLL_INTERVAL_MS);
        }
      } catch (err) {
        if (!isCurrent()) return;
        if (isAbort(err)) return;
        setState({
          loading: false,
          error: err instanceof Error ? err.message : errorMsg,
          stage: "",
          progress: 0,
        });
      }
    },
    [],
  );

  return { ...state, execute, reset };
}
