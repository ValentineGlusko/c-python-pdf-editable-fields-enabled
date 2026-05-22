# PDF Form Unlocker

Small CLI utility for normalizing locked AcroForm PDFs so their form fields can be edited again.

It changes PDF form metadata and widget annotations only. Page drawing content is copied as-is, so existing page artwork, including barcodes at the bottom of pages, is preserved.

## Features

- Removes PDF encryption when the file can be opened with an empty owner/user password.
- Removes XFA packets so Acrobat can treat the result as a regular AcroForm PDF.
- Detects barcode fields by names/tooltips such as `barcode`, `PDF417`, `QR`, and `DataMatrix`, then skips field normalization for them.
- Clears read-only and locked flags from text fields, checkboxes, radio groups, dropdowns, and widgets.
- Converts fields whose names look like `state` fields from dropdown/choice fields into regular text fields.
- Sets AcroForm and field default appearance to a configurable PDF font resource and size. Defaults to `CourierStd-Bold`, size 10.
- Sets checkbox appearance style to cross.
- Enables comb formatting for fixed-length single-line text fields, so each character can sit in its own box.
- Keeps multiline explanation fields top-left aligned.
- Flattens the AcroForm field tree to terminal fields so strict readers such as iText can call `GetWidgets()[0]` without encountering non-terminal parent fields.

Barcode fields still participate in the safe field-tree compatibility step, because iText needs terminal fields at the AcroForm root. Their field metadata and appearance values such as `/DA`, `/Ff`, `/F`, `/V`, `/DV`, and `/Rect` are otherwise preserved.
- Can process one PDF or a whole directory.

## Install

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
```

## Usage

```powershell
pdf-form-unlocker input.pdf output.pdf
```

GUI mode:

```powershell
pdf-form-unlocker-gui
```

Or from the project folder without installing scripts:

```powershell
.\.venv\Scripts\python.exe -m pdf_form_unlocker.gui
```

Directory mode:

```powershell
pdf-form-unlocker .\locked-pdfs .\unlocked-pdfs
```

If a PDF fails in folder mode, processing continues and the failed PDF is copied to:

```text
<export-folder>\NotProcessed
```

Custom output suffix for generated PDF names:

```powershell
pdf-form-unlocker .\locked-pdfs .\unlocked-pdfs --pdf-suffix "_unlocked"
```

Verbose report:

```powershell
pdf-form-unlocker input.pdf output.pdf --verbose
```

Custom field font and size:

```powershell
pdf-form-unlocker input.pdf output.pdf --font "CourierStd-Bold" --font-size 12
```

If a PDF requires a real open password, pass it explicitly:

```powershell
pdf-form-unlocker input.pdf output.pdf --password "secret"
```

AES-encrypted PDFs require the `cryptography` dependency, which is included in the project dependencies.

## Notes

PDF viewers differ in how they render form appearances. The tool sets the field metadata that viewers such as Acrobat use for editable fields. It intentionally does not flatten or rasterize pages.

The tool prefers an existing `/CourierStd-Bold` font resource from the source PDF. If it is missing, it creates an indirect `/CourierStd-Bold` Type1 font resource and uses `/CourierStd-Bold 10 Tf 0 g` in field appearances.

The `--font` value is a PDF font resource name, not a Windows font picker. The default is `CourierStd-Bold`. The GUI accepts `Courier Std Bold` as an alias and writes it as `/CourierStd-Bold` in the PDF.

If the requested font resource is not found in a PDF, the file is still processed with the default `CourierStd-Bold` font and the log/report includes the missing font name and file name.

In the GUI, errors are shown in red. In single-PDF mode, a failed PDF is not copied anywhere. In folder mode, failed PDFs are copied to `NotProcessed`.

In the GUI, `PDF suffix` is used for single-PDF export file names. `Folder suffix` is used for folder-mode export folder names. If an export file already exists, it is overwritten and the log shows that in blue.
