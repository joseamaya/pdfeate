import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { PDFDocument } from "pdf-lib";

type Behavior = "ok" | "error" | "silent" | "throw";

class FakeWorker {
  static instances: FakeWorker[] = [];
  static behavior: Behavior = "ok";

  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: ErrorEvent) => void) | null = null;
  onmessageerror: (() => void) | null = null;

  constructor() {
    FakeWorker.instances.push(this);
    if (FakeWorker.behavior === "error") {
      queueMicrotask(() => this.onerror?.({ message: "boom" } as ErrorEvent));
    }
  }

  postMessage(message: { id: number; bytes: ArrayBuffer }) {
    if (FakeWorker.behavior === "throw") throw new Error("post failed");
    if (FakeWorker.behavior !== "ok") return;

    void PDFDocument.load(new Uint8Array(message.bytes), {
      ignoreEncryption: true,
      updateMetadata: false,
    })
      .then((document) => {
        queueMicrotask(() =>
          this.onmessage?.({
            data: { id: message.id, pages: document.getPageCount() },
          } as MessageEvent),
        );
      })
      .catch(() => {
        queueMicrotask(() =>
          this.onmessage?.({
            data: { id: message.id, pages: null },
          } as MessageEvent),
        );
      });
  }

  terminate() {}
}

async function load() {
  vi.resetModules();
  return import("../lib/pdfPages");
}

async function makePdf(pages: number, name = "doc.pdf"): Promise<File> {
  const document = await PDFDocument.create();
  for (let index = 0; index < pages; index++) {
    document.addPage([200, 200]);
  }
  const bytes = await document.save();
  return new File([bytes.buffer as ArrayBuffer], name, {
    type: "application/pdf",
  });
}

beforeEach(() => {
  FakeWorker.instances = [];
  FakeWorker.behavior = "ok";
  vi.stubGlobal("Worker", FakeWorker);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("countPages (worker)", () => {
  it("counts pages through the worker and reuses the instance", async () => {
    const { countPages } = await load();

    expect(await countPages(await makePdf(3))).toBe(3);
    expect(await countPages(await makePdf(5))).toBe(5);
    expect(FakeWorker.instances).toHaveLength(1);
  });

  it("treats images as a single page without a worker", async () => {
    const { countPages } = await load();

    expect(
      await countPages(new File(["x"], "photo.png", { type: "image/png" })),
    ).toBe(1);
    expect(FakeWorker.instances).toHaveLength(0);
  });

  it("returns null for an unreadable PDF", async () => {
    const { countPages } = await load();

    expect(
      await countPages(new File(["nope"], "fake.pdf", { type: "application/pdf" })),
    ).toBeNull();
  });

  it("returns null when Worker is unavailable", async () => {
    vi.stubGlobal("Worker", undefined);
    const { countPages } = await load();

    expect(await countPages(await makePdf(3))).toBeNull();
  });

  it("resolves quickly when the worker errors before the request", async () => {
    vi.useFakeTimers();
    FakeWorker.behavior = "error";
    const { countPages } = await load();

    const promise = countPages(await makePdf(3));
    await vi.advanceTimersByTimeAsync(0);

    await expect(promise).resolves.toBeNull();
  });

  it("times out instead of hanging forever", async () => {
    vi.useFakeTimers();
    FakeWorker.behavior = "silent";
    const { countPages } = await load();

    const promise = countPages(await makePdf(3));
    await vi.advanceTimersByTimeAsync(8000);

    await expect(promise).resolves.toBeNull();
  });

  it("returns null when postMessage throws", async () => {
    FakeWorker.behavior = "throw";
    const { countPages } = await load();

    await expect(countPages(await makePdf(3))).resolves.toBeNull();
  });
});

describe("pageLimitError (worker)", () => {
  it("accepts files within the limit", async () => {
    const { pageLimitError } = await load();

    expect(await pageLimitError([await makePdf(50)], 100)).toBeNull();
  });

  it("reports the total when the limit is exceeded", async () => {
    const { pageLimitError } = await load();

    const message = await pageLimitError([await makePdf(150)], 100);

    expect(message).toContain("150 páginas");
    expect(message).toContain("100");
  });

  it("sums pages across files", async () => {
    const { pageLimitError } = await load();

    const message = await pageLimitError(
      [await makePdf(60, "a.pdf"), await makePdf(60, "b.pdf")],
      100,
    );

    expect(message).toContain("120 páginas");
  });
});
