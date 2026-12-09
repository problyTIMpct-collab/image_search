from __future__ import annotations

import math
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any, Sequence


@dataclass(frozen=True)
class OCRSegment:
    text: str
    bbox: tuple[float, float, float, float] | None
    confidence: float | None
    image_index: int


class _HTMLTextParser(HTMLParser):
    _BLOCK_TAGS = {
        "article",
        "br",
        "div",
        "li",
        "p",
        "section",
        "tr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _html_lines(markup: str) -> list[str]:
    parser = _HTMLTextParser()
    parser.feed(markup)
    parser.close()
    return [
        cleaned
        for line in "".join(parser.parts).splitlines()
        if (cleaned := re.sub(r"\s+", " ", line).strip())
    ]


def _get_field(value: Any, name: str) -> Any:
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)


class SuryaOCREngine:
    def __init__(self) -> None:
        from surya import RecognitionPredictor, SuryaInferenceManager

        self._manager = SuryaInferenceManager(method="vllm", lazy=True)
        self._manager.start()
        self._predictor = RecognitionPredictor(self._manager)

    def recognize(self, images: Sequence[Any]) -> list[OCRSegment]:
        predictions = self._predictor(list(images))
        segments: list[OCRSegment] = []
        for image_index, prediction in enumerate(predictions):
            image_width, image_height = images[image_index].size
            for block in _get_field(prediction, "blocks") or []:
                markup = _get_field(block, "html")
                if not isinstance(markup, str) or not markup:
                    continue
                raw_bbox = _get_field(block, "bbox")
                bbox: tuple[float, float, float, float] | None = None
                if (
                    isinstance(raw_bbox, (list, tuple))
                    and len(raw_bbox) == 4
                    and all(isinstance(value, (int, float)) for value in raw_bbox)
                ):
                    x1, y1, x2, y2 = (float(value) for value in raw_bbox)
                    bbox = (
                        x1 / image_width,
                        y1 / image_height,
                        x2 / image_width,
                        y2 / image_height,
                    )

                raw_confidence = _get_field(block, "confidence")
                confidence = (
                    float(raw_confidence)
                    if isinstance(raw_confidence, (int, float))
                    and math.isfinite(float(raw_confidence))
                    else None
                )
                segments.extend(
                    OCRSegment(line, bbox, confidence, image_index)
                    for line in _html_lines(markup)
                )
        return segments

    def close(self) -> None:
        self._manager.stop()
