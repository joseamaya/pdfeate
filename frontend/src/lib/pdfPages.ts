/**
 * Page counting is lazy-loaded so pdf-lib never enters the initial bundle.
 * Returns null when the file cannot be parsed; the server remains the source
 * of truth in that case.
 */
export async function countPages(file: File): Promise<number | null> {
  const isPdf =
    file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");
  if (!isPdf) return 1;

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
