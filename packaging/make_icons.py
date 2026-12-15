"""Build the ExcaliNMR app icons and splash images from the SVG masters in packaging/branding/.

Run from the repository root:  python packaging/make_icons.py
Needs only PySide6 (Qt draws the SVGs) and Pillow (writes .ico and .icns), both already used
for development. Writes:
  packaging/icons/nmrproc.{ico,icns,png}       installer and app-bundle icons
  src/nmrproc/gui/resources/nmrproc.png        window / Dock icon used by the running program
  src/nmrproc/gui/resources/splash{,@2x}.png   startup splash screen

The masters: icon_win*.svg (Windows / Linux, near full-bleed rounded square), icon_mac*.svg
(Apple's grid, a rounded square inset in a 1024 canvas). The *_small versions have heavier lines
and are used at 32 px and below so the mark stays legible in a taskbar or file list.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
BRANDING = ROOT / "packaging" / "branding"
ICONS = ROOT / "packaging" / "icons"
RESOURCES = ROOT / "src" / "nmrproc" / "gui" / "resources"
SMALL = 32  # at and below this size use the heavier *_small master


def render(svg: Path, width: int, height: int | None = None) -> Image.Image:
    """Draw an SVG at the given pixel size with Qt; returns an RGBA Pillow image."""
    from PySide6 import QtCore, QtGui, QtSvg

    height = height or width
    renderer = QtSvg.QSvgRenderer(str(svg))
    if not renderer.isValid():
        raise ValueError(f"could not read {svg}")
    image = QtGui.QImage(width, height, QtGui.QImage.Format.Format_ARGB32)
    image.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGBA")


def icon_set(kind: str, sizes) -> list[Image.Image]:
    return [render(BRANDING / f"icon_{kind}{'_small' if s <= SMALL else ''}.svg", s) for s in sizes]


def main() -> None:
    from PySide6 import QtGui

    _app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication(sys.argv[:1])  # Qt needs one to draw
    ICONS.mkdir(parents=True, exist_ok=True)

    win = icon_set("win", (16, 24, 32, 48, 64, 128, 256))
    win[-1].save(ICONS / "nmrproc.ico", format="ICO", sizes=[im.size for im in win],
                 append_images=win[:-1])
    mac = icon_set("mac", (16, 32, 64, 128, 256, 512, 1024))
    mac[-1].save(ICONS / "nmrproc.icns", format="ICNS", append_images=mac[:-1])
    render(BRANDING / "icon_win.svg", 1024).save(ICONS / "nmrproc.png")

    render(BRANDING / "icon_win.svg", 256).save(RESOURCES / "nmrproc.png")
    render(BRANDING / "splash.svg", 640, 360).save(RESOURCES / "splash.png")
    render(BRANDING / "splash.svg", 1280, 720).save(RESOURCES / "splash@2x.png")
    print("icons written to", ICONS, "and", RESOURCES)


if __name__ == "__main__":
    main()
