# Canada Visa Generator

- Standalone local Windows desktop package using the existing Tkinter application.
- `Canada_Visa_Generator.exe` starts directly in the Canada workflow with the Canada-specific window title; the Australia executable keeps its existing default.
- Local Canada intake review and generation of editable IMM5257, IMM5707 and IMM5476 PDFs.
- Separate installer and portable archive; no web server or database is required.
- Packaged self-test covers the Canada start profile, Tkinter startup, the existing Australia 956A generator, Canada XFA draft generation and the bundled PDF profile.
- Canada: Import ausgefüllter Google Forms Antwort-PDFs (lokal, ohne OCR/Server); unklare Antworten werden zur manuellen Prüfung markiert. Siehe docs/canada-google-forms-pdf-import.md.

Version `0.1.6` was built and installed successfully in Windows CI run `49405765131`; 216 unit tests and the smoke test passed. The final installer and portable archive are stored locally under `release/` with their SHA-256 files.

Generated Canada forms still require a complete manual review in desktop Adobe Acrobat. Signatures remain blank.
