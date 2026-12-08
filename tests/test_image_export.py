"""File > Export image: formats, size and resolution, and the self-test check of every format."""
from pathlib import Path

import numpy as np
import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
from PIL import Image

from nmrproc.gui.app import _check_image_export
from nmrproc.gui.image_export import (
    CM_PER_INCH,
    FORMATS,
    ExportImageDialog,
    ImageOptions,
    save_figure_image,
)
from nmrproc.gui.main_window import MainWindow

PATH = Path(__file__).resolve().parent.parent / "testdata" / "triphenylphosphine-1H" / "10"


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def window(qapp, monkeypatch):
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: "discard")
    win = MainWindow()
    win.resize(1100, 700)
    win.show()
    assert win.load_path(PATH)
    qapp.processEvents()
    yield win
    win.close()


@pytest.mark.parametrize("fmt", [f[1] for f in FORMATS])
def test_every_format_is_written(window, tmp_path, fmt):
    out = tmp_path / f"x.{fmt}"
    assert window.export_image(out, ImageOptions(fmt=fmt, dpi=150))
    assert out.stat().st_size > 1000
    head = out.read_bytes()[:8]
    expected = {"tiff": (b"II*\x00", b"MM\x00*"), "png": (b"\x89PNG",), "pdf": (b"%PDF",),
                "svg": (b"<?xml",)}[fmt]
    assert head.startswith(expected)


def test_bitmap_size_resolution_and_lzw(window, tmp_path):
    options = ImageOptions(fmt="tiff", dpi=600, width_in=8.0 / CM_PER_INCH,
                           height_in=5.0 / CM_PER_INCH)
    out = tmp_path / "x.tiff"
    assert window.export_image(out, options)
    with Image.open(out) as image:
        assert abs(image.size[0] - round(8.0 / CM_PER_INCH * 600)) <= 2
        assert abs(image.size[1] - round(5.0 / CM_PER_INCH * 600)) <= 2
        assert round(image.info["dpi"][0]) == 600
        assert image.info["compression"] == "tiff_lzw"
        corner = np.asarray(image.convert("RGB"))[2, 2]
        assert tuple(corner) == (255, 255, 255)  # white background


def test_the_screen_is_left_as_it_was(window, tmp_path):
    before = window.figure.get_size_inches().copy()
    xlim = window.ax.get_xlim()
    assert window.export_image(tmp_path / "x.png", ImageOptions(fmt="png", dpi=300))
    assert np.allclose(window.figure.get_size_inches(), before)
    assert window.ax.get_xlim() == pytest.approx(xlim)


def test_extension_is_added_and_bad_options_refused(window, tmp_path):
    written = save_figure_image(window.figure, tmp_path / "plain", ImageOptions(fmt="png"))
    assert written.name == "plain.png" and written.exists()
    kept = save_figure_image(window.figure, tmp_path / "a.tif", ImageOptions(fmt="tiff"))
    assert kept.name == "a.tif"
    with pytest.raises(ValueError):
        save_figure_image(window.figure, tmp_path / "b", ImageOptions(fmt="bmp"))
    with pytest.raises(ValueError):
        save_figure_image(window.figure, tmp_path / "c", ImageOptions(dpi=0))


def test_dialog_choices(qapp):
    dialog = ExportImageDialog()
    o = dialog.options()
    assert (o.fmt, o.dpi) == ("tiff", 300)
    assert o.width_in * CM_PER_INCH == pytest.approx(17.0)
    dialog.unit_combo.setCurrentIndex(dialog.unit_combo.findData(1.0))  # inches
    assert dialog.width_spin.value() == pytest.approx(17.0 / CM_PER_INCH, abs=0.01)
    assert dialog.options().width_in == pytest.approx(17.0 / CM_PER_INCH, abs=0.01)
    dialog.resolution_combo.setCurrentIndex(dialog.resolution_combo.findData(0))  # custom
    dialog.custom_dpi.setValue(450)
    assert dialog.options().dpi == 450
    assert "pixels" in dialog.pixels_label.text()
    dialog.format_combo.setCurrentIndex(dialog.format_combo.findData("pdf"))
    assert not dialog.resolution_combo.isEnabled()
    assert "Vector" in dialog.pixels_label.text()


def test_export_image_asks_and_remembers_choices(window, tmp_path, monkeypatch):
    chosen = ImageOptions(fmt="png", dpi=150)
    monkeypatch.setattr(ExportImageDialog, "exec",
                        lambda self: QtWidgets.QDialog.DialogCode.Accepted)
    monkeypatch.setattr(ExportImageDialog, "options", lambda self: chosen)
    target = tmp_path / "asked.png"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName",
                        lambda *a, **k: (str(target), ""))
    assert window.export_image()
    assert target.exists() and window._image_options == chosen
    monkeypatch.setattr(ExportImageDialog, "exec",
                        lambda self: QtWidgets.QDialog.DialogCode.Rejected)
    assert not window.export_image()  # cancelled


def test_menu_item_follows_loaded_data(qapp, monkeypatch):
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: "discard")
    win = MainWindow()
    assert not win.export_image_action.isEnabled()
    assert win.load_path(PATH)
    assert win.export_image_action.isEnabled()
    win.close()


def test_self_test_image_check(window, tmp_path):
    assert _check_image_export(window, tmp_path) == []
    assert len(list(tmp_path.iterdir())) == len(FORMATS)


def test_installer_recipe_bundles_every_image_writer():
    """PyInstaller cannot see matplotlib's lazily loaded writers; the recipe must list them."""
    spec = (Path(__file__).resolve().parent.parent / "packaging" / "nmrproc.spec").read_text(
        encoding="utf-8")
    for module in ("matplotlib.backends.backend_pdf", "matplotlib.backends.backend_svg",
                   "matplotlib.backends.backend_agg", "PIL.TiffImagePlugin"):
        assert f'"{module}"' in spec
