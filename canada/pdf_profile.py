"""Verified Google Forms response-PDF profile for the Canada intake.

The profile deliberately remains separate from the CSV source profile.  It
uses the same audited 234-column question-to-CanadaCase contract, but verifies
the ordered labels printed by the 50-page Skia/PDF response format before any
answer is assigned.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

from .verified_intake import COLUMN_TARGETS, HEADER_SHA256, PDF_PROFILE


ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
SCHEMA_VERSION = "canada_trv_google_form_pdf_v1"

# SHA-256 of the supplied local reference PDF.  It identifies the verified
# specimen only; imports are verified by their label profile, not by customer
# file bytes.
REFERENCE_PDF_SHA256 = "7d4018dfae7c0ca2950df2b2c144b04e740ae87edbe99614eed9892334c9998f"
REFERENCE_PAGE_COUNT = 50
REFERENCE_PRODUCER_PREFIX = "Skia/PDF m159"

# Normalized labels from the audited 234-column contract (without timestamp),
# and the actual printed prompts in the supplied completed response PDF.
CANONICAL_LABEL_SHA256 = "eb83467ef9eee030d193ee2b6862e174e70490730956865a534a2496ab74ac91"
REFERENCE_LABEL_SHA256 = "9e39a0b29c651ef0172964171759cff0205b5528ebc7e42f1ceb26372410c5df"
ACCEPTED_LABEL_SHA256 = frozenset((CANONICAL_LABEL_SHA256, REFERENCE_LABEL_SHA256))
MIN_LABEL_SCORE = 0.92


@dataclass(frozen=True)
class PdfQuestion:
    index: int
    label: str
    target: str
    occurrence: int


def normalize_question_label(value: str) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.replace("º", "o")
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def label_fingerprint(labels) -> str:
    normalized = [normalize_question_label(label) for label in labels]
    payload = json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _matrix():
    path = ROOT / "canada" / "coverage_matrix.yaml"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise RuntimeError("Verified Canada mapping profile is unavailable") from error
    rows = sorted(data.get("source_fields", ()), key=lambda row: row.get("csv_index", -1))
    if len(rows) != 234 or data.get("source", {}).get("header_sha256") != HEADER_SHA256:
        raise RuntimeError("Verified Canada mapping profile failed its identity check")
    return rows


def source_headers() -> tuple[str, ...]:
    rows = _matrix()
    headers = tuple(str(row.get("source_header_raw", "")) for row in rows)
    # Keep the existing exact ordered CSV identity as the mapping authority.
    from .source_readers import header_fingerprint
    if header_fingerprint(list(headers)) != HEADER_SHA256:
        raise RuntimeError("Verified Canada source headers no longer match their fingerprint")
    return headers


def questions() -> tuple[PdfQuestion, ...]:
    rows = _matrix()
    result = []
    for row in rows[1:]:
        index = int(row["csv_index"])
        target = COLUMN_TARGETS.get(index)
        if not target or row.get("reader_observation", {}).get("actual_targets") != [target]:
            raise RuntimeError(f"Verified PDF mapping drift at question {index}")
        result.append(PdfQuestion(
            index=index,
            label=str(row["source_header_raw"]),
            target=target,
            occurrence=int(row.get("exact_header_occurrence", 1)),
        ))
    if len(result) != 233 or label_fingerprint(q.label for q in result) != CANONICAL_LABEL_SHA256:
        raise RuntimeError("Verified PDF question profile failed its fingerprint check")
    return tuple(result)


__all__ = [
    "ACCEPTED_LABEL_SHA256",
    "CANONICAL_LABEL_SHA256",
    "MIN_LABEL_SCORE",
    "PDF_PROFILE",
    "PdfQuestion",
    "REFERENCE_LABEL_SHA256",
    "REFERENCE_PAGE_COUNT",
    "REFERENCE_PDF_SHA256",
    "REFERENCE_PRODUCER_PREFIX",
    "SCHEMA_VERSION",
    "label_fingerprint",
    "normalize_question_label",
    "questions",
    "source_headers",
]
