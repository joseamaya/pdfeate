import { render, screen } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import RouteErrorBoundary from "../components/RouteErrorBoundary";

function Boom(): never {
  throw new Error("chunk failed");
}

describe("RouteErrorBoundary", () => {
  it("shows a recovery action instead of a blank screen", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {});

    try {
      render(
        <RouteErrorBoundary>
          <Boom />
        </RouteErrorBoundary>,
      );

      expect(screen.getByRole("alert").textContent).toContain(
        "No se pudo cargar esta sección",
      );
      expect(screen.getByRole("button", { name: "Recargar" })).toBeTruthy();
    } finally {
      consoleError.mockRestore();
    }
  });
});
