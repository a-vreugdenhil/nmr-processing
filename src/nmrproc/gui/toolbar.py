"""The plot toolbar used by the 1D and 2D windows.

matplotlib's own Home button returns to the first view the toolbar remembered: the view on
screen the first time you zoomed or panned. After opening a saved session that is the session's
saved zoom, not the whole spectrum (reported by beta testers). Here Home always shows the full
spectrum, exactly like the window's own "full spectrum" action.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import ClassVar

from matplotlib.backends.backend_qtagg import NavigationToolbar2QT

HOME_TOOLTIP = "Show the full spectrum (zoom all the way out)"


class PlotToolbar(NavigationToolbar2QT):
    """Standard toolbar whose Home button calls ``show_full`` (the window's full view)."""

    toolitems: ClassVar = [
        (name, HOME_TOOLTIP, image, callback) if callback == "home"
        else (name, tooltip, image, callback)
        for name, tooltip, image, callback in NavigationToolbar2QT.toolitems
    ]

    def __init__(self, canvas, parent, show_full: Callable[[], None]):
        self._show_full = show_full
        super().__init__(canvas, parent)

    def home(self, *args):
        """Show the whole spectrum, whatever view the toolbar remembered first.

        The view before is kept in the toolbar's history, so Back still returns to it.
        """
        self.push_current()  # remember where we were (Back returns there)
        self._show_full()
        self.push_current()  # and the full view, so Back/Forward step between the two
        self.set_history_buttons()
