"""Build the 2D quick user guide: docs/ExcaliNMR-2d-user-guide.pdf.

Run from the repository root after changing the 2D window (button names, version, layout):

    pip install -e ".[dev]"
    python docs/make_user_guide_2d.py

Works like docs/make_user_guide.py (the 1D guide): it opens the 2D window without showing it,
takes the screenshot itself from the glycan HSQC test data, and writes the PDF with the standard
PDF fonts only. Edit the text in ``SECTIONS``. Labels in **bold** that name buttons, check boxes
or menu items of the 2D window should be listed in ``UI_LABELS`` (``MAIN_WINDOW_LABELS`` for the
1D window's): tests/test_user_guide.py checks they still exist in the program.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "docs" / "ExcaliNMR-2d-user-guide.pdf"
DATA = ROOT / "testdata" / "glycan-1d-2d" / "13"  # edited HSQC; 1D 1H (10) and 13C (14) beside it
ICON = ROOT / "packaging" / "icons" / "nmrproc.png"
SHOT_SIZE = (1300, 800)  # window size for the screenshot, in pixels
VIEW = ((5.75, 3.25), (104.0, 56.0))  # the zoomed region shown: F2 (1H) and F1 (13C), in ppm
CROSSHAIR_AT = (4.62, 88.3)  # a cross peak (F2, F1) to show the crosshair on
# Lowest contour for the picture (%): a little above the automatic 2.1 %, so that a few weak
# artefacts lying on the F2 or F1 lines of strong peaks are not picked.
LOWEST_LEVEL = 4.0

# Every 2D-window button, check box and menu item named in the guide; the test checks each one
# still appears in src/nmrproc/gui/window2d.py.
UI_LABELS = [
    "Lowest level", "Lower (show more)", "Higher (show less)", "Number of levels",
    "Positive (blue)", "Negative (red)", "Spectra along the axes", "Projection",
    "Choose 1D folder...", "Crosshair (", "Linear prediction in F1", "Symmetrize",
    "Magnitude in F2 (HMBC style)", "Auto phase", "Flip 180°", "Reset", "F2 zero order", "F1 zero order",
    "Set reference: click a peak", "Clear reference", "Pick peaks in view", "Add peak: click",
    "Include diagonal peaks", "Show peak numbers", "Delete selected", "Clear all",
    "Export &cross peaks (CSV)", "&Save session", "Export &image (TIFF, PNG, PDF, SVG)",
    "Show full spectrum", "Slices: click a peak", "Hide slices",
]
# Named in the guide but found in the main (1D) window.
MAIN_WINDOW_LABELS = ["Open experiment folder", "Open &session"]

SECTIONS = [
    ("1. Open a 2D spectrum",
     ("In the main ExcaliNMR window choose <b>File > Open experiment folder</b> and select the "
      "<b>numbered</b> folder of the 2D experiment (it holds a file called ser; Varian: the "
      "experiment's <b>.fid</b> folder). ExcaliNMR "
      "recognises 2D data and opens it in a <b>window of its own</b>, leaving the 1D window as it "
      "was; you can have several 2D windows open. ExcaliNMR chooses processing settings that suit "
      "the experiment, so the data need not have been processed in TopSpin. COSY and HMBC are shown as <b>magnitude</b> spectra (all peaks "
      "positive, nothing to phase); HSQC, NOESY and ROESY are <b>phase-sensitive</b> and are "
      "phased automatically. A saved 2D session reopens with <b>File > Open session</b> in the "
      "main window.")),
    ("2. Contour levels",
     ("<b>Lowest level</b> is the lowest contour as a percentage of the tallest peak. It is set "
      "automatically just above the t<sub>1</sub> noise (the streaks running down through the "
      "strongest peaks). Click <b>Lower (show more)</b> to see weak cross peaks or "
      "<b>Higher (show less)</b> to clear away noise; each click changes the level by a factor "
      "of 1.4. <b>Number of levels</b> sets how many contours are drawn above it. Positive "
      "contours are blue and negative ones red; untick <b>Positive (blue)</b> or "
      "<b>Negative (red)</b> to hide either. In an edited HSQC, CH<sub>2</sub> groups have the "
      "opposite sign (red) to CH and CH<sub>3</sub> (blue). In a NOESY of a small molecule, NOE "
      "cross peaks have the opposite sign to the diagonal, while chemical-exchange peaks have "
      "the same sign. The contours are redrawn for the region you zoom into, so zooming in shows "
      "full detail.")),
    ("3. Spectra along the axes and the crosshair",
     ("Under <b>Spectra along the axes</b>, the top (F2) and left (F1) spectra are chosen "
      "automatically: if the sample's folder contains a 1D spectrum of the right nucleus (for "
      "example the <sup>1</sup>H and <sup>13</sup>C spectra beside an HSQC), that spectrum is "
      "shown, auto-phased and lined up with the 2D axes; otherwise the <b>Projection</b> of the "
      "2D spectrum is used. <b>Choose 1D folder...</b> picks another experiment. The "
      "<b>crosshair</b> (on at the start) draws grey lines from the mouse pointer across to "
      "both spectra, so you can see at a glance which signals a cross peak correlates; untick "
      "<b>Crosshair (X)</b>, or press <b>X</b>, to switch it off or on. The status bar at the bottom always shows the F2 and F1 shifts and the "
      "intensity under the pointer.")),
    ("4. Processing and phase",
     ("The <b>Processing</b> box has a column for each dimension: window function, LB, SSB and "
      "size after zero filling. The defaults are usually right; changes are applied a moment "
      "after you make them. <b>Linear prediction in F1</b> sharpens cross peaks along F1. "
      "<b>Symmetrize</b> (COSY, "
      "NOESY) keeps only features that appear on both sides of the diagonal and so removes "
      "t<sub>1</sub> noise, but it can also create false peaks where two noise streaks cross: "
      "use it for viewing, not to prove that a weak peak is real. <b>Magnitude in F2 (HMBC "
      "style)</b> is switched on automatically for HMBC. For phase-sensitive spectra, "
      "<b>Auto phase</b> sets the F2 phase (and for NOESY and ROESY the F1 phase too); to adjust "
      "by hand, click <b>Slices: click a peak</b> and click a strong cross peak: the spectra "
      "along the axes are replaced by the row (top, F2) and column (left, F1) through it, in "
      "orange. Move <b>F2 zero order</b> until the top slice shows a clean, symmetric peak "
      "with no dip on either side, and <b>F1 zero order</b> for the left slice; the slices "
      "follow the sliders, and you can click other peaks to check them. <b>Hide slices</b> "
      "brings the axis spectra back; <b>Reset</b> sets all phases to zero. In an edited HSQC, "
      "CH and CH<sub>3</sub> should be positive and CH<sub>2</sub> negative; if it opens the "
      "other way round, click <b>Flip 180°</b>.")),
    ("5. Reference",
     ("If the data were referenced in TopSpin, the 2D spectrum opens referenced the same way "
      "(the Reference and view box says so). Otherwise click <b>Set reference: click a "
      "peak</b>, click a cross peak (or a diagonal peak) whose shifts you know, and type its "
      "true F2 and F1 shifts. <b>Clear reference</b> removes the referencing.")),
    ("6. Pick cross peaks",
     ("Zoom into the region of interest and click <b>Pick peaks in view</b>: every peak above "
      "the lowest contour level in the visible region is marked with a cross and numbered, and "
      "listed in the table with its F2 and F1 shifts and its intensity (negative peaks too "
      "while the red contours are shown). In COSY and NOESY spectra the diagonal is skipped "
      "unless <b>Include diagonal peaks</b> is ticked. To add peaks one at a time, click "
      "<b>Add peak: click</b> and click near each one; press <b>Esc</b> when finished. Select "
      "rows in the table to highlight those peaks (orange) and <b>Delete selected</b> to remove "
      "them, or <b>Clear all</b> to start again; <b>Show peak numbers</b> hides or shows the "
      "numbers. <b>File > Export cross peaks (CSV)</b> saves the list for a spreadsheet.")),
    ("Saving your work",
     ("<b>File > Save session</b> keeps the processing, phases, reference and cross peaks, "
      "together with the contour levels, the axis spectra, the zoomed view and the crosshair "
      "setting. <b>File > Export image</b> saves the contour plot and axis spectra as currently "
      "zoomed, on a white background, as TIFF, PNG, PDF or SVG (17 x 15 cm unless you choose "
      "otherwise); the crosshair is never included. <b>Show full spectrum</b> zooms back out to "
      "the whole 2D spectrum. Problems or suggestions: <b>Help > Report a problem</b> in the "
      "main window.")),
]

ZOOM_NOTE = (
    "Zoom with the magnifying glass by dragging a box around a region. While Zoom or Pan is "
    "switched on, clicks on the spectrum zoom or pan; ExcaliNMR switches them off when you start "
    "one of its click tools, but if you zoom partway through, <b>click the magnifying glass "
    "again to switch it off</b>. A yellow banner above the plot shows which ExcaliNMR tool is "
    "active; press <b>Esc</b> to finish with it.")


def take_screenshot(folder: Path) -> Path:
    """The 2D window with the glycan edited HSQC, zoomed, peaks picked and the crosshair on."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no window appears
    os.environ.setdefault("QT_API", "pyside6")
    from matplotlib.backend_bases import MouseEvent
    from PySide6 import QtWidgets

    from nmrproc.gui.window2d import Window2D

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = Window2D(DATA)
    window.resize(*SHOT_SIZE)
    window.show()
    app.processEvents()
    window.ax.set_xlim(*VIEW[0])
    window.ax.set_ylim(*VIEW[1])
    window.level_spin.setValue(LOWEST_LEVEL)
    window._redraw_view()
    window.pick_peaks_in_view()
    window.crosshair_check.setChecked(True)
    for _ in range(3):
        app.processEvents()
        window.canvas.draw()
    x, y = window.ax.transData.transform(CROSSHAIR_AT)
    MouseEvent("motion_notify_event", window.canvas, x, y)._process()  # also fills the status bar
    app.processEvents()
    shot = folder / "window2d.png"
    window.grab().save(str(shot))
    window._saved_snapshot = window.session.snapshot()  # nothing to save: close quietly
    window.close()
    return shot


def build(output: Path = OUTPUT) -> Path:
    sys.path.insert(0, str(ROOT / "src"))
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfbase.pdfmetrics import registerFontFamily
    from reportlab.platypus import (
        CondPageBreak,
        Image,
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

    base = ParagraphStyle("body", fontName="Helvetica", fontSize=10.5, leading=13.5)
    small = ParagraphStyle("small", parent=base, fontSize=9.5, leading=12.5, textColor=grey)
    title = ParagraphStyle("title", parent=base, fontName="Helvetica-Bold", fontSize=19,
                           leading=23, textColor=blue)
    subtitle = ParagraphStyle("subtitle", parent=base, fontSize=10.5, leading=13, textColor=grey)
    heading = ParagraphStyle("heading", parent=base, fontName="Helvetica-Bold", fontSize=13,
                             leading=17, textColor=blue, spaceBefore=7, spaceAfter=2)
    note_heading = ParagraphStyle("note", parent=base, fontName="Helvetica-Bold", fontSize=12,
                                  leading=16, textColor=colors.HexColor("#7a5200"))

    with tempfile.TemporaryDirectory() as folder:
        shot = take_screenshot(Path(folder))
        shot_w, shot_h = ImageReader(str(shot)).getSize()

        head = Table([[Image(str(ICON), 0.62 * inch, 0.62 * inch),
                       [Paragraph("ExcaliNMR 2D: quick user guide", title),
                        Paragraph(f"Version {__version__} · COSY, HSQC, HMBC, NOESY and ROESY "
                                  "from Bruker and Varian spectrometers", subtitle)]]],
                     colWidths=[0.75 * inch, width - 0.75 * inch], hAlign="LEFT")
        head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                  ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        story = [head, Spacer(1, 8), Image(str(shot), width, width * shot_h / shot_w),
                 Spacer(1, 2), Paragraph(
                     "An edited HSQC, zoomed in, with cross peaks picked and the crosshair on a "
                     "cross peak. F2 (<sup>1</sup>H) runs across the bottom with its spectrum "
                     "above the plot; F1 (<sup>13</sup>C) runs down the right-hand side, shift "
                     "increasing downwards as in TopSpin, with its spectrum on the left. The "
                     "toolbar and file handling work as in the 1D guide.", small), Spacer(1, 8)]

        note = [Paragraph("Zooming, and the zoom and pan tools", note_heading), Spacer(1, 4),
                Paragraph(ZOOM_NOTE, base)]
        box = Table([[note]], colWidths=[width])
        box.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), amber_bg),
                                 ("LINEBEFORE", (0, 0), (0, -1), 4, amber),
                                 ("LEFTPADDING", (0, 0), (-1, -1), 12),
                                 ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                                 ("TOPPADDING", (0, 0), (-1, -1), 8),
                                 ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
        story.append(box)
        for name, text in SECTIONS:  # text may run on to the next page; a heading never ends one
            story += [CondPageBreak(0.9 * inch), Paragraph(name, heading), Paragraph(text, base)]

        def footer(canvas, doc):
            canvas.saveState()
            canvas.setFont("Helvetica", 8.5)
            canvas.setFillColor(colors.HexColor("#777777"))
            canvas.drawString(0.5 * inch, 0.35 * inch,
                              f"ExcaliNMR {__version__} 2D quick user guide")
            canvas.drawRightString(8.0 * inch, 0.35 * inch, f"Page {doc.page}")
            canvas.restoreState()

        output.parent.mkdir(parents=True, exist_ok=True)
        doc = SimpleDocTemplate(str(output), pagesize=letter, leftMargin=0.5 * inch,
                                rightMargin=0.5 * inch, topMargin=0.5 * inch,
                                bottomMargin=0.6 * inch,
                                title=f"ExcaliNMR {__version__}: 2D quick user guide",
                                author="ExcaliNMR project", invariant=True)
        doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else OUTPUT
    print("Wrote", build(target))
