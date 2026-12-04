import { useState, useCallback } from "react";

interface UseFileUploadOptions {
  validate?: (file: File) => boolean;
  multiple?: boolean;
}

export function useFileUpload({ validate, multiple = false }: UseFileUploadOptions = {}) {
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);

  const handleFiles = useCallback(
    (files: FileList | null) => {
      if (!files || files.length === 0) return;
      const valid = Array.from(files).filter((f) => !validate || validate(f));
      if (valid.length === 0) return;

      setSelectedFiles((prev) => {
        if (!multiple) return valid.slice(0, 1);
        const key = (f: File) => `${f.name}:${f.size}:${f.lastModified}`;
        const seen = new Set(prev.map(key));
        return [...prev, ...valid.filter((f) => !seen.has(key(f)))];
      });
    },
    [validate, multiple],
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
