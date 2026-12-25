"""Finds the words on a page and where they are."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from typing import Any

import cv2
import numpy as np
import pypdfium2

Point = tuple[float, float]
Image = np.ndarray[Any, np.dtype[np.uint8]]
MAX_SIDE = 2200  # larger photos take longer and don't read better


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

    # Its check for upside-down words turns "9.89" into "68.6", so it stays off.
    return RapidOCR(params={"Global.log_level": "error", "Global.use_cls": False})


def open_image(data: bytes) -> Image:
    image = cv2.imdecode(
        np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR
    )  # also applies the camera's rotation
    if image is None:
        raise UnreadableFile("This isn't an image we can open.")
    return shrink(image)  # type: ignore[arg-type]


def shrink(image: Image) -> Image:
    scale = MAX_SIDE / max(image.shape[:2])
    if scale >= 1:
        return image
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)  # type: ignore[return-value]


def read_image(image: Image) -> Page:
    found = _reader()(image)
    words = []
    if found.boxes is not None:
        for box, text, score in zip(found.boxes, found.txts, found.scores, strict=True):
            if text.strip():
                corners = tuple((float(x), float(y)) for x, y in box)
                words.append(Word(text.strip(), float(score), corners))  # type: ignore[arg-type]
    return Page(image.shape[1], image.shape[0], tuple(words))


def read_pdf(data: bytes, max_pages: int = 10) -> list[tuple[Page, Image]]:
    """Uses the text inside the PDF if there is any. Scanned PDFs are read like photos."""
    try:
        document = pypdfium2.PdfDocument(data)
    except pypdfium2.PdfiumError as error:
        raise UnreadableFile("This PDF is damaged or has a password.") from error
    pages = []
    for index in range(min(len(document), max_pages)):
        pdf_page = document[index]
        scale = MAX_SIDE / max(pdf_page.get_size())
        image = pdf_page.render(scale=scale, rev_byteorder=False).to_numpy()[:, :, :3].copy()
        words = _pdf_words(pdf_page, scale)
        page = Page(image.shape[1], image.shape[0], words) if len(words) >= 10 else read_image(image)
        pages.append((page, image))
    return pages


def _pdf_words(pdf_page: Any, scale: float) -> tuple[Word, ...]:
    text_page = pdf_page.get_textpage()
    height = pdf_page.get_height()
    words = []
    for index in range(text_page.count_rects()):
        left, bottom, right, top = text_page.get_rect(index)
        text = text_page.get_text_bounded(left, bottom, right, top).strip()
        if text:
            x0, x1, y0, y1 = (v * scale for v in (left, right, height - top, height - bottom))
            words.append(Word(" ".join(text.split()), 1.0, ((x0, y0), (x1, y0), (x1, y1), (x0, y1))))
    return tuple(words)
