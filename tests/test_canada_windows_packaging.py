from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class CanadaWindowsPackagingTests(unittest.TestCase):
    def test_desktop_requirements_exclude_server_and_database_stack(self):
        requirements = (ROOT / "requirements.canada-desktop.txt").read_text(
            encoding="utf-8"
        ).casefold()
        for forbidden in (
            "fastapi",
            "next.js",
            "sqlalchemy",
            "postgres",
            "psycopg",
            "uvicorn",
            "docker",
        ):
            self.assertNotIn(forbidden, requirements)
        self.assertIn("pymupdf", requirements)
        self.assertIn("reportlab", requirements)
        self.assertIn("pyinstaller", requirements)

    def test_builder_uses_exact_canada_artifact_names_and_pinned_inputs(self):
        builder = (ROOT / "tools/build_canada_windows.py").read_text(
            encoding="utf-8"
        )
        for expected in (
            'APP_NAME = "Canada_Visa_Generator"',
            'INSTALLER_NAME = "Canada_Visa_Generator_Setup.exe"',
            'PORTABLE_NAME = "Canada_Visa_Generator_Portable.zip"',
            "templates/canada/IMM5257.pdf",
            "templates/canada/IMM5707.pdf",
            "templates/canada/IMM5476.pdf",
            "canada/coverage_matrix.yaml",
            "templates/australia/FORM_956A.pdf",
            '"--collect-submodules",\n        "canada"',
            '"--collect-submodules",\n        "australia"',
        ):
            self.assertIn(expected, builder)
        self.assertNotIn('"--specpath"', builder)

    def test_packaged_self_test_requires_all_checks(self):
        builder = (ROOT / "tools/build_canada_windows.py").read_text(
            encoding="utf-8"
        )
        self_test = (ROOT / "release_self_test.py").read_text(encoding="utf-8")
        checks = (
            "empty_recipient_defaults",
            "legacy_settings_preserved",
            "tkinter_startup",
            "desktop_start_profile",
            "bundled_template_pdf_generation",
            "bundled_canada_xfa_drafts",
            "bundled_canada_pdf_profile",
        )
        for check in checks:
            self.assertIn(check, builder)
            self.assertIn(check, self_test)

    def test_canada_installer_is_separate_from_existing_australia_installer(self):
        canada = (ROOT / "installer/Canada_Visa_Generator.iss").read_text(
            encoding="utf-8"
        )
        australia = (ROOT / "installer/956A_Generator.iss").read_text(
            encoding="utf-8"
        )
        self.assertIn("OutputBaseFilename=Canada_Visa_Generator_Setup", canada)
        self.assertIn('#define MyAppExeName "Canada_Visa_Generator.exe"', canada)
        canada_app_id = next(
            line for line in canada.splitlines() if line.startswith("AppId=")
        )
        australia_app_id = next(
            line for line in australia.splitlines() if line.startswith("AppId=")
        )
        self.assertNotEqual(canada_app_id, australia_app_id)
        self.assertIn("OutputBaseFilename=956A_Generator_Setup", australia)

    def test_canada_ci_does_not_change_the_australia_release_trigger(self):
        canada_ci = (ROOT / ".github/workflows/canada-windows-release.yml").read_text(
            encoding="utf-8"
        )
        australia_ci = (ROOT / ".github/workflows/windows-release.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn('"canada-v*"', canada_ci)
        self.assertIn("Canada_Visa_Generator_Setup.exe", canada_ci)
        self.assertIn('"v*"', australia_ci)
        self.assertIn("956A_Generator_Setup.exe", australia_ci)


if __name__ == "__main__":
    unittest.main()
