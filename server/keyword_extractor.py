from __future__ import annotations

import html
import json
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from html.parser import HTMLParser
from pathlib import Path
from typing import Sequence

import yake


_DATA_DIR = Path(__file__).parent / "data"
_MAX_QUERY_WORDS = 12
_BLOCK_TAGS = {
    "br",
    "div",
    "h1",
    "h2",
    "h3",
    "li",
    "p",
    "section",
    "tr",
}
_IGNORED_TAGS = {"script", "style"}
_NOISE_PATTERNS = [
    re.compile(
        r"^\s*(?:ingredients?|inci|active ingredients?|inactive ingredients?)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:warning|caution|danger|precaution|keep out of reach of children)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:for external use only|avoid contact with eyes|do not swallow)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:address|street|road|avenue|postcode|postal code|zip code|"
        r"district|ward|telephone|phone|tel\.)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:manufactured|distributed|imported|produced)\s+by\b",
        re.IGNORECASE,
    ),
    re.compile(r"(?:https?://|www\.|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,})", re.IGNORECASE),
    re.compile(
        r"\b(?:lot|batch|serial)(?:\s*(?:no\.?|number|#))?\s*[:#-]?\s*[A-Z0-9-]{3,}\b",
        re.IGNORECASE,
    ),
]
_SPF_PATTERN = re.compile(r"\bSPF\s*[-:]?\s*\d{1,3}\+?(?!\d)", re.IGNORECASE)
_VOLUME_PATTERN = re.compile(
    r"(?<!\w)\d+(?:[.,]\d+)?\s*(?:fl\.?\s*oz|oz|ml|mL|l|g|mg|kg)\b",
    re.IGNORECASE,
)
_SHADE_PATTERN = re.compile(
    r"\b(?:shade|colour|color|teinte|tono|màu(?:\s+sắc)?)\b|색상",
    re.IGNORECASE,
)
_HANGUL_PATTERN = re.compile(r"[\uac00-\ud7af]")


@dataclass(frozen=True)
class OCRLine:
    text: str
    bbox: tuple[float, float, float, float] | None = None


@dataclass(frozen=True)
class RankedKeyword:
    text: str
    score: float
    rank_score: float


@dataclass(frozen=True)
class SearchResult:
    cleaned_text: str
    keywords: list[RankedKeyword]
    query: str
    alternatives: list[str]
    brand: str | None
    product_type: str | None


class _TextOnlyHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.ignored_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _IGNORED_TAGS:
            self.ignored_depth += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _IGNORED_TAGS:
            self.ignored_depth = max(0, self.ignored_depth - 1)
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.ignored_depth:
            self.parts.append(data)


def _normalize_for_match(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    without_accents = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    return " ".join(re.findall(r"[^\W_]+", without_accents, flags=re.UNICODE))


def _clean_line(line: str) -> str:
    line = unicodedata.normalize("NFKC", line)
    line = re.sub(r"[\u200b-\u200f\ufeff]", "", line)
    line = re.sub(r"[^\w\s&+/%.'’'-]", " ", line, flags=re.UNICODE)
    line = re.sub(r"\s+", " ", line)
    return line.strip(" \t\r\n|,:;")


def clean_ocr_text(text: str) -> str:
    """Remove HTML, duplicate lines, control characters, and stray symbols."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")

    parser = _TextOnlyHTMLParser()
    parser.feed(html.unescape(text))
    parser.close()

    lines: list[str] = []
    seen: set[str] = set()
    for raw_line in "".join(parser.parts).splitlines():
        line = _clean_line(raw_line)
        normalized = _normalize_for_match(line)
        if line and normalized and normalized not in seen:
            seen.add(normalized)
            lines.append(line)
    return "\n".join(lines)


def _is_noise_line(line: str) -> bool:
    stripped = line.strip()
    if any(pattern.search(stripped) for pattern in _NOISE_PATTERNS):
        return True
    if re.fullmatch(r"(?=.*[A-Z])(?=.*\d)[A-Z0-9-]{6,}", stripped, re.IGNORECASE):
        return True
    return False


def _load_catalog(filename: str) -> list[dict[str, object]]:
    path = _DATA_DIR / filename
    with path.open(encoding="utf-8") as catalog_file:
        catalog = json.load(catalog_file)
    if not isinstance(catalog, list):
        raise ValueError(f"{path} must contain a JSON list")
    for entry in catalog:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("name"), str)
            or not isinstance(entry.get("aliases"), list)
            or any(not isinstance(alias, str) for alias in entry["aliases"])
        ):
            raise ValueError(f"{path} contains an invalid catalog entry")
    return catalog


def _find_catalog_match(
    text: str,
    catalog: Sequence[dict[str, object]],
    *,
    fuzzy_threshold: float,
    minimum_fuzzy_length: int,
) -> str | None:
    normalized_text = f" {_normalize_for_match(text)} "
    words = _normalize_for_match(text).split()
    matches: list[tuple[float, int, str]] = []

    for entry in catalog:
        name = str(entry["name"])
        aliases = [name, *(str(alias) for alias in entry["aliases"])]
        best_score = 0.0
        best_alias_length = 0
        exact_match = False

        for alias in aliases:
            normalized_alias = _normalize_for_match(alias)
            if not normalized_alias:
                continue
            if f" {normalized_alias} " in normalized_text:
                if not exact_match or len(normalized_alias) > best_alias_length:
                    best_score = 1.0
                    best_alias_length = len(normalized_alias)
                    exact_match = True
                continue

            if len(normalized_alias.replace(" ", "")) < minimum_fuzzy_length:
                continue
            alias_words = normalized_alias.split()
            minimum_words = max(1, len(alias_words) - 1)
            maximum_words = min(len(words), len(alias_words) + 1)
            for window_size in range(minimum_words, maximum_words + 1):
                for start in range(0, len(words) - window_size + 1):
                    candidate = " ".join(words[start : start + window_size])
                    score = SequenceMatcher(
                        None, normalized_alias, candidate, autojunk=False
                    ).ratio()
                    if score > best_score or (
                        score > 0.0
                        and score == best_score
                        and len(normalized_alias) > best_alias_length
                    ):
                        best_score = score
                        best_alias_length = len(normalized_alias)

        if exact_match or best_score >= fuzzy_threshold:
            matches.append((best_score, best_alias_length, name))

    if not matches:
        return None
    matches.sort(key=lambda item: (-item[0], -item[1], item[2].casefold()))
    if (
        len(matches) > 1
        and matches[0][0] < 1.0
        and matches[0][0] - matches[1][0] < 0.04
    ):
        return None
    return matches[0][2]


def _context_boost(
    keyword: str,
    lines: Sequence[OCRLine],
    image_size: tuple[int, int] | None,
) -> float:
    if image_size is None:
        return 0.0
    image_width, image_height = image_size
    if image_width <= 0 or image_height <= 0:
        raise ValueError("image_size dimensions must be positive")

    normalized_keyword = f" {_normalize_for_match(keyword)} "
    best_boost = 0.0
    for line in lines:
        normalized_line = f" {_normalize_for_match(line.text)} "
        if normalized_keyword not in normalized_line or line.bbox is None:
            continue
        if len(line.bbox) != 4:
            raise ValueError("OCRLine.bbox must contain x1, y1, x2, y2")
        _, y1, _, y2 = line.bbox
        if y2 < y1:
            raise ValueError("OCRLine.bbox bottom must not be above its top")
        height_ratio = min(1.0, max(0.0, (y2 - y1) / image_height))
        top_ratio = min(1.0, max(0.0, y1 / image_height))
        font_size_score = min(1.0, height_ratio / 0.02)
        top_position_score = 1.0 - top_ratio
        best_boost = max(
            best_boost, 0.20 * font_size_score + 0.05 * top_position_score
        )
    return best_boost


def _extract_attributes(text: str) -> list[str]:
    attributes: list[str] = []
    seen: set[str] = set()

    def add(value: str) -> None:
        value = _clean_line(value)
        normalized = _normalize_for_match(value)
        if value and normalized and normalized not in seen:
            seen.add(normalized)
            attributes.append(value)

    for match in _SPF_PATTERN.finditer(text):
        add(match.group(0))
    for match in _VOLUME_PATTERN.finditer(text):
        add(match.group(0))
    for line in text.splitlines():
        match = _SHADE_PATTERN.search(line)
        if not match:
            continue
        shade = line[match.end() :].strip(" :-#")
        shade = re.split(r"[;|]", shade, maxsplit=1)[0].strip()
        if shade:
            add(f"Shade {shade}")
    return attributes


def _word_tokens(phrase: str) -> list[str]:
    return re.findall(r"\w+(?:\+|[-/]\w+)*", phrase, flags=re.UNICODE)


def _assemble_query(phrases: Sequence[str]) -> str:
    words: list[str] = []
    seen: set[str] = set()
    for phrase in phrases:
        for word in _word_tokens(phrase):
            normalized = _normalize_for_match(word)
            if word.endswith("+"):
                normalized += "+"
            if not normalized or normalized in seen:
                continue
            if len(words) >= _MAX_QUERY_WORDS:
                return " ".join(words)
            words.append(word)
            seen.add(normalized)
    return " ".join(words)


def _alphabetic_index(index: int) -> str:
    letters = ""
    while True:
        index, remainder = divmod(index, 26)
        letters = chr(ord("a") + remainder) + letters
        if index == 0:
            return letters
        index -= 1


def _prepare_yake_text(text: str) -> tuple[str, dict[str, str]]:
    replacements: dict[str, str] = {}
    reverse_replacements: dict[str, str] = {}
    mapped_lines: list[str] = []

    for line in text.splitlines():
        mapped_tokens: list[str] = []
        for token in line.split():
            if not _HANGUL_PATTERN.search(token):
                mapped_tokens.append(token)
                continue
            placeholder = replacements.get(token)
            if placeholder is None:
                placeholder = f"hangulterm{_alphabetic_index(len(replacements))}"
                replacements[token] = placeholder
                reverse_replacements[placeholder] = token
            mapped_tokens.append(placeholder)
        mapped_lines.append(" ".join(mapped_tokens))

    return "\n".join(mapped_lines), reverse_replacements


def _restore_keyword_text(phrase: str, replacements: dict[str, str]) -> str:
    return " ".join(replacements.get(token, token) for token in phrase.split())


def build_search(
    text: str,
    *,
    language: str = "en",
    ocr_lines: Sequence[OCRLine] | None = None,
    image_size: tuple[int, int] | None = None,
) -> SearchResult:
    """Return cleaned OCR, YAKE-ranked phrases, a query, and query alternatives.

    OCR boxes use pixel coordinates in x1, y1, x2, y2 order. Supplying
    ``image_size`` lets larger, higher-position text help rank unknown labels.
    """
    cleaned_text = clean_ocr_text(text)
    cleaned_lines = cleaned_text.splitlines()
    searchable_lines = [line for line in cleaned_lines if not _is_noise_line(line)]
    searchable_text = "\n".join(searchable_lines)
    if image_size is not None and (
        len(image_size) != 2 or image_size[0] <= 0 or image_size[1] <= 0
    ):
        raise ValueError("image_size must contain positive width and height")
    raw_context_lines = ocr_lines or [OCRLine(line) for line in searchable_lines]
    context_lines: list[OCRLine] = []
    for line in raw_context_lines:
        cleaned_line = clean_ocr_text(line.text)
        if cleaned_line and any(
            not _is_noise_line(cleaned_line_part)
            for cleaned_line_part in cleaned_line.splitlines()
        ):
            context_lines.append(OCRLine(cleaned_line, line.bbox))

    if not searchable_text:
        return SearchResult(cleaned_text, [], "", [], None, None)

    yake_text, hangul_replacements = _prepare_yake_text(searchable_text)
    extractor = yake.KeywordExtractor(
        lan=language,
        n=3,
        dedup_lim=0.85,
        dedup_func="seqm",
        window_size=1,
        top=30,
    )
    raw_keywords = extractor.extract_keywords(yake_text)
    keywords = [
        RankedKeyword(
            text=_restore_keyword_text(phrase, hangul_replacements),
            score=float(score),
            rank_score=float(score)
            / (
                1.0
                + _context_boost(
                    _restore_keyword_text(phrase, hangul_replacements),
                    context_lines,
                    image_size,
                )
            ),
        )
        for phrase, score in raw_keywords
        if clean_ocr_text(_restore_keyword_text(phrase, hangul_replacements))
        and not _is_noise_line(
            _restore_keyword_text(phrase, hangul_replacements)
        )
    ]
    keywords.sort(key=lambda keyword: (keyword.score, keyword.text.casefold()))

    brand = _find_catalog_match(
        searchable_text,
        _load_catalog("brands.json"),
        fuzzy_threshold=0.86,
        minimum_fuzzy_length=6,
    )
    product_type = _find_catalog_match(
        searchable_text,
        _load_catalog("product_types.json"),
        fuzzy_threshold=0.80,
        minimum_fuzzy_length=4,
    )
    attributes = _extract_attributes(searchable_text)

    priority_phrases = [
        phrase for phrase in (brand, product_type) if phrase is not None
    ]
    priority_phrases.extend(attributes)
    query_order = sorted(keywords, key=lambda keyword: (keyword.rank_score, keyword.score))
    query = _assemble_query(
        [*priority_phrases, *(keyword.text for keyword in query_order)]
    )

    alternatives: list[str] = []
    for keyword in query_order:
        alternative = _assemble_query([*priority_phrases, keyword.text])
        if alternative and alternative != query and alternative not in alternatives:
            alternatives.append(alternative)
        if len(alternatives) == 3:
            break

    return SearchResult(
        cleaned_text=cleaned_text,
        keywords=keywords,
        query=query,
        alternatives=alternatives,
        brand=brand,
        product_type=product_type,
    )
