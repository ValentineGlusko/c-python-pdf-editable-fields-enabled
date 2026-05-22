from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.errors import DependencyError
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    IndirectObject,
    NameObject,
    NumberObject,
    TextStringObject,
)


FIELD_FLAG_READ_ONLY = 1
FIELD_FLAG_MULTILINE = 1 << 12
FIELD_FLAG_COMBO = 1 << 17
FIELD_FLAG_EDIT = 1 << 18
FIELD_FLAG_COMB = 1 << 24
FIELD_FLAG_PUSHBUTTON = 1 << 16
FIELD_FLAG_RADIO = 1 << 15

ANNOT_FLAG_PRINT = 1 << 2
ANNOT_FLAG_READ_ONLY = 1 << 6
ANNOT_FLAG_LOCKED = 1 << 7
ANNOT_FLAG_LOCKED_CONTENTS = 1 << 9

DEFAULT_FONT_NAME = "CourierStd-Bold"
DEFAULT_FONT_SIZE = 10.0


class PdfFormUnlockerError(RuntimeError):
    """Raised when a PDF cannot be processed safely."""


@dataclass
class ProcessReport:
    input_path: Path
    output_path: Path
    encrypted_input: bool = False
    fields_seen: int = 0
    widgets_seen: int = 0
    fields_unlocked: int = 0
    widgets_unlocked: int = 0
    state_fields_converted: int = 0
    checkbox_styles_changed: int = 0
    comb_fields_enabled: int = 0
    multiline_fields_aligned: int = 0
    document_permissions_removed: int = 0
    xfa_removed: int = 0
    field_tree_flattened: int = 0
    barcode_fields_ignored: int = 0
    overwritten_output: bool = False
    messages: list[str] = field(default_factory=list)


@dataclass
class ProcessFailure:
    input_path: Path
    error: str
    not_processed_path: Path | None = None


@dataclass(frozen=True)
class AppearanceSettings:
    font_name: str = DEFAULT_FONT_NAME
    font_size: float = DEFAULT_FONT_SIZE

    @property
    def resource_name(self) -> str:
        return _normalize_font_resource_name(self.font_name)

    @property
    def resource(self) -> NameObject:
        return NameObject(f"/{self.resource_name}")

    @property
    def default_appearance(self) -> str:
        return f"/{self.resource_name} {_format_font_size(self.font_size)} Tf 0 g"


def process_path(
    input_path: Path,
    output_path: Path,
    *,
    password: str = "",
    suffix: str = "_editable",
    appearance: AppearanceSettings | None = None,
) -> list[ProcessReport | ProcessFailure]:
    appearance = appearance or AppearanceSettings()
    input_path = input_path.resolve()
    output_path = output_path.resolve()

    if input_path.is_dir():
        output_path.mkdir(parents=True, exist_ok=True)
        reports: list[ProcessReport | ProcessFailure] = []
        for pdf_path in sorted(input_path.glob("*.pdf")):
            target = output_path / f"{pdf_path.stem}{suffix}{pdf_path.suffix}"
            try:
                reports.append(process_pdf(pdf_path, target, password=password, appearance=appearance))
            except Exception as exc:
                not_processed_path = _copy_to_not_processed(pdf_path, output_path)
                reports.append(
                    ProcessFailure(
                        input_path=pdf_path,
                        error=str(exc),
                        not_processed_path=not_processed_path,
                    )
                )
        return reports

    if not input_path.is_file():
        raise PdfFormUnlockerError(f"Input path does not exist: {input_path}")

    if output_path.exists() and output_path.is_dir():
        output_path = output_path / f"{input_path.stem}{suffix}{input_path.suffix}"

    return [process_pdf(input_path, output_path, password=password, appearance=appearance)]


def _copy_to_not_processed(pdf_path: Path, output_dir: Path) -> Path | None:
    not_processed_dir = output_dir / "NotProcessed"
    not_processed_dir.mkdir(parents=True, exist_ok=True)
    target = _unique_path(not_processed_dir / pdf_path.name)
    try:
        shutil.copy2(pdf_path, target)
    except OSError:
        return None
    return target


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(1, 10_000):
        candidate = path.with_name(f"{path.stem}_{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    return path.with_name(f"{path.stem}_{id(path)}{path.suffix}")


def process_pdf(
    input_path: Path,
    output_path: Path,
    *,
    password: str = "",
    appearance: AppearanceSettings | None = None,
) -> ProcessReport:
    appearance = appearance or AppearanceSettings()
    input_path = input_path.resolve()
    output_path = output_path.resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    report = ProcessReport(input_path=input_path, output_path=output_path)
    report.overwritten_output = output_path.exists()
    try:
        reader = PdfReader(str(input_path), strict=False)
        report.encrypted_input = bool(reader.is_encrypted)

        if reader.is_encrypted:
            decrypt_result = reader.decrypt(password)
            if decrypt_result == 0:
                raise PdfFormUnlockerError(
                    f"Cannot decrypt {input_path}. Provide the PDF open password with --password."
                )
            report.messages.append("Input encryption removed in output PDF.")

        writer = PdfWriter(clone_from=reader)
        _normalize_document(writer, report, appearance)

        with output_path.open("wb") as output_file:
            writer.write(output_file)
    except DependencyError as exc:
        raise PdfFormUnlockerError(
            "This PDF uses encryption that requires the optional 'cryptography' package. "
            "Install project dependencies with 'pip install -e .' and try again."
        ) from exc

    return report


def _normalize_document(writer: PdfWriter, report: ProcessReport, appearance: AppearanceSettings) -> None:
    root = writer.root_object
    _remove_document_security_permissions(root, report)

    acroform = _resolve(root.get(NameObject("/AcroForm")))
    if not isinstance(acroform, DictionaryObject):
        report.messages.append("No AcroForm dictionary found.")
        return

    if NameObject("/SigFlags") in acroform:
        acroform.pop(NameObject("/SigFlags"), None)
        report.document_permissions_removed += 1
        report.messages.append("Removed AcroForm signature flags.")

    if NameObject("/XFA") in acroform:
        acroform.pop(NameObject("/XFA"), None)
        report.xfa_removed += 1
        report.messages.append("Removed XFA packet so Acrobat treats the file as a regular AcroForm.")

    appearance = _ensure_default_font(writer, acroform, appearance, report)
    acroform.pop(NameObject("/NeedAppearances"), None)

    fields = _resolve(acroform.get(NameObject("/Fields")))
    if isinstance(fields, ArrayObject):
        for field_ref in fields:
            _normalize_field(field_ref, report, appearance)
        _flatten_field_tree_for_readers(acroform, fields, report)

    for page in writer.pages:
        annots = _resolve(page.get(NameObject("/Annots")))
        if not isinstance(annots, ArrayObject):
            continue
        for annot_ref in annots:
            annot = _resolve(annot_ref)
            if isinstance(annot, DictionaryObject) and annot.get(NameObject("/Subtype")) == NameObject("/Widget"):
                if _is_barcode_field(_widget_full_name(annot), annot):
                    _lock_barcode_field(annot)
                    continue
                report.widgets_seen += 1
                if _unlock_widget(annot):
                    report.widgets_unlocked += 1


def _normalize_field(
    field_ref,
    report: ProcessReport,
    appearance: AppearanceSettings,
    inherited_name: str = "",
) -> None:
    field = _resolve(field_ref)
    if not isinstance(field, DictionaryObject):
        return

    partial_name = _text(field.get(NameObject("/T")))
    full_name = ".".join(part for part in [inherited_name, partial_name] if part)
    has_field_type = NameObject("/FT") in field
    if has_field_type:
        report.fields_seen += 1

    is_barcode = _is_barcode_field(full_name, field)
    if is_barcode:
        report.barcode_fields_ignored += 1
        _lock_barcode_field(field)
    else:
        if _unlock_field(field, appearance):
            report.fields_unlocked += 1

        field_type = field.get(NameObject("/FT"))
        if _is_state_field(full_name, field) and field_type == NameObject("/Ch"):
            _convert_choice_to_text(field)
            report.state_fields_converted += 1
            report.messages.append(f"Converted state choice field to text: {full_name or '<unnamed>'}")

        if _is_checkbox(field):
            if _set_checkbox_cross_style(field):
                report.checkbox_styles_changed += 1

        if _should_enable_comb(field, full_name):
            if _enable_comb(field):
                report.comb_fields_enabled += 1

        if _is_multiline_text_field(field):
            if _align_multiline_top_left(field):
                report.multiline_fields_aligned += 1

    if is_barcode:
        kids = _resolve(field.get(NameObject("/Kids")))
        if isinstance(kids, ArrayObject):
            for kid_ref in kids:
                _normalize_field(kid_ref, report, appearance, full_name)
        return

    kids = _resolve(field.get(NameObject("/Kids")))
    if isinstance(kids, ArrayObject):
        for kid_ref in kids:
            kid = _resolve(kid_ref)
            if (
                isinstance(kid, DictionaryObject)
                and kid.get(NameObject("/Subtype")) == NameObject("/Widget")
                and _is_checkbox(field)
            ):
                _set_checkbox_cross_style(kid)
            _normalize_field(kid_ref, report, appearance, full_name)


def _flatten_field_tree_for_readers(
    acroform: DictionaryObject, fields: ArrayObject, report: ProcessReport
) -> None:
    terminal_fields: list[tuple[object, str]] = []

    for field_ref in fields:
        _collect_terminal_fields(field_ref, "", terminal_fields)

    if not terminal_fields:
        return

    flattened = ArrayObject()
    for field_ref, full_name in terminal_fields:
        field = _resolve(field_ref)
        if not isinstance(field, DictionaryObject):
            continue
        if full_name:
            field[NameObject("/T")] = TextStringObject(full_name)
        field.pop(NameObject("/Parent"), None)
        flattened.append(field_ref)

    if len(flattened) != len(fields):
        acroform[NameObject("/Fields")] = flattened
        report.field_tree_flattened = len(flattened)
        report.messages.append(
            f"Flattened AcroForm field tree to {len(flattened)} terminal fields for reader compatibility."
        )


def _collect_terminal_fields(field_ref, inherited_name: str, output: list[tuple[object, str]]) -> None:
    field = _resolve(field_ref)
    if not isinstance(field, DictionaryObject):
        return

    partial_name = _text(field.get(NameObject("/T")))
    full_name = ".".join(part for part in [inherited_name, partial_name] if part)
    kids = _resolve(field.get(NameObject("/Kids")))
    has_field_type = NameObject("/FT") in field

    field_kids = []
    if isinstance(kids, ArrayObject):
        for kid_ref in kids:
            kid = _resolve(kid_ref)
            if not isinstance(kid, DictionaryObject):
                continue
            if kid.get(NameObject("/Subtype")) != NameObject("/Widget"):
                field_kids.append(kid_ref)
            elif NameObject("/FT") in kid or NameObject("/Kids") in kid:
                field_kids.append(kid_ref)

    if has_field_type and not field_kids:
        output.append((field_ref, full_name))
        return

    for kid_ref in field_kids:
        _collect_terminal_fields(kid_ref, full_name, output)


def _ensure_default_font(
    writer: PdfWriter,
    acroform: DictionaryObject,
    appearance: AppearanceSettings,
    report: ProcessReport,
) -> AppearanceSettings:
    dr = _resolve(acroform.get(NameObject("/DR")))
    if not isinstance(dr, DictionaryObject):
        dr = DictionaryObject()
        acroform[NameObject("/DR")] = dr

    fonts = _resolve(dr.get(NameObject("/Font")))
    if not isinstance(fonts, DictionaryObject):
        fonts = DictionaryObject()
        dr[NameObject("/Font")] = fonts

    requested = appearance.resource
    default = AppearanceSettings()
    if requested not in fonts and requested != default.resource:
        report.messages.append(
            f"Font '{appearance.resource_name}' was not found in {report.input_path.name}; "
            f"processed using default font '{default.resource_name}'."
        )
        appearance = default

    acroform[NameObject("/DA")] = TextStringObject(appearance.default_appearance)

    fonts.pop(NameObject("/CourierStdBold"), None)
    font = _resolve(fonts.get(appearance.resource))
    if not isinstance(font, DictionaryObject):
        font = DictionaryObject()
        fonts[appearance.resource] = writer._add_object(font)
        font.update(_fallback_font_dictionary(appearance.resource))
        font[NameObject("/FontDescriptor")] = writer._add_object(
            _fallback_font_descriptor(appearance.resource)
        )
    return appearance


def _fallback_font_dictionary(resource: NameObject) -> DictionaryObject:
    return DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): resource,
            NameObject("/Name"): resource,
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
            NameObject("/FirstChar"): NumberObject(0),
            NameObject("/LastChar"): NumberObject(255),
            NameObject("/Widths"): ArrayObject([NumberObject(600) for _ in range(256)]),
        }
    )


def _fallback_font_descriptor(resource: NameObject) -> DictionaryObject:
    return DictionaryObject(
        {
            NameObject("/Type"): NameObject("/FontDescriptor"),
            NameObject("/FontName"): resource,
            NameObject("/FontFamily"): TextStringObject(str(resource).lstrip("/").replace("-", " ")),
            NameObject("/FontStretch"): NameObject("/Normal"),
            NameObject("/FontWeight"): NumberObject(700 if "bold" in str(resource).lower() else 400),
            NameObject("/Flags"): NumberObject(34),
            NameObject("/FontBBox"): ArrayObject(
                [NumberObject(-113), NumberObject(-250), NumberObject(749), NumberObject(801)]
            ),
            NameObject("/ItalicAngle"): NumberObject(0),
            NameObject("/Ascent"): NumberObject(801),
            NameObject("/Descent"): NumberObject(-250),
            NameObject("/CapHeight"): NumberObject(562),
            NameObject("/StemV"): NumberObject(84),
        }
    )


def _remove_document_security_permissions(root: DictionaryObject, report: ProcessReport) -> None:
    for key in (NameObject("/Perms"),):
        if key in root:
            root.pop(key, None)
            report.document_permissions_removed += 1
            report.messages.append(f"Removed document-level {key} permissions dictionary.")


def _unlock_field(field: DictionaryObject, appearance: AppearanceSettings) -> bool:
    changed = False
    old_flags = int(field.get(NameObject("/Ff"), 0))
    new_flags = old_flags & ~FIELD_FLAG_READ_ONLY
    if new_flags != old_flags:
        field[NameObject("/Ff")] = NumberObject(new_flags)
        changed = True

    field[NameObject("/DA")] = TextStringObject(appearance.default_appearance)
    return changed


def _unlock_widget(widget: DictionaryObject) -> bool:
    old_flags = int(widget.get(NameObject("/F"), 0))
    new_flags = (old_flags | ANNOT_FLAG_PRINT) & ~(
        ANNOT_FLAG_READ_ONLY | ANNOT_FLAG_LOCKED | ANNOT_FLAG_LOCKED_CONTENTS
    )
    if new_flags != old_flags:
        widget[NameObject("/F")] = NumberObject(new_flags)
        return True
    return False


def _lock_barcode_field(field: DictionaryObject) -> None:
    field[NameObject("/Ff")] = NumberObject(int(field.get(NameObject("/Ff"), 0)) | FIELD_FLAG_READ_ONLY)
    field[NameObject("/F")] = NumberObject(int(field.get(NameObject("/F"), 0)) | ANNOT_FLAG_PRINT)


def _convert_choice_to_text(field: DictionaryObject) -> None:
    field[NameObject("/FT")] = NameObject("/Tx")
    field.pop(NameObject("/Opt"), None)
    field.pop(NameObject("/I"), None)
    field.pop(NameObject("/TI"), None)
    flags = int(field.get(NameObject("/Ff"), 0))
    flags &= ~(FIELD_FLAG_COMBO | FIELD_FLAG_EDIT)
    field[NameObject("/Ff")] = NumberObject(flags)


def _is_checkbox(field: DictionaryObject) -> bool:
    if field.get(NameObject("/FT")) != NameObject("/Btn"):
        return False
    flags = int(field.get(NameObject("/Ff"), 0))
    return not flags & (FIELD_FLAG_RADIO | FIELD_FLAG_PUSHBUTTON)


def _set_checkbox_cross_style(obj: DictionaryObject) -> bool:
    mk = _resolve(obj.get(NameObject("/MK")))
    if not isinstance(mk, DictionaryObject):
        mk = DictionaryObject()
        obj[NameObject("/MK")] = mk

    old_caption = mk.get(NameObject("/CA"))
    if old_caption != TextStringObject("8"):
        mk[NameObject("/CA")] = TextStringObject("8")
        return True
    return False


def _is_multiline_text_field(field: DictionaryObject) -> bool:
    return field.get(NameObject("/FT")) == NameObject("/Tx") and bool(
        int(field.get(NameObject("/Ff"), 0)) & FIELD_FLAG_MULTILINE
    )


def _align_multiline_top_left(field: DictionaryObject) -> bool:
    changed = False
    if field.get(NameObject("/Q")) != NumberObject(0):
        field[NameObject("/Q")] = NumberObject(0)
        changed = True
    if field.get(NameObject("/DS")) is not None:
        field.pop(NameObject("/DS"), None)
        changed = True
    return changed


def _should_enable_comb(field: DictionaryObject, field_name: str) -> bool:
    if field.get(NameObject("/FT")) != NameObject("/Tx"):
        return False
    if _is_multiline_text_field(field):
        return False
    if _is_state_field(field_name, field):
        return False
    max_len = field.get(NameObject("/MaxLen"))
    if max_len is None:
        return False
    try:
        return int(max_len) > 1
    except (TypeError, ValueError):
        return False


def _is_barcode_field(field_name: str, field: DictionaryObject | None = None) -> bool:
    haystack = field_name.lower()
    if field is not None:
        haystack = " ".join(
            [
                haystack,
                _text(field.get(NameObject("/T"))).lower(),
                _text(field.get(NameObject("/TU"))).lower(),
            ]
        )
    barcode_tokens = ("barcode", "bar_code", "pdf417", "qr", "datamatrix", "data_matrix")
    return any(token in haystack for token in barcode_tokens)


def _widget_full_name(widget: DictionaryObject) -> str:
    names = []
    current = widget
    while isinstance(current, DictionaryObject):
        name = _text(current.get(NameObject("/T")))
        if name:
            names.append(name)
        current = _resolve(current.get(NameObject("/Parent")))
    return ".".join(reversed(names))


def _enable_comb(field: DictionaryObject) -> bool:
    flags = int(field.get(NameObject("/Ff"), 0))
    new_flags = flags | FIELD_FLAG_COMB
    if new_flags != flags:
        field[NameObject("/Ff")] = NumberObject(new_flags)
        return True
    return False


def _is_state_field(field_name: str, field: DictionaryObject) -> bool:
    name = field_name.lower()
    if name in {"state", "province"}:
        return True
    tokens = name.replace("-", "_").replace(" ", "_").split("_")
    if "state" in tokens or "province" in tokens:
        return True
    tooltip = _text(field.get(NameObject("/TU"))).lower()
    return tooltip in {"state", "province"} or " state" in f" {tooltip} "


def _resolve(value):
    if isinstance(value, IndirectObject):
        return value.get_object()
    return value


def _text(value) -> str:
    if value is None:
        return ""
    return str(value)


def _normalize_font_resource_name(font_name: str) -> str:
    clean = font_name.strip().lstrip("/")
    if not clean:
        return DEFAULT_FONT_NAME

    compact = " ".join(clean.replace("_", " ").split()).lower()
    aliases = {
        "courier std bold": "CourierStd-Bold",
        "courierstd bold": "CourierStd-Bold",
        "courierstd-bold": "CourierStd-Bold",
        "courier std": "CourierStd",
    }
    if compact in aliases:
        return aliases[compact]

    return clean.replace(" ", "-")


def _format_font_size(font_size: float) -> str:
    if font_size <= 0:
        return _format_font_size(DEFAULT_FONT_SIZE)
    if float(font_size).is_integer():
        return str(int(font_size))
    return f"{font_size:.2f}".rstrip("0").rstrip(".")
