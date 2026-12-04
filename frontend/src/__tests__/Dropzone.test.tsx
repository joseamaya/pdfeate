import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import Dropzone from "../components/Dropzone";

describe("Dropzone", () => {
  it("is reachable and operable with the keyboard", () => {
    const click = vi
      .spyOn(HTMLInputElement.prototype, "click")
      .mockImplementation(() => {});

    render(<Dropzone onFiles={() => {}} hint="Sube un PDF" />);

    const zone = screen.getByRole("button", { name: /Sube un PDF/ });
    expect(zone.getAttribute("tabindex")).toBe("0");

    fireEvent.keyDown(zone, { key: "Enter" });
    expect(click).toHaveBeenCalledTimes(1);

    fireEvent.keyDown(zone, { key: " " });
    expect(click).toHaveBeenCalledTimes(2);

    click.mockRestore();
  });

  it("forwards dropped files", () => {
    const onFiles = vi.fn();
    render(<Dropzone onFiles={onFiles} hint="Sube un PDF" />);

    const file = new File(["x"], "doc.pdf", { type: "application/pdf" });
    fireEvent.drop(screen.getByRole("button", { name: /Sube un PDF/ }), {
      dataTransfer: { files: [file] },
    });

    expect(onFiles).toHaveBeenCalledTimes(1);
    expect(onFiles.mock.calls[0][0][0].name).toBe("doc.pdf");
  });

  it("does not open the picker when disabled", () => {
    const click = vi
      .spyOn(HTMLInputElement.prototype, "click")
      .mockImplementation(() => {});

    render(<Dropzone onFiles={() => {}} hint="Sube un PDF" disabled />);
    const zone = screen.getByRole("button", { name: /Sube un PDF/ });

    expect(zone.getAttribute("tabindex")).toBe("-1");
    fireEvent.click(zone);
    expect(click).not.toHaveBeenCalled();

    click.mockRestore();
  });
});
