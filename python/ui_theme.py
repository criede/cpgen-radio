"""The GUI's look in one place: text and notice colours for light and dark, card-style group
boxes, form rows as wide as their content, the accent button.

Why no application style sheet: it would put every widget behind Qt's style-sheet style
(slower polish, native controls lost) - a codeplug tab has hundreds of widgets. And why no
drawing overrides in the application's proxy style: each one is a Python call per painted
control, waiting for the GIL (AGENTS.md, tab-switch rule). So only the few widgets that need
it are styled, each by itself.

Colours are looked up by role, never written into a widget's code: fixed greys and pastel
boxes were unreadable in the dark theme. style_text()/style_notice() remember their widget
and restyle it when the system switches between light and dark.
"""
from __future__ import annotations

import weakref
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSpinBox, QComboBox, QFormLayout, QGroupBox, QLabel, QProxyStyle, QPushButton,
    QSizePolicy, QStyle, QWidget,
)

#: Outer margin of a page and inner margin of a card.
PAGE_MARGIN = 12
#: Smallest width of a spin box or combo box in a form, so short ones still line up.
MIN_FIELD_WIDTH = 160

# role -> (light theme, dark theme); each at least 4.5:1 on that theme's window colour (WCAG AA).
_TEXT_COLORS = {
    "muted": ("#5a5a5a", "#b8b8b8"),
    "danger": ("#b3261e", "#ff8a80"),
    "warning": ("#8a4b00", "#ffb74d"),
    "success": ("#1a7f37", "#6fcf86"),
    "link": ("#1a56c4", "#82b1ff"),
}
# kind -> (background, border, text), light and dark.
_NOTICE_COLORS = {
    "warning": (("#fff4ce", "#e0c060", "#3b2f00"), ("#43390f", "#8a7430", "#ffe9a8")),
    "info": (("#eef4fb", "#9bb8d8", "#1b2a3a"), ("#1d2d3f", "#46678c", "#d6e6f7")),
}
# Row and cell backgrounds, light and dark, each readable under the theme's own text colour.
# The conflict tiers are a warm ramp red -> orange -> yellow: no green (it read as "fine"), and
# none close to "fused", the values the data fusion took over.
_TINTS = {
    "critical": ("#f5bcbc", "#642a2a"),
    "medium": ("#fcd6a8", "#5e4015"),
    "low": ("#fff4b8", "#4c4718"),
    "fused": ("#cfe2ff", "#1f3f63"),
    "not_delivered": ("#eeeeee", "#383838"),
}

_styled: "weakref.WeakKeyDictionary[QWidget, tuple[Any, ...]]" = weakref.WeakKeyDictionary()
_watching = False


def is_dark() -> bool:
    return QGuiApplication.palette().color(QPalette.ColorRole.Window).lightness() < 128


def color_name(role: str) -> str:
    return _TEXT_COLORS[role][is_dark()]


def color(role: str) -> QColor:
    return QColor(color_name(role))


def tint(role: str | None) -> QColor | None:
    """Background of a table row or cell; None for a role without one ("none")."""
    pair = _TINTS.get(role or "")
    return QColor(pair[is_dark()]) if pair else None


def tint_css(role: str) -> str:
    """The same background for rich text, with its text colour: a legend's text is not
    rebuilt when the system switches between light and dark."""
    return f"background-color: {_TINTS[role][is_dark()]}; color: {('#1b1b1b', '#f0f0f0')[is_dark()]}"


def _sheet(widget: QWidget, how: str, name: str, extra: str) -> str:
    if how == "text":
        return f"color: {color_name(name)}; {extra}"
    background, border, text = _NOTICE_COLORS[name][is_dark()]
    box = f"background: {background}; border: 1px solid {border}; border-radius: 4px; color: {text}; {extra}"
    if isinstance(widget, QLabel):
        return f"QLabel {{ {box} }}"
    # A frame: its labels are QFrames too and would each get their own box.
    return f"QFrame {{ {box} }} QLabel {{ border: none; background: transparent; color: {text}; }}"


def _restyle_all() -> None:
    for widget, how in list(_styled.items()):
        try:
            widget.setStyleSheet(_sheet(widget, *how))
        except RuntimeError:
            pass  # its C++ side is already gone


def _style(widget: QWidget, how: str, name: str, extra: str) -> None:
    global _watching
    if not _watching:
        # The application palette follows the scheme change, so look again after it.
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _scheme: QTimer.singleShot(0, _restyle_all))
        _watching = True
    _styled[widget] = (how, name, extra)
    widget.setStyleSheet(_sheet(widget, how, name, extra))


def style_text(widget: QWidget, role: str, extra: str = "") -> None:
    """Text colour by role ("muted" for hints, "warning", "danger"); `extra` is more CSS."""
    _style(widget, "text", role, extra)


def style_notice(widget: QWidget, kind: str, extra: str = "") -> None:
    """A boxed note ("info", "warning") - a QLabel, or a QFrame holding labels."""
    _style(widget, "notice", kind, extra + (" padding: 6px 8px;" if isinstance(widget, QLabel) else ""))


def style_primary(button: QPushButton) -> None:
    """The one main action of a window in the accent colour."""
    button.setFlat(False)
    button.setStyleSheet(
        "QPushButton { background: palette(highlight); color: palette(highlighted-text); font-weight: bold;"
        " border: 1px solid palette(highlight); border-radius: 4px; padding: 4px 12px; }"
        "QPushButton:hover { border-color: palette(window-text); }"
        "QPushButton:pressed { background: palette(dark); }"
        "QPushButton:focus { border: 2px solid palette(window-text); padding: 3px 11px; }"
        "QPushButton:disabled { background: palette(mid); border-color: palette(mid); }"
    )


class _CardStyle(QProxyStyle):
    """Set on group boxes only (a widget's style is not inherited by its children): the
    contents start below the title, inside the card."""

    def subControlRect(self, control, option, sub_control, widget=None) -> QRect:  # noqa: N802 - Qt override
        if (control == QStyle.ComplexControl.CC_GroupBox and isinstance(widget, CardGroupBox)
                and sub_control == QStyle.SubControl.SC_GroupBoxContents):
            return option.rect.adjusted(1, widget.header_height(), -1, -1)
        return super().subControlRect(control, option, sub_control, widget)  # pyright: ignore[reportArgumentType]  # stub: None is allowed


_card_style: _CardStyle | None = None


class CardGroupBox(QGroupBox):
    """A group box as a card: light fill, hairline border, bold title inside. The native frame
    is a hard black line through the title, and nested or folded boxes were mostly lines. A
    title's explanation - from the first " (" or " - " on - is drawn plain and muted, so the
    name stands out from it; what does not fit is elided (the full title is the tooltip then)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        global _card_style
        if _card_style is None:
            _card_style = _CardStyle()
        self.setStyle(_card_style)

    def _title_font(self) -> QFont:
        font = QFont(self.font())
        font.setBold(True)
        return font

    def header_height(self) -> int:
        if not QGroupBox.title(self):
            return 1
        return QFontMetrics(self._title_font()).height() + 14

    @staticmethod
    def split_title(title: str) -> tuple[str, str]:
        cuts = [at for at in (title.find(" ("), title.find(" - ")) if at > 0]
        at = min(cuts) if cuts else len(title)
        return title[:at], title[at:]

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        group = QPalette.ColorGroup.Active if self.isEnabled() else QPalette.ColorGroup.Disabled
        text = self.palette().color(group, QPalette.ColorRole.WindowText)
        border = QColor(self.palette().color(QPalette.ColorRole.WindowText))
        border.setAlpha(45)
        painter.setPen(QPen(border, 1))
        painter.setBrush(QColor(255, 255, 255, 10 if is_dark() else 130))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        name, rest = self.split_title(QGroupBox.title(self))
        if not name:
            return
        bold = QFontMetrics(self._title_font())
        plain = QFontMetrics(self.font())
        baseline = (self.header_height() + bold.ascent() - bold.descent()) / 2 + 1
        room = self.width() - 2 * PAGE_MARGIN
        shown = bold.elidedText(name, Qt.TextElideMode.ElideRight, room)
        painter.setPen(text)
        painter.setFont(self._title_font())
        painter.drawText(QPointF(PAGE_MARGIN, baseline), shown)
        if not rest:
            return
        used = bold.horizontalAdvance(shown)
        painter.setFont(self.font())
        painter.setPen(color("muted") if self.isEnabled() else text)
        painter.drawText(QPointF(PAGE_MARGIN + used, baseline),
                         plain.elidedText(rest, Qt.TextElideMode.ElideRight, max(0, room - used)))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        title = QGroupBox.title(self)
        needed = QFontMetrics(self._title_font()).horizontalAdvance(title) + 2 * PAGE_MARGIN
        if needed > self.width() and not self.toolTip():
            self.setToolTip(title)


class FormLayout(QFormLayout):
    """Form rows as wide as their content: a number or a short choice no longer stretches
    over the whole window with its arrows at the far right edge. Text fields, lists and rows
    of several widgets still use the full width."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

    def addRow(self, *args) -> None:  # noqa: N802 - Qt override
        field = args[-1]
        if isinstance(field, (QAbstractSpinBox, QComboBox)):
            if field.minimumWidth() == 0:
                field.setMinimumWidth(MIN_FIELD_WIDTH)
            if (isinstance(field, QComboBox)
                    and field.sizeAdjustPolicy() == QComboBox.SizeAdjustPolicy.AdjustToContentsOnFirstShow):
                # Filled later (lookups): the width has to follow the items.
                field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        elif isinstance(field, QWidget) and not isinstance(field, QAbstractButton):
            policy = field.sizePolicy()
            if policy.horizontalPolicy() == QSizePolicy.Policy.Preferred:
                policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
                field.setSizePolicy(policy)
        super().addRow(*args)
