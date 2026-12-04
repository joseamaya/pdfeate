import { useState } from "react";
import { useFileUpload } from "../hooks/useFileUpload";
import { useJobOperation } from "../hooks/useJobOperation";
import { getDownloadUrl } from "../api/client";
import type { UploadResult } from "../api/client";
import Skeleton from "../components/Skeleton";
import ProgressBar from "../components/ProgressBar";
import EmptyState from "../components/EmptyState";
import ErrorState from "../components/ErrorState";
import Dropzone from "../components/Dropzone";
import { getLimits } from "../config/limits";
import { usePageGuard } from "../hooks/usePageGuard";
import { useToast } from "../components/Toast";

export default function ConvertSection() {
  const { loading, error, progress, stage, execute, reset } = useJobOperation();
  const { checking, run } = usePageGuard();
  const { toast } = useToast();
  const {
    selectedFiles,
    handleFiles,
    removeFile,
    clearFiles,
  } = useFileUpload({
    multiple: true,
    validate: (f) => f.type === "application/pdf" || f.name.endsWith(".pdf"),
    onError: (message) => toast(message, "error"),
  });
  const [results, setResults] = useState<UploadResult[]>([]);

  function handleUpload() {
    return run(
      selectedFiles,
      getLimits().maxPages,
      (message) => toast(message, "error"),
      async () => {
        const form = new FormData();
        selectedFiles.forEach((file) => form.append("files", file));
        form.append("operation", "convert");

        await execute(
          form,
          (data) => {
            if (data.results) {
              setResults(data.results);
              toast("Conversión completada", "success");
            }
          },
          "Error al subir los archivos",
        );
      },
      { perFile: true },
    );
  }

  function handleReset() {
    reset();
    clearFiles();
    setResults([]);
  }

  const hasContent = selectedFiles.length > 0 || loading || error || results.length > 0;

  return (
    <div>
      {!hasContent && (
        <EmptyState
          icon="🖼️"
          title="Convierte tus PDFs a JPG"
          description="Cada página del PDF se convertirá en una imagen JPG de alta calidad"
        />
      )}

      <Dropzone
        onFiles={(files) => {
          reset();
          setResults([]);
          handleFiles(files);
        }}
        accept=".pdf"
        multiple
        disabled={loading || checking}
        hint="Arrastra los PDFs aquí o haz clic para seleccionarlos"
      />

      {selectedFiles.length > 0 && !results.length && (
        <div className="mt-4 bg-card border border-border rounded-xl p-4 animate-fade-in">
          <div className="space-y-2">
            {selectedFiles.map((file, i) => (
              <div key={i} className="flex justify-between items-center group">
                <span className="text-sm text-text truncate">{file.name}</span>
                <button aria-label="Quitar archivo"
                  type="button"
                  className="text-error bg-transparent border-none cursor-pointer text-lg p-0 opacity-0 group-hover:opacity-100 focus-visible:opacity-100 transition-opacity disabled:opacity-40 disabled:cursor-not-allowed"
                  onClick={() => removeFile(i)}
                  disabled={loading}
                >
                  ✕
                </button>
              </div>
            ))}
          </div>
          <div className="flex items-center gap-3 mt-4">
            <button
              type="button"
              className="bg-primary text-white rounded-md text-sm font-medium cursor-pointer px-4 py-2 transition-all hover:bg-primary-hover disabled:opacity-50 disabled:cursor-not-allowed"
              onClick={handleUpload}
              disabled={loading || selectedFiles.length === 0}
            >
              {loading || checking ? (
                <span className="inline-flex items-center gap-2">
                  <span className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
                  {checking ? "Comprobando páginas…" : stage || "Procesando..."}
                </span>
              ) : (
                "Subir y convertir"
              )}
            </button>
            {loading && (
              <span className="text-xs text-text-secondary">{progress}%</span>
            )}
          </div>
          {loading && <ProgressBar progress={progress} className="mt-3" />}
        </div>
      )}

      {loading && !selectedFiles.length && (
        <div className="mt-4 bg-card border border-border rounded-xl p-4 animate-fade-in">
          <Skeleton rows={2} height="h-5" />
          <ProgressBar progress={progress} className="mt-3" />
        </div>
      )}

      {error && <ErrorState message={error} onRetry={handleUpload} />}

      {results.length > 0 && (
        <div className="mt-4 animate-fade-in">
          {results.map((r, i) => (
            <div key={i} className="flex justify-between items-center bg-card border border-border rounded-xl p-3 mb-2 transition-all hover:shadow-sm">
              <div className="flex items-center gap-2 min-w-0">
                <span className={`w-2.5 h-2.5 rounded-full flex-shrink-0 ${r.status === "completed" ? "bg-success" : "bg-error"}`} />
                <span className="text-sm text-text truncate">{r.filename}</span>
                {r.status === "completed" && (
                  <span className="bg-primary-light text-primary text-xs font-semibold px-2 py-0.5 rounded-full flex-shrink-0">
                    {r.page_count} págs
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2 flex-shrink-0 ml-2">
                {r.status === "completed" && r.id && (
                  <a
                    href={getDownloadUrl(r.id)}
                    className="bg-success text-white rounded-md text-sm font-medium cursor-pointer px-4 py-2 no-underline transition-all hover:bg-green-700"
                    download
                  >
                    Descargar ZIP
                  </a>
                )}
                {r.status === "error" && (
                  <span className="text-error text-xs">{r.error_detail}</span>
                )}
              </div>
            </div>
          ))}
          <button
            type="button"
            className="bg-border text-text rounded-md text-sm font-medium cursor-pointer px-4 py-2 mt-2 transition-all hover:bg-stone-300"
            onClick={handleReset}
          >
            Limpiar todo
          </button>
        </div>
      )}
    </div>
  );
}
