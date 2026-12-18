"""Build the installation guide as a PDF: docs/ExcaliNMR-install-guide.pdf.

The text is docs/INSTALL.md (what GitHub shows); this script turns it into a PDF in the style of
the user guides, for testers who get the program through a Teams channel or email rather than
GitHub. Run from the repository root after changing INSTALL.md or the version:

    python docs/make_install_guide.py

Only the Markdown that INSTALL.md uses is understood: a ``#`` title, ``##`` headings,
paragraphs, numbered and ``-`` lists (continuation lines indented), **bold**, `code` and
[links](...). Links to other files of the repository become links to them on GitHub.
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "INSTALL.md"
OUTPUT = ROOT / "docs" / "ExcaliNMR-install-guide.pdf"
ICON = ROOT / "packaging" / "icons" / "nmrproc.png"
REPO_URL = "https://github.com/a-vreugdenhil/nmr-processing/blob/main/"


def inline(text: str) -> str:
    """Markdown inline markup -> reportlab paragraph markup."""
    text = html.escape(text, quote=False)

    def link(m):
        label, target = m.group(1), m.group(2)
        if not re.match(r"[a-z]+://", target):  # a file in the repository, relative to docs/
            target = REPO_URL + str(Path("docs", target)).replace("\\", "/")
            target = re.sub(r"docs/\.\./", "", target)
        return f'<a href="{target}" color="#003e2d"><u>{label}</u></a>'

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", link, text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`([^`]+)`", r'<font name="Courier">\1</font>', text)
    return text


def blocks(markdown: str):
    """(kind, text) pieces: 'title', 'heading', 'para', 'number' (n, text), 'bullet'."""
    lines = markdown.splitlines()
    current = None
    for line in lines + [""]:
        stripped = line.strip()
        m_num = re.match(r"(\d+)\.\s+(.*)", stripped)
        starts_item = bool(m_num) or stripped.startswith("- ")
        ends_block = not stripped or stripped.startswith("#") or (
            starts_item and not line.startswith(" "))
        if ends_block and current:
            yield current
            current = None
        if not stripped:
            continue
        if stripped.startswith("## "):
            yield ("heading", stripped[3:])
        elif stripped.startswith("# "):
            yield ("title", stripped[2:])
        elif m_num and not line.startswith(" "):
            current = ("number", f"{m_num.group(1)}.", m_num.group(2))
        elif stripped.startswith("- ") and not line.startswith(" "):
            current = ("bullet", "•", stripped[2:])
        elif current:
            current = current[:-1] + (current[-1] + " " + stripped,)
        else:
            current = ("para", stripped)
    if current:
        yield current


def build(output: Path = OUTPUT) -> Path:
    sys.path.insert(0, str(ROOT / "src"))
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.pdfbase.pdfmetrics import registerFontFamily
    from reportlab.platypus import (
        Image,
        ListFlowable,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    from nmrproc import __version__

    registerFontFamily("Helvetica", normal="Helvetica", bold="Helvetica-Bold",
                       italic="Helvetica-Oblique", boldItalic="Helvetica-BoldOblique")
    green = colors.HexColor("#003e2d")  # Trent Green, as in the user guides
    grey = colors.HexColor("#444444")
    width = 7.5 * inch - 12
    base = ParagraphStyle("body", fontName="Helvetica", fontSize=11, leading=15, spaceAfter=5)
    title_style = ParagraphStyle("title", parent=base, fontName="Helvetica-Bold", fontSize=19,
                                 leading=23, textColor=green, spaceAfter=0)
    subtitle = ParagraphStyle("subtitle", parent=base, fontSize=10.5, leading=13,
                              textColor=grey, spaceAfter=0)
    heading = ParagraphStyle("heading", parent=base, fontName="Helvetica-Bold", fontSize=13,
                             leading=17, textColor=green, spaceBefore=10, spaceAfter=3)
    item = ParagraphStyle("item", parent=base, spaceAfter=3)

    story, title = [], "Installing ExcaliNMR"
    pending_list = []

    def flush_list():
        if pending_list:
            numbered = pending_list[0][0] == "number"
            flow = ListFlowable(
                [Paragraph(inline(text), item) for _kind, _mark, text in pending_list],
                bulletType="1" if numbered else "bullet", start="1" if numbered else "•",
                leftIndent=18, bulletFontName="Helvetica-Bold" if numbered else "Helvetica",
                bulletColor=green if numbered else colors.black)
            story.extend([flow, Spacer(1, 4)])
            pending_list.clear()

    for block in blocks(SOURCE.read_text(encoding="utf-8")):
        kind = block[0]
        if kind in ("number", "bullet"):
            if pending_list and pending_list[0][0] != kind:
                flush_list()
            pending_list.append(block)
            continue
        flush_list()
        if kind == "title":
            title = block[1]
            head = Table([[Image(str(ICON), 0.62 * inch, 0.62 * inch),
                           [Paragraph(inline(title), title_style),
                            Paragraph(f"Version {__version__} · for Windows and macOS",
                                      subtitle)]]],
                         colWidths=[0.75 * inch, width - 0.75 * inch], hAlign="LEFT")
            head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                      ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
            story.extend([head, Spacer(1, 10)])
        elif kind == "heading":
            story.append(Paragraph(inline(block[1]), heading))
        else:
            story.append(Paragraph(inline(block[1]), base))
    flush_list()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8.5)
        canvas.setFillColor(colors.HexColor("#777777"))
        canvas.drawString(0.5 * inch, 0.35 * inch, f"ExcaliNMR {__version__} installation guide")
        canvas.drawRightString(8.0 * inch, 0.35 * inch, f"Page {doc.page}")
        canvas.restoreState()

    output.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(output), pagesize=letter, leftMargin=0.5 * inch,
                            rightMargin=0.5 * inch, topMargin=0.5 * inch, bottomMargin=0.6 * inch,
                            title=f"ExcaliNMR {__version__}: {title}",
                            author="ExcaliNMR project", invariant=True)
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else OUTPUT
    print("Wrote", build(target))
