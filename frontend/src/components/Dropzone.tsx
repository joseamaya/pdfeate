import { useRef, useState } from "react";

interface DropzoneProps {
  onFiles: (files: FileList | null) => void;
  hint: string;
  accept?: string;
  multiple?: boolean;
  disabled?: boolean;
}

/**
 * Accessible file dropzone: click, drag & drop and keyboard (native button).
 */
export default function Dropzone({
  onFiles,
  hint,
  accept,
  multiple = false,
  disabled = false,
}: DropzoneProps) {
  const [dragOver, setDragOver] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  function openPicker() {
    if (!disabled) inputRef.current?.click();
  }

  return (
    <div>
      <input
        ref={inputRef}
        type="file"
        accept={accept}
        multiple={multiple}
        className="sr-only"
        tabIndex={-1}
        aria-hidden="true"
        onClick={(event) => event.stopPropagation()}
        onChange={(event) => {
          onFiles(event.target.files);
          event.target.value = "";
        }}
      />
      <button
        type="button"
        aria-disabled={disabled || undefined}
        aria-label={`${hint}. También puedes arrastrar archivos aquí o pulsar Enter para abrir el selector.`}
        onClick={openPicker}
        onDragOver={(event) => {
          if (disabled || !event.dataTransfer.types.includes("Files")) return;
          event.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node)) {
            setDragOver(false);
          }
        }}
        onDrop={(event) => {
          event.preventDefault();
          setDragOver(false);
          if (!disabled && event.dataTransfer.files.length > 0) {
            onFiles(event.dataTransfer.files);
          }
        }}
        className={`w-full border-2 border-dashed rounded-xl p-12 text-center bg-card transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 ${
          dragOver
            ? "border-primary bg-primary-light scale-[1.01]"
            : "border-border"
        } ${
          disabled
            ? "opacity-60 cursor-not-allowed"
            : "cursor-pointer hover:border-primary hover:bg-primary-light"
        }`}
      >
        <span className="block text-text-secondary">{hint}</span>
      </button>
    </div>
  );
}
