import { useRef, useState } from "react";

interface DropzoneProps {
  onFiles: (files: FileList | null) => void;
  hint: string;
  accept?: string;
  multiple?: boolean;
  disabled?: boolean;
}

/**
 * Accessible file dropzone: mouse, drag & drop and keyboard (Enter/Space).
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
    <div
      role="button"
      tabIndex={disabled ? -1 : 0}
      aria-disabled={disabled || undefined}
      aria-label={`${hint}. También puedes arrastrar archivos aquí o pulsar Enter para abrir el selector.`}
      onClick={openPicker}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          openPicker();
        }
      }}
      onDragOver={(event) => {
        if (disabled) return;
        event.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragOver(false);
        if (!disabled) onFiles(event.dataTransfer.files);
      }}
      className={`border-2 border-dashed rounded-xl p-12 text-center cursor-pointer bg-card transition-all hover:border-primary hover:bg-primary-light focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2 ${
        dragOver
          ? "border-primary bg-primary-light scale-[1.01]"
          : "border-border"
      } ${disabled ? "opacity-60 cursor-not-allowed" : ""}`}
    >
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
      <p className="text-text-secondary">{hint}</p>
    </div>
  );
}
