"""Build fully synthetic Google Forms response PDFs for the Canada PDF reader.

No customer data: every answer is invented, and the question prompts come from
the audited, versioned Canada question profile. The geometry mirrors the
measured properties of Google Forms print exports (cards, red radio/checkbox
markers, DD/MM/AAAA date labels, dropdown values).
"""
from __future__ import annotations

import pymupdf as fitz

from canada.pdf_profile import questions

PAGE_W, PAGE_H = 594.96, 841.92
CARD_X0 = 28.88
CARD_W = 538.50
RED = (224 / 255, 32 / 255, 26 / 255)
GREY = (0.8549, 0.8549, 0.8549)
TEXT_DARK = (0.125, 0.129, 0.141)
MARGIN_TOP, MARGIN_BOTTOM = 36.0, 36.0


def wrap(text, fontsize, width=CARD_W - 50):
    lines = []
    for paragraph in str(text).split("\n"):
        current = ""
        for word in paragraph.split():
            candidate = (current + " " + word).strip()
            if current and fitz.get_text_length(candidate, fontname="helv", fontsize=fontsize) > width:
                lines.append(current)
                current = word
            else:
                current = candidate
        if current:
            lines.append(current)
    return lines


class _Writer:
    def __init__(self):
        self.doc = fitz.open()
        self.page = None
        self.y = 0.0
        self.new_page()

    def new_page(self):
        self.page = self.doc.new_page(width=PAGE_W, height=PAGE_H)
        self.y = MARGIN_TOP

    def _prompt_lines(self, prompt):
        return wrap(prompt, 12)

    def card(self, prompt, answer=None, *, force_new_page=False):
        """Draw one card. ``answer`` is a callable(page, x0, y) -> height used."""
        lines = self._prompt_lines(prompt) if prompt else []
        answer_height = answer[1] if answer else 24.0
        height = max(48.0, 20 + 16 * len(lines) + answer_height + 12)
        if force_new_page or self.y + height > PAGE_H - MARGIN_BOTTOM:
            self.new_page()
        rect = fitz.Rect(CARD_X0, self.y, CARD_X0 + CARD_W, self.y + height)
        self.page.draw_rect(rect, color=GREY, fill=(1, 1, 1), width=0.75)
        y = rect.y0 + 22
        for line in lines:
            self.page.insert_text((rect.x0 + 24, y), line, fontname="helv", fontsize=12, color=TEXT_DARK)
            y += 16
        if answer:
            answer[0](self.page, rect.x0 + 24, y + 6)
        self.y = rect.y1 + 10
        return rect


def text_answer(value):
    lines = wrap(value, 10)

    def draw(page, x, y):
        for offset, line in enumerate(lines):
            page.insert_text((x, y + 10 + offset * 13), line, fontname="helv", fontsize=10, color=TEXT_DARK)
    return draw, 13.0 * len(lines) + 8


def radio_answer(options, selected=None, *, missing_inner=False, also_selected=()):
    def draw(page, x, y):
        for option, lines, offset in _option_rows(options):
            cy = y + 8 + offset
            center = fitz.Point(x + 7, cy)
            chosen = option == selected or option in also_selected
            page.draw_circle(center, 6.75, color=RED if chosen else (0.37, 0.39, 0.41), fill=None, width=1.2)
            if chosen and not missing_inner:
                page.draw_circle(center, 1.875, color=RED, fill=None, width=3.0)
            _option_text(page, x, cy, lines)
    return draw, _options_height(options)


def _option_rows(options, width=CARD_W - 80):
    """Yield (option, wrapped lines, vertical offset) for single/multi-line options."""
    offset = 0.0
    for option in options:
        lines = wrap(option, 11, width)
        yield option, lines, offset
        offset += 22 + 13 * (len(lines) - 1)


def _options_height(options):
    rows = list(_option_rows(options))
    return rows[-1][2] + 22 + 13 * (len(rows[-1][1]) - 1) + 4 if rows else 4.0


def _option_text(page, x, cy, lines):
    for index, line in enumerate(lines):
        page.insert_text((x + 24, cy + 4 + 13 * index), line, fontname="helv", fontsize=11, color=TEXT_DARK)


def checkbox_answer(options, selected=()):
    def draw(page, x, y):
        for option, lines, offset in _option_rows(options):
            cy = y + 8 + offset
            box = fitz.Rect(x, cy - 7.5, x + 15, cy + 7.5)
            if option in selected:
                page.draw_rect(box, color=None, fill=RED)
            else:
                # Skia prints the empty box outline as a filled grey path.
                page.draw_rect(box, color=None, fill=(0.37, 0.39, 0.41))
                page.draw_rect(box + (2.0, 2.0, -2.0, -2.0), color=None, fill=(1, 1, 1))
            _option_text(page, x, cy, lines)
    return draw, _options_height(options)


def date_answer(day="", month="", year=""):
    def draw(page, x, y):
        for offset, (label, value) in enumerate((("DD", day), ("MM", month), ("AAAA", year))):
            px = x + offset * 60
            page.insert_text((px, y + 6), label, fontname="helv", fontsize=8, color=TEXT_DARK)
            if value:
                page.insert_text((px, y + 22), value, fontname="helv", fontsize=10, color=TEXT_DARK)
    return draw, 32.0


def dropdown_answer(value="Escolher"):
    def draw(page, x, y):
        page.insert_text((x, y + 6), "Dropdown", fontname="helv", fontsize=8, color=TEXT_DARK)
        page.insert_text((x + 4, y + 22), value, fontname="helv", fontsize=11, color=(0.373, 0.388, 0.408))
    return draw, 32.0


def build_response_pdf(path, answers, *, respondent_email="", label_overrides=None,
                       continuation_after=None, continuation_answer=None):
    """Write a synthetic response PDF.

    ``answers`` maps question index -> answer tuple from the helpers above;
    unlisted questions are drawn as visible but unanswered cards, like
    conditionally skipped Google Forms sections.
    """
    label_overrides = label_overrides or {}
    writer = _Writer()
    writer.card("CANADÁ - TURISMO", text_answer("Formulário sintético de teste"))
    if respondent_email:
        writer.card("E-mail", text_answer(respondent_email))
    for question in questions():
        label = label_overrides.get(question.index, question.label)
        writer.card(label, answers.get(question.index))
        if continuation_after == question.index and continuation_answer:
            # Headerless continuation of the same question on the next page.
            writer.card("", continuation_answer, force_new_page=True)
    writer.doc.save(path)
    writer.doc.close()
    return path
