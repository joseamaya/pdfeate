import { renderHook, act } from "@testing-library/react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";

import { createJob, getJob, ApiError } from "../api/client";
import { useJobOperation } from "../hooks/useJobOperation";

vi.mock("../api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../api/client")>();
  return { ...actual, createJob: vi.fn(), getJob: vi.fn() };
});

const created = vi.mocked(createJob);
const fetched = vi.mocked(getJob);

const upload = {
  id: "abc",
  filename: "sample.pdf",
  page_count: 3,
  status: "completed",
  error_detail: null,
};

beforeEach(() => {
  vi.useFakeTimers();
  created.mockReset();
  fetched.mockReset();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("useJobOperation", () => {
  it("polls until the job is done and delivers the result", async () => {
    created.mockResolvedValue("job-1");
    fetched
      .mockResolvedValueOnce({
        id: "job-1",
        status: "running",
        stage: "uniendo archivos",
        progress: 60,
        result: null,
        error: null,
      })
      .mockResolvedValueOnce({
        id: "job-1",
        status: "done",
        stage: "completado",
        progress: 100,
        result: { result: upload },
        error: null,
      });

    const onSuccess = vi.fn();
    const { result } = renderHook(() => useJobOperation());

    let pending: Promise<void>;
    await act(async () => {
      pending = result.current.execute(new FormData(), onSuccess, "falló");
      await vi.advanceTimersByTimeAsync(1000);
      await pending;
    });

    expect(onSuccess).toHaveBeenCalledWith({ result: upload });
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBeNull();
    expect(fetched).toHaveBeenCalledTimes(2);
  });

  it("surfaces a failed job as an error", async () => {
    created.mockResolvedValue("job-2");
    fetched.mockResolvedValue({
      id: "job-2",
      status: "error",
      stage: "error",
      progress: 0,
      result: null,
      error: "El PDF está dañado.",
    });

    const onSuccess = vi.fn();
    const { result } = renderHook(() => useJobOperation());

    await act(async () => {
      await result.current.execute(new FormData(), onSuccess, "falló");
    });

    expect(onSuccess).not.toHaveBeenCalled();
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBe("El PDF está dañado.");
  });

  it("stops polling on reset", async () => {
    created.mockResolvedValue("job-3");
    fetched.mockResolvedValue({
      id: "job-3",
      status: "running",
      stage: "procesando",
      progress: 40,
      result: null,
      error: null,
    });

    const { result } = renderHook(() => useJobOperation());

    await act(async () => {
      void result.current.execute(new FormData(), () => {}, "falló");
      await vi.advanceTimersByTimeAsync(500);
      result.current.reset();
      await vi.advanceTimersByTimeAsync(3000);
    });

    expect(result.current.loading).toBe(false);
    expect(fetched.mock.calls.length).toBe(1);
  });

  it("retries transient poll failures and then succeeds", async () => {
    created.mockResolvedValue("job-4");
    fetched
      .mockRejectedValueOnce(new ApiError("ocupado", 429, 1))
      .mockResolvedValueOnce({
        id: "job-4",
        status: "done",
        stage: "completado",
        progress: 100,
        result: { result: upload },
        error: null,
      });

    const onSuccess = vi.fn();
    const { result } = renderHook(() => useJobOperation());

    let pending: Promise<void>;
    await act(async () => {
      pending = result.current.execute(new FormData(), onSuccess, "falló");
      await vi.advanceTimersByTimeAsync(1100);
      await pending;
    });

    expect(onSuccess).toHaveBeenCalledWith({ result: upload });
    expect(result.current.error).toBeNull();
    expect(fetched).toHaveBeenCalledTimes(2);
  });

  it("does not retry a job that no longer exists", async () => {
    created.mockResolvedValue("job-5");
    fetched.mockRejectedValue(
      new ApiError("El trabajo ya no está disponible.", 404),
    );

    const onSuccess = vi.fn();
    const { result } = renderHook(() => useJobOperation());

    await act(async () => {
      await result.current.execute(new FormData(), onSuccess, "falló");
    });

    expect(onSuccess).not.toHaveBeenCalled();
    expect(result.current.error).toContain("no está disponible");
    expect(fetched).toHaveBeenCalledTimes(1);
  });
});
