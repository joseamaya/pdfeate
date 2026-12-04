import { describe, it, expect, vi, beforeEach } from "vitest";
import { uploadPdfs, getDownloadUrl, getPdfDownloadUrl } from "../api/client";

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("getDownloadUrl", () => {
  it("returns correct URL", () => {
    expect(getDownloadUrl("abc123")).toBe("/api/download/abc123");
  });
});

describe("getPdfDownloadUrl", () => {
  it("returns URL with name param when provided", () => {
    const url = getPdfDownloadUrl("abc123", "documento.pdf");
    expect(url).toContain("/api/download-pdf/abc123");
    expect(url).toContain("name=documento.pdf");
  });

  it("returns URL without name param when omitted", () => {
    const url = getPdfDownloadUrl("abc123");
    expect(url).toBe("/api/download-pdf/abc123");
  });
});

function createXhrMock() {
  let status = 200;
  let responseText = "";
  let getResponseHeaderVal = "application/json";
  const open = vi.fn();
  const send = vi.fn();
  const abort = vi.fn();
  const setRequestHeader = vi.fn();

  class XhrMock {
    open = open;
    send = send;
    abort = abort;
    setRequestHeader = setRequestHeader;
    upload = {} as Record<string, unknown>;
    getResponseHeader = vi.fn(() => getResponseHeaderVal);
    readyState = 4;
    get status() { return status; }
    set status(v) { status = v; }
    get responseText() { return responseText; }
    set responseText(v) { responseText = v; }
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    ontimeout: (() => void) | null = null;
  }

  function resolve(body: string, s = 200, contentType?: string) {
    status = s;
    responseText = body;
    getResponseHeaderVal =
      contentType ?? (s === 200 ? "application/json" : "text/plain");
    if (instance.onload) instance.onload();
  }

  let instance: XhrMock;

  vi.stubGlobal("XMLHttpRequest", function (this: XhrMock) {
    instance = new XhrMock();
    return instance;
  } as unknown as typeof XMLHttpRequest);

  return { resolve };
}

describe("uploadPdfs", () => {
  it("calls /api/upload with FormData", async () => {
    const { resolve } = createXhrMock();

    const file = new File(["dummy"], "test.pdf", { type: "application/pdf" });
    const promise = uploadPdfs([file]);

    resolve(JSON.stringify([{ id: "1", filename: "test.pdf", page_count: 3, status: "completed", error_detail: null }]));

    const result = await promise;
    expect(result).toHaveLength(1);
    expect(result[0].filename).toBe("test.pdf");
  });

  it("uses a readable fallback for 5xx instead of internal text", async () => {
    const { resolve } = createXhrMock();

    const file = new File(["dummy"], "test.pdf", { type: "application/pdf" });
    const promise = uploadPdfs([file]);

    resolve("Internal Server Error", 500);

    await expect(promise).rejects.toThrow("No se pudo convertir el PDF.");
  });

  it("ignores HTML error pages and uses the status message", async () => {
    const { resolve } = createXhrMock();

    const file = new File(["dummy"], "test.pdf", { type: "application/pdf" });
    const promise = uploadPdfs([file]);

    resolve("<html><body>413 Request Entity Too Large</body></html>", 413, "text/html");

    await expect(promise).rejects.toThrow(/demasiado grande/);
  });

  it("falls back when the JSON body has no detail", async () => {
    const { resolve } = createXhrMock();

    const file = new File(["dummy"], "test.pdf", { type: "application/pdf" });
    const promise = uploadPdfs([file]);

    resolve(JSON.stringify({ message: "nope" }), 400);

    await expect(promise).rejects.toThrow("No se pudo convertir el PDF.");
  });

  it("extracts the detail message from a JSON error body", async () => {
    const { resolve } = createXhrMock();

    const file = new File(["dummy"], "test.pdf", { type: "application/pdf" });
    const promise = uploadPdfs([file]);

    resolve(
      JSON.stringify({
        detail: "test.pdf tiene 300 páginas. El máximo para esta operación es 100.",
      }),
      400,
    );

    await expect(promise).rejects.toThrow(
      "test.pdf tiene 300 páginas. El máximo para esta operación es 100.",
    );
  });

  it("maps 413 to a readable message when the body is empty", async () => {
    const { resolve } = createXhrMock();

    const file = new File(["dummy"], "test.pdf", { type: "application/pdf" });
    const promise = uploadPdfs([file]);

    resolve("", 413);

    await expect(promise).rejects.toThrow(/demasiado grande/);
  });

  it("maps 503 to a retryable message", async () => {
    const { resolve } = createXhrMock();

    const file = new File(["dummy"], "test.pdf", { type: "application/pdf" });
    const promise = uploadPdfs([file]);

    resolve("", 503);

    await expect(promise).rejects.toThrow(/servidor está ocupado/i);
  });

  it("maps 429 to a throttle message", async () => {
    const { resolve } = createXhrMock();

    const file = new File(["dummy"], "test.pdf", { type: "application/pdf" });
    const promise = uploadPdfs([file]);

    resolve("", 429);

    await expect(promise).rejects.toThrow(/Demasiadas solicitudes/);
  });

  it("formats FastAPI validation error arrays", async () => {
    const { resolve } = createXhrMock();

    const file = new File(["dummy"], "test.pdf", { type: "application/pdf" });
    const promise = uploadPdfs([file]);

    resolve(JSON.stringify({ detail: [{ msg: "Field required" }] }), 422);

    await expect(promise).rejects.toThrow("Field required");
  });
});
