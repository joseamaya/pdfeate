export interface Limits {
  maxFileSize: number;
  maxTotalUpload: number;
  maxFiles: number;
  maxPages: number;
}

export const DEFAULT_LIMITS: Limits = {
  maxFileSize: 50 * 1024 * 1024,
  maxTotalUpload: 100 * 1024 * 1024,
  maxFiles: 20,
  maxPages: 100,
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

/** Fetch the backend limits once; falls back to defaults on any error. */
export function preloadLimits(): Promise<Limits> {
  if (!pending) {
    pending = fetch("/api/limits")
      .then(async (response) => {
        if (!response.ok) return current;
        const data = (await response.json()) as Record<string, unknown>;
        current = {
          maxFileSize: positive(data.max_file_size, DEFAULT_LIMITS.maxFileSize),
          maxTotalUpload: positive(
            data.max_total_upload,
            DEFAULT_LIMITS.maxTotalUpload,
          ),
          maxFiles: positive(data.max_files, DEFAULT_LIMITS.maxFiles),
          maxPages: positive(data.max_pages, DEFAULT_LIMITS.maxPages),
        };
        return current;
      })
      .catch(() => current);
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
