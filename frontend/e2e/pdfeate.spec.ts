import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const fixture = resolve(process.cwd(), "../backend/tests/fixtures/sample.pdf");
const pdfBuffer = readFileSync(fixture);

function pdfFile(name: string) {
  return { name, mimeType: "application/pdf", buffer: pdfBuffer };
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
