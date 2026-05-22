using iText.Forms;
using iText.Forms.Fields;
using iText.Kernel.Pdf;

var path = args.Length > 0
    ? args[0]
    : @"C:\Users\happo\Documents\Codex\2026-05-22\c-python-pdf-editable-fields-enabled\i-129 - editable-acroform.pdf";

Console.WriteLine(path);

using var reader = new PdfReader(path);
using var document = new PdfDocument(reader);

Console.WriteLine($"Pages: {document.GetNumberOfPages()}");
var form = PdfAcroForm.GetAcroForm(document, false);
Console.WriteLine($"Form null: {form is null}");

var fields = form!.GetAllFormFields();
Console.WriteLine($"Fields: {fields.Count}");

var i = 0;
foreach (var field in fields)
{
    i++;
    try
    {
        var widgets = field.Value.GetWidgets();
        Console.WriteLine($"{i}: {field.Key} type={field.Value.GetType().FullName} widgets={widgets.Count}");
        var widget = widgets[0];
        var page = widget.GetPage();
        var rect = widget.GetRectangle();
        Console.WriteLine($"   page-null={page is null} rect-null={rect is null} rect={rect}");
    }
    catch (Exception ex)
    {
        Console.WriteLine($"FAILED on {i}: {field.Key}");
        Console.WriteLine(ex.GetType().FullName);
        Console.WriteLine(ex.Message);
        Console.WriteLine(ex.StackTrace);
        throw;
    }
}
