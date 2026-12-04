import { describe, it, expect } from "vitest";
import {
  DEFAULT_LIMITS,
  displaySize,
  validateSelection,
} from "../config/limits";

const MB = 1024 * 1024;

const limits = {
  maxFileSize: 10 * MB,
  maxTotalUpload: 25 * MB,
  maxFiles: 2,
  maxPages: 100,
  splitMaxPages: 200,
  organizeMaxPages: 200,
};

function file(size: number, name = "doc.pdf"): File {
  return new File([new Uint8Array(size)], name, { type: "application/pdf" });
}

describe("validateSelection", () => {
  it("accepts files within the limits", () => {
    expect(validateSelection([file(5 * MB)], [], limits)).toBeNull();
  });

  it("rejects an oversized file with its name", () => {
    expect(validateSelection([file(11 * MB, "big.pdf")], [], limits)).toContain(
      "big.pdf",
    );
  });

  it("rejects too many files", () => {
    const message = validateSelection([file(1), file(1)], [file(1)], limits);
    expect(message).toContain("2 archivos");
  });

  it("rejects an oversized total selection", () => {
    const totalLimits = { ...limits, maxFileSize: 100 * MB };
    const message = validateSelection(
      [file(20 * MB)],
      [file(10 * MB)],
      totalLimits,
    );
    expect(message).toContain("25 MB");
  });

  it("formats byte sizes for humans", () => {
    expect(displaySize(50 * MB)).toBe("50 MB");
    expect(displaySize(1.5 * MB)).toBe("1.5 MB");
  });

  it("ships defaults that match the backend", () => {
    expect(DEFAULT_LIMITS.maxFiles).toBe(20);
    expect(DEFAULT_LIMITS.maxFileSize).toBe(50 * MB);
    expect(DEFAULT_LIMITS.maxTotalUpload).toBe(100 * MB);
    expect(DEFAULT_LIMITS.maxPages).toBe(100);
    expect(DEFAULT_LIMITS.splitMaxPages).toBe(200);
    expect(DEFAULT_LIMITS.organizeMaxPages).toBe(200);
  });
});
