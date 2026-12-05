import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { PDFDocument } from "pdf-lib";

const fixture = fileURLToPath(
  new URL("../../backend/tests/fixtures/sample.pdf", import.meta.url),
);
const pdfBuffer = readFileSync(fixture);

function pdfFile(name: string) {
  return { name, mimeType: "application/pdf", buffer: pdfBuffer };
}

async function makePdf(pages: number): Promise<Buffer> {
  const document = await PDFDocument.create();
  for (let index = 0; index < pages; index++) {
    document.addPage([200, 200]);
  }
  return Buffer.from(await document.save());
}

test("deep links load the SPA", async ({ page }) => {
  await page.goto("/organize");

  await expect(
    page.getByRole("heading", { name: "Organizar páginas" }),
  ).toBeVisible();
});

test("merges two PDFs and offers the download", async ({ page }) => {
  await page.goto("/merge");

  await page.locator('input[type="file"]').setInputFiles([
    pdfFile("a.pdf"),
    pdfFile("b.pdf"),
  ]);
  await page.getByRole("button", { name: "Unir y descargar PDF" }).click();

  await expect(page.getByText("PDF unificado")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText("6 págs")).toBeVisible();

  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Descargar PDF" }).click(),
  ]);
  expect(download.suggestedFilename()).toMatch(/\.pdf$/i);
});

test("rejects an over-limit PDF before calling the API", async ({ page }) => {
  const jobRequests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/api/jobs")) jobRequests.push(request.url());
  });
  const workerLoaded = page.waitForRequest((request) =>
    request.url().includes("pdfPages.worker"),
  );

  await page.goto("/convert");
  await page.locator('input[type="file"]').setInputFiles({
    name: "big.pdf",
    mimeType: "application/pdf",
    buffer: await makePdf(150),
  });
  await page.getByRole("button", { name: "Subir y convertir" }).click();

  await workerLoaded;
  await expect(page.getByText(/150 páginas/)).toBeVisible();
  expect(jobRequests).toHaveLength(0);
});

test("surfaces the upload quota error", async ({ page }) => {
  await page.goto("/merge");
  await page.locator('input[type="file"]').setInputFiles({
    name: "big.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.alloc(2 * 1024 * 1024),
  });
  await page.getByRole("button", { name: "Unir y descargar PDF" }).click();

  await expect(page.getByText(/cuota de subida/i)).toBeVisible({
    timeout: 20_000,
  });
});
