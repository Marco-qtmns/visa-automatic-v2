# Canada Windows desktop build

The Canada release is a parallel packaging path for the existing local Tkinter
application. It does not replace or rename the existing Australia 956A release.

## Build inputs

- `app.py` and the existing `canada/` and `australia/` desktop modules
- the three pinned official Canada templates in `templates/canada/`
- `canada/coverage_matrix.yaml`
- the existing Australia template, retained for Australia regression support
- `requirements.canada-desktop.txt`, which intentionally excludes the V2 web,
  API, database and container dependencies

## Local Windows build

Install Inno Setup 6, then run `build_canada_windows.bat` on 64-bit Windows.
The script runs the complete desktop unit suite and smoke test before packaging.
It then executes the packaged application's self-test.

Expected release files:

- `release/Canada_Visa_Generator_Setup.exe`
- `release/Canada_Visa_Generator_Setup.exe.sha256`
- `release/Canada_Visa_Generator_Portable.zip`
- `release/Canada_Visa_Generator_Portable.zip.sha256`

With `--verify-install`, the Python build script also installs the application into
a temporary directory, runs the packaged self-test and uninstalls it. The GitHub
Actions workflow always uses this mode.

## CI release

`.github/workflows/canada-windows-release.yml` can be started manually. A tag named
`canada-vX.Y.Z`, matching `VERSION.txt`, additionally creates a GitHub release. The
existing `vX.Y.Z` Australia release trigger remains unchanged.

## Verification boundary

Automated checks verify package contents, startup and synthetic PDF generation. A
real response PDF and all three generated official forms must still be reviewed in
desktop Adobe Acrobat before the implementation can be described as fully verified.
