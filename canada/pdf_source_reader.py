"""Read completed Google Forms response PDFs into the existing CanadaCase.

The verified source is a print-style Skia PDF: it has no AcroForm widgets, but
contains selectable text, text coordinates and vector controls. Nothing in
this adapter performs OCR, calls a service, or changes an answer based on an
inference. Unclear selections stay blank and are represented by unconfirmed
provenance so the existing review UI can resolve them.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import difflib
import math
from pathlib import Path
import re

import pymupdf as fitz

from .pdf_profile import (
    ACCEPTED_LABEL_SHA256,
    MIN_LABEL_SCORE,
    PDF_PROFILE,
    SCHEMA_VERSION,
    label_fingerprint,
    normalize_question_label,
    questions,
    source_headers,
)
from .verified_intake import build_mapped_case

CARD_LEFT_RATIO = 28.88 / 594.96
CARD_WIDTH_RATIO = 538.50 / 594.96
RED = (0.8784, 0.1255, 0.1020)
GRAY_BORDER = (0.8549, 0.8549, 0.8549)


@dataclass
class PdfCard:
    page_number: int
    card_number: int
    rect: fitz.Rect
    spans: list[dict]
    words: list[tuple]
    drawings: list[dict]
    prompt: str
    continuations: list["PdfCard"] = field(default_factory=list)


@dataclass(frozen=True)
class ExtractedAnswer:
    value: str
    kind: str
    ambiguous_reason: str = ""


@dataclass(frozen=True)
class MatchedQuestion:
    question: object
    card: PdfCard
    score: float


def _color_distance(left, right) -> float:
    if left is None or right is None:
        return math.inf
    return math.sqrt(sum((float(left[i]) - float(right[i])) ** 2 for i in range(3)))


def _is_white(color) -> bool:
    return bool(color) and all(float(value) >= 0.92 for value in color)


def _span_is_dark(span) -> bool:
    color = int(span.get("color", 0))
    rgb = ((color >> 16) & 255, (color >> 8) & 255, color & 255)
    # Google renders dropdown values in #5F6368 while prompts/answers are
    # darker. Both are content; the red required-field marker remains outside
    # this neutral-grey tolerance.
    return max(rgb) < 140 and max(rgb) - min(rgb) < 35


def _rect_inside(inner: fitz.Rect, outer: fitz.Rect, tolerance=1.0) -> bool:
    return (
        inner.x0 >= outer.x0 - tolerance
        and inner.y0 >= outer.y0 - tolerance
        and inner.x1 <= outer.x1 + tolerance
        and inner.y1 <= outer.y1 + tolerance
    )


def _join_spans(spans, *, line_separator="\n") -> str:
    lines: list[list[dict]] = []
    for span in sorted(spans, key=lambda item: (round(item["bbox"][1], 1), item["bbox"][0])):
        y = float(span["bbox"][1])
        if not lines or abs(float(lines[-1][0]["bbox"][1]) - y) > 1.6:
            lines.append([span])
        else:
            lines[-1].append(span)
    rendered = []
    for line in lines:
        pieces = []
        previous_x = None
        for span in sorted(line, key=lambda item: item["bbox"][0]):
            text = str(span.get("text", ""))
            if not text:
                continue
            if (
                pieces and previous_x is not None
                and float(span["bbox"][0]) - previous_x > 1.0
                and not pieces[-1].endswith((" ", "\n", "/", "-"))
                and not text.startswith((" ", ",", ".", ":", ";", "/", ")"))
            ):
                pieces.append(" ")
            pieces.append(text)
            previous_x = float(span["bbox"][2])
        value = "".join(pieces).strip()
        if value:
            rendered.append(value)
    return line_separator.join(rendered).strip()


def _prompt(spans) -> str:
    selected = [
        span for span in spans
        if 11.45 <= float(span.get("size", 0)) <= 12.55 and _span_is_dark(span)
    ]
    return _join_spans(selected, line_separator=" ")


def _card_rectangles(page, drawings) -> list[fitz.Rect]:
    expected_left = page.rect.width * CARD_LEFT_RATIO
    expected_width = page.rect.width * CARD_WIDTH_RATIO
    result: list[fitz.Rect] = []
    for drawing in drawings:
        rect = fitz.Rect(drawing["rect"])
        if rect.height < 44 or abs(rect.x0 - expected_left) > 3.2 or abs(rect.width - expected_width) > 4.5:
            continue
        fill = drawing.get("fill")
        stroke = drawing.get("color")
        rounded = (
            drawing.get("type") == "fs" and _is_white(fill)
            and _color_distance(stroke, GRAY_BORDER) <= 0.12
        )
        layered = drawing.get("type") == "f" and _is_white(fill)
        if not (rounded or layered):
            continue
        if not any(abs(rect.y0 - old.y0) < 1.2 and abs(rect.y1 - old.y1) < 1.2 for old in result):
            result.append(rect)
    return sorted(result, key=lambda rect: rect.y0)


def extract_cards(document) -> list[PdfCard]:
    """Return visual question cards using all three verified PyMuPDF views."""
    cards = []
    for page_index, page in enumerate(document):
        text_dict = page.get_text("dict")
        words = page.get_text("words")
        drawings = page.get_drawings()
        spans = []
        for block in text_dict.get("blocks", ()):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", ()):
                spans.extend(line.get("spans", ()))
        for card_index, rect in enumerate(_card_rectangles(page, drawings), start=1):
            card_spans = [span for span in spans if _rect_inside(fitz.Rect(span["bbox"]), rect, 0.8)]
            card_words = [word for word in words if _rect_inside(fitz.Rect(word[:4]), rect, 0.8)]
            card_drawings = [drawing for drawing in drawings if fitz.Rect(drawing["rect"]).intersects(rect)]
            cards.append(PdfCard(
                page_number=page_index + 1, card_number=card_index, rect=rect,
                spans=card_spans, words=card_words, drawings=card_drawings,
                prompt=_prompt(card_spans),
            ))
    return cards


def _label_score(expected: str, observed: str) -> float:
    expected = normalize_question_label(expected)
    observed = normalize_question_label(observed)
    if not expected or not observed:
        return 0.0
    sequence = difflib.SequenceMatcher(None, expected, observed).ratio()
    expected_words, observed_words = set(expected.split()), set(observed.split())
    overlap = len(expected_words & observed_words) / max(1, len(expected_words | observed_words))
    containment = 0.0
    if expected in observed or observed in expected:
        containment = 0.82 + 0.18 * min(len(expected), len(observed)) / max(len(expected), len(observed))
    return max(sequence * 0.85 + overlap * 0.15, containment)


def match_questions(cards: list[PdfCard]) -> tuple[list[MatchedQuestion], list[PdfCard], str]:
    """Align 233 ordered questions while skipping section/continuation cards."""
    expected = questions()
    if len(cards) < len(expected):
        raise ValueError(
            f"PDF_PROFILE_MISMATCH: found {len(cards)} visual cards; expected at least {len(expected)}"
        )
    rows, columns = len(expected), len(cards)
    impossible = -10 ** 9
    scores = [[impossible] * (columns + 1) for _ in range(rows + 1)]
    previous = [[None] * (columns + 1) for _ in range(rows + 1)]
    scores[0][0] = 0.0
    for row in range(rows + 1):
        for column in range(columns):
            if scores[row][column] <= impossible:
                continue
            skipped = scores[row][column] - 0.08
            if skipped > scores[row][column + 1]:
                scores[row][column + 1] = skipped
                previous[row][column + 1] = (row, column, "skip")
            if row < rows:
                matched = scores[row][column] + _label_score(expected[row].label, cards[column].prompt)
                if matched > scores[row + 1][column + 1]:
                    scores[row + 1][column + 1] = matched
                    previous[row + 1][column + 1] = (row, column, "match")
    row, column = rows, columns
    matched_with_indexes, skipped_indexes = [], []
    while row or column:
        step = previous[row][column]
        if step is None:
            raise ValueError("PDF_PROFILE_MISMATCH: question-card alignment failed")
        old_row, old_column, action = step
        if action == "match":
            score = _label_score(expected[old_row].label, cards[old_column].prompt)
            matched_with_indexes.append((old_column, MatchedQuestion(expected[old_row], cards[old_column], score)))
        else:
            skipped_indexes.append(old_column)
        row, column = old_row, old_column
    matched_with_indexes.reverse()
    skipped_indexes.reverse()
    matched = [item for _, item in matched_with_indexes]
    low = [item for item in matched if item.score < MIN_LABEL_SCORE]
    if low:
        item = low[0]
        raise ValueError(
            "PDF_PROFILE_MISMATCH: question "
            f"{item.question.index} label was not recognized (score {item.score:.3f})"
        )
    observed_hash = label_fingerprint(item.card.prompt for item in matched)
    if observed_hash not in ACCEPTED_LABEL_SHA256:
        raise ValueError(
            "PDF_PROFILE_MISMATCH: ordered printed-question fingerprint is not verified "
            f"({observed_hash})"
        )
    by_index = {index: item for index, item in matched_with_indexes}
    preceding = None
    for index, card in enumerate(cards):
        if index in by_index:
            preceding = by_index[index]
        elif index in skipped_indexes and preceding and not normalize_question_label(card.prompt):
            preceding.card.continuations.append(card)
    skipped = [cards[index] for index in skipped_indexes]
    return matched, skipped, observed_hash


def _control_band(controls, position):
    centers = sorted((fitz.Rect(item["rect"]).y0 + fitz.Rect(item["rect"]).y1) / 2 for item in controls)
    center = (fitz.Rect(position["rect"]).y0 + fitz.Rect(position["rect"]).y1) / 2
    index = min(range(len(centers)), key=lambda offset: abs(centers[offset] - center))
    lower = -math.inf if index == 0 else (centers[index - 1] + center) / 2
    upper = math.inf if index + 1 == len(centers) else (center + centers[index + 1]) / 2
    return lower, upper


def _control_text(card, control, controls) -> str:
    rect = fitz.Rect(control["rect"])
    lower, upper = _control_band(controls, control)
    spans = []
    for span in card.spans:
        span_rect = fitz.Rect(span["bbox"])
        center = (span_rect.y0 + span_rect.y1) / 2
        if (
            span_rect.x0 >= rect.x1 + 3.0 and lower <= center < upper
            and float(span.get("size", 0)) <= 11.3 and _span_is_dark(span)
        ):
            spans.append(span)
    return _join_spans(spans, line_separator=" ")


def _radio_answer_fragment(card) -> ExtractedAnswer | None:
    outer, inner = [], []
    for drawing in card.drawings:
        rect = fitz.Rect(drawing["rect"])
        if drawing.get("type") != "s" or drawing.get("fill") is not None:
            continue
        if 10 <= rect.width <= 17 and 10 <= rect.height <= 17 and abs(rect.width - rect.height) < 2:
            outer.append(drawing)
        elif 2 <= rect.width <= 6 and 2 <= rect.height <= 6 and _color_distance(drawing.get("color"), RED) <= 0.18:
            inner.append(drawing)
    if not outer:
        return None
    selected = []
    for control in outer:
        rect = fitz.Rect(control["rect"])
        if _color_distance(control.get("color"), RED) > 0.18:
            continue
        center = ((rect.x0 + rect.x1) / 2, (rect.y0 + rect.y1) / 2)
        if any(
            math.dist(center, (
                (fitz.Rect(mark["rect"]).x0 + fitz.Rect(mark["rect"]).x1) / 2,
                (fitz.Rect(mark["rect"]).y0 + fitz.Rect(mark["rect"]).y1) / 2,
            )) <= 2.5 for mark in inner
        ):
            selected.append(control)
    if not selected:
        red_outer = any(_color_distance(item.get("color"), RED) <= 0.18 for item in outer)
        reason = "Red radio outline had no matching inner selection marker" if red_outer else ""
        return ExtractedAnswer("", "radio", reason)
    if len(selected) != 1:
        return ExtractedAnswer("", "radio", "Multiple selected radio controls were detected")
    text = _control_text(card, selected[0], outer)
    if not text:
        return ExtractedAnswer("", "radio", "Selected radio control has no associated answer text")
    other = re.match(r"^\s*Outro\s*:\s*(.*)$", text, flags=re.IGNORECASE)
    return ExtractedAnswer((other.group(1).strip() or "Outro") if other else text, "radio")


def _checkbox_answer_fragment(card) -> ExtractedAnswer | None:
    controls = []
    for drawing in card.drawings:
        rect = fitz.Rect(drawing["rect"])
        if (
            drawing.get("type") == "f" and drawing.get("color") is None
            and 12 <= rect.width <= 18 and 12 <= rect.height <= 18
            and abs(rect.width - rect.height) < 2
            and card.rect.x0 + 12 <= rect.x0 <= card.rect.x0 + 42
        ):
            controls.append(drawing)
    if not controls:
        return None
    values = []
    for control in controls:
        if _color_distance(control.get("fill"), RED) > 0.18:
            continue
        value = _control_text(card, control, controls)
        if not value:
            return ExtractedAnswer("", "checkbox", "Selected checkbox has no associated answer text")
        values.append(value)
    return ExtractedAnswer(", ".join(values), "checkbox")


def _date_answer_fragment(card) -> ExtractedAnswer | None:
    fixed = {normalize_question_label(span.get("text", "")) for span in card.spans}
    if not {"dd", "mm", "aaaa"}.issubset(fixed):
        return None
    candidates = []
    for span in card.spans:
        text = str(span.get("text", "")).strip()
        if 9.5 <= float(span.get("size", 0)) <= 11.1 and re.fullmatch(r"\d{1,4}", text):
            candidates.append(span)
    candidates.sort(key=lambda item: (round(item["bbox"][1], 1), item["bbox"][0]))
    numbers = [str(item["text"]).strip() for item in candidates]
    for offset in range(max(0, len(numbers) - 2)):
        day, month, year = numbers[offset:offset + 3]
        if len(year) != 4:
            continue
        raw = f"{int(day):02d}/{int(month):02d}/{int(year):04d}"
        try:
            return ExtractedAnswer(date(int(year), int(month), int(day)).isoformat(), "date")
        except ValueError:
            return ExtractedAnswer(raw, "date")
    return ExtractedAnswer("", "date")


def _dropdown_answer_fragment(card) -> ExtractedAnswer | None:
    if not any(normalize_question_label(span.get("text", "")) == "dropdown" for span in card.spans):
        return None
    values = [
        span for span in card.spans
        if 10.75 <= float(span.get("size", 0)) <= 11.3 and _span_is_dark(span)
        and fitz.Rect(span["bbox"]).x0 >= card.rect.x0 + 22
        and normalize_question_label(span.get("text", "")) != "dropdown"
    ]
    value = _join_spans(values, line_separator=" ")
    return ExtractedAnswer("" if normalize_question_label(value) == "escolher" else value, "dropdown")


def _free_text_answer_fragment(card) -> ExtractedAnswer:
    fixed = {"dd", "mm", "aaaa", "dropdown", "adicionar arquivo"}
    values = [
        span for span in card.spans
        if 9.45 <= float(span.get("size", 0)) <= 10.75 and _span_is_dark(span)
        and normalize_question_label(span.get("text", "")) not in fixed
        and str(span.get("text", "")).strip() != "/"
    ]
    kind = "file" if any(
        normalize_question_label(span.get("text", "")) == "adicionar arquivo" for span in card.spans
    ) else "text"
    return ExtractedAnswer(_join_spans(values), kind)


def extract_answer(card: PdfCard) -> ExtractedAnswer:
    """Extract one logical answer, including headerless page continuations."""
    fragments = [card, *card.continuations]
    for reader, kind in (
        (_checkbox_answer_fragment, "checkbox"),
        (_radio_answer_fragment, "radio"),
        (_date_answer_fragment, "date"),
        (_dropdown_answer_fragment, "dropdown"),
    ):
        results = [result for fragment in fragments if (result := reader(fragment)) is not None]
        if not results:
            continue
        ambiguous = [result.ambiguous_reason for result in results if result.ambiguous_reason]
        values = [result.value for result in results if result.value]
        if kind == "radio" and len(values) > 1:
            ambiguous.append("Multiple selected radio controls were detected across pages")
            values = []
        separator = ", " if kind == "checkbox" else "\n"
        return ExtractedAnswer(separator.join(values), kind, "; ".join(ambiguous))
    results = [_free_text_answer_fragment(fragment) for fragment in fragments]
    values = [result.value for result in results if result.value]
    return ExtractedAnswer("\n".join(values), results[0].kind if results else "text")


def _raw_response(headers, values):
    result = {}
    for header, value in zip(headers, values):
        result.setdefault(str(header or ""), []).append(str(value or ""))
    return result


def _record_has_values(record, ignored=()):
    excluded = {"id", "status", "raw_source", "source_role", "source_block_index", *ignored}
    return any(str(value or "").strip() for name, value in vars(record).items() if name not in excluded)


def _filter_repeated_records(case, ambiguous_targets):
    def ambiguous(prefix):
        return any(path.startswith(prefix) for path in ambiguous_targets)
    case.activities = [
        item for index, item in enumerate(case.activities)
        if _record_has_values(item, ("has_more_activities_answer",)) or ambiguous(f"activities[{index}].")
    ]
    case.family.children = [
        item for index, item in enumerate(case.family.children)
        if _record_has_values(item, ("has_more_children_answer", "guardian_status"))
        or ambiguous(f"family.children[{index}].")
    ]
    case.family.parents = [
        item for index, item in enumerate(case.family.parents)
        if _record_has_values(item, ("guardian_status", "confirmed_role"))
        or ambiguous(f"family.parents[{index}].")
    ]
    case.documents = [item for item in case.documents if item.references.strip()]


def _current_path(case, original_path):
    patterns = (
        (r"^activities\[(\d+)\](\..+)$", case.activities, 0),
        (r"^family\.children\[(\d+)\](\..+)$", case.family.children, 0),
        (r"^family\.parents\[(\d+)\](\..+)$", case.family.parents, 0),
        (r"^documents\[(\d+)\](\..+)$", case.documents, 212),
    )
    for pattern, records, offset in patterns:
        match = re.match(pattern, original_path)
        if not match:
            continue
        original_index = int(match.group(1)) + offset
        source_index = original_index + 1 if offset == 0 else original_index
        for current_index, record in enumerate(records):
            if record.source_block_index == source_index:
                prefix = original_path[:original_path.index("[")]
                return f"{prefix}[{current_index}]{match.group(2)}"
        return None
    return original_path


def read_google_forms_pdf(path: str | Path):
    """Read one completed verified response PDF and return one CanadaCase."""
    path = Path(path)
    try:
        document = fitz.open(path)
    except (OSError, RuntimeError, ValueError) as error:
        raise ValueError("PDF_SOURCE_INVALID: unable to open the selected PDF") from error
    try:
        if not document.is_pdf or document.needs_pass:
            raise ValueError("PDF_SOURCE_INVALID: select an unencrypted Google Forms response PDF")
        if not len(document):
            raise ValueError("PDF_SOURCE_INVALID: the PDF has no pages")
        if any(page.first_widget is not None for page in document):
            raise ValueError("PDF_PROFILE_MISMATCH: response PDF must not contain AcroForm widgets")
        cards = extract_cards(document)
        matched, skipped, observed_hash = match_questions(cards)
        extracted = {item.question.index: extract_answer(item.card) for item in matched}
        values = [""] * 234
        refs, ambiguous = {}, {}
        for item in matched:
            answer = extracted[item.question.index]
            values[item.question.index] = answer.value
            page_end = item.card.continuations[-1].page_number if item.card.continuations else item.card.page_number
            pages = str(item.card.page_number) if page_end == item.card.page_number else f"{item.card.page_number}-{page_end}"
            source_ref = (
                f"pdf:{SCHEMA_VERSION}:question[{item.question.index}]:"
                f"page[{pages}]:card[{item.card.card_number}]:{answer.kind}"
            )
            refs[item.question.target] = source_ref
            if answer.ambiguous_reason:
                ambiguous[item.question.target] = source_ref + ":" + answer.ambiguous_reason
        respondent_email = ""
        for card in skipped:
            if normalize_question_label(card.prompt) == "e mail":
                respondent_email = extract_answer(card).value.strip()
                break
    finally:
        document.close()

    headers = source_headers()
    raw = _raw_response(headers, values)
    if respondent_email:
        raw["E-mail (respondent)"] = [respondent_email]
    case = build_mapped_case(
        headers, values, import_profile=PDF_PROFILE, schema_version=SCHEMA_VERSION,
        source_header_sha256=observed_hash, source_role="pdf", raw_response=raw, seed=False,
    )
    _filter_repeated_records(case, set(ambiguous))
    current_refs = {}
    for original_path, source_ref in refs.items():
        path_now = _current_path(case, original_path)
        if path_now is not None:
            current_refs[path_now] = source_ref
    current_ambiguous = {}
    for original_path, source_ref in ambiguous.items():
        current_ambiguous[_current_path(case, original_path) or original_path] = source_ref
    case.source_email = respondent_email or case.contact.email
    from .provenance import mark, seed_source
    seed_source(
        case, source_type="pdf_explicit", source_scheme="pdf", source_refs=current_refs,
    )
    for target, source_ref in current_ambiguous.items():
        mark(case, target, "", "pdf_ambiguous", source_ref, False)
    return case


__all__ = [
    "ExtractedAnswer", "PdfCard", "extract_answer", "extract_cards",
    "match_questions", "read_google_forms_pdf",
]
