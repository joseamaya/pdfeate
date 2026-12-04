export interface Limits {
  maxFileSize: number;
  maxTotalUpload: number;
  maxFiles: number;
  maxPages: number;
  splitMaxPages: number;
  organizeMaxPages: number;
}

export const DEFAULT_LIMITS: Limits = {
  maxFileSize: 50 * 1024 * 1024,
  maxTotalUpload: 100 * 1024 * 1024,
  maxFiles: 20,
  maxPages: 100,
  splitMaxPages: 200,
  organizeMaxPages: 200,
};

let current: Limits = DEFAULT_LIMITS;
let pending: Promise<Limits> | null = null;

function positive(value: unknown, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

export function getLimits(): Limits {
  return current;
}

async function fetchLimits(): Promise<Limits | null> {
  try {
    const response = await fetch("/api/limits");
    if (!response.ok) return null;
    const data = (await response.json()) as Record<string, unknown>;
    return {
      maxFileSize: positive(data.max_file_size, DEFAULT_LIMITS.maxFileSize),
      maxTotalUpload: positive(
        data.max_total_upload,
        DEFAULT_LIMITS.maxTotalUpload,
      ),
      maxFiles: positive(data.max_files, DEFAULT_LIMITS.maxFiles),
      maxPages: positive(data.max_pages, DEFAULT_LIMITS.maxPages),
      splitMaxPages: positive(
        data.split_max_pages,
        DEFAULT_LIMITS.splitMaxPages,
      ),
      organizeMaxPages: positive(
        data.organize_max_pages,
        DEFAULT_LIMITS.organizeMaxPages,
      ),
    };
  } catch {
    return null;
  }
}

/**
 * Fetch the backend limits once. A failed attempt (cold start, 429, offline)
 * is retried and then released, so a later navigation can try again instead of
 * pinning the defaults for the whole session.
 */
export function preloadLimits(): Promise<Limits> {
  if (!pending) {
    pending = (async () => {
      for (let attempt = 0; attempt < 2; attempt++) {
        const result = await fetchLimits();
        if (result) {
          current = result;
          return current;
        }
        await new Promise((resolve) => setTimeout(resolve, 1000));
      }
      pending = null;
      return current;
    })();
  }
  return pending;
}

export function displaySize(bytes: number): string {
  const mb = bytes / (1024 * 1024);
  return `${Number.isInteger(mb) ? mb : mb.toFixed(1)} MB`;
}

/** Returns a human-readable error, or null when the selection is valid. */
export function validateSelection(
  incoming: File[],
  currentFiles: File[] = [],
  limits: Limits = getLimits(),
): string | null {
  const all = [...currentFiles, ...incoming];

  if (all.length > limits.maxFiles) {
    return `Puedes subir hasta ${limits.maxFiles} archivos por operación.`;
  }

  const oversized = incoming.find((file) => file.size > limits.maxFileSize);
  if (oversized) {
    return `${oversized.name} supera el máximo de ${displaySize(limits.maxFileSize)}.`;
  }

  const total = all.reduce((sum, file) => sum + file.size, 0);
  if (total > limits.maxTotalUpload) {
    return `La selección supera el máximo de ${displaySize(limits.maxTotalUpload)}.`;
  }

  return null;
}
