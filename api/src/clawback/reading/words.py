"""Finds the words on a page and where they are."""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any

import numpy as np
import pypdfium2

# A small file can hold a picture of a billion pixels. OpenCV refuses anything above this.
os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = str(50_000_000)
# ONNX Runtime reports its use to Microsoft, unless this is set before it loads.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
import cv2

Point = tuple[float, float]
Gap = tuple[float, float, float, float]  # left, top, right, bottom
Image = np.ndarray[Any, np.dtype[np.uint8]]
MAX_SIDE = 2200  # larger photos take longer and don't read better
MAX_PAGES = 10
_pdf_lock = threading.Lock()  # PDFium can only do one thing at a time
_reader_lock = threading.Lock()  # and reading already uses every core it may


class UnreadableFile(Exception):
    """The file isn't an image or PDF that we can open."""


@dataclass(frozen=True, slots=True)
class Word:
    text: str
    score: float
    box: tuple[Point, Point, Point, Point]  # clockwise from the top left


@dataclass(frozen=True, slots=True)
class Page:
    width: int
    height: int
    words: tuple[Word, ...]


@cache
def _reader() -> Any:
    from rapidocr import RapidOCR

    return RapidOCR(
        params={
            "Global.log_level": "error",
            "Global.use_cls": False,  # its check for upside-down words turns "9.89" into "68.6"
            "EngineConfig.onnxruntime.intra_op_num_threads": int(os.environ.get("READER_THREADS", "2")),
        }
    )


def open_image(data: bytes, most: int = MAX_SIDE) -> Image:
    try:
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)  # also turns it upright
    except cv2.error as error:
        raise UnreadableFile("This picture is too large.") from error
    if image is None:
        raise UnreadableFile("This isn't a picture we can open.")
    scale = most / max(image.shape[:2])
    if scale < 1:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    return image  # type: ignore[return-value]


def read_image(image: Image) -> Page:
    with _reader_lock:
        found = _reader()(image, use_det=True, use_cls=False, use_rec=True)  # it remembers what the last call wanted
    words = []
    if found.boxes is not None:
        for box, text, score in zip(found.boxes, found.txts, found.scores, strict=True):
            if text.strip():
                corners = tuple((float(x), float(y)) for x, y in box)
                words.append(Word(text.strip(), float(score), corners))  # type: ignore[arg-type]
    return Page(image.shape[1], image.shape[0], tuple(words))


def look_again(image: Image, gaps: Sequence[Gap]) -> list[Word]:
    """Reads places where a number should be. A digit that stands alone is easily missed on a whole page."""
    words = []
    for x0, y0, x1, y1 in gaps:
        piece = image[max(int(y0), 0) : int(y1) + 1, max(int(x0), 0) : int(x1) + 1]
        if min(piece.shape[:2], default=0) < 8:
            continue
        with _reader_lock:
            found = _reader()(piece, use_det=False, use_cls=False, use_rec=True)
        for text, score in zip(found.txts or (), found.scores or (), strict=True):
            if text.strip():
                words.append(Word(text.strip(), float(score), ((x0, y0), (x1, y0), (x1, y1), (x0, y1))))
    return words


def read_pdf(data: bytes) -> list[tuple[Page, Image]]:
    """Uses the text inside the PDF if there is any. Scanned PDFs are read like photos."""
    printed = []
    with _pdf_lock:
        try:
            document = pypdfium2.PdfDocument(data)
        except pypdfium2.PdfiumError as error:
            raise UnreadableFile("This PDF is damaged or has a password.") from error
        try:
            if len(document) > MAX_PAGES:
                raise UnreadableFile(f"This PDF has {len(document)} pages. The limit is {MAX_PAGES}.")
            for index in range(len(document)):
                pdf_page = document[index]
                scale = MAX_SIDE / max(pdf_page.get_size())
                image = pdf_page.render(scale=scale).to_numpy()[:, :, :3].copy()
                printed.append((image, _pdf_words(pdf_page, scale)))
        finally:
            document.close()
    return [
        (Page(image.shape[1], image.shape[0], words) if len(words) >= 10 else read_image(image), image)
        for image, words in printed
    ]


def _pdf_words(pdf_page: Any, scale: float) -> tuple[Word, ...]:
    text_page = pdf_page.get_textpage()
    height = pdf_page.get_height()
    words = []
    for index in range(text_page.count_rects()):
        left, bottom, right, top = text_page.get_rect(index)
        # PDFs can contain characters that no database takes, such as zero bytes and halves of emoji
        text = text_page.get_text_bounded(left, bottom, right, top).encode(errors="ignore").decode()
        text = re.sub(r"[\x00-\x1f]+", " ", text).strip()
        if text:
            x0, x1, y0, y1 = (v * scale for v in (left, right, height - top, height - bottom))
            words.append(Word(" ".join(text.split()), 1.0, ((x0, y0), (x1, y0), (x1, y1), (x0, y1))))
    return tuple(words)


def to_jpeg(image: Image) -> bytes:
    _, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return encoded.tobytes()
