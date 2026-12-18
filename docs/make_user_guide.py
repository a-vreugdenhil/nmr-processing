"""Build the quick user guide: docs/ExcaliNMR-1d-user-guide.pdf.

Run from the repository root after changing the program (button names, version, layout):

    pip install -e ".[dev]"
    python docs/make_user_guide.py

It opens ExcaliNMR without showing a window, takes the screenshots itself from the glycan test data,
and writes the PDF using only the standard PDF fonts, so it works the same on Windows, macOS and
Linux. Edit the text in ``SECTIONS`` below. Labels in **bold** that name buttons, check boxes or
menu items should also be listed in ``UI_LABELS``: a test checks they still exist in the program.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "docs" / "ExcaliNMR-1d-user-guide.pdf"
DATA = ROOT / "testdata" / "glycan-1d-2d" / "10"
ICON = ROOT / "packaging" / "icons" / "nmrproc.png"
SHOT_SIZE = (1300, 780)  # window size for the screenshot, in pixels

# Every button, check box and menu item named in the guide. tests/test_user_guide.py checks
# that each one still appears in the program, so the guide cannot quietly go out of date.
UI_LABELS = [
    "Open experiment folder", "Open JCAMP-DX &file", "&New window", "Open &session",
    "Auto phase", "Reset", "Zero order",
    "Flip 180°", "Mixed-sign peaks (JMOD, APT, DEPT)",
    "First order", "Click spectrum to set pivot", "Correct baseline", "Smooth curve",
    "Polynomial", "Flexibility", "Flexible", "Stiff",
    "Set reference: click a peak", "Show peak labels", "Signal-to-noise threshold",
    "Export &peak list (CSV)", "Draw integrals: drag across a peak", "Suggest ranges",
    "Set selected to this value", "Show integrals", "Measure J: click two lines",
    "Analyse multiplet: drag across it", "Digital resolution", "&Save session",
    "&Report a problem", "Process", "Analyze", "Export &image (TIFF, PNG, PDF, SVG)",
]

SECTIONS = [
    ("1. Open a spectrum",
     ("Choose <b>File > Open experiment folder</b> (or the button at the top of the Process tab) "
     "and select the <b>numbered</b> experiment folder, for example <b>10</b>, that contains the "
     "fid file (Varian data: the folder whose name ends in <b>.fid</b>). Benchtop JCAMP-DX files "
     "(.dx, .jdx) open with <b>File > Open JCAMP-DX file</b>. You can also drag a folder or file "
     "onto the window. To compare spectra, open each in its own window with <b>File > New "
     "window</b>; the <b>Window</b> menu arranges them and can link their zoom. The spectrum "
     "is Fourier "
     "transformed straight away using the window function and zero filling shown in the Process "
     "tab, which you can change at any time. A saved session reopens with <b>File > Open "
     "session</b>.")),
    ("2. Phase",
     ("In the Process tab, click <b>Auto phase</b>; for most spectra this is all you need. To "
     "fine-tune, move the <b>Zero order</b> slider until the largest peak is symmetric, then use "
     "<b>First order</b> to correct peaks far away from it (a dotted red line shows the pivot "
     "while you phase). To pivot on a different peak, tick <b>Click spectrum to set pivot</b> and "
     "click that peak; <b>Reset</b> sets both phases back to zero. If the baseline still rolls, "
     "tick <b>Correct baseline</b>: the <b>Smooth curve</b> method follows rolling baselines and "
     "broad background humps (common in <sup>19</sup>F spectra); choose <b>Flexible</b> for "
     "sharp bends or <b>Stiff</b> if it starts to follow broad peaks (<b>Polynomial</b> is the "
     "older method). For JMOD (APT) and DEPT spectra, where some peaks should "
     "point down, <b>Mixed-sign peaks (JMOD, APT, DEPT)</b> is ticked automatically so Auto phase "
     "allows negative peaks; it makes the strongest peaks mostly positive (for JMOD, CH and "
     "CH<sub>3</sub> up). <b>Flip 180°</b> turns the spectrum upside down if you want the "
     "opposite convention.")),
    ("3. Reference and pick peaks",
     ("If the data were referenced in TopSpin, the spectrum opens referenced the same way (the "
     "Analyze tab says so); otherwise click <b>Set reference: click a peak</b>, click your "
     "reference signal (for example TMS or the solvent) and choose or type its shift. Then tick "
     "<b>Show "
     "peak labels</b> to label peaks with their shifts in ppm. Raise the <b>Signal-to-noise "
     "threshold</b> to hide noise and small peaks, or lower it to label weaker ones. "
     "<b>File > Export peak list (CSV)</b> saves the list for a spreadsheet.")),
    ("4. Integrate",
     ("In the Analyze tab, click <b>Draw integrals: drag across a peak</b> and drag across each "
     "signal; a blue box marks each range, and you can drag a box's edges to adjust it. "
     "Alternatively, <b>Suggest ranges</b> finds the signals for you (raise its threshold to skip "
     "small impurity peaks). To calibrate, select a row in the table, type a value such as "
     "<b>3.00</b> for a CH<sub>3</sub> group and click <b>Set selected to this value</b>; the "
     "other integrals scale to match. Press <b>Esc</b> when finished; <b>Show integrals</b> hides "
     "or shows them.")),
    ("5. Measure J couplings",
     ("Zoom in on the multiplet first so its lines are clearly separated, then <b>switch the zoom "
     "tool off</b>. Click <b>Measure J: click two lines</b> and click two lines of the multiplet: "
     "the splitting in Hz is added to the table and drawn as a green arrow, and you can measure "
     "further pairs before pressing Esc. For an automatic reading, click <b>Analyse multiplet: "
     "drag across it</b> and drag across the whole multiplet: ExcaliNMR lists the lines and "
     "spacings and names simple patterns (d, t, q, dd and so on) with their J values. The "
     "<b>digital resolution</b> shown under the J table is a guide to precision; more zero "
     "filling gives finer values.")),
    ("Saving your work",
     ("<b>File > Save session</b> keeps your processing settings, reference, integrals and J "
     "measurements so you can reopen them later. The File menu also exports the spectrum, "
     "integrals and J couplings as CSV files, and <b>File > Export image</b> saves the plot as "
     "currently zoomed, on a white background, as TIFF, PNG, PDF or SVG at the size and "
     "resolution you choose (for example 17 x 10 cm at 300 or 600 dpi). Problems or "
     "suggestions: <b>Help > Report a problem</b>.")),
]

ZOOM_NOTE = (
    "While Zoom or Pan is switched on (its button looks pressed), clicking and dragging on the "
    "spectrum zooms or pans instead of setting the pivot, referencing, integrating or measuring "
    "J. ExcaliNMR switches them off when you start one of its tools, but if you zoom in partway "
    "through, <b>click the magnifying glass (or arrows) again to switch it off</b> before you "
    "carry on. A yellow banner above the plot shows which ExcaliNMR tool is active; press "
    "<b>Esc</b> to finish with it.")


def take_screenshots(folder: Path) -> tuple[Path, Path]:
    """The main window with the glycan spectrum, and the plot toolbar on its own."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no window appears
    os.environ.setdefault("QT_API", "pyside6")
    from PySide6 import QtCore, QtWidgets

    from nmrproc.gui.main_window import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = MainWindow()
    window.resize(*SHOT_SIZE)
    window.show()
    if not window.load_path(DATA):
        raise SystemExit(f"Could not load the example data: {DATA}")
    window.auto_phase_button.click()
    window.baseline_check.setChecked(True)
    window.peaks_check.setChecked(True)
    window.ax.set_xlim(5.6, 3.2)
    window.statusBar().clearMessage()  # it shows the data folder's full path (your user name)
    for _ in range(3):
        app.processEvents()
        window.canvas.draw()
    shot, bar = folder / "window.png", folder / "toolbar.png"
    pixmap = window.grab()
    pixmap.save(str(shot))
    buttons = [b for b in window.toolbar.findChildren(QtWidgets.QToolButton) if b.isVisible()]
    area = QtCore.QRect()
    for button in buttons:  # just the buttons, not the empty rest of the toolbar
        area = area.united(QtCore.QRect(button.mapTo(window, QtCore.QPoint(0, 0)), button.size()))
    area.adjust(-4, -4, 4, 4)
    ratio = pixmap.devicePixelRatio()
    pixmap.copy(QtCore.QRect(int(area.x() * ratio), int(area.y() * ratio),
                             int(area.width() * ratio), int(area.height() * ratio))).save(str(bar))
    window._saved_snapshot = window.session.snapshot()  # nothing to save: close quietly
    window.close()
    return shot, bar


def build(output: Path = OUTPUT) -> Path:
    sys.path.insert(0, str(ROOT / "src"))
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase.pdfmetrics import registerFontFamily
    from reportlab.platypus import (
        Image,
        KeepTogether,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    from nmrproc import __version__

    registerFontFamily("Helvetica", normal="Helvetica", bold="Helvetica-Bold",
                       italic="Helvetica-Oblique", boldItalic="Helvetica-BoldOblique")
    blue, amber, amber_bg = (colors.HexColor(c) for c in ("#003e2d", "#c98a00", "#fff6dc"))  # Trent Green
    grey = colors.HexColor("#444444")
    width = 7.5 * inch - 12  # text width: letter paper, 0.5 inch margins

    base = ParagraphStyle("body", fontName="Helvetica", fontSize=11, leading=15)
    small = ParagraphStyle("small", parent=base, fontSize=9.5, leading=12.5, textColor=grey)
    title = ParagraphStyle("title", parent=base, fontName="Helvetica-Bold", fontSize=19,
                           leading=23, textColor=blue)
    subtitle = ParagraphStyle("subtitle", parent=base, fontSize=10.5, leading=13, textColor=grey)
    heading = ParagraphStyle("heading", parent=base, fontName="Helvetica-Bold", fontSize=13,
                             leading=17, textColor=blue, spaceBefore=10, spaceAfter=3)
    note_heading = ParagraphStyle("note", parent=base, fontName="Helvetica-Bold", fontSize=12,
                                  leading=16, textColor=colors.HexColor("#7a5200"))

    with tempfile.TemporaryDirectory() as folder:
        shot, bar = take_screenshots(Path(folder))
        shot_w, shot_h = ImageReader(str(shot)).getSize()
        bar_w, bar_h = ImageReader(str(bar)).getSize()
        bar_width = 2.3 * inch

        head = Table([[Image(str(ICON), 0.62 * inch, 0.62 * inch),
                       [Paragraph("ExcaliNMR 1D: quick user guide", title),
                        Paragraph(f"Version {__version__} · processing 1D NMR data",
                                  subtitle)]]],
                     colWidths=[0.75 * inch, width - 0.75 * inch], hAlign="LEFT")
        head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story = [head, Spacer(1, 8), Image(str(shot), width, width * shot_h / shot_w),
                 Spacer(1, 2), Paragraph(
                     "The spectrum is on the right, with the plot toolbar above it. Settings are "
                     "on the left in two tabs: <b>Process</b> (data, window function, phase, "
                     "baseline, view) and <b>Analyze</b> (reference, peaks, integrals, "
                     "J coupling).", small), Spacer(1, 8)]

        toolbar_row = Table(
            [[Image(str(bar), bar_width, bar_width * bar_h / bar_w),
              Paragraph("Pan is the <b>four-way arrow</b>, Zoom is the <b>magnifying glass</b>, "
                        "and the <b>house</b> shows the whole spectrum again.", small)]],
            colWidths=[bar_width + 0.2 * inch, width - bar_width - 0.2 * inch - 24])
        toolbar_row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                         ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        note = [Paragraph("Important: switch off the zoom and pan tools before using ExcaliNMR's "
                          "tools", note_heading), Spacer(1, 4), toolbar_row, Spacer(1, 4),
                Paragraph(ZOOM_NOTE, base)]
        box = Table([[note]], colWidths=[width])
        box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), amber_bg),
                                 ("LINEBEFORE", (0, 0), (0, -1), 4, amber),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 12),
                                 ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                                 ("TOPPADDING", (0, 0), (-1, -1), 8),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
        story.append(box)
        for name, text in SECTIONS:
            story.append(KeepTogether([Paragraph(name, heading), Paragraph(text, base)]))

        def footer(canvas, doc):
            canvas.saveState()
            canvas.setFont("Helvetica", 8.5)
            canvas.setFillColor(colors.HexColor("#777777"))
            canvas.drawString(0.5 * inch, 0.35 * inch, f"ExcaliNMR {__version__} quick user guide")
            canvas.drawRightString(8.0 * inch, 0.35 * inch, f"Page {doc.page}")
            canvas.restoreState()

        output.parent.mkdir(parents=True, exist_ok=True)
        doc = SimpleDocTemplate(str(output), pagesize=letter, leftMargin=0.5 * inch,
                                rightMargin=0.5 * inch, topMargin=0.5 * inch,
                                bottomMargin=0.6 * inch,
                                title=f"ExcaliNMR {__version__}: 1D quick user guide",
                                author="ExcaliNMR project", invariant=True)
        doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else OUTPUT
    print("Wrote", build(target))
