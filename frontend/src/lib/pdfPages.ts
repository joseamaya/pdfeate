type PendingCount = (pages: number | null) => void;

let worker: Worker | null = null;
let nextId = 0;
const pending = new Map<number, PendingCount>();

const WORKER_TIMEOUT_MS = 8000;

function resetWorker(): void {
  const instance = worker;
  worker = null;
  instance?.terminate();

  const resolvers = [...pending.values()];
  pending.clear();
  for (const resolve of resolvers) resolve(null);
}

function getWorker(): Worker | null {
  if (typeof Worker === "undefined") return null;
  if (worker) return worker;

  try {
    const instance = new Worker(
      new URL("../workers/pdfPages.worker.ts", import.meta.url),
      { type: "module" },
    );

    instance.onmessage = (
      event: MessageEvent<{ id?: unknown; pages?: unknown }>,
    ) => {
      const { id, pages } = event.data ?? {};
      if (typeof id !== "number") return;

      const resolve = pending.get(id);
      if (!resolve) return;

      pending.delete(id);
      resolve(typeof pages === "number" ? pages : null);
    };
    instance.onerror = (event) => {
      console.warn("El worker de páginas falló", event.message);
      resetWorker();
    };
    instance.onmessageerror = () => resetWorker();

    worker = instance;
  } catch (error) {
    console.warn(
      "Worker no disponible; se omite la comprobación de páginas en cliente",
      error,
    );
    worker = null;
  }

  return worker;
}

async function countInWorker(file: File): Promise<number | null> {
  // Read the file before creating the worker: an error event fired while
  // awaiting could otherwise clear a map that does not contain this request.
  const bytes = await file.arrayBuffer();
  const instance = getWorker();
  if (!instance) return null;

  return new Promise((resolve) => {
    const id = nextId++;
    const finish = (pages: number | null) => {
      clearTimeout(timeout);
      pending.delete(id);
      resolve(pages);
    };

    const timeout = setTimeout(() => {
      pending.delete(id);
      resolve(null);
      if (worker === instance) resetWorker();
    }, WORKER_TIMEOUT_MS);

    pending.set(id, finish);

    // The worker may have failed between getWorker() and this point.
    if (worker !== instance) {
      finish(null);
      return;
    }

    try {
      instance.postMessage({ id, bytes }, [bytes]);
    } catch (error) {
      console.warn("No se pudo enviar el PDF al worker", error);
      finish(null);
    }
  });
}

/**
 * Counts PDF pages off the main thread. Returns null when the worker is not
 * available or the file cannot be parsed; the server remains the source of
 * truth in that case (so no expensive main-thread parse is attempted).
 */
export async function countPages(file: File): Promise<number | null> {
  const isPdf =
    file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
  if (!isPdf) return 1;

  return countInWorker(file);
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

if (import.meta.hot) {
  import.meta.hot.dispose(() => resetWorker());
}
