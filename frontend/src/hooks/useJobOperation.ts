import { useCallback, useEffect, useRef, useState } from "react";

import { createJob, getJob, type JobResultPayload } from "../api/client";

const POLL_INTERVAL_MS = 1000;
const MAX_WAIT_MS = 5 * 60 * 1000;

interface JobOperationState {
  loading: boolean;
  error: string | null;
  stage: string;
  progress: number;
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
        while (isCurrent()) {
          if (Date.now() - startedAt > MAX_WAIT_MS) {
            throw new Error(
              "La operación tardó demasiado. Inténtalo de nuevo.",
            );
          }

          const job = await getJob(jobId, controller.signal);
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

          await new Promise((resolve) =>
            setTimeout(resolve, POLL_INTERVAL_MS),
          );
        }
      } catch (err) {
        if (!isCurrent()) return;
        if (err instanceof DOMException && err.name === "AbortError") return;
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
