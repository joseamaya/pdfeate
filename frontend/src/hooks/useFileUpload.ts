import { useState, useCallback } from "react";

import { validateSelection } from "../config/limits";

interface UseFileUploadOptions {
  validate?: (file: File) => boolean;
  multiple?: boolean;
  onError?: (message: string) => void;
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
      if (typed.length === 0) return;

      const problem = validateSelection(typed, multiple ? selectedFiles : []);
      if (problem) {
        onError?.(problem);
        return;
      }

      setSelectedFiles((prev) => {
        if (!multiple) return typed.slice(0, 1);
        const key = (f: File) => `${f.name}:${f.size}:${f.lastModified}`;
        const seen = new Set(prev.map(key));
        return [...prev, ...typed.filter((f) => !seen.has(key(f)))];
      });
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
