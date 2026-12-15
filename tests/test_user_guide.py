"""The quick user guide (docs/make_user_guide.py) still matches the program and still builds."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "docs" / "make_user_guide.py"
GUI_SOURCE = (ROOT / "src" / "nmrproc" / "gui" / "main_window.py").read_text(encoding="utf-8")


def load_guide():
    spec = importlib.util.spec_from_file_location("make_user_guide", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("label", load_guide().UI_LABELS)
def test_every_control_named_in_the_guide_exists(label):
    """If this fails, a button or menu was renamed: update docs/make_user_guide.py and rebuild."""
    assert label in GUI_SOURCE


def test_the_committed_guide_exists():
    pdf = ROOT / "docs" / "ExcaliNMR-1d-user-guide.pdf"
    assert pdf.exists() and pdf.read_bytes().startswith(b"%PDF")


@pytest.mark.skipif(not (ROOT / "testdata" / "glycan-1d-2d" / "10").exists(),
                    reason="testdata/ folder not present")
def test_the_guide_builds_without_personal_paths(tmp_path):
    pytest.importorskip("reportlab")
    pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    out = load_guide().build(tmp_path / "guide.pdf")
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 50_000  # includes the screenshots
    assert str(Path.home()).encode() not in data and str(ROOT).encode() not in data


# ---- the 2D guide (docs/make_user_guide_2d.py) ---------------------------------------------------

SCRIPT_2D = ROOT / "docs" / "make_user_guide_2d.py"
WINDOW_2D_SOURCE = (ROOT / "src" / "nmrproc" / "gui" / "window2d.py").read_text(encoding="utf-8")


def load_guide_2d():
    spec = importlib.util.spec_from_file_location("make_user_guide_2d", SCRIPT_2D)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("label", load_guide_2d().UI_LABELS)
def test_every_2d_control_named_in_the_2d_guide_exists(label):
    """If this fails, a 2D button or menu was renamed: update docs/make_user_guide_2d.py."""
    assert label in WINDOW_2D_SOURCE


@pytest.mark.parametrize("label", load_guide_2d().MAIN_WINDOW_LABELS)
def test_main_window_controls_named_in_the_2d_guide_exist(label):
    assert label in GUI_SOURCE


def test_the_committed_2d_guide_exists():
    pdf = ROOT / "docs" / "ExcaliNMR-2d-user-guide.pdf"
    assert pdf.exists() and pdf.read_bytes().startswith(b"%PDF")


@pytest.mark.skipif(not (ROOT / "testdata" / "glycan-1d-2d" / "13").exists(),
                    reason="testdata/ folder not present")
def test_the_2d_guide_builds_without_personal_paths(tmp_path):
    pytest.importorskip("reportlab")
    pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    out = load_guide_2d().build(tmp_path / "guide2d.pdf")
    data = out.read_bytes()
    assert data.startswith(b"%PDF") and len(data) > 50_000  # includes the screenshot
    assert str(Path.home()).encode() not in data and str(ROOT).encode() not in data
