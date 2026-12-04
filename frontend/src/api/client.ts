export interface UploadResult {
  id: string | null;
  filename: string;
  page_count: number;
  status: string;
  error_detail: string | null;
}

export interface JobResultPayload {
  results?: UploadResult[];
  result?: UploadResult;
}

export interface JobSnapshot {
  id: string;
  status: "queued" | "running" | "done" | "error";
  stage: string;
  progress: number;
  result: JobResultPayload | null;
  error: string | null;
}

export class ApiError extends Error {
  readonly status: number;
  readonly retryAfter: number | null;

  constructor(message: string, status: number, retryAfter: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

function uploadFormData(url: string, formData: FormData, onProgress?: (pct: number) => void): Promise<Response> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) {
        onProgress(Math.round((e.loaded / e.total) * 100));
      }
    };

    xhr.onload = () => {
      resolve(new Response(xhr.responseText, {
        status: xhr.status,
        statusText: xhr.statusText,
        headers: { "content-type": xhr.getResponseHeader("content-type") ?? "" },
      }));
    };

    xhr.onerror = () => reject(new Error("Network error"));
    xhr.ontimeout = () => reject(new Error("Request timed out"));

    xhr.send(formData);
  });
}

const STATUS_MESSAGES: Record<number, string> = {
  413: "El archivo es demasiado grande o supera el límite de la operación.",
  429: "Demasiadas solicitudes. Espera un momento e inténtalo de nuevo.",
  503: "El servidor está ocupado. Inténtalo de nuevo en unos segundos.",
};

function formatDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) =>
        item && typeof item === "object" && "msg" in item
          ? String((item as { msg: unknown }).msg)
          : "",
      )
      .filter(Boolean)
      .join(" ");
  }
  return "";
}

/** Turn an API response into a readable Error (never raw JSON). */
async function apiError(res: Response, fallback: string): Promise<Error> {
  const statusMessage = STATUS_MESSAGES[res.status];

  // Never surface proxy/HTML error pages or internal 5xx text.
  if (res.status >= 500) {
    return new Error(statusMessage || fallback);
  }

  let raw: string;
  try {
    raw = await res.text();
  } catch {
    raw = "";
  }

  let detail = "";
  if (raw) {
    try {
      const body = JSON.parse(raw) as { detail?: unknown };
      detail = formatDetail(body?.detail);
    } catch {
      const contentType = res.headers.get("content-type") ?? "";
      if (contentType.startsWith("text/plain") && raw.length <= 200) {
        detail = raw.trim();
      }
    }
  }

  return new ApiError(
    detail || statusMessage || fallback,
    res.status,
    retryAfterSeconds(res),
  );
}

function retryAfterSeconds(res: Response): number | null {
  const header = res.headers.get("retry-after");
  if (!header) return null;
  const seconds = Number(header);
  return Number.isFinite(seconds) && seconds > 0 ? seconds : null;
}

export async function uploadPdfs(
  files: File[],
  onProgress?: (pct: number) => void,
): Promise<UploadResult[]> {
  const formData = new FormData();
  files.forEach((file) => formData.append("files", file));

  const res = await uploadFormData("/api/upload", formData, onProgress);

  if (!res.ok) {
    throw await apiError(res, "No se pudo convertir el PDF.");
  }

  return res.json();
}

export async function mergeUpload(
  files: File[],
  onProgress?: (pct: number) => void,
): Promise<UploadResult> {
  const formData = new FormData();
  files.forEach((file) => formData.append("files", file));

  const res = await uploadFormData("/api/merge", formData, onProgress);

  if (!res.ok) {
    throw await apiError(res, "No se pudieron unir los archivos.");
  }

  return res.json();
}

export async function splitPdf(
  file: File,
  mode: string,
  everyN?: number,
  ranges?: string,
  onProgress?: (pct: number) => void,
): Promise<UploadResult> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("mode", mode);
  if (everyN !== undefined) formData.append("every_n", String(everyN));
  if (ranges !== undefined) formData.append("ranges", ranges);

  const res = await uploadFormData("/api/split", formData, onProgress);

  if (!res.ok) {
    throw await apiError(res, "No se pudo dividir el PDF.");
  }

  return res.json();
}

export async function compressPdf(
  file: File,
  quality: number,
  reduceDpi: boolean,
  onProgress?: (pct: number) => void,
): Promise<UploadResult> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("quality", String(quality));
  formData.append("reduce_dpi", String(reduceDpi));

  const res = await uploadFormData("/api/compress", formData, onProgress);

  if (!res.ok) {
    throw await apiError(res, "No se pudo comprimir el PDF.");
  }

  return res.json();
}

export interface PageOp {
  page: number;
  rotate: number;
}

export async function organizeUpload(
  file: File,
  onProgress?: (pct: number) => void,
): Promise<UploadResult> {
  const formData = new FormData();
  formData.append("file", file);

  const res = await uploadFormData("/api/organize/upload", formData, onProgress);

  if (!res.ok) {
    throw await apiError(res, "No se pudo subir el PDF.");
  }

  return res.json();
}

export async function organizeApply(fileId: string, pages: PageOp[]): Promise<UploadResult> {
  const res = await fetch("/api/organize/apply", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ file_id: fileId, pages }),
  });

  if (!res.ok) {
    throw await apiError(res, "No se pudieron aplicar los cambios.");
  }

  return res.json();
}

export function getThumbnailUrl(fileId: string, page: number): string {
  return `/api/organize/thumbnail/${fileId}/${page}`;
}

export async function organizeCleanup(fileId: string): Promise<void> {
  await fetch(`/api/organize/cleanup/${fileId}`, { method: "DELETE" });
}

export async function extractPages(
  file: File,
  pages: string,
  output: "zip" | "pdf",
  onProgress?: (pct: number) => void,
): Promise<UploadResult> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("pages", pages);
  formData.append("output", output);

  const res = await uploadFormData("/api/extract", formData, onProgress);

  if (!res.ok) {
    throw await apiError(res, "No se pudieron extraer las páginas.");
  }

  return res.json();
}

export async function addWatermark(
  file: File,
  text: string,
  opacity: number,
  position: string,
  onProgress?: (pct: number) => void,
): Promise<UploadResult> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("text", text);
  formData.append("opacity", String(opacity));
  formData.append("position", position);

  const res = await uploadFormData("/api/watermark", formData, onProgress);

  if (!res.ok) {
    throw await apiError(res, "No se pudo añadir la marca de agua.");
  }

  return res.json();
}

export async function protectPdf(
  file: File,
  password: string,
  onProgress?: (pct: number) => void,
): Promise<UploadResult> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("password", password);

  const res = await uploadFormData("/api/protect", formData, onProgress);

  if (!res.ok) {
    throw await apiError(res, "No se pudo proteger el PDF.");
  }

  return res.json();
}

export async function unlockPdf(
  file: File,
  password: string,
  onProgress?: (pct: number) => void,
): Promise<UploadResult> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("password", password);

  const res = await uploadFormData("/api/unlock", formData, onProgress);

  if (!res.ok) {
    throw await apiError(res, "No se pudo quitar la contraseña.");
  }

  return res.json();
}

export async function createJob(
  formData: FormData,
  onProgress?: (pct: number) => void,
): Promise<string> {
  const res = await uploadFormData("/api/jobs", formData, onProgress);
  if (!res.ok) {
    throw await apiError(res, "No se pudo iniciar la operación.");
  }
  const data = (await res.json()) as { job_id?: string };
  if (!data.job_id) {
    throw new Error("Respuesta inválida del servidor.");
  }
  return data.job_id;
}

export async function getJob(
  jobId: string,
  signal?: AbortSignal,
): Promise<JobSnapshot> {
  // Combine the caller's signal with a per-request timeout so a stalled
  // response cannot hang the poll loop forever.
  const timeout = AbortSignal.timeout(15_000);
  const combined = signal ? AbortSignal.any([signal, timeout]) : timeout;

  const res = await fetch(`/api/jobs/${jobId}`, { signal: combined });
  if (!res.ok) {
    if (res.status === 404) {
      throw new ApiError(
        "El trabajo ya no está disponible. Inténtalo de nuevo.",
        404,
      );
    }
    throw await apiError(res, "No se pudo consultar el estado del trabajo.");
  }
  return (await res.json()) as JobSnapshot;
}

export function getDownloadUrl(id: string): string {
  return `/api/download/${id}`;
}

export function getPdfDownloadUrl(id: string, name?: string): string {
  const params = name ? `?name=${encodeURIComponent(name)}` : "";
  return `/api/download-pdf/${id}${params}`;
}
