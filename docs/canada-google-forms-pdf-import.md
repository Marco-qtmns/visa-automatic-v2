# Canada – Import ausgefüllter Google Forms Antwort-PDFs

Stand: 14.12.2026, Branch `integrate-new-changes` (Basis `cbac2a4`), nicht committet.

## Ablauf in der Desktop-Anwendung

1. Ziel „Canada“ wählen, „Browse“ → Google Forms Antwort-PDF (`*.pdf`), CSV oder `.canada-case.json` auswählen.
2. „Read“: `CanadaWorkflow.read_source` erkennt `.pdf` und ruft `canada.pdf_source_reader.read_google_forms_pdf` auf, danach die bestehende `prepare_case`.
3. Die bestehende Review-Oberfläche öffnet sich. Unklare Antworten erscheinen als `PDF_ANSWER_AMBIGUOUS` und sind dort manuell korrigierbar.
4. „Create Canada PDF drafts“ erzeugt IMM5257, IMM5707 und IMM5476 über die bestehenden XFA-Generatoren. Unterschriften bleiben leer.

Passt ein PDF nicht zum verifizierten Profil (z. B. geänderte Fragetexte im Google Form), bricht der Import mit einer verständlichen Meldung ab und verweist auf den CSV-Export oder die manuelle Eingabe.

## Komponenten

| Datei | Zweck |
|---|---|
| `canada/pdf_source_reader.py` | Karten-Erkennung (PyMuPDF `get_text("dict")`, `get_text("words")`, `get_drawings()`), Fragezuordnung über die portugiesischen Beschriftungen, Extraktion von Freitext, Radio, Checkbox (auch über Seitenumbrüche), Datum (ISO 8601), Dropdown („Escolher“ = leer). Leere Partner-/Kinder-/Eltern-/Aktivitäts-/Dokumentblöcke erzeugen keine Datensätze. |
| `canada/pdf_profile.py` | Eigenes, fingerprint-gebundenes PDF-Profil auf Basis der auditierten 234-Spalten-Zuordnung (233 Fragen + Zeitstempel). |
| `canada/verified_intake.py` | Gemeinsamer `build_mapped_case` für CSV und PDF; `is_verified_profile`. |
| `canada/validation.py`, `canada/provenance.py` | Neue Prüfungen (identische Namen, Platzhalter wie XXXX, Pass-Gültigkeit, Reisezeitraum, Reisedauer, unklare PDF-Antworten); Provenienz `pdf_explicit` / `pdf_ambiguous`. |
| `canada/workflow.py`, `app.py` | PDF-Auswahl und -Import in der Tkinter-Desktop-Anwendung. |

Kundenantworten werden nicht verändert: unklare Auswahlen bleiben leer und unbestätigt, ungültige Daten (z. B. 31/02/2024) werden unverändert zur Prüfung übernommen.

## Tests

Alle Test-PDFs werden zur Laufzeit synthetisch erzeugt (`tests/canada_synthetic_pdf.py`). Es wird kein Kunden-PDF gelesen, versioniert oder in den Installer übernommen.

`tests/test_canada_pdf_source_reader.py` (12 Tests):
- vollständige synthetische Antwort entspricht Frage für Frage der CSV-Zuordnung (233 Fragen)
- Radio inkl. „Outro“, Checkbox inkl. mehrzeiliger Optionstexte, Datum, Dropdown/„Escolher“
- unklare Radio-Auswahl (fehlender Innenkreis, Mehrfachauswahl) → leer, `pdf_ambiguous`, im Review korrigierbar
- leere bedingte Abschnitte erzeugen keine Datensätze; Provenienz folgt umnummerierten Kindern
- Checkbox-Fortsetzung auf der Folgeseite
- geänderte Fragebeschriftung, Nicht-PDF, leeres PDF, PDF mit AcroForm-Feldern → Abbruch
- Quell-PDF bleibt unverändert
- PDF → IMM5257, IMM5707, IMM5476 (XFA-Datasets geprüft)
- `app.py`: PDF-Auswahl und Weiterleitung in die Review

`tests/test_canada_pdf_source_validation.py`: verwendet jetzt das echte PDF-Profil (`PDF_PROFILE`, `SCHEMA_VERSION`).

### Ergebnis vom 14.12.2026

Linux, Python 3.12.16, PyMuPDF 1.28.2, pytest 8:

| Gruppe | Ergebnis |
|---|---|
| PDF-Import, Packaging, App-Routing, Australien, Settings, Smoke | 41 passed |
| Drafts, CSV-Import, Pipeline, Verified Intake, Name/Adresse | 63 passed |
| Übrige Canada-Tests (Review, Familie, Coverage, Vorbereitung …) | 109 passed |
| **Gesamt** | **213 passed, 0 failed** |

### Prüfung mit dem Referenz-Antwort-PDF (14.12.2026)

Das Referenz-PDF (SHA-256 `7d4018df…998f`, 50 Seiten) wurde ausserhalb des Repositorys verarbeitet; es wurde nichts davon versioniert.

- Alle 233 Fragen zugeordnet, 14 Abschnitts-/Fortsetzungskarten übersprungen, keine unklaren Antworten.
- Erkannte Antworttypen: 97 Freitext, 75 Radio, 31 Datum, 21 Datei-Upload, 7 Dropdown, 2 Checkbox (davon eine über zwei Seiten).
- Radio-, Checkbox- und Datumswerte stichprobenartig visuell gegen die gerenderten Seiten geprüft: übereinstimmend.
- Leere Kinder-, Partner- und Gastgeberabschnitte erzeugen keine Datensätze.
- Die Validierung meldet die im Datensatz tatsächlich vorhandenen Probleme (u. a. identische Vor-/Nachnamenfelder, Platzhalter `XXXX` bei Pass- und Identitätsnummer, Ausstellungs- = Ablaufdatum des Passes, Pass läuft vor Reiseende ab, 180 Tage Aufenthalt bei 1 Tag Reisezeitraum) und blockiert die Formularerzeugung, bis die Angaben im Review korrigiert sind.
- Nach Testkorrekturen in einer Kopie im Speicher werden IMM5257, IMM5707 und IMM5476 erzeugt; keine Unterschriftsfelder befüllt. Diese Testausgaben wurden verworfen.

Beobachtungen für die Review-Praxis: Platzhalter in nicht kritischen Feldern (z. B. Arbeitgeber, Funktion, Sterbeangaben der Eltern) werden nicht als Fehler gemeldet; die Minderjährigkeitsprüfung (`LEGAL_GUARDIAN_REQUIRED`) greift erst, wenn das Antragsdatum im Review gesetzt ist.

## Noch offen (vor „vollständig verifiziert“)

- Die drei erzeugten Formulare in Adobe Acrobat öffnen und prüfen (Validierung, Barcodes, leere Unterschriften).
- Testsuite zusätzlich unter Windows/macOS mit der Projekt-`.venv` ausführen.
- `Canada_Visa_Generator_Setup.exe` und `Canada_Visa_Generator_Portable.zip` auf Windows mit `build_canada_windows.bat` bauen.
