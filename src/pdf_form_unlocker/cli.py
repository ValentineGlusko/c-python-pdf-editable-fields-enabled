from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .processor import AppearanceSettings, PdfFormUnlockerError, ProcessFailure, process_path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pdf-form-unlocker",
        description="Unlock and normalize editable fields in AcroForm PDFs.",
    )
    parser.add_argument("input", type=Path, help="Input PDF file or directory.")
    parser.add_argument("output", type=Path, help="Output PDF file or directory.")
    parser.add_argument(
        "--password",
        default="",
        help="PDF open password. Empty string is tried by default.",
    )
    parser.add_argument(
        "--suffix",
        "--pdf-suffix",
        default="_editable",
        dest="suffix",
        help="Suffix for generated files in directory mode.",
    )
    parser.add_argument(
        "--font",
        default="CourierStd-Bold",
        help="PDF font resource name for editable fields. Default: CourierStd-Bold.",
    )
    parser.add_argument(
        "--font-size",
        type=float,
        default=10.0,
        help="Editable field font size. Default: 10.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print per-file normalization details.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        reports = process_path(
            args.input,
            args.output,
            password=args.password,
            suffix=args.suffix,
            appearance=AppearanceSettings(font_name=args.font, font_size=args.font_size),
        )
    except PdfFormUnlockerError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    exit_code = 0
    for report in reports:
        if isinstance(report, ProcessFailure):
            exit_code = 1
            destination = (
                f" copied to {report.not_processed_path}" if report.not_processed_path is not None else ""
            )
            print(f"\033[31mERROR: {report.input_path}: {report.error}{destination}\033[0m", file=sys.stderr)
            continue
        print(f"{report.input_path} -> {report.output_path}")
        print(
            "  fields={fields}, widgets={widgets}, unlocked={unlocked}, "
            "state_to_text={states}, checkbox_cross={checks}, comb={comb}, "
            "multiline_aligned={multi}, doc_permissions_removed={perms}, "
            "xfa_removed={xfa}, flattened_fields={flat}, barcode_ignored={barcodes}".format(
                fields=report.fields_seen,
                widgets=report.widgets_seen,
                unlocked=report.fields_unlocked + report.widgets_unlocked,
                states=report.state_fields_converted,
                checks=report.checkbox_styles_changed,
                comb=report.comb_fields_enabled,
                multi=report.multiline_fields_aligned,
                perms=report.document_permissions_removed,
                xfa=report.xfa_removed,
                flat=report.field_tree_flattened,
                barcodes=report.barcode_fields_ignored,
            )
        )
        if args.verbose and report.messages:
            for message in report.messages:
                print(f"  - {message}")
        if report.overwritten_output:
            print(f"\033[34m  - File overwritten: {report.output_path.name}\033[0m")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
