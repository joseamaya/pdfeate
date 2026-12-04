import { renderHook, act } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import { useFileUpload } from "../hooks/useFileUpload";

function fileList(files: File[]): FileList {
  return {
    ...files,
    length: files.length,
    item: (index: number) => files[index] ?? null,
  } as unknown as FileList;
}

function file(name = "doc.pdf", size = 10): File {
  return new File([new Uint8Array(size)], name, { type: "application/pdf" });
}

describe("useFileUpload", () => {
  it("dedupes before validating so re-selecting does not double count", () => {
    const onError = vi.fn();
    const { result } = renderHook(() =>
      useFileUpload({ multiple: true, onError }),
    );
    const doc = file();

    act(() => result.current.handleFiles(fileList([doc])));
    act(() => result.current.handleFiles(fileList([doc])));

    expect(result.current.selectedFiles).toHaveLength(1);
    expect(onError).not.toHaveBeenCalled();
  });

  it("reports an error instead of silently ignoring an invalid file", () => {
    const onError = vi.fn();
    const { result } = renderHook(() =>
      useFileUpload({ validate: () => false, onError }),
    );

    act(() => result.current.handleFiles(fileList([file("other.txt")])));

    expect(result.current.selectedFiles).toHaveLength(0);
    expect(onError).toHaveBeenCalledWith(
      "El archivo no es válido para esta operación.",
    );
  });

  it("keeps only the first file in single-file mode", () => {
    const { result } = renderHook(() => useFileUpload({ multiple: false }));

    act(() => result.current.handleFiles(fileList([file("a.pdf"), file("b.pdf")])));

    expect(result.current.selectedFiles.map((f) => f.name)).toEqual(["a.pdf"]);
  });
});
