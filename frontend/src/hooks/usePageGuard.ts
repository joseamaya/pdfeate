import { useCallback, useEffect, useRef, useState } from "react";

import { pageLimitError } from "../lib/pdfPages";

interface RunOptions {
  perFile?: boolean;
}

/**
 * Runs a page-count check before an upload while blocking re-entry.
 *
 * The button/dropzone should be disabled with `checking`, and the guard keeps
 * double-clicks or navigation during the check from starting two operations.
 */
export function usePageGuard() {
  const [checking, setChecking] = useState(false);
  const busy = useRef(false);

  const run = useCallback(
    async (
      files: File[],
      limit: number,
      onError: (message: string) => void,
      action: () => Promise<void>,
      { perFile = false }: RunOptions = {},
    ) => {
      if (busy.current) return;
      busy.current = true;
      setChecking(true);

      try {
        const error = perFile
          ? await firstPerFileError(files, limit)
          : await pageLimitError(files, limit);
        if (error) {
          onError(error);
          return;
        }
        setChecking(false);
        await action();
      } finally {
        busy.current = false;
        setChecking(false);
      }
    },
    [],
  );

  return { checking, run };
}

async function firstPerFileError(
  files: File[],
  limit: number,
): Promise<string | null> {
  for (const file of files) {
    const error = await pageLimitError([file], limit);
    if (error) return error;
  }
  return null;
}

/**
 * Page check for screens that keep their own loading state.
 *
 * Returns false when another check is in flight, the component unmounted, or
 * the selection is too large (after calling onError).
 */
export function usePageCheck() {
  const [checking, setChecking] = useState(false);
  const busy = useRef(false);
  const mounted = useRef(true);

  useEffect(
    () => () => {
      mounted.current = false;
    },
    [],
  );

  const check = useCallback(
    async (
      files: File[],
      limit: number,
      onError: (message: string) => void,
    ): Promise<boolean> => {
      if (busy.current || !mounted.current) return false;
      busy.current = true;
      setChecking(true);

      try {
        const error = await pageLimitError(files, limit);
        if (!mounted.current) return false;
        if (error) {
          onError(error);
          return false;
        }
        return true;
      } finally {
        busy.current = false;
        if (mounted.current) setChecking(false);
      }
    },
    [],
  );

  return { checking, check };
}
