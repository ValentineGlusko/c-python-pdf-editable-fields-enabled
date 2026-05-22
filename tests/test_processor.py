from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

from pdf_form_unlocker.processor import (
    ANNOT_FLAG_LOCKED,
    ANNOT_FLAG_READ_ONLY,
    AppearanceSettings,
    FIELD_FLAG_COMBO,
    FIELD_FLAG_COMB,
    FIELD_FLAG_MULTILINE,
    FIELD_FLAG_READ_ONLY,
    ProcessFailure,
    process_pdf,
    process_path,
)


class ProcessorTests(unittest.TestCase):
    def test_unlocks_and_normalizes_form_fields(self) -> None:
        with TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            input_pdf = tmp_path / "locked.pdf"
            output_pdf = tmp_path / "editable.pdf"
            _write_sample_form(input_pdf)

            report = process_pdf(input_pdf, output_pdf)

            self.assertEqual(report.fields_seen, 4)
            self.assertEqual(report.state_fields_converted, 1)
            self.assertEqual(report.checkbox_styles_changed, 1)
            self.assertEqual(report.comb_fields_enabled, 1)
            self.assertEqual(report.multiline_fields_aligned, 1)

            reader = PdfReader(str(output_pdf))
            acroform = reader.trailer["/Root"]["/AcroForm"]
            self.assertNotIn("/NeedAppearances", acroform)
            self.assertEqual(acroform["/DA"], "/CourierStd-Bold 10 Tf 0 g")

            fields = {field["/T"]: field for field in acroform["/Fields"]}
            self.assertEqual(fields["state"]["/FT"], "/Tx")
            self.assertNotIn("/Opt", fields["state"])
            self.assertFalse(int(fields["state"]["/Ff"]) & FIELD_FLAG_READ_ONLY)
            self.assertFalse(int(fields["state"]["/Ff"]) & FIELD_FLAG_COMBO)

            self.assertEqual(fields["agree"]["/MK"]["/CA"], "8")

            self.assertTrue(int(fields["account_number"]["/Ff"]) & FIELD_FLAG_COMB)

            self.assertEqual(fields["explanation"]["/Q"], 0)
            self.assertNotIn("/DS", fields["explanation"])

            page_annots = reader.pages[0]["/Annots"]
            for annot in page_annots:
                flags = int(annot.get_object()["/F"])
                self.assertFalse(flags & ANNOT_FLAG_READ_ONLY)
            self.assertFalse(flags & ANNOT_FLAG_LOCKED)

    def test_custom_font_appearance(self) -> None:
        with TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            input_pdf = tmp_path / "locked.pdf"
            output_pdf = tmp_path / "editable.pdf"
            _write_sample_form(input_pdf)

            process_pdf(
                input_pdf,
                output_pdf,
                appearance=AppearanceSettings(font_name="Courier Std Bold", font_size=12.5),
            )

            reader = PdfReader(str(output_pdf))
            acroform = reader.trailer["/Root"]["/AcroForm"]
            self.assertEqual(acroform["/DA"], "/CourierStd-Bold 12.5 Tf 0 g")

            fields = {field["/T"]: field for field in acroform["/Fields"]}
            self.assertEqual(fields["account_number"]["/DA"], "/CourierStd-Bold 12.5 Tf 0 g")

    def test_missing_font_falls_back_to_default_and_reports_file(self) -> None:
        with TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            input_pdf = tmp_path / "locked.pdf"
            output_pdf = tmp_path / "editable.pdf"
            _write_sample_form(input_pdf)

            report = process_pdf(
                input_pdf,
                output_pdf,
                appearance=AppearanceSettings(font_name="DefinitelyMissingFont", font_size=14),
            )

            reader = PdfReader(str(output_pdf))
            acroform = reader.trailer["/Root"]["/AcroForm"]
            self.assertEqual(acroform["/DA"], "/CourierStd-Bold 10 Tf 0 g")
            self.assertTrue(
                any("DefinitelyMissingFont" in message and "locked.pdf" in message for message in report.messages)
            )

    def test_folder_mode_copies_failed_pdfs_to_not_processed(self) -> None:
        with TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            input_dir = tmp_path / "input"
            output_dir = tmp_path / "output"
            input_dir.mkdir()

            _write_sample_form(input_dir / "good.pdf")
            bad_pdf = input_dir / "bad.pdf"
            bad_pdf.write_bytes(b"not a pdf")

            reports = process_path(input_dir, output_dir, suffix="_done")

            failures = [report for report in reports if isinstance(report, ProcessFailure)]
            successes = [report for report in reports if not isinstance(report, ProcessFailure)]
            self.assertEqual(len(successes), 1)
            self.assertEqual(len(failures), 1)
            self.assertTrue((output_dir / "good_done.pdf").exists())
            self.assertIsNotNone(failures[0].not_processed_path)
            self.assertTrue(failures[0].not_processed_path.exists())
            self.assertEqual(failures[0].not_processed_path.name, "bad.pdf")

    def test_reports_when_output_is_overwritten(self) -> None:
        with TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            input_pdf = tmp_path / "locked.pdf"
            output_pdf = tmp_path / "editable.pdf"
            _write_sample_form(input_pdf)
            output_pdf.write_bytes(b"existing")

            report = process_pdf(input_pdf, output_pdf)

            self.assertTrue(report.overwritten_output)


def _write_sample_form(path: Path) -> None:
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)

    state = DictionaryObject(
        {
            NameObject("/FT"): NameObject("/Ch"),
            NameObject("/T"): TextStringObject("state"),
            NameObject("/Ff"): NumberObject(FIELD_FLAG_READ_ONLY | FIELD_FLAG_COMBO),
            NameObject("/Opt"): ArrayObject([TextStringObject("CA"), TextStringObject("NY")]),
            NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/F"): NumberObject(ANNOT_FLAG_READ_ONLY | ANNOT_FLAG_LOCKED),
        }
    )
    checkbox = DictionaryObject(
        {
            NameObject("/FT"): NameObject("/Btn"),
            NameObject("/T"): TextStringObject("agree"),
            NameObject("/Ff"): NumberObject(FIELD_FLAG_READ_ONLY),
            NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/F"): NumberObject(ANNOT_FLAG_READ_ONLY),
        }
    )
    explanation = DictionaryObject(
        {
            NameObject("/FT"): NameObject("/Tx"),
            NameObject("/T"): TextStringObject("explanation"),
            NameObject("/Ff"): NumberObject(FIELD_FLAG_READ_ONLY | FIELD_FLAG_MULTILINE),
            NameObject("/Q"): NumberObject(1),
            NameObject("/DS"): TextStringObject("text-align:center"),
            NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/F"): NumberObject(ANNOT_FLAG_READ_ONLY),
        }
    )
    account_number = DictionaryObject(
        {
            NameObject("/FT"): NameObject("/Tx"),
            NameObject("/T"): TextStringObject("account_number"),
            NameObject("/Ff"): NumberObject(FIELD_FLAG_READ_ONLY),
            NameObject("/MaxLen"): NumberObject(8),
            NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/Type"): NameObject("/Annot"),
            NameObject("/F"): NumberObject(ANNOT_FLAG_READ_ONLY),
        }
    )

    field_refs = [writer._add_object(field) for field in (state, checkbox, explanation, account_number)]
    page[NameObject("/Annots")] = ArrayObject(field_refs)
    writer._root_object[NameObject("/AcroForm")] = DictionaryObject(
        {NameObject("/Fields"): ArrayObject(field_refs)}
    )

    with path.open("wb") as handle:
        writer.write(handle)


if __name__ == "__main__":
    unittest.main()
