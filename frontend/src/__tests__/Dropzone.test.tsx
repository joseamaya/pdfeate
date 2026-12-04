import { render, screen, fireEvent } from "@testing-library/react";
import { describe, it, expect, vi } from "vitest";
import Dropzone from "../components/Dropzone";

describe("Dropzone", () => {
  it("renders a native, labelled button and opens the picker on click", () => {
    const click = vi
      .spyOn(HTMLInputElement.prototype, "click")
      .mockImplementation(() => {});

    render(<Dropzone onFiles={() => {}} hint="Sube un PDF" />);
    const zone = screen.getByRole("button", { name: /Sube un PDF/ });

    expect(zone.tagName).toBe("BUTTON");
    expect(zone.getAttribute("aria-label")).toContain("Sube un PDF");

    fireEvent.click(zone);
    expect(click).toHaveBeenCalledTimes(1);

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

    expect(zone.getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(zone);
    expect(click).not.toHaveBeenCalled();

    click.mockRestore();
  });

  it("forwards files from the input and resets its value", () => {
    const onFiles = vi.fn();
    const { container } = render(<Dropzone onFiles={onFiles} hint="Sube un PDF" />);
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    const file = new File(["x"], "doc.pdf", { type: "application/pdf" });

    fireEvent.change(input, { target: { files: [file] } });

    expect(onFiles).toHaveBeenCalledTimes(1);
    expect(input.value).toBe("");
  });

  it("ignores drops when disabled", () => {
    const onFiles = vi.fn();
    render(<Dropzone onFiles={onFiles} hint="Sube un PDF" disabled />);

    const file = new File(["x"], "doc.pdf", { type: "application/pdf" });
    fireEvent.drop(screen.getByRole("button", { name: /Sube un PDF/ }), {
      dataTransfer: { files: [file] },
    });

    expect(onFiles).not.toHaveBeenCalled();
  });
});
