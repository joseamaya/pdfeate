import { describe, it, expect } from "vitest";
import { PDFDocument } from "pdf-lib";

import { countPages, pageLimitError } from "../lib/pdfPages";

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

describe("countPages", () => {
  it("counts a real PDF", async () => {
    expect(await countPages(await makePdf(3))).toBe(3);
  });

  it("treats images as a single page", async () => {
    expect(await countPages(new File(["x"], "photo.png", { type: "image/png" }))).toBe(1);
  });

  it("returns null for an unreadable PDF (server decides)", async () => {
    expect(
      await countPages(new File(["not a pdf"], "fake.pdf", { type: "application/pdf" })),
    ).toBeNull();
  });
});

describe("pageLimitError", () => {
  it("accepts files within the limit", async () => {
    expect(await pageLimitError([await makePdf(50)], 100)).toBeNull();
  });

  it("reports the total when the limit is exceeded", async () => {
    const message = await pageLimitError([await makePdf(150)], 100);
    expect(message).toContain("150 páginas");
    expect(message).toContain("100");
  });

  it("sums pages across files", async () => {
    const message = await pageLimitError(
      [await makePdf(60, "a.pdf"), await makePdf(60, "b.pdf")],
      100,
    );
    expect(message).toContain("120 páginas");
  });
});
