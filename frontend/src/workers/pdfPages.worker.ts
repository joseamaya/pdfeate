import { PDFDocument } from "pdf-lib";

interface CountRequest {
  id: number;
  bytes: ArrayBuffer;
}

interface CountResponse {
  id: number;
  pages: number | null;
}

const workerScope = self as unknown as {
  onmessage: ((event: MessageEvent<CountRequest>) => void) | null;
  postMessage: (message: CountResponse) => void;
};

workerScope.onmessage = async (event: MessageEvent<CountRequest>) => {
  const { id, bytes } = event.data;
  try {
    const document = await PDFDocument.load(new Uint8Array(bytes), {
      ignoreEncryption: true,
      updateMetadata: false,
    });
    workerScope.postMessage({ id, pages: document.getPageCount() });
  } catch {
    workerScope.postMessage({ id, pages: null });
  }
};
