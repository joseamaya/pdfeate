import { renderHook, act } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach } from "vitest";

import { pageLimitError } from "../lib/pdfPages";
import { usePageGuard } from "../hooks/usePageGuard";

vi.mock("../lib/pdfPages", () => ({ pageLimitError: vi.fn() }));

const mockedPageLimit = vi.mocked(pageLimitError);

function file(name = "doc.pdf"): File {
  return new File(["x"], name, { type: "application/pdf" });
}

beforeEach(() => {
  mockedPageLimit.mockReset();
});

describe("usePageGuard", () => {
  it("blocks the action and reports the page error", async () => {
    mockedPageLimit.mockResolvedValue("demasiadas páginas");
    const onError = vi.fn();
    const action = vi.fn().mockResolvedValue(undefined);
    const { result } = renderHook(() => usePageGuard());

    await act(async () => {
      await result.current.run([file()], 100, onError, action);
    });

    expect(action).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledWith("demasiadas páginas");
    expect(result.current.checking).toBe(false);
  });

  it("runs the action when the selection is valid", async () => {
    mockedPageLimit.mockResolvedValue(null);
    const action = vi.fn().mockResolvedValue(undefined);
    const { result } = renderHook(() => usePageGuard());

    await act(async () => {
      await result.current.run([file()], 100, vi.fn(), action);
    });

    expect(action).toHaveBeenCalledTimes(1);
  });

  it("checks each file separately when perFile is set", async () => {
    mockedPageLimit
      .mockResolvedValueOnce(null)
      .mockResolvedValueOnce("la segunda es enorme");
    const onError = vi.fn();
    const action = vi.fn().mockResolvedValue(undefined);
    const { result } = renderHook(() => usePageGuard());

    await act(async () => {
      await result.current.run([file("a.pdf"), file("b.pdf")], 100, onError, action, {
        perFile: true,
      });
    });

    expect(mockedPageLimit).toHaveBeenCalledTimes(2);
    expect(action).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledWith("la segunda es enorme");
  });

  it("ignores a second run while the first check is in flight", async () => {
    let release: (value: string | null) => void = () => {};
    mockedPageLimit.mockImplementation(
      () => new Promise((resolve) => (release = resolve)),
    );
    const action = vi.fn().mockResolvedValue(undefined);
    const { result } = renderHook(() => usePageGuard());

    await act(async () => {
      const first = result.current.run([file()], 100, vi.fn(), action);
      const second = result.current.run([file()], 100, vi.fn(), action);
      release(null);
      await Promise.all([first, second]);
    });

    expect(action).toHaveBeenCalledTimes(1);
  });
});
