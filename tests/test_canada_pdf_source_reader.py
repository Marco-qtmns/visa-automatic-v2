"""Google Forms response-PDF import, exercised only with synthetic PDFs.

The PDFs are generated at test time from the versioned question profile and
the synthetic CSV fixture. No customer PDF is read, stored or versioned.
"""
from __future__ import annotations

import csv
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import pymupdf as fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from canada.pdf_profile import PDF_PROFILE, SCHEMA_VERSION, questions
from canada.pdf_source_reader import _current_path, read_google_forms_pdf
from canada.review import ReviewSession
from canada.source_readers import read_google_forms_csv
from canada.validation import validate_case
from canada.workflow import CanadaWorkflow
from tests.canada_synthetic_pdf import (
    build_response_pdf, checkbox_answer, date_answer, dropdown_answer,
    radio_answer, text_answer,
)

FIXTURE = ROOT / 'tests/fixtures/canada_20260929_synthetic.csv'


def get_path(case, path):
    obj = case
    for part in path.split('.'):
        if '[' in part:
            name, index = part[:-1].split('[')
            obj = getattr(obj, name)[int(index)]
        else:
            obj = getattr(obj, part)
    return obj


def collapse(value):
    return ' '.join(str(value or '').split())


class PdfSourceReaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def pdf(self, answers, **options):
        return build_response_pdf(self.folder / f'response-{len(list(self.folder.iterdir()))}.pdf',
                                  answers, **options)

    def test_full_synthetic_response_matches_csv_mapping(self):
        with FIXTURE.open(encoding='utf-8', newline='') as handle:
            row = list(csv.reader(handle))[1]
        answers = {q.index: text_answer(row[q.index]) for q in questions() if row[q.index].strip()}
        pdf_case = read_google_forms_pdf(self.pdf(answers, respondent_email='respondent@example.test'))
        csv_case = read_google_forms_csv(FIXTURE)[0]
        self.assertEqual(pdf_case.import_profile, PDF_PROFILE)
        self.assertEqual(pdf_case.schema_version, SCHEMA_VERSION)
        self.assertEqual(pdf_case.source_headers, csv_case.source_headers)
        compared = 0
        for question in questions():
            expected = collapse(get_path(csv_case, question.target))
            current = _current_path(pdf_case, question.target)
            actual = '' if current is None else collapse(get_path(pdf_case, current))
            self.assertEqual(actual, expected, f'question {question.index} -> {question.target}')
            compared += 1
        self.assertEqual(compared, 233)
        self.assertEqual(pdf_case.raw_response['E-mail (respondent)'], ['respondent@example.test'])
        origin = pdf_case.provenance['identity.family_name']
        self.assertEqual(origin.source_type, 'pdf_explicit')
        self.assertTrue(origin.source_ref.startswith(f'pdf:{SCHEMA_VERSION}:question[1]:page['))

    def test_choice_date_and_dropdown_answers(self):
        case = read_google_forms_pdf(self.pdf({
            1: text_answer('SYNTHETIC'), 2: text_answer('TESTER ALPHA'),
            4: date_answer('07', '03', '1990'),
            7: dropdown_answer('Brasil'), 9: dropdown_answer('Escolher'),
            14: radio_answer(['Solteiro(a)', 'Casado(a)', 'Outro: União estável registrada'], 'Casado(a)'),
            34: checkbox_answer(['Inglês', 'Francês', 'Uma opção sintética longa que ocupa mais de uma linha '
                                 'no cartão da pergunta para testar respostas com várias linhas'],
                                ['Inglês', 'Uma opção sintética longa que ocupa mais de uma linha '
                                 'no cartão da pergunta para testar respostas com várias linhas']),
            38: date_answer('31', '02', '2024'),
            47: text_answer('Rua Sintética 1\nApto 2'),
        }))
        self.assertEqual(case.identity.family_name, 'SYNTHETIC')
        self.assertEqual(case.identity.date_of_birth, '1990-03-07')
        self.assertEqual(case.identity.nationality, 'Brasil')
        self.assertEqual(case.identity.residence_country, '')
        self.assertEqual(case.identity.marital_status, 'Casado(a)')
        self.assertEqual(
            case.identity.languages,
            'Inglês, Uma opção sintética longa que ocupa mais de uma linha no cartão da pergunta '
            'para testar respostas com várias linhas',
        )
        # Impossible dates are kept as entered for review, never corrected.
        self.assertEqual(case.passport.issue_date, '31/02/2024')
        self.assertEqual(case.contact.address, 'Rua Sintética 1\nApto 2')

    def test_radio_other_answer_uses_entered_text(self):
        case = read_google_forms_pdf(self.pdf({
            14: radio_answer(['Solteiro(a)', 'Outro: União estável registrada'], 'Outro: União estável registrada'),
        }))
        self.assertEqual(case.identity.marital_status, 'União estável registrada')

    def test_ambiguous_radio_is_blank_unconfirmed_and_reviewable(self):
        path = self.pdf({
            1: text_answer('SYNTHETIC'), 2: text_answer('TESTER'),
            22: radio_answer(['Sim', 'Não'], 'Sim', missing_inner=True),
            23: radio_answer(['Sim', 'Não'], 'Sim', also_selected=('Não',)),
        })
        case = CanadaWorkflow().read_source(path)[0]
        for target in ('relationships.spouse_accompanying_answer', 'relationships.has_previous_relationship'):
            self.assertEqual(get_path(case, target), '')
            self.assertEqual(case.provenance[target].source_type, 'pdf_ambiguous')
            self.assertFalse(case.provenance[target].confirmed)
        found = [i for i in validate_case(case).issues if i.code == 'PDF_ANSWER_AMBIGUOUS']
        self.assertEqual({i.field for i in found},
                         {'relationships.spouse_accompanying_answer', 'relationships.has_previous_relationship'})
        session = ReviewSession(case)
        issue = next(i for i in session.issues() if i.code == 'PDF_ANSWER_AMBIGUOUS'
                     and i.field == 'relationships.spouse_accompanying_answer')
        session.resolve_issue(issue, {'relationships.spouse_accompanying_answer': 'Não'})
        session.apply()
        self.assertEqual(case.relationships.spouse_accompanying_answer, 'Não')
        self.assertEqual(case.provenance['relationships.spouse_accompanying_answer'].source_type, 'staff_entered')

    def test_empty_conditional_sections_create_no_records(self):
        case = read_google_forms_pdf(self.pdf({
            1: text_answer('SYNTHETIC'),
            # Second child block only; the first block stays visible but empty.
            147: text_answer('SYNTHETIC CHILD'), 148: text_answer('Kim'),
            157: radio_answer(['Sim', 'Não'], 'Não'),
        }))
        self.assertEqual(case.family.parents, [])
        self.assertEqual(case.activities, [])
        self.assertEqual(case.documents, [])
        self.assertEqual(len(case.family.children), 1)
        child = case.family.children[0]
        self.assertEqual((child.family_name, child.given_names, child.source_block_index),
                         ('SYNTHETIC CHILD', 'Kim', 2))
        self.assertIn('/question[147]:', case.provenance['family.children[0].family_name'].source_ref.replace(':question', '/question'))

    def test_checkbox_selection_continues_on_next_page(self):
        case = read_google_forms_pdf(self.pdf(
            {34: checkbox_answer(['Inglês', 'Francês'], ['Inglês'])},
            continuation_after=34,
            continuation_answer=checkbox_answer(['Nenhum', 'Outro'], ['Nenhum']),
        ))
        self.assertEqual(case.identity.languages, 'Inglês, Nenhum')
        self.assertRegex(case.provenance['identity.languages'].source_ref, r'page\[\d+-\d+\]')

    def test_changed_question_label_fails_closed(self):
        path = self.pdf({1: text_answer('SYNTHETIC')},
                        label_overrides={48: 'Pergunta completamente diferente sobre outro assunto'})
        with self.assertRaisesRegex(ValueError, 'PDF_PROFILE_MISMATCH'):
            read_google_forms_pdf(path)
        with self.assertRaisesRegex(ValueError, 'does not match the verified Canada Google Forms'):
            CanadaWorkflow().read_source(path)

    def test_invalid_pdf_sources_are_rejected(self):
        not_pdf = self.folder / 'not-a-pdf.pdf'
        not_pdf.write_text('synthetic text', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'PDF_SOURCE_INVALID'):
            read_google_forms_pdf(not_pdf)

        blank = self.folder / 'blank.pdf'
        with fitz.open() as doc:
            doc.new_page()
            doc.save(blank)
        with self.assertRaisesRegex(ValueError, 'PDF_PROFILE_MISMATCH'):
            read_google_forms_pdf(blank)

        widget_pdf = self.folder / 'widget.pdf'
        with fitz.open(self.pdf({1: text_answer('SYNTHETIC')})) as doc:
            widget = fitz.Widget()
            widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
            widget.field_name = 'synthetic'
            widget.rect = fitz.Rect(10, 10, 100, 30)
            doc[0].add_widget(widget)
            doc.save(widget_pdf)
        with self.assertRaisesRegex(ValueError, 'PDF_PROFILE_MISMATCH.*AcroForm'):
            read_google_forms_pdf(widget_pdf)

    def test_source_pdf_is_not_modified(self):
        path = self.pdf({1: text_answer('SYNTHETIC')})
        before = path.read_bytes()
        CanadaWorkflow().read_source(path)
        self.assertEqual(path.read_bytes(), before)

    def test_pdf_case_generates_three_official_drafts(self):
        import xml.etree.ElementTree as ET
        from canada.pdf_drafts import DATA, FORMS, generate_drafts, packets
        path = self.pdf({
            1: text_answer('EXEMPLO'), 2: text_answer('Alex Sintético'),
            4: date_answer('03', '02', '1990'), 5: text_answer('Brasília'),
            7: dropdown_answer('Brasil'), 9: dropdown_answer('Brasil'),
            14: radio_answer(['Solteiro(a)', 'Casado(a)'], 'Solteiro(a)'),
            36: text_answer('SYN000001'), 37: dropdown_answer('Brasil'),
            38: date_answer('05', '01', '2024'), 39: date_answer('04', '01', '2034'),
            47: text_answer('Quadra Sintética 10, Bloco B'), 48: text_answer('Brasília'),
            49: text_answer('DF'), 50: text_answer('70000-000'),
            51: text_answer('applicant@example.test'), 52: text_answer('+55 61 90000-0000'),
            53: text_answer('Turismo'), 54: date_answer('01', '06', '2027'),
            55: date_answer('15', '06', '2027'), 56: text_answer('14'),
        })
        case = CanadaWorkflow().read_source(path)[0]
        self.assertFalse([i.code for i in validate_case(case).issues if i.status == 'ERROR'])
        output = self.folder / 'drafts'
        report = generate_drafts(case, output)
        self.assertFalse(report['submission_ready'])
        self.assertEqual(set(report['forms']), set(FORMS))

        def data(form):
            with fitz.open(output / f'{form}-DRAFT.pdf') as doc:
                return ET.fromstring(doc.xref_stream(packets(doc)['datasets'][1])).find(DATA)

        visa = data('IMM5257')
        self.assertEqual(visa.find('.//Name/FamilyName').text, 'EXEMPLO')
        self.assertEqual(visa.find('.//FaxEmail/Email').text, 'applicant@example.test')
        self.assertEqual(data('IMM5476').find('.//SectionA/familyName').text, 'EXEMPLO')
        self.assertIsNotNone(data('IMM5707'))

    def test_app_read_source_routes_pdf_case_to_review(self):
        from app import App
        path = self.pdf({1: text_answer('SYNTHETIC'), 2: text_answer('TESTER')})
        ui = SimpleNamespace(
            source_path=Mock(), settings_data={}, workflow=CanadaWorkflow(),
            select_csv_row=Mock(), show_canada_review=Mock(), status=Mock(),
            applicant=None, _load_applicant_to_ui=Mock(),
        )
        ui.source_path.get.return_value = str(path)
        with patch('app.messagebox.showerror') as error, \
                patch('canada.representative_store.apply_default_profile'):
            App.read_source(ui)
        error.assert_not_called()
        ui.select_csv_row.assert_not_called()
        self.assertEqual(ui.canada_case.identity.family_name, 'SYNTHETIC')
        self.assertEqual(ui.canada_case.import_profile, PDF_PROFILE)
        ui.show_canada_review.assert_called_once_with(ui.canada_case)

    def test_app_offers_pdf_for_canada(self):
        from app import App
        ui = SimpleNamespace(workflow=SimpleNamespace(key='canada'), source_path=Mock())
        with patch('app.filedialog.askopenfilename', return_value='') as dialog:
            App.choose_source(ui)
        patterns = ' '.join(pattern for _, pattern in dialog.call_args.kwargs['filetypes'])
        self.assertIn('*.pdf', patterns)
        self.assertIn('*.csv', patterns)


if __name__ == '__main__':
    unittest.main()
