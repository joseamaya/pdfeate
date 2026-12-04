import { useState, useCallback } from "react";

import { validateSelection } from "../config/limits";

interface UseFileUploadOptions {
  validate?: (file: File) => boolean;
  multiple?: boolean;
  onError?: (message: string) => void;
}

function fileKey(file: File): string {
  return `${file.name}:${file.size}:${file.lastModified}`;
}

export function useFileUpload({
  validate,
  multiple = false,
  onError,
}: UseFileUploadOptions = {}) {
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);

  const handleFiles = useCallback(
    (files: FileList | null) => {
      if (!files || files.length === 0) return;

      const typed = Array.from(files).filter((f) => !validate || validate(f));
      if (typed.length === 0) {
        onError?.("El archivo no es válido para esta operación.");
        return;
      }

      const base = multiple ? selectedFiles : [];
      const seen = new Set(base.map(fileKey));
      const unique = typed.filter((file) => !seen.has(fileKey(file)));
      if (unique.length === 0) return;

      // Dedupe first: re-selecting an existing file must not count against
      // the total size or the file count.
      const problem = validateSelection(unique, base);
      if (problem) {
        onError?.(problem);
        return;
      }

      setSelectedFiles(multiple ? [...base, ...unique] : unique.slice(0, 1));
    },
    [validate, multiple, onError, selectedFiles],
  );

  const removeFile = useCallback((index: number) => {
    setSelectedFiles((prev) => prev.filter((_, i) => i !== index));
  }, []);

  const clearFiles = useCallback(() => {
    setSelectedFiles([]);
  }, []);

  return {
    selectedFiles,
    handleFiles,
    removeFile,
    clearFiles,
    setSelectedFiles,
  };
}
