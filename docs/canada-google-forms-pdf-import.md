# Canada – Import ausgefüllter Google Forms Antwort-PDFs

Stand: 14.12.2026, Branch `integrate-new-changes` (Basis `cbac2a4`, Stand `90634d4`).

## Ablauf in der Desktop-Anwendung

1. `Canada_Visa_Generator.exe` startet direkt im Canada-Modus. Über „Browse“ ein Google Forms Antwort-PDF (`*.pdf`), CSV oder `.canada-case.json` auswählen.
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
| `canada/validation.py`, `canada/provenance.py` | Neue Prüfungen (identische Namen, Platzhalter wie XXXX, Pass-Gültigkeit, Reisezeitraum, Reisedauer, unklare PDF-Antworten). Eine widersprüchliche Reisedauer wird nur zur Prüfung angezeigt und blockiert nicht, weil die Angabe in keinem offiziellen Formular steht; massgeblich sind Ankunfts- und Abreisedatum.; Provenienz `pdf_explicit` / `pdf_ambiguous`. |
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

Lokale Projekt-`.venv` (macOS, Python 3.14.7, PyMuPDF 1.28.2, `unittest`):

| Gruppe | Ergebnis |
|---|---|
| Vollständige Desktop-Suite einschliesslich PDF-/CSV-Import, XFA, Review und Australien | **216 passed, 0 failed** |
| `tests/smoke_test.py` | **passed** |

Windows-CI-Lauf [49405765131](https://github.com/Marco-qtmns/visa-automatic-v2/actions/runs/49405765131) (Python 3.13.17):

- 216 Tests und Smoke-Test bestanden.
- PyInstaller-Paket erfolgreich gebaut.
- Portable und installierte Anwendung jeweils mit sieben Checks verifiziert; beide Berichte melden `ok: true`, Version `0.1.6` und Startprofil `Canada / canada / Canada Visa Generator`.
- Inno-Setup-Installer automatisiert installiert, aus dem Installationsverzeichnis geprüft und wieder deinstalliert.
- `Canada_Visa_Generator_Setup.exe` und `Canada_Visa_Generator_Portable.zip` als Branch-Artefakte erzeugt; auf diesem Branch wurde absichtlich kein öffentliches GitHub-Release erstellt.

### Prüfung mit dem Referenz-Antwort-PDF (14.12.2026)

Das Referenz-PDF (SHA-256 `7d4018df…998f`, 50 Seiten) wurde ausserhalb des Repositorys verarbeitet; es wurde nichts davon versioniert.

- Alle 233 Fragen zugeordnet, 14 Abschnitts-/Fortsetzungskarten übersprungen, keine unklaren Antworten.
- Erkannte Antworttypen: 97 Freitext, 75 Radio, 31 Datum, 21 Datei-Upload, 7 Dropdown, 2 Checkbox (davon eine über zwei Seiten).
- Radio-, Checkbox- und Datumswerte stichprobenartig visuell gegen die gerenderten Seiten geprüft: übereinstimmend.
- Leere Kinder-, Partner- und Gastgeberabschnitte erzeugen keine Datensätze.
- Die Validierung meldet die im Datensatz tatsächlich vorhandenen Probleme (u. a. identische Vor-/Nachnamenfelder, Platzhalter `XXXX` bei Pass- und Identitätsnummer, Ausstellungs- = Ablaufdatum des Passes, Pass läuft vor Reiseende ab, 180 Tage Aufenthalt bei 1 Tag Reisezeitraum) und blockiert die Formularerzeugung, bis die Angaben im Review korrigiert sind.
- Nach Testkorrekturen in einer Kopie im Speicher werden IMM5257, IMM5707 und IMM5476 erzeugt; keine Unterschriftsfelder befüllt. Diese Testausgaben wurden verworfen.

Beobachtungen für die Review-Praxis: Platzhalter in nicht kritischen Feldern (z. B. Arbeitgeber, Funktion, Sterbeangaben der Eltern) werden nicht als Fehler gemeldet; die Minderjährigkeitsprüfung (`LEGAL_GUARDIAN_REQUIRED`) greift erst, wenn das Antragsdatum im Review gesetzt ist.

## Windows-Artefakte

| Datei | SHA-256 |
|---|---|
| `Canada_Visa_Generator_Setup.exe` | `dbc8a1db26c4bc904fa1bfe89e211bc0b8b8bb6348122b5d8da6b19075a4fa44` |
| `Canada_Visa_Generator_Portable.zip` | `2f748edce8a45e41f276ea7a90e6b9f991f41adad703d87a4ef0e048afa7772f` |

Die ZIP-Integritätsprüfung war fehlerfrei. Als PDFs sind im Paket nur die drei gepinnten offiziellen Canada-Templates und das unveränderte Australia-Template enthalten; das Referenz-Antwort-PDF und gespeicherte Kundendaten sind nicht enthalten.

## Noch offen (vor „vollständig verifiziert“)

- Die im Referenz-PDF gemeldeten kritischen Kundenangaben müssen ausdrücklich bestätigt bzw. korrigiert werden; insbesondere Dokumentnummern/-daten, Reisezeitraum/-dauer und die für den minderjährigen Antrag erforderlichen Angaben dürfen nicht geraten werden.
- Danach müssen IMM5257, IMM5707 und IMM5476 aus dem korrigierten Fall erzeugt und in Adobe Acrobat vollständig geprüft werden (Werte, Validierung/Barcodes, Editierbarkeit und leere Unterschriften).
- Ein manueller Start-/SmartScreen-Test auf den vorgesehenen Windows-10/11-Arbeitsplätzen bleibt zusätzlich zum automatisierten Windows-Runner sinnvoll.
