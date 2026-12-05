import contextlib
import io
import logging
from functools import lru_cache
import os
import re
import subprocess
import tempfile
import uuid
import zipfile
from pathlib import Path

from pdf2image import convert_from_bytes
from PIL import Image
from pypdf import PdfReader, PdfWriter
from reportlab.lib.colors import Color
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as rl_canvas

from app.config import (
    UPLOAD_DIR,
    JPG_QUALITY,
    PDF_DPI,
    SPLIT_MAX_PAGES,
    COMPRESS_QUALITY,
    COMPRESS_DPI,
    MAX_IMAGE_PIXELS,
    THUMBNAIL_SIZE,
    THUMBNAIL_QUALITY,
    ORGANIZE_MAX_PAGES,
)
from app.services.pdf_validation import safe_stem

A4_WIDTH_IN = 8.27
A4_HEIGHT_IN = 11.69

_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _is_valid_id(file_id: str) -> bool:
    return bool(_ID_RE.fullmatch(file_id or ""))


def _page_sort_key(path: str) -> int:
    """pdftoppm names pages with a numeric suffix; sort them numerically."""
    match = re.search(r"-(\d+)\.\w+$", Path(path).name)
    return int(match.group(1)) if match else 0


def _a4_canvas(img: Image.Image) -> Image.Image:
    a4_w = int(A4_WIDTH_IN * PDF_DPI)
    a4_h = int(A4_HEIGHT_IN * PDF_DPI)
    page = Image.new("RGB", (a4_w, a4_h), (255, 255, 255))
    img.thumbnail((a4_w, a4_h), Image.LANCZOS)
    page.paste(img, ((a4_w - img.width) // 2, (a4_h - img.height) // 2))
    return page


def _images_to_pdf(image_paths: list[Path], output_path: Path, quality: int) -> None:
    """Assemble a PDF from image files. Images are loaded lazily, one at a time."""
    images = [Image.open(path) for path in image_paths]
    try:
        images[0].save(
            output_path,
            save_all=True,
            append_images=images[1:],
            format="PDF",
            quality=quality,
        )
    finally:
        for image in images:
            image.close()


_WATERMARK_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)


@lru_cache(maxsize=1)
def _watermark_font_name() -> str:
    for font_path in _WATERMARK_FONT_CANDIDATES:
        if Path(font_path).exists():
            try:
                pdfmetrics.registerFont(TTFont("PdfeateBold", font_path))
                return "PdfeateBold"
            except Exception:
                logger.warning("No se pudo registrar %s", font_path, exc_info=True)

    raise ValueError(
        "El texto contiene caracteres que necesitan una fuente Unicode "
        "y el servidor no tiene ninguna disponible."
    )


logger = logging.getLogger("pdfeate.pdf")


class PdfService:
    def process_pdf(self, file_bytes: bytes, filename: str) -> tuple[str, int, str]:
        base_name = safe_stem(filename)
        zip_id = uuid.uuid4().hex
        zip_path = UPLOAD_DIR / f"{zip_id}.zip"

        with tempfile.TemporaryDirectory() as tmp:
            paths = convert_from_bytes(
                file_bytes,
                dpi=PDF_DPI,
                fmt="jpeg",
                jpegopt={"quality": JPG_QUALITY},
                output_folder=tmp,
                paths_only=True,
                thread_count=1,
            )
            if not paths:
                raise ValueError("El PDF no contiene páginas.")
            paths.sort(key=_page_sort_key)

            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as zf:
                for i, path in enumerate(paths, start=1):
                    zf.write(path, arcname=f"{base_name}_page_{i}.jpg")

        return base_name, len(paths), zip_id

    def merge_files(self, file_list: list[tuple[bytes, str]]) -> tuple[str, int]:
        writer = PdfWriter()
        # pypdf keeps indirect references into the source readers, so they must
        # stay alive until writer.write() below.
        readers = []
        total = 0

        with tempfile.TemporaryDirectory() as tmp:
            for idx, (file_bytes, filename) in enumerate(file_list):
                suffix = Path(filename).suffix.lower()
                if suffix == ".pdf":
                    reader = PdfReader(io.BytesIO(file_bytes))
                    if reader.is_encrypted:
                        try:
                            if not reader.decrypt(""):
                                raise ValueError(f"{filename} está protegido con contraseña.")
                        except ValueError:
                            raise
                        except Exception:
                            raise ValueError(f"{filename} está protegido con contraseña.")
                    readers.append(reader)
                    for page in reader.pages:
                        writer.add_page(page)
                    total += len(reader.pages)
                    continue

                img = Image.open(io.BytesIO(file_bytes))
                try:
                    if img.width * img.height > MAX_IMAGE_PIXELS:
                        raise ValueError(f"{filename} tiene una resolución demasiado alta.")
                    canvas = _a4_canvas(img.convert("RGB"))
                    page_path = Path(tmp) / f"image_{idx}.pdf"
                    canvas.save(page_path, format="PDF", quality=JPG_QUALITY)
                finally:
                    img.close()

                image_reader = PdfReader(page_path)
                readers.append(image_reader)
                writer.add_page(image_reader.pages[0])
                total += 1

        if total == 0:
            raise ValueError("No hay páginas para unir.")

        file_id = uuid.uuid4().hex
        output_path = UPLOAD_DIR / f"{file_id}.pdf"
        writer.write(output_path)
        return file_id, total

    @staticmethod
    def _parse_ranges(ranges_str: str, total_pages: int) -> list[list[int]]:
        groups: list[list[int]] = []
        seen: set[int] = set()
        for part in ranges_str.split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                start_str, end_str = part.split("-", 1)
                start = int(start_str.strip())
                end = int(end_str.strip())
            else:
                start = end = int(part)
            if start < 1 or end > total_pages or start > end:
                raise ValueError(
                    f"Rango inválido: {part}. El PDF tiene {total_pages} páginas (1-{total_pages})."
                )
            page_nums = list(range(start, end + 1))
            if any(p in seen for p in page_nums):
                raise ValueError(f"Rango {part} se solapa con otro rango.")
            seen.update(page_nums)
            groups.append(page_nums)
        if not groups:
            raise ValueError("No se especificaron rangos válidos.")
        return groups

    @staticmethod
    def _compute_page_groups(
        total_pages: int, mode: str, every_n: int | None = None, ranges: str | None = None
    ) -> list[list[int]]:
        if mode == "all":
            return [[i] for i in range(1, total_pages + 1)]
        if mode == "every":
            n = every_n or 1
            return [list(range(i, min(i + n, total_pages + 1))) for i in range(1, total_pages + 1, n)]
        if mode == "ranges":
            if not ranges:
                raise ValueError("El modo 'ranges' requiere el parámetro 'ranges'.")
            return PdfService._parse_ranges(ranges, total_pages)
        raise ValueError(f"Modo de división desconocido: {mode}")

    def split_pdf(
        self,
        file_bytes: bytes,
        filename: str,
        mode: str,
        every_n: int | None = None,
        ranges: str | None = None,
    ) -> tuple[str, int, str]:
        base_name = safe_stem(filename)
        reader = PdfReader(io.BytesIO(file_bytes))
        total_pages = len(reader.pages)
        if total_pages == 0:
            raise ValueError("El PDF no contiene páginas.")
        if total_pages > SPLIT_MAX_PAGES:
            raise ValueError(
                f"El PDF tiene {total_pages} páginas. "
                f"El límite máximo es {SPLIT_MAX_PAGES}."
            )
        groups = self._compute_page_groups(total_pages, mode, every_n, ranges)
        zip_id = uuid.uuid4().hex
        zip_path = UPLOAD_DIR / f"{zip_id}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for idx, page_nums in enumerate(groups, start=1):
                writer = PdfWriter()
                for pn in page_nums:
                    writer.add_page(reader.pages[pn - 1])
                buf = io.BytesIO()
                writer.write(buf)
                buf.seek(0)
                if len(groups) == 1:
                    zf.writestr(f"{base_name}.pdf", buf.read())
                else:
                    zf.writestr(f"{base_name}_parte_{idx}.pdf", buf.read())
        return base_name, total_pages, zip_id

    def compress_pdf(
        self, file_bytes: bytes, filename: str, quality: int = COMPRESS_QUALITY, reduce_dpi: bool = True
    ) -> tuple[str, int, str]:
        base_name = safe_stem(filename)
        file_id = uuid.uuid4().hex
        output_path = UPLOAD_DIR / f"{file_id}.pdf"

        try:
            subprocess.run(["gs", "--version"], capture_output=True, check=True)
            self._compress_with_gs(file_bytes, output_path, quality)
            total_pages = len(PdfReader(io.BytesIO(file_bytes)).pages)
        except (FileNotFoundError, subprocess.CalledProcessError):
            total_pages = self._compress_with_pillow(file_bytes, output_path, quality, reduce_dpi)

        return base_name, total_pages, file_id

    @staticmethod
    def _compress_with_gs(file_bytes: bytes, output_path: Path, quality: int) -> None:
        if quality >= 80:
            pdf_settings = "/printer"
        elif quality >= 40:
            pdf_settings = "/ebook"
        else:
            pdf_settings = "/screen"

        subprocess.run(
            [
                "gs",
                "-sDEVICE=pdfwrite",
                "-dCompatibilityLevel=1.4",
                f"-dPDFSETTINGS={pdf_settings}",
                "-dNOPAUSE",
                "-dQUIET",
                "-dBATCH",
                "-dNumRenderingThreads=4",
                f"-sOutputFile={output_path}",
                "-",
            ],
            input=file_bytes,
            capture_output=True,
            check=True,
        )

    @staticmethod
    def _compress_with_pillow(file_bytes: bytes, output_path: Path, quality: int, reduce_dpi: bool) -> int:
        dpi = COMPRESS_DPI if reduce_dpi else PDF_DPI
        with tempfile.TemporaryDirectory() as tmp:
            paths = convert_from_bytes(
                file_bytes,
                dpi=dpi,
                fmt="jpeg",
                jpegopt={"quality": quality},
                output_folder=tmp,
                paths_only=True,
                thread_count=1,
            )
            if not paths:
                raise ValueError("El PDF no contiene páginas.")
            paths.sort(key=_page_sort_key)
            _images_to_pdf(paths, output_path, quality)
            return len(paths)

    def organize_upload(self, file_bytes: bytes, filename: str) -> tuple[str, int]:
        reader = PdfReader(io.BytesIO(file_bytes))
        total_pages = len(reader.pages)
        if total_pages == 0:
            raise ValueError("El PDF no contiene páginas.")
        if total_pages > ORGANIZE_MAX_PAGES:
            raise ValueError(
                f"El PDF tiene {total_pages} páginas. "
                f"El límite máximo es {ORGANIZE_MAX_PAGES}."
            )

        file_id = uuid.uuid4().hex
        pdf_path = UPLOAD_DIR / f"{file_id}.pdf"
        pdf_path.write_bytes(file_bytes)

        with tempfile.TemporaryDirectory() as tmp:
            paths = convert_from_bytes(
                file_bytes,
                dpi=72,
                fmt="jpeg",
                output_folder=tmp,
                paths_only=True,
                thread_count=1,
            )
            paths.sort(key=_page_sort_key)
            for i, path in enumerate(paths, start=1):
                with Image.open(path) as img:
                    thumb = img.copy()
                try:
                    thumb.thumbnail((THUMBNAIL_SIZE, int(THUMBNAIL_SIZE * 1.4)))
                    thumb.save(
                        UPLOAD_DIR / f"{file_id}_thumb_{i}.jpg",
                        "JPEG",
                        quality=THUMBNAIL_QUALITY,
                    )
                finally:
                    thumb.close()

        return file_id, total_pages

    @staticmethod
    def get_thumbnail_path(file_id: str, page: int) -> Path:
        if not _is_valid_id(file_id) or page < 1:
            raise FileNotFoundError(f"PDF {file_id} not found")
        thumb_path = UPLOAD_DIR / f"{file_id}_thumb_{page}.jpg"
        if not thumb_path.exists():
            pdf_path = UPLOAD_DIR / f"{file_id}.pdf"
            if not pdf_path.exists():
                raise FileNotFoundError(f"PDF {file_id} not found")
            pdf_bytes = pdf_path.read_bytes()
            images = convert_from_bytes(pdf_bytes, dpi=72, first_page=page, last_page=page)
            if not images:
                raise ValueError(f"Página {page} no encontrada")
            thumb = images[0]
            thumb.thumbnail((THUMBNAIL_SIZE, int(THUMBNAIL_SIZE * 1.4)))
            # Write atomically: two concurrent requests for the same page must
            # never let a reader stream a half-written JPEG.
            fd, tmp_name = tempfile.mkstemp(dir=UPLOAD_DIR, suffix=".jpg")
            os.close(fd)
            try:
                thumb.save(tmp_name, "JPEG", quality=THUMBNAIL_QUALITY)
                os.replace(tmp_name, thumb_path)
            finally:
                if os.path.exists(tmp_name):
                    with contextlib.suppress(FileNotFoundError):
                        os.unlink(tmp_name)
        return thumb_path

    def apply_organization(self, file_id: str, page_ops: list[dict]) -> tuple[str, int]:
        if not _is_valid_id(file_id):
            raise ValueError("Identificador no válido.")
        pdf_path = UPLOAD_DIR / f"{file_id}.pdf"
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF {file_id} no encontrado")

        reader = PdfReader(pdf_path)
        writer = PdfWriter()
        for op in page_ops:
            orig = op["page"]
            rotate = op.get("rotate", 0)
            if orig < 1 or orig > len(reader.pages):
                raise ValueError(
                    f"Número de página {orig} fuera de rango (1-{len(reader.pages)})"
                )
            page = reader.pages[orig - 1]
            if rotate:
                page.rotate(rotate)
            writer.add_page(page)

        output_id = uuid.uuid4().hex
        output_path = UPLOAD_DIR / f"{output_id}.pdf"
        writer.write(output_path)
        return output_id, len(page_ops)

    @staticmethod
    def cleanup_organize(file_id: str) -> None:
        if not _is_valid_id(file_id):
            return
        pdf_path = UPLOAD_DIR / f"{file_id}.pdf"
        if pdf_path.exists():
            pdf_path.unlink()
        for p in UPLOAD_DIR.glob(f"{file_id}_thumb_*.jpg"):
            p.unlink()

    @staticmethod
    def _parse_pages_list(pages_str: str, total_pages: int) -> list[int]:
        pages: list[int] = []
        seen: set[int] = set()
        for part in pages_str.split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                start_str, end_str = part.split("-", 1)
                start = int(start_str.strip())
                end = int(end_str.strip())
            else:
                start = end = int(part)
            if start < 1 or end > total_pages or start > end:
                raise ValueError(
                    f"Rango inválido: {part}. El PDF tiene {total_pages} páginas (1-{total_pages})."
                )
            for pn in range(start, end + 1):
                if pn in seen:
                    raise ValueError(f"Página {pn} duplicada.")
                seen.add(pn)
                pages.append(pn)
        if not pages:
            raise ValueError("No se especificaron páginas válidas.")
        return pages

    def extract_pages(self, file_bytes: bytes, filename: str, pages_str: str, output_mode: str = "zip") -> tuple[str, int, str]:
        base_name = safe_stem(filename)
        reader = PdfReader(io.BytesIO(file_bytes))
        total_pages = len(reader.pages)
        if total_pages == 0:
            raise ValueError("El PDF no contiene páginas.")
        page_nums = self._parse_pages_list(pages_str, total_pages)

        if output_mode == "pdf":
            writer = PdfWriter()
            for pn in page_nums:
                writer.add_page(reader.pages[pn - 1])
            file_id = uuid.uuid4().hex
            output_path = UPLOAD_DIR / f"{file_id}.pdf"
            writer.write(output_path)
            return base_name, len(page_nums), file_id
        else:
            zip_id = uuid.uuid4().hex
            zip_path = UPLOAD_DIR / f"{zip_id}.zip"
            with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for pn in page_nums:
                    writer = PdfWriter()
                    writer.add_page(reader.pages[pn - 1])
                    buf = io.BytesIO()
                    writer.write(buf)
                    buf.seek(0)
                    zf.writestr(f"{base_name}_pagina_{pn}.pdf", buf.read())
            return base_name, len(page_nums), zip_id

    def add_watermark(self, file_bytes: bytes, filename: str, text: str, opacity: float = 0.3, position: str = "center") -> tuple[str, int, str]:
        text = text.strip()
        if not text:
            raise ValueError("El texto de la marca de agua no puede estar vacío.")
        if len(text) > 200:
            raise ValueError("La marca de agua no puede superar los 200 caracteres.")
        if any(ord(char) < 32 for char in text):
            raise ValueError(
                "La marca de agua no puede contener saltos de línea ni caracteres de control."
            )

        base_name = safe_stem(filename)
        reader = PdfReader(io.BytesIO(file_bytes))
        if reader.is_encrypted:
            try:
                if not reader.decrypt(""):
                    raise ValueError("El PDF está protegido con contraseña.")
            except ValueError:
                raise
            except Exception:
                raise ValueError("El PDF está protegido con contraseña.")

        total = len(reader.pages)
        if total == 0:
            raise ValueError("El PDF no contiene páginas.")

        # Helvetica keeps the overlay tiny; embed DejaVu only for text that
        # cannot be represented in WinAnsi (cp1252 maps to Helvetica).
        try:
            text.encode("cp1252")
            font_name = "Helvetica-Bold"
        except UnicodeEncodeError:
            font_name = _watermark_font_name()

        alpha = max(0.0, min(1.0, float(opacity)))
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)

        for page in writer.pages:
            # Work in unrotated page space with the visible (crop) box.
            page.transfer_rotation_to_content()
            box = page.cropbox
            left = float(box.left)
            bottom = float(box.bottom)
            width = float(box.width)
            height = float(box.height)
            if width <= 0 or height <= 0:
                raise ValueError("El PDF contiene una página con dimensiones inválidas.")

            canvas = rl_canvas.Canvas(
                buffer := io.BytesIO(),
                pagesize=(max(float(box.right), left + width), max(float(box.top), bottom + height)),
            )
            font_size = max(8.0, min(width, height) * 0.06)
            available = max(width - 60.0, 10.0)
            while font_size > 8.0:
                if canvas.stringWidth(text, font_name, font_size) <= available:
                    break
                font_size *= 0.9

            canvas.setFont(font_name, font_size)
            canvas.setFillColor(Color(0.5, 0.5, 0.5, alpha=alpha))
            text_width = canvas.stringWidth(text, font_name, font_size)

            if position == "top-left":
                x = left + 30.0
                y = bottom + height - font_size - 30.0
            elif position == "bottom-right":
                x = left + width - text_width - 30.0
                y = bottom + 30.0
            else:
                x = left + (width - text_width) / 2
                y = bottom + (height - font_size) / 2

            canvas.drawString(x, y, text)
            canvas.save()
            buffer.seek(0)

            # Vector overlay: the original text stays selectable. Attach the
            # page to the writer before merging (pypdf 6+ requirement).
            page.merge_page(PdfReader(buffer).pages[0])

        file_id = uuid.uuid4().hex
        output_path = UPLOAD_DIR / f"{file_id}.pdf"
        writer.pdf_header = b"%PDF-1.7"

        fd, tmp_name = tempfile.mkstemp(dir=UPLOAD_DIR, suffix=".pdf")
        os.close(fd)
        try:
            writer.write(tmp_name)
            os.replace(tmp_name, output_path)
        finally:
            if os.path.exists(tmp_name):
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(tmp_name)

        return base_name, total, file_id

    @staticmethod
    def protect_pdf(file_bytes: bytes, filename: str, password: str) -> tuple[str, int, str]:
        if not password:
            raise ValueError("La contraseña no puede estar vacía.")
        base_name = safe_stem(filename)
        reader = PdfReader(io.BytesIO(file_bytes))
        total_pages = len(reader.pages)
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        writer.encrypt(user_password=password, owner_password=None)
        file_id = uuid.uuid4().hex
        output_path = UPLOAD_DIR / f"{file_id}.pdf"
        writer.write(output_path)
        return base_name, total_pages, file_id

    @staticmethod
    def unlock_pdf(file_bytes: bytes, filename: str, password: str) -> tuple[str, int, str]:
        if not password:
            raise ValueError("La contraseña no puede estar vacía.")
        base_name = safe_stem(filename)
        reader = PdfReader(io.BytesIO(file_bytes))
        if reader.is_encrypted:
            try:
                if not reader.decrypt(password):
                    raise ValueError("Contraseña incorrecta.")
            except ValueError:
                raise
            except Exception:
                raise ValueError("Contraseña incorrecta.")
        total_pages = len(reader.pages)
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        file_id = uuid.uuid4().hex
        output_path = UPLOAD_DIR / f"{file_id}.pdf"
        writer.write(output_path)
        return base_name, total_pages, file_id

    @staticmethod
    def get_zip_path(zip_id: str) -> Path:
        if not _is_valid_id(zip_id):
            raise FileNotFoundError("ZIP not found")
        return UPLOAD_DIR / f"{zip_id}.zip"

    @staticmethod
    def get_pdf_path(file_id: str) -> Path:
        if not _is_valid_id(file_id):
            raise FileNotFoundError("PDF not found")
        return UPLOAD_DIR / f"{file_id}.pdf"
