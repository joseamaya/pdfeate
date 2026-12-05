type PendingCount = (pages: number | null) => void;

let worker: Worker | null = null;
let nextId = 0;
const pending = new Map<number, PendingCount>();

const WORKER_TIMEOUT_MS = 10_000;

function resetWorker(): void {
  worker?.terminate();
  worker = null;
  for (const resolve of pending.values()) resolve(null);
  pending.clear();
}

function getWorker(): Worker | null {
  if (typeof Worker === "undefined") return null;
  if (worker) return worker;

  try {
    worker = new Worker(
      new URL("../workers/pdfPages.worker.ts", import.meta.url),
      { type: "module" },
    );
    worker.onmessage = (event: MessageEvent<{ id: number; pages: number | null }>) => {
      const { id, pages } = event.data;
      pending.get(id)?.(pages);
      pending.delete(id);
    };
    worker.onerror = resetWorker;
  } catch {
    worker = null;
  }

  return worker;
}

async function countInWorker(file: File): Promise<number | null> {
  const instance = getWorker();
  if (!instance) return null;

  const bytes = await file.arrayBuffer();
  return new Promise((resolve) => {
    const id = nextId++;
    const timer = setTimeout(() => {
      pending.delete(id);
      resetWorker();
      resolve(null);
    }, WORKER_TIMEOUT_MS);

    pending.set(id, (pages) => {
      clearTimeout(timer);
      resolve(pages);
    });
    instance.postMessage({ id, bytes }, [bytes]);
  });
}

async function countOnMainThread(file: File): Promise<number | null> {
  try {
    const { PDFDocument } = await import("pdf-lib");
    const bytes = await file.arrayBuffer();
    const document = await PDFDocument.load(bytes, {
      ignoreEncryption: true,
      updateMetadata: false,
    });
    return document.getPageCount();
  } catch {
    return null;
  }
}

/**
 * Counts PDF pages off the main thread when possible (Web Worker), falling
 * back to a lazy main-thread parse. Returns null when the file cannot be
 * parsed; the server remains the source of truth in that case.
 */
export async function countPages(file: File): Promise<number | null> {
  const isPdf =
    file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
  if (!isPdf) return 1;

  const workerResult = await countInWorker(file);
  if (workerResult !== null) return workerResult;

  return countOnMainThread(file);
}

/** Returns a readable error when the selection exceeds the page limit. */
export async function pageLimitError(
  files: File[],
  limit: number,
): Promise<string | null> {
  let total = 0;
  for (const file of files) {
    const pages = await countPages(file);
    if (pages === null) return null;
    total += pages;
  }

  if (total > limit) {
    return `La selección tiene ${total} páginas. El máximo para esta operación es ${limit}.`;
  }
  return null;
}
