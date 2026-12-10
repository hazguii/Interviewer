"""Small layout helpers shared by the tabs."""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QFormLayout, QSizePolicy


def grow_form(form: QFormLayout) -> QFormLayout:
    """On macOS, form fields keep their minimum width by default (tiny boxes): let them fill the row."""
    form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    form.setRowWrapPolicy(QFormLayout.DontWrapRows)
    return form


def wide_combo(min_chars: int = 30) -> QComboBox:
    """A drop-down that uses the available width and is never shrunk below `min_chars` characters."""
    combo = QComboBox()
    combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(min_chars)
    combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    combo.setMinimumHeight(28)
    return combo


# --- dark mode ------------------------------------------------------------------------------------
# Colours in the code are written for a light background; in dark mode they are swapped for lighter
# versions so that text stays readable.
_DARK = {"#2e7d32": "#66bb6a", "#c62828": "#ef5350", "#1565c0": "#64b5f6", "#e65100": "#ffb74d",
         "#6a1b9a": "#ce93d8", "#333": "#e0e0e0", "#444": "#cfcfcf", "#555": "#bdbdbd", "#666": "#b0b0b0",
         "#888": "#9e9e9e", "#9e9e9e": "#8a8a8a"}


def is_dark() -> bool:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance()
    if app is None:
        return False
    try:
        return app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:
        return app.palette().window().color().lightness() < 128


def theme(css: str) -> str:
    """Returns `css` (or one colour) with colours adapted to dark mode when it is on."""
    if not is_dark():
        return css
    import re
    return re.sub(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", lambda m: _DARK.get(m.group(0).lower(), m.group(0)), css)
