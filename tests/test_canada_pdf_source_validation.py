"""Synthetic validation/provenance checks shared by the local PDF importer."""
from __future__ import annotations

import unittest

from canada.models import CanadaCase, FamilyMember
from canada.pdf_profile import PDF_PROFILE, SCHEMA_VERSION
from canada.provenance import mark, seed_source
from canada.review import ReviewSession
from canada.validation import ensure_generation_allowed, validate_case


def example() -> CanadaCase:
    case = CanadaCase(import_profile=PDF_PROFILE)
    case.schema_version = SCHEMA_VERSION
    case.source_headers = ['Synthetic question']
    case.raw_response = {'Synthetic question':['Synthetic answer']}
    case.staff_review.application_date = '2026-09-29'
    case.identity.family_name = 'Example'
    case.identity.given_names = 'Applicant'
    case.identity.date_of_birth = '1990-01-01'
    case.passport.number = 'P1234567'
    return case


def issues(case, code):
    return [issue for issue in validate_case(case).issues if issue.code == code]


class PdfSourceValidationTests(unittest.TestCase):
    def test_seed_source_defaults_remain_csv_and_pdf_refs_are_explicit(self):
        csv_case = example()
        seed_source(csv_case, {0:'identity.family_name'})
        origin = csv_case.provenance['identity.family_name']
        self.assertEqual(origin.source_type, 'csv_explicit')
        self.assertEqual(
            origin.source_ref,
            f'csv:{SCHEMA_VERSION}:column[0]:Synthetic question',
        )
        self.assertTrue(origin.confirmed)

        pdf_case = example()
        seed_source(
            pdf_case,
            {0:'identity.family_name'},
            source_type='pdf_explicit',
            source_scheme='pdf',
            source_refs={'identity.family_name':'pdf:page[2]:card[3]:family-name'},
        )
        origin = pdf_case.provenance['identity.family_name']
        self.assertEqual(origin.source_type, 'pdf_explicit')
        self.assertEqual(origin.source_ref, 'pdf:page[2]:card[3]:family-name')
        self.assertTrue(origin.confirmed)

    def test_identical_name_components_are_reviewable_and_not_changed(self):
        case = example()
        case.identity.given_names = '  EXAMPLE  '
        before = (case.identity.family_name, case.identity.given_names)
        found = issues(case, 'NAME_COMPONENTS_IDENTICAL')
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].status, 'REVIEW')
        ensure_generation_allowed(case)
        self.assertEqual((case.identity.family_name, case.identity.given_names), before)

        case.family.parents = [FamilyMember(
            family_name='Synthetic Parent', given_names='synthetic parent',
            birth_country='Brazil', confirmed_role='mother', source_block_index=1,
        )]
        self.assertEqual(len(issues(case, 'NAME_COMPONENTS_IDENTICAL')), 2)

    def test_placeholder_in_critical_value_blocks_draft_without_mutation(self):
        case = example()
        case.passport.number = 'XXXX'
        case.contact.email = 'client-XXXX@example.test'
        before = (case.passport.number, case.contact.email)
        found = issues(case, 'PLACEHOLDER_VALUE')
        self.assertEqual({item.field for item in found}, {'passport.number', 'contact.email'})
        self.assertTrue(all(item.status == 'ERROR' for item in found))
        with self.assertRaisesRegex(ValueError, 'PLACEHOLDER_VALUE'):
            ensure_generation_allowed(case)
        self.assertEqual((case.passport.number, case.contact.email), before)

    def test_passport_validity_and_expiry_before_travel_block_draft(self):
        case = example()
        case.passport.issue_date = '2020-01-01'
        case.passport.expiry_date = '2027-06-10'
        case.trip.arrival_date = '2027-06-01'
        case.trip.departure_date = '2027-06-15'
        found = issues(case, 'PASSPORT_EXPIRES_BEFORE_TRAVEL')
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].status, 'ERROR')
        with self.assertRaisesRegex(ValueError, 'PASSPORT_EXPIRES_BEFORE_TRAVEL'):
            ensure_generation_allowed(case)

        case = example()
        case.passport.issue_date = '2030-01-01'
        case.passport.expiry_date = '2029-01-01'
        self.assertTrue(issues(case, 'PASSPORT_VALIDITY_INVALID'))
        with self.assertRaisesRegex(ValueError, 'PASSPORT_VALIDITY_INVALID'):
            ensure_generation_allowed(case)

        case = example()
        case.passport.issue_date = '01/2020'
        self.assertEqual(len(issues(case, 'PASSPORT_DATE_INVALID')), 1)

    def test_trip_order_and_numeric_duration_contradictions_block_draft(self):
        case = example()
        case.trip.arrival_date = '2027-06-15'
        case.trip.departure_date = '2027-06-01'
        self.assertEqual(len(issues(case, 'TRIP_DATE_RANGE_INVALID')), 1)
        with self.assertRaisesRegex(ValueError, 'TRIP_DATE_RANGE_INVALID'):
            ensure_generation_allowed(case)

        case.trip.arrival_date = '2027-06-01'
        case.trip.departure_date = '2027-06-15'
        case.trip.duration_days = '99 dias'
        mismatch = issues(case, 'TRIP_DURATION_MISMATCH')
        self.assertEqual(len(mismatch), 1)
        self.assertEqual(mismatch[0].source_values['elapsed_days'], '14')
        # The duration answer is not exported to the official forms: the
        # contradiction is reviewable but must not block draft generation.
        self.assertEqual(mismatch[0].status, 'REVIEW')
        self.assertEqual(mismatch[0].severity, 'warning')
        ensure_generation_allowed(case)
        self.assertEqual(case.trip.duration_days, '99 dias')

        case.trip.duration_days = '14'
        self.assertFalse(issues(case, 'TRIP_DURATION_MISMATCH'))
        case.trip.duration_days = '15 dias'
        self.assertFalse(issues(case, 'TRIP_DURATION_MISMATCH'))

    def test_example_uses_the_real_pdf_profile(self):
        from canada.verified_intake import is_verified_profile
        self.assertTrue(is_verified_profile(example()))

    def test_ambiguous_pdf_answer_stays_reviewable_until_explicit_edit(self):
        case = example()
        mark(
            case,
            'identity.family_name',
            case.identity.family_name,
            'pdf_ambiguous',
            'pdf:page[2]:card[3]:family-name',
            False,
        )
        found = issues(case, 'PDF_ANSWER_AMBIGUOUS')
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].status, 'REVIEW')
        ensure_generation_allowed(case)

        session = ReviewSession(case)
        issue = next(item for item in session.issues() if item.code == 'PDF_ANSWER_AMBIGUOUS')
        session.resolve_issue(issue, {'identity.family_name':'Corrected'})
        session.apply()
        self.assertEqual(case.identity.family_name, 'Corrected')
        self.assertFalse(issues(case, 'PDF_ANSWER_AMBIGUOUS'))
        self.assertEqual(case.provenance['identity.family_name'].source_type, 'staff_entered')


if __name__ == '__main__':
    unittest.main()
