"""Build and verify the standalone Canada Visa Generator for Windows.

This is deliberately parallel to the existing 956A release path. It packages the
same local Tkinter application and desktop modules without pulling in the V2 web
application or its server/database dependency stack.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
APP_NAME = "Canada_Visa_Generator"
INSTALLER_NAME = "Canada_Visa_Generator_Setup.exe"
PORTABLE_NAME = "Canada_Visa_Generator_Portable.zip"


def command(*args, **kwargs):
    subprocess.run([str(arg) for arg in args], cwd=ROOT, check=True, **kwargs)


def verify_packaged_application(executable: Path, report_path: Path, version: str) -> None:
    report_path.unlink(missing_ok=True)
    command(executable, "--self-test", report_path, timeout=120)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    required_checks = {
        "empty_recipient_defaults",
        "legacy_settings_preserved",
        "tkinter_startup",
        "bundled_template_pdf_generation",
        "bundled_canada_xfa_drafts",
        "bundled_canada_pdf_profile",
    }
    missing_checks = required_checks.difference(report.get("checks", []))
    if not report.get("ok") or report.get("version") != version or missing_checks:
        raise RuntimeError(
            "Packaged Canada application failed verification: "
            f"missing_checks={sorted(missing_checks)}, report={report}"
        )


def write_checksum(artifact: Path) -> None:
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    artifact.with_suffix(artifact.suffix + ".sha256").write_text(
        f"{digest}  {artifact.name}\n",
        encoding="ascii",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--verify-install",
        action="store_true",
        help="Install and uninstall on a disposable Windows CI runner only",
    )
    args = parser.parse_args()

    if sys.platform != "win32":
        raise SystemExit("Build this installer on Windows (or use GitHub Actions).")

    version = (ROOT / "VERSION.txt").read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit("VERSION.txt must contain a numeric x.y.z version")

    compiler = (
        shutil.which("ISCC.exe")
        or r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    )
    if not Path(compiler).is_file():
        raise SystemExit("Install Inno Setup 6 before building the installer.")

    # Regression coverage is shared intentionally: the Canada package must keep
    # CSV import and the existing Australia desktop workflow working.
    command(
        sys.executable,
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests",
        "-p",
        "test_*.py",
        "-v",
    )
    command(sys.executable, "tests/smoke_test.py")

    command(
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name",
        APP_NAME,
        "--workpath",
        "build/canada-windows",
        "--specpath",
        "build/canada-windows",
        "--distpath",
        "dist",
        "--collect-data",
        "reportlab",
        "--collect-submodules",
        "canada",
        "--collect-submodules",
        "australia",
        "--add-data",
        "templates/australia/FORM_956A.pdf:templates/australia",
        "--add-data",
        "templates/canada/IMM5257.pdf:templates/canada",
        "--add-data",
        "templates/canada/IMM5707.pdf:templates/canada",
        "--add-data",
        "templates/canada/IMM5476.pdf:templates/canada",
        "--add-data",
        "canada/coverage_matrix.yaml:canada",
        "--add-data",
        "VERSION.txt:.",
        "app.py",
    )

    release = ROOT / "release"
    release.mkdir(exist_ok=True)
    application = ROOT / "dist" / APP_NAME
    executable = application / f"{APP_NAME}.exe"

    verify_packaged_application(
        executable,
        release / "canada-portable-self-test.json",
        version,
    )
    shutil.copy2(ROOT / "instructions_canada.txt", application / "instructions.txt")

    command(
        compiler,
        f"/DMyAppVersion={version}",
        "installer/Canada_Visa_Generator.iss",
    )
    installer = release / INSTALLER_NAME
    if not installer.is_file():
        raise RuntimeError(f"Inno Setup did not create {installer}")

    if args.verify_install:
        with tempfile.TemporaryDirectory(prefix="canada-visa-install-test-") as tmp:
            destination = Path(tmp) / "application"
            command(
                installer,
                "/VERYSILENT",
                "/SUPPRESSMSGBOXES",
                "/NORESTART",
                "/SP-",
                f"/DIR={destination}",
                timeout=120,
            )
            try:
                verify_packaged_application(
                    destination / f"{APP_NAME}.exe",
                    release / "canada-installed-self-test.json",
                    version,
                )
            finally:
                command(
                    destination / "unins000.exe",
                    "/VERYSILENT",
                    "/SUPPRESSMSGBOXES",
                    "/NORESTART",
                    timeout=120,
                )

    portable_base = release / PORTABLE_NAME.removesuffix(".zip")
    portable = Path(shutil.make_archive(str(portable_base), "zip", application))
    if portable.name != PORTABLE_NAME:
        raise RuntimeError(f"Unexpected portable archive name: {portable.name}")

    for artifact in (installer, portable):
        write_checksum(artifact)

    shutil.copy2(ROOT / "instructions_canada.txt", release / "instructions_canada.txt")
    print(f"Verified Canada Windows release {version}: {installer} and {portable}")


if __name__ == "__main__":
    main()
