"""Modern custom-painted rounded floating tray menu and submenus."""

from __future__ import annotations

import ctypes
import math
import time
from dataclasses import dataclass
from typing import Callable

import win32con
import win32gui
from PyQt6.QtCore import (
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
)
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
)
from PyQt6.QtWidgets import QWidget

from src.config import AppConfig, DebouncedConfigSaver
from src.ui_motion import (
    SPRING_POP,
    SPRING_SLIDE,
    SafeTriangleGuard,
    SpringPhysics,
    WormStretchSpring,
    clamp,
    draw_soft_shadow,
    ease_in_cubic,
    lerp,
    lerp_color,
)

_USER32 = ctypes.windll.user32
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02

SNOW_INTENSITY_LABELS: dict[str, str] = {
    "light": "小雪",
    "medium": "中雪",
    "heavy": "大雪",
    "blizzard": "暴风雪",
}
WIND_MODE_LABELS: dict[str, str] = {
    "none": "无风",
    "breeze": "微风",
    "strong": "强风",
    "gust": "阵风",
}
TREE_POSITION_LABELS: dict[str, str] = {
    "bottom_right": "右下角",
    "bottom_left": "左下角",
    "draggable": "自由拖拽",
}


@dataclass
class MenuEntry:
    """Single item or structural separator inside a floating menu card."""

    key: str
    label: str = ""
    kind: str = "action"  # "action" | "submenu" | "radio" | "toggle" | "separator" | "section_header"
    icon: str = ""
    label_getter: Callable[[], str] | None = None
    icon_getter: Callable[[], str] | None = None
    value_getter: Callable[[], str] | None = None
    checked_getter: Callable[[], bool] | None = None
    on_trigger: Callable[[], None] | None = None
    children: list[MenuEntry] | None = None
    close_on_click: bool = True
    danger: bool = False
    guarded: bool = False
    guard_label: str = ""

    def resolved_label(self) -> str:
        return self.label_getter() if self.label_getter is not None else self.label

    def resolved_icon(self) -> str:
        return self.icon_getter() if self.icon_getter is not None else self.icon

    def is_interactive(self) -> bool:
        return self.kind in ("action", "submenu", "radio", "toggle")


@dataclass(slots=True)
class _RowLayout:
    index: int
    entry: MenuEntry
    rect: QRectF


def compute_popup_pos(anchor: QPoint, card_size: QSize, avail: QRect, shadow_margin: int) -> QPoint:
    """Compute top-left widget position so visible card sits above `anchor` inside `avail`."""
    margin = 8
    max_x = max(avail.left() + margin, avail.right() - margin - card_size.width() + 1)
    max_y = max(avail.top() + margin, avail.bottom() - margin - card_size.height() + 1)

    desired_x = anchor.x() - card_size.width() // 2
    desired_y = anchor.y() - card_size.height() - 8

    card_x = max(avail.left() + margin, min(max_x, desired_x))
    card_y = max(avail.top() + margin, min(max_y, desired_y))
    return QPoint(card_x - shadow_margin, card_y - shadow_margin)


def compute_submenu_pos(
    parent_card_rect: QRect,
    row_global_top: int,
    sub_card_size: QSize,
    avail: QRect,
    shadow_margin: int,
    card_pad_y: int,
) -> QPoint:
    """Compute top-left widget position for submenu on right (or left fallback) within `avail`."""
    margin = 8
    gap = 4

    if parent_card_rect.right() + gap + sub_card_size.width() <= avail.right() - margin:
        desired_x = parent_card_rect.right() + 1 + gap
    else:
        desired_x = parent_card_rect.left() - gap - sub_card_size.width()

    max_x = max(avail.left() + margin, avail.right() - margin - sub_card_size.width() + 1)
    card_x = max(avail.left() + margin, min(max_x, desired_x))

    desired_y = row_global_top - card_pad_y
    max_y = max(avail.top() + margin, avail.bottom() - margin - sub_card_size.height() + 1)
    card_y = max(avail.top() + margin, min(max_y, desired_y))

    return QPoint(card_x - shadow_margin, card_y - shadow_margin)


def _draw_thin_icon(painter: QPainter, name: str, rect: QRectF, color: QColor) -> None:
    """Draw a crisp 15x15 thin-line minimalist vector icon centered inside `rect`."""
    if not name:
        return
    cx = rect.center().x()
    cy = rect.center().y()
    r = min(rect.width(), rect.height()) * 0.44

    painter.save()
    pen = QPen(color, 1.45)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if name == "pause":
        painter.drawLine(QPointF(cx - 2.6, cy - 4.2), QPointF(cx - 2.6, cy + 4.2))
        painter.drawLine(QPointF(cx + 2.6, cy - 4.2), QPointF(cx + 2.6, cy + 4.2))
    elif name == "play":
        tri = QPainterPath()
        tri.moveTo(QPointF(cx - 2.6, cy - 4.5))
        tri.lineTo(QPointF(cx + 4.4, cy))
        tri.lineTo(QPointF(cx - 2.6, cy + 4.5))
        tri.closeSubpath()
        painter.drawPath(tri)
    elif name == "snow":
        for k in range(3):
            ang = math.radians(k * 60.0)
            dx = math.sin(ang) * r
            dy = math.cos(ang) * r
            painter.drawLine(QPointF(cx - dx, cy - dy), QPointF(cx + dx, cy + dy))
        for k in range(6):
            ang = math.radians(k * 60.0)
            bx = cx + math.sin(ang) * (r * 0.62)
            by = cy - math.cos(ang) * (r * 0.62)
            left_a = ang - math.radians(48.0)
            right_a = ang + math.radians(48.0)
            blen = r * 0.28
            painter.drawLine(QPointF(bx, by), QPointF(bx + math.sin(left_a) * blen, by - math.cos(left_a) * blen))
            painter.drawLine(QPointF(bx, by), QPointF(bx + math.sin(right_a) * blen, by - math.cos(right_a) * blen))
    elif name == "wind":
        p1 = QPainterPath()
        p1.moveTo(QPointF(cx - 5.5, cy - 3.0))
        p1.lineTo(QPointF(cx + 2.5, cy - 3.0))
        p1.cubicTo(QPointF(cx + 5.2, cy - 3.0), QPointF(cx + 5.2, cy - 6.0), QPointF(cx + 2.4, cy - 6.0))
        painter.drawPath(p1)

        painter.drawLine(QPointF(cx - 6.0, cy + 0.3), QPointF(cx + 5.2, cy + 0.3))

        p3 = QPainterPath()
        p3.moveTo(QPointF(cx - 4.5, cy + 3.5))
        p3.lineTo(QPointF(cx + 1.8, cy + 3.5))
        p3.cubicTo(QPointF(cx + 4.2, cy + 3.5), QPointF(cx + 4.2, cy + 6.2), QPointF(cx + 1.6, cy + 6.2))
        painter.drawPath(p3)
    elif name == "decor":
        star = QPainterPath()
        star.moveTo(QPointF(cx - 1.0, cy - 5.6))
        star.quadTo(QPointF(cx - 1.0, cy - 0.8), QPointF(cx + 3.8, cy - 0.8))
        star.quadTo(QPointF(cx - 1.0, cy - 0.8), QPointF(cx - 1.0, cy + 4.0))
        star.quadTo(QPointF(cx - 1.0, cy - 0.8), QPointF(cx - 5.8, cy - 0.8))
        star.quadTo(QPointF(cx - 1.0, cy - 0.8), QPointF(cx - 1.0, cy - 5.6))
        painter.drawPath(star)
        painter.drawLine(QPointF(cx + 3.6, cy + 2.2), QPointF(cx + 3.6, cy + 5.2))
        painter.drawLine(QPointF(cx + 2.1, cy + 3.7), QPointF(cx + 5.1, cy + 3.7))
    elif name == "pin":
        pin = QPainterPath()
        pin.moveTo(QPointF(cx, cy + 6.0))
        pin.cubicTo(QPointF(cx - 4.8, cy + 1.4), QPointF(cx - 4.8, cy - 5.4), QPointF(cx, cy - 5.4))
        pin.cubicTo(QPointF(cx + 4.8, cy - 5.4), QPointF(cx + 4.8, cy + 1.4), QPointF(cx, cy + 6.0))
        painter.drawPath(pin)
        painter.drawEllipse(QPointF(cx, cy - 1.1), 1.7, 1.7)
    elif name == "interact":
        painter.drawLine(QPointF(cx - 4.8, cy + 4.8), QPointF(cx + 2.6, cy - 2.6))
        painter.drawLine(QPointF(cx + 3.8, cy - 5.8), QPointF(cx + 3.8, cy - 2.4))
        painter.drawLine(QPointF(cx + 2.1, cy - 4.1), QPointF(cx + 5.5, cy - 4.1))
        painter.drawEllipse(QPointF(cx - 3.6, cy - 3.4), 1.3, 1.3)
    elif name == "settings":
        painter.drawLine(QPointF(cx - 5.5, cy - 2.8), QPointF(cx + 5.5, cy - 2.8))
        painter.drawLine(QPointF(cx - 5.5, cy + 2.8), QPointF(cx + 5.5, cy + 2.8))
        painter.setBrush(QColor(255, 255, 255, 255))
        painter.drawEllipse(QPointF(cx - 1.8, cy - 2.8), 1.9, 1.9)
        painter.drawEllipse(QPointF(cx + 2.0, cy + 2.8), 1.9, 1.9)
    elif name == "exit":
        arc_rect = QRectF(cx - 4.8, cy - 4.4, 9.6, 9.6)
        painter.drawArc(arc_rect, 128 * 16, 284 * 16)
        painter.drawLine(QPointF(cx, cy - 5.6), QPointF(cx, cy - 0.6))
    elif name == "snooze":
        moon = QPainterPath()
        moon.moveTo(QPointF(cx + 1.2, cy - 5.4))
        moon.cubicTo(QPointF(cx - 4.8, cy - 4.2), QPointF(cx - 4.8, cy + 4.4), QPointF(cx + 1.6, cy + 5.2))
        moon.cubicTo(QPointF(cx - 1.4, cy + 3.0), QPointF(cx - 1.4, cy - 3.0), QPointF(cx + 1.2, cy - 5.4))
        painter.drawPath(moon)
        painter.drawPoint(QPointF(cx + 4.2, cy - 3.2))

    painter.restore()


class _FloatingMenuCard(QWidget):
    """Base frameless white rounded floating menu card with fixed canvas, spring pop, and sliding highlight."""

    SHADOW_MARGIN = 22
    CARD_RADIUS = 12.0
    CARD_PAD_Y = 7
    ROW_H = 34
    SEP_H = 11
    HEADER_H = 22
    MIN_CARD_W = 212
    CLOSE_DURATION = 0.14
    GUARD_ARM_DURATION = 3.5

    def __init__(
        self,
        entries: list[MenuEntry],
        min_width: int = 212,
        accept_focus: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        if not accept_focus:
            flags |= Qt.WindowType.WindowDoesNotAcceptFocus
        super().__init__(parent, flags)

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        if not accept_focus:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)

        self.MIN_CARD_W = max(168, int(min_width))
        self.entries: list[MenuEntry] = list(entries)
        self._rows: list[_RowLayout] = []
        self._card_rect: QRectF = QRectF()
        self._hovered_idx: int = -1
        self._highlighted_key: str | None = None
        self._has_icons: bool = False

        self._label_font = QFont("Microsoft YaHei UI", 9)
        self._label_font.setWeight(QFont.Weight.Normal)
        self._value_font = QFont("Microsoft YaHei UI", 8)
        self._header_font = QFont("Microsoft YaHei UI", 8)
        self._header_font.setWeight(QFont.Weight.Medium)

        # Canvas-space spring motion (never animates via resize()/move() during open/close)
        self._open_spring = SpringPhysics(1.0, 1.0, stiffness=SPRING_POP[0], damping=SPRING_POP[1])
        self._slide_in_dir: int = 0  # 0 = vertical root pop, +1/-1 = horizontal submenu slide
        self._closing: bool = False
        self._close_elapsed: float = 0.0

        # Smooth worm-stretch highlight tracking pill + vertical red bar
        self._hi_span = WormStretchSpring(0.0, float(self.ROW_H))
        self._hi_alpha_spring = SpringPhysics(0.0, 0.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1])
        self._armed_key: str | None = None
        self._armed_until: float = 0.0

        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._last_anim_tick = time.perf_counter()

        self.rebuild_layout()

    def _ensure_anim_running(self) -> None:
        if not self._anim_timer.isActive():
            self._last_anim_tick = time.perf_counter()
            self._anim_timer.start()

    def _active_highlight_row(self) -> _RowLayout | None:
        if 0 <= self._hovered_idx < len(self._rows):
            row = self._rows[self._hovered_idx]
            if row.entry.is_interactive():
                return row
        if self._highlighted_key is not None:
            for row in self._rows:
                if row.entry.key == self._highlighted_key and row.entry.is_interactive():
                    return row
        return None

    def _clear_armed(self) -> None:
        self._armed_key = None
        self._armed_until = 0.0

    def _is_armed(self, key: str, now: float | None = None) -> bool:
        if self._armed_key != key:
            return False
        t_now = time.monotonic() if now is None else now
        if t_now >= self._armed_until:
            self._clear_armed()
            return False
        return True

    def _check_guarded_click(self, entry: MenuEntry) -> bool:
        """Return True if guarded entry just entered armed confirmation (do not trigger yet)."""
        if not entry.guarded:
            self._clear_armed()
            return False
        now = time.monotonic()
        if self._is_armed(entry.key, now):
            self._clear_armed()
            return False
        self._armed_key = entry.key
        self._armed_until = now + self.GUARD_ARM_DURATION
        self._ensure_anim_running()
        self.update()
        return True

    def _sync_highlight_target(self, snap: bool = False) -> None:
        row = self._active_highlight_row()
        if row is None:
            if snap:
                self._hi_alpha_spring.snap(0.0)
            else:
                self._hi_alpha_spring.set_target(0.0)
                self._ensure_anim_running()
            return

        ty = row.rect.top()
        tb = row.rect.bottom()
        if snap or self._hi_alpha_spring.value < 0.05:
            self._hi_span.set_span(ty, tb, snap=True)
        else:
            self._hi_span.set_span(ty, tb, snap=False)

        if snap:
            self._hi_alpha_spring.snap(1.0)
        else:
            self._hi_alpha_spring.set_target(1.0)
            self._ensure_anim_running()

    def _on_anim_tick(self, dt_override: float | None = None) -> None:
        now = time.perf_counter()
        raw_dt = (now - self._last_anim_tick) if dt_override is None else float(dt_override)
        dt = clamp(raw_dt, 0.001, 0.05)
        self._last_anim_tick = now

        armed_active = False
        if self._armed_key is not None:
            if time.monotonic() >= self._armed_until:
                self._clear_armed()
            else:
                armed_active = True

        if self._closing:
            self._close_elapsed += dt
            if self._close_elapsed >= self.CLOSE_DURATION:
                self._closing = False
                self._clear_armed()
                self._anim_timer.stop()
                self.hide()
                return
        else:
            self._open_spring.step(dt)

        self._hi_span.step(dt)
        self._hi_alpha_spring.step(dt)

        self.update()

        settled = (
            not self._closing
            and not armed_active
            and self._open_spring.is_settled()
            and self._hi_span.is_settled()
            and self._hi_alpha_spring.is_settled()
        )
        if settled:
            self._anim_timer.stop()

    def set_entries(self, entries: list[MenuEntry], min_width: int | None = None) -> None:
        if min_width is not None:
            self.MIN_CARD_W = max(168, int(min_width))
        self.entries = list(entries)
        self._hovered_idx = -1
        self._highlighted_key = None
        self._hi_alpha_spring.snap(0.0)
        self.rebuild_layout()

    def rebuild_layout(self) -> None:
        fm_label = QFontMetrics(self._label_font)
        fm_val = QFontMetrics(self._value_font)
        fm_hdr = QFontMetrics(self._header_font)

        self._has_icons = any(bool(e.resolved_icon()) for e in self.entries if e.is_interactive())
        left_content_x = 42 if self._has_icons else 18

        max_row_w = self.MIN_CARD_W
        for entry in self.entries:
            if entry.kind == "separator":
                continue
            if entry.kind == "section_header":
                w = 18 + fm_hdr.horizontalAdvance(entry.resolved_label()) + 18
                max_row_w = max(max_row_w, w)
                continue
            label_w = fm_label.horizontalAdvance(entry.resolved_label())
            val_text = entry.value_getter() if entry.value_getter is not None else ""
            if entry.kind == "submenu":
                right_w = (fm_val.horizontalAdvance(val_text) + 18) if val_text else 18
            elif entry.kind in ("radio", "toggle"):
                right_w = 24
            else:
                right_w = (fm_val.horizontalAdvance(val_text) + 12) if val_text else 0
            gap = 18 if right_w > 0 else 8
            row_w = left_content_x + label_w + gap + right_w + 14
            max_row_w = max(max_row_w, row_w)

        card_w = int(max_row_w)
        y_cursor = float(self.SHADOW_MARGIN + self.CARD_PAD_Y)
        rows: list[_RowLayout] = []
        for idx, entry in enumerate(self.entries):
            if entry.kind == "separator":
                h = float(self.SEP_H)
            elif entry.kind == "section_header":
                h = float(self.HEADER_H)
            else:
                h = float(self.ROW_H)
            rows.append(_RowLayout(index=idx, entry=entry, rect=QRectF(float(self.SHADOW_MARGIN), y_cursor, float(card_w), h)))
            y_cursor += h

        card_h = int(y_cursor - self.SHADOW_MARGIN + self.CARD_PAD_Y)
        self._rows = rows
        self._card_rect = QRectF(float(self.SHADOW_MARGIN), float(self.SHADOW_MARGIN), float(card_w), float(card_h))
        self.setFixedSize(card_w + self.SHADOW_MARGIN * 2, card_h + self.SHADOW_MARGIN * 2)
        self.update()

    def card_size(self) -> QSize:
        return QSize(int(self._card_rect.width()), int(self._card_rect.height()))

    def visible_card_global_rect(self) -> QRect:
        tl = self.mapToGlobal(QPoint(int(self._card_rect.left()), int(self._card_rect.top())))
        return QRect(tl, self.card_size())

    def row_global_rect(self, index: int) -> QRect | None:
        if index < 0 or index >= len(self._rows):
            return None
        r = self._rows[index].rect
        tl = self.mapToGlobal(QPoint(int(r.left()), int(r.top())))
        return QRect(tl, QSize(int(r.width()), int(r.height())))

    def _row_index_at(self, local_pos: QPointF) -> int:
        if not self._card_rect.contains(local_pos):
            return -1
        for row in self._rows:
            if row.entry.is_interactive() and row.rect.contains(local_pos):
                return row.index
        return -1

    def assert_topmost(self) -> None:
        try:
            win32gui.SetWindowPos(
                int(self.winId()),
                win32con.HWND_TOPMOST,
                0,
                0,
                0,
                0,
                win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE,
            )
        except Exception:
            pass

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self.assert_topmost()

    def play_fade_in(self, animate: bool = True, slide_dir: int = 0) -> None:
        self._closing = False
        self._close_elapsed = 0.0
        self._slide_in_dir = int(slide_dir)
        self.setWindowOpacity(1.0)
        if not animate:
            self._open_spring.snap(1.0)
            self.update()
            return
        self._open_spring.snap(0.0)
        self._open_spring.set_target(1.0)
        self._ensure_anim_running()

    def play_close(self, animate: bool = True) -> None:
        self._clear_armed()
        if not animate:
            self._closing = False
            self._anim_timer.stop()
            if self.isVisible():
                self.hide()
            return
        if not self.isVisible() or self._closing:
            return
        self._closing = True
        self._close_elapsed = 0.0
        self._ensure_anim_running()

    def _handle_pointer_row(self, idx: int, global_pt: QPoint) -> None:
        if idx != self._hovered_idx:
            self._hovered_idx = idx
            self._sync_highlight_target(snap=False)
            self._on_hover_changed(idx)
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        idx = self._row_index_at(event.position())
        self._handle_pointer_row(idx, event.globalPosition().toPoint())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        if self._hovered_idx != -1:
            self._hovered_idx = -1
            self._sync_highlight_target(snap=False)
            self._on_hover_changed(-1)
            self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            idx = self._row_index_at(event.position())
            if idx >= 0:
                self._activate_row(idx)
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def _on_hover_changed(self, row_idx: int) -> None:
        pass

    def _activate_row(self, row_idx: int) -> None:
        pass

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        card = self._card_rect
        if self._closing:
            cp = ease_in_cubic(self._close_elapsed / self.CLOSE_DURATION)
            overall_alpha = clamp(1.0 - cp, 0.0, 1.0)
            pop_scale = lerp(1.0, 0.96, cp)
            dx_off = 0.0
            dy_off = 3.0 * cp
        else:
            op = self._open_spring.value
            overall_alpha = clamp(op * 1.15, 0.0, 1.0)
            pop_scale = lerp(0.94, 1.0, op)
            if self._slide_in_dir != 0:
                dx_off = -self._slide_in_dir * 6.0 * (1.0 - op)
                dy_off = 0.0
            else:
                dx_off = 0.0
                dy_off = 8.0 * (1.0 - op)

        if overall_alpha <= 0.01:
            painter.end()
            return

        painter.setOpacity(overall_alpha)
        pivot = card.center()
        painter.translate(pivot.x() + dx_off, pivot.y() + dy_off)
        painter.scale(pop_scale, pop_scale)
        painter.translate(-pivot)

        # Restrained multi-layer ambient shadow around floating rounded card
        draw_soft_shadow(painter, card, self.CARD_RADIUS, opacity_mult=overall_alpha, max_spread=14.0, y_offset=3.2)

        # Translucent pure-white card surface + crisp subtle border.
        painter.setPen(QPen(QColor(222, 230, 240, 220), 1.0))
        painter.setBrush(QColor(255, 255, 255, 246))
        painter.drawRoundedRect(card, self.CARD_RADIUS, self.CARD_RADIUS)

        # Silky worm-stretch highlight tracking pill + vertical red bar sliding smoothly across rows
        hi_a = clamp(self._hi_alpha_spring.value, 0.0, 1.0)
        hi_s, hi_e = self._hi_span.span
        hi_top = min(hi_s, hi_e)
        hi_bot = max(hi_s, hi_e)
        hi_h = max(18.0, hi_bot - hi_top)
        if hi_a > 0.02:
            hi_rect = QRectF(card.left() + 6.0, hi_top + 1.5, card.width() - 12.0, hi_h - 3.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 234, 237, int(242 * hi_a)))
            painter.drawRoundedRect(hi_rect, 8.0, 8.0)

            bar_h = clamp(hi_h * 0.54, 16.0, 26.0)
            bar_rect = QRectF(card.left() + 9.0, hi_rect.center().y() - bar_h * 0.5, 3.0, bar_h)
            painter.setBrush(QColor(232, 68, 84, int(255 * hi_a)))
            painter.drawRoundedRect(bar_rect, 1.5, 1.5)

        left_content_x = card.left() + (42.0 if self._has_icons else 18.0)
        now_mono = time.monotonic()

        for row in self._rows:
            entry = row.entry
            r = row.rect

            if entry.kind == "separator":
                y_mid = round(r.center().y()) + 0.5
                painter.setPen(QPen(QColor(226, 232, 240, 195), 1.0))
                painter.drawLine(QPointF(card.left() + 14.0, y_mid), QPointF(card.right() - 14.0, y_mid))
                continue

            if entry.kind == "section_header":
                painter.setFont(self._header_font)
                painter.setPen(QColor(148, 163, 184, 240))
                painter.drawText(
                    QRectF(card.left() + 18.0, r.top() + 2.0, r.width() - 32.0, r.height() - 2.0),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    entry.resolved_label(),
                )
                continue

            is_row_armed = entry.guarded and self._is_armed(entry.key, now_mono)
            if is_row_armed:
                rem = clamp((self._armed_until - now_mono) / self.GUARD_ARM_DURATION, 0.0, 1.0)
                arm_rect = QRectF(card.left() + 6.0, r.top() + 1.5, card.width() - 12.0, r.height() - 3.0)
                painter.setPen(QPen(QColor(240, 100, 114, 190), 1.0))
                painter.setBrush(QColor(255, 224, 228, 244))
                painter.drawRoundedRect(arm_rect, 8.0, 8.0)

                prog_w = max(0.0, (arm_rect.width() - 12.0) * rem)
                if prog_w > 1.0:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(232, 68, 84, 225))
                    painter.drawRoundedRect(
                        QRectF(arm_rect.left() + 6.0, arm_rect.bottom() - 3.2, prog_w, 2.2),
                        1.1,
                        1.1,
                    )

            overlap = clamp(1.0 - abs(hi_top - r.top()) / max(1.0, r.height() * 0.85), 0.0, 1.0) * hi_a

            if is_row_armed:
                base_fg = QColor(200, 30, 50)
                icon_col = QColor(220, 42, 62)
            else:
                fg_cold = QColor(185, 48, 62) if entry.danger else QColor(30, 41, 59)
                fg_hot = QColor(200, 30, 50) if entry.danger else QColor(220, 48, 66)
                base_fg = lerp_color(fg_cold, fg_hot, overlap)

                ic_cold = QColor(195, 58, 72) if entry.danger else QColor(71, 85, 105)
                ic_hot = QColor(228, 62, 78)
                icon_col = lerp_color(ic_cold, ic_hot, overlap)

            icon_name = entry.resolved_icon()
            if icon_name:
                icon_rect = QRectF(card.left() + 18.0, r.center().y() - 8.0, 16.0, 16.0)
                _draw_thin_icon(painter, icon_name, icon_rect, icon_col)

            # Label text
            painter.setFont(self._label_font)
            painter.setPen(base_fg)
            val_str = entry.value_getter() if entry.value_getter is not None else ""
            if is_row_armed:
                display_label = entry.guard_label or "再次点击确认"
                right_reserve = 16.0
            else:
                display_label = entry.resolved_label()
                if entry.kind == "submenu":
                    right_reserve = (
                        QFontMetrics(self._value_font).horizontalAdvance(val_str) + 32.0 if val_str else 28.0
                    )
                elif entry.kind in ("radio", "toggle"):
                    right_reserve = 32.0
                elif val_str:
                    right_reserve = QFontMetrics(self._value_font).horizontalAdvance(val_str) + 24.0
                else:
                    right_reserve = 16.0
            label_rect = QRectF(left_content_x, r.top(), max(20.0, r.right() - right_reserve - left_content_x), r.height())
            painter.drawText(
                label_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                display_label,
            )

            # Right side: value + chevron OR checkmark
            if entry.kind == "submenu":
                val_str = entry.value_getter() if entry.value_getter is not None else ""
                if val_str:
                    painter.setFont(self._value_font)
                    painter.setPen(lerp_color(QColor(100, 116, 139), QColor(216, 78, 92), overlap))
                    painter.drawText(
                        QRectF(card.left() + 80.0, r.top(), card.right() - 28.0 - (card.left() + 80.0), r.height()),
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                        val_str,
                    )
                chev_pen = QPen(lerp_color(QColor(148, 163, 184), QColor(224, 72, 88), overlap), 1.45)
                chev_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                chev_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(chev_pen)
                cx = card.right() - 18.0
                cy = r.center().y()
                painter.drawLine(QPointF(cx - 2.5, cy - 3.6), QPointF(cx + 1.5, cy))
                painter.drawLine(QPointF(cx + 1.5, cy), QPointF(cx - 2.5, cy + 3.6))

            elif entry.kind in ("radio", "toggle"):
                checked = bool(entry.checked_getter()) if entry.checked_getter is not None else False
                if checked:
                    chk_pen = QPen(QColor(228, 66, 82), 1.9)
                    chk_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    chk_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.setPen(chk_pen)
                    cx = card.right() - 21.0
                    cy = r.center().y()
                    chk_path = QPainterPath()
                    chk_path.moveTo(QPointF(cx - 4.2, cy + 0.2))
                    chk_path.lineTo(QPointF(cx - 1.2, cy + 3.3))
                    chk_path.lineTo(QPointF(cx + 4.8, cy - 3.2))
                    painter.drawPath(chk_path)
                elif entry.kind == "toggle":
                    painter.setPen(QPen(QColor(203, 213, 225, 165), 1.1))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    box_x = card.right() - 26.0
                    box_y = r.center().y() - 5.5
                    painter.drawRoundedRect(QRectF(box_x, box_y, 11.0, 11.0), 3.0, 3.0)

            elif entry.value_getter is not None:
                val_str = entry.value_getter()
                if val_str:
                    painter.setFont(self._value_font)
                    painter.setPen(lerp_color(QColor(148, 163, 184), QColor(216, 78, 92), overlap))
                    painter.drawText(
                        QRectF(card.left() + 80.0, r.top(), card.right() - 16.0 - (card.left() + 80.0), r.height()),
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                        val_str,
                    )

        painter.end()


class ModernSubMenu(_FloatingMenuCard):
    """Floating secondary submenu owned by ModernTrayMenu."""

    def __init__(self, root_menu: ModernTrayMenu) -> None:
        super().__init__(entries=[], min_width=176, accept_focus=False, parent=None)
        self._root_menu = root_menu

    def _on_hover_changed(self, row_idx: int) -> None:
        if row_idx >= 0:
            self._root_menu._cancel_submenu_close()

    def _activate_row(self, row_idx: int) -> None:
        if row_idx < 0 or row_idx >= len(self._rows):
            return
        entry = self._rows[row_idx].entry
        if self._check_guarded_click(entry):
            return
        if entry.on_trigger is not None:
            entry.on_trigger()
        self.update()
        self._root_menu.update()
        if entry.close_on_click:
            self._root_menu.close_all()
        else:
            self._root_menu.rebuild_layout()


class ModernTrayMenu(_FloatingMenuCard):
    """Custom modern white rounded tray popup menu with smooth secondary submenus."""

    def __init__(
        self,
        cfg: AppConfig,
        overlay: object,
        saver: DebouncedConfigSaver,
        on_quit: Callable[[], None],
        pomodoro_widget: object | None = None,
        on_open_snooze: Callable[[], None] | None = None,
        on_open_hotkeys: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        self.cfg = cfg
        self.overlay = overlay
        self.saver = saver
        self.on_quit = on_quit
        self.pomodoro_widget = pomodoro_widget
        self.on_open_snooze = on_open_snooze
        self.on_open_hotkeys = on_open_hotkeys

        entries = self._build_entries()
        super().__init__(entries=entries, min_width=232, accept_focus=True, parent=parent)

        self._submenu = ModernSubMenu(self)
        self._active_submenu_key: str | None = None

        self._submenu_open_timer = QTimer(self)
        self._submenu_open_timer.setSingleShot(True)
        self._submenu_open_timer.setInterval(60)
        self._submenu_open_timer.timeout.connect(self._open_pending_submenu)
        self._pending_submenu_row: int | None = None

        self._submenu_close_timer = QTimer(self)
        self._submenu_close_timer.setSingleShot(True)
        self._submenu_close_timer.setInterval(170)
        self._submenu_close_timer.timeout.connect(self._close_submenu_if_unhovered)

        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setInterval(28)
        self._dismiss_timer.timeout.connect(self._poll_click_outside)
        self._safe_tri = SafeTriangleGuard(max_samples=6)
        self._deferred_hover_idx: int = -1
        self._safe_tri_timer = QTimer(self)
        self._safe_tri_timer.setSingleShot(True)
        self._safe_tri_timer.setInterval(310)
        self._safe_tri_timer.timeout.connect(self._commit_deferred_hover)
        self._opened_at: float = 0.0
        self._wait_button_release: bool = False
        self._prev_buttons_down: bool = False
        self._has_hovered_any: bool = False

    def _mutate(self, updater: Callable[[], None], close_menu: bool = False) -> None:
        updater()
        self.saver.schedule()
        self.rebuild_layout()
        self._submenu.update()
        if close_menu:
            self.close_all()

    def _build_entries(self) -> list[MenuEntry]:
        cfg = self.cfg
        ov = self.overlay

        snow_children = [
            MenuEntry(
                key=f"snow_{code}",
                label=label,
                kind="radio",
                checked_getter=lambda c=code: cfg.snow_intensity == c,
                on_trigger=lambda c=code: self._mutate(
                    lambda: (setattr(cfg, "snow_intensity", c), ov.set_snow_intensity(c))
                ),
                close_on_click=True,
            )
            for code, label in (
                ("light", "小雪"),
                ("medium", "中雪"),
                ("heavy", "大雪"),
                ("blizzard", "暴风雪"),
            )
        ]

        wind_children = [
            MenuEntry(
                key=f"wind_{code}",
                label=label,
                kind="radio",
                checked_getter=lambda c=code: cfg.wind_mode == c,
                on_trigger=lambda c=code: self._mutate(
                    lambda: (setattr(cfg, "wind_mode", c), ov.set_wind_mode(c))
                ),
                close_on_click=True,
            )
            for code, label in (
                ("none", "无风"),
                ("breeze", "微风"),
                ("strong", "强风"),
                ("gust", "阵风"),
            )
        ]

        decor_children = [
            MenuEntry(
                key="decor_lights",
                label="任务栏灯串",
                kind="toggle",
                checked_getter=lambda: cfg.show_taskbar_lights,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "show_taskbar_lights", not cfg.show_taskbar_lights),
                        ov.set_show_taskbar_lights(cfg.show_taskbar_lights),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="decor_taskbar_snow",
                label="任务栏积雪",
                kind="toggle",
                checked_getter=lambda: cfg.show_taskbar_snow,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "show_taskbar_snow", not cfg.show_taskbar_snow),
                        ov.set_show_taskbar_snow(cfg.show_taskbar_snow),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="decor_tree",
                label="圣诞树",
                kind="toggle",
                checked_getter=lambda: cfg.show_tree,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "show_tree", not cfg.show_tree),
                        ov.set_show_tree(cfg.show_tree),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="decor_snowman",
                label="雪人",
                kind="toggle",
                checked_getter=lambda: cfg.show_snowman,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "show_snowman", not cfg.show_snowman),
                        ov.set_show_snowman(cfg.show_snowman),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="decor_icicles",
                label="窗角冰凌",
                kind="toggle",
                checked_getter=lambda: cfg.show_window_icicles,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "show_window_icicles", not cfg.show_window_icicles),
                        ov.set_show_window_icicles(cfg.show_window_icicles),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="decor_pomodoro",
                label="番茄钟挂件",
                kind="toggle",
                checked_getter=lambda: cfg.show_pomodoro_widget,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "show_pomodoro_widget", not cfg.show_pomodoro_widget),
                        ov.set_show_pomodoro_widget(cfg.show_pomodoro_widget),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="decor_sleigh",
                label="整点驯鹿雪橇",
                kind="toggle",
                checked_getter=lambda: cfg.sleigh_easter_egg_enabled,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "sleigh_easter_egg_enabled", not cfg.sleigh_easter_egg_enabled),
                        ov.set_show_sleigh(cfg.sleigh_easter_egg_enabled),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="decor_frost",
                label="闲置边角霜花",
                kind="toggle",
                checked_getter=lambda: cfg.corner_frost_enabled,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "corner_frost_enabled", not cfg.corner_frost_enabled),
                        ov.set_show_corner_frost(cfg.corner_frost_enabled),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(key="sep_size", kind="separator"),
            MenuEntry(key="hdr_size", label="圣诞树大小", kind="section_header"),
            MenuEntry(
                key="tree_size_160",
                label="小 (160px)",
                kind="radio",
                checked_getter=lambda: cfg.tree_height == 160,
                on_trigger=lambda: self._mutate(lambda: (setattr(cfg, "tree_height", 160), ov.set_tree_height(160))),
                close_on_click=False,
            ),
            MenuEntry(
                key="tree_size_200",
                label="中 (200px)",
                kind="radio",
                checked_getter=lambda: cfg.tree_height == 200,
                on_trigger=lambda: self._mutate(lambda: (setattr(cfg, "tree_height", 200), ov.set_tree_height(200))),
                close_on_click=False,
            ),
            MenuEntry(
                key="tree_size_250",
                label="大 (250px)",
                kind="radio",
                checked_getter=lambda: cfg.tree_height == 250,
                on_trigger=lambda: self._mutate(lambda: (setattr(cfg, "tree_height", 250), ov.set_tree_height(250))),
                close_on_click=False,
            ),
            MenuEntry(key="sep_light", kind="separator"),
            MenuEntry(key="hdr_light", label="圣诞树灯效", kind="section_header"),
            MenuEntry(
                key="tree_light_warm",
                label="暖金微呼吸",
                kind="radio",
                checked_getter=lambda: cfg.tree_light_mode == "warm_gold",
                on_trigger=lambda: self._mutate(
                    lambda: (setattr(cfg, "tree_light_mode", "warm_gold"), ov.set_tree_light_mode("warm_gold"))
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="tree_light_multi",
                label="节日彩灯微呼吸",
                kind="radio",
                checked_getter=lambda: cfg.tree_light_mode == "festive_multi",
                on_trigger=lambda: self._mutate(
                    lambda: (setattr(cfg, "tree_light_mode", "festive_multi"), ov.set_tree_light_mode("festive_multi"))
                ),
                close_on_click=False,
            ),
        ]

        pos_children = [
            MenuEntry(
                key=f"pos_{code}",
                label=label,
                kind="radio",
                checked_getter=lambda c=code: cfg.tree_position_mode == c,
                on_trigger=lambda c=code: self._mutate(
                    lambda: (setattr(cfg, "tree_position_mode", c), ov.set_tree_position_mode(c))
                ),
                close_on_click=True,
            )
            for code, label in (
                ("bottom_right", "右下角"),
                ("bottom_left", "左下角"),
                ("draggable", "允许自由拖拽"),
            )
        ]

        def _open_pomo_label() -> str:
            pw = self.pomodoro_widget
            if pw is not None and hasattr(pw, "is_expanded") and pw.is_expanded():
                return "收起番茄钟设置"
            return "打开番茄钟"

        def _open_pomo_val() -> str:
            pomo = ov.interaction.pomodoro
            if pomo.state in ("running", "paused"):
                return pomo.formatted_time()
            return "自定义时长"

        def _trigger_open_pomo() -> None:
            cfg.show_pomodoro_widget = True
            self.saver.schedule()
            pw = self.pomodoro_widget
            if pw is not None and hasattr(pw, "toggle_expanded"):
                ov.set_show_pomodoro_widget(True)
                pw.toggle_expanded()
            else:
                ov.open_pomodoro_widget()

        def _pomodoro_label() -> str:
            pomo = ov.interaction.pomodoro
            if pomo.state == "running":
                return f"暂停专注 ({pomo.formatted_time()})"
            if pomo.state == "paused":
                return f"继续专注 ({pomo.formatted_time()})"
            mins = cfg.pomodoro_minutes
            m_txt = f"{int(mins)}" if abs(mins - round(mins)) < 1e-3 else f"{mins:g}"
            return f"开启 {m_txt} 分钟专注"

        def _gift_clear_val() -> str:
            cnt = len(ov.interaction.gift_manager.gifts)
            return f"{cnt}" if cnt > 0 else ""

        def _trigger_open_tab(tab_key: str) -> None:
            cfg.show_pomodoro_widget = True
            self.saver.schedule()
            ov.open_pomodoro_widget(tab_key=tab_key)

        interact_children = [
            MenuEntry(
                key="interact_show_pomo",
                label="显示番茄钟",
                kind="toggle",
                checked_getter=lambda: cfg.show_pomodoro_widget,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "show_pomodoro_widget", not cfg.show_pomodoro_widget),
                        ov.set_show_pomodoro_widget(cfg.show_pomodoro_widget),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="interact_open_pomo",
                kind="action",
                label_getter=_open_pomo_label,
                value_getter=_open_pomo_val,
                on_trigger=_trigger_open_pomo,
                close_on_click=True,
            ),
            MenuEntry(
                key="interact_pomodoro",
                kind="action",
                label_getter=_pomodoro_label,
                on_trigger=ov.toggle_pomodoro,
                close_on_click=True,
            ),
            MenuEntry(
                key="interact_soundscape",
                label="环境白噪音混音",
                kind="action",
                value_getter=lambda: (
                    "3轨"
                    if any(v > 0.01 for v in (cfg.ambient_fireplace, cfg.ambient_wind, cfg.ambient_musicbox))
                    else "静音"
                ),
                on_trigger=lambda: _trigger_open_tab("sound"),
                close_on_click=True,
            ),
            MenuEntry(
                key="interact_journal",
                label="冬日手账与回忆",
                kind="action",
                value_getter=lambda: f"{cfg.focus_sessions_completed}次" if cfg.focus_sessions_completed > 0 else "",
                on_trigger=lambda: _trigger_open_tab("journal"),
                close_on_click=True,
            ),
            MenuEntry(key="sep_interact", kind="separator"),
            MenuEntry(
                key="interact_snowman",
                label="开始滚雪球堆雪人",
                kind="action",
                on_trigger=ov.start_snowman_builder,
                close_on_click=True,
            ),
            MenuEntry(
                key="interact_shake",
                label="摇晃圣诞树抖雪",
                kind="action",
                on_trigger=ov.trigger_tree_shake,
                close_on_click=True,
            ),
            MenuEntry(
                key="interact_fly_sleigh",
                label="立即放飞驯鹿雪橇",
                kind="action",
                on_trigger=ov.trigger_sleigh_flyby,
                close_on_click=True,
            ),
            MenuEntry(
                key="interact_clear",
                label="清除全部积雪",
                kind="action",
                guarded=True,
                guard_label="再点确认清除积雪",
                on_trigger=ov.clear_all_snow,
                close_on_click=True,
            ),
            MenuEntry(
                key="interact_clear_gifts",
                label="一键清理礼盒",
                kind="action",
                guarded=True,
                guard_label="再点确认清理礼盒",
                value_getter=_gift_clear_val,
                on_trigger=ov.clear_all_gifts,
                close_on_click=True,
            ),
        ]

        settings_children = [
            MenuEntry(
                key="set_window_snow",
                label="窗口积雪联动",
                kind="toggle",
                checked_getter=lambda: cfg.window_snow_enabled,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "window_snow_enabled", not cfg.window_snow_enabled),
                        ov.set_window_snow_enabled(cfg.window_snow_enabled),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="set_mouse_sweep",
                label="鼠标扫雪",
                kind="toggle",
                checked_getter=lambda: cfg.mouse_sweep_enabled,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "mouse_sweep_enabled", not cfg.mouse_sweep_enabled),
                        ov.set_mouse_sweep_enabled(cfg.mouse_sweep_enabled),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="set_sound",
                label="交互音效",
                kind="toggle",
                checked_getter=lambda: cfg.sound_enabled,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "sound_enabled", not cfg.sound_enabled),
                        ov.set_sound_enabled(cfg.sound_enabled),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="set_auto_hide_fs",
                label="全屏时自动隐藏",
                kind="toggle",
                checked_getter=lambda: cfg.auto_hide_fullscreen,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "auto_hide_fullscreen", not cfg.auto_hide_fullscreen),
                        ov.set_auto_hide_fullscreen(cfg.auto_hide_fullscreen),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="set_alt_ghost",
                label="Alt 靠近树体微透",
                kind="toggle",
                checked_getter=lambda: cfg.alt_ghost_tree_enabled,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "alt_ghost_tree_enabled", not cfg.alt_ghost_tree_enabled),
                        ov.set_alt_ghost_tree_enabled(cfg.alt_ghost_tree_enabled),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="set_daylight_auto",
                label="昼夜自然光效",
                kind="toggle",
                checked_getter=lambda: cfg.day_night_auto,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "day_night_auto", not cfg.day_night_auto),
                        ov.set_daylight_auto(cfg.day_night_auto),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="set_debug",
                label="调试窗口红线",
                kind="toggle",
                checked_getter=lambda: cfg.debug_mode,
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "debug_mode", not cfg.debug_mode),
                        ov.set_debug_mode(cfg.debug_mode),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="set_hotkeys",
                label="自定义快捷键...",
                kind="action",
                value_getter=lambda: cfg.hotkey_snowman,
                on_trigger=lambda: self.on_open_hotkeys() if self.on_open_hotkeys is not None else None,
                close_on_click=True,
            ),
            MenuEntry(key="sep_power", kind="separator"),
            MenuEntry(key="hdr_power", label="电源策略", kind="section_header"),
            MenuEntry(
                key="power_auto",
                label="自动随电源节能（默认）",
                kind="radio",
                checked_getter=lambda: cfg.power_mode == "auto",
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "power_mode", "auto"),
                        setattr(cfg, "power_save_mode", False),
                        ov.set_power_mode("auto"),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="power_performance",
                label="始终流畅",
                kind="radio",
                checked_getter=lambda: cfg.power_mode == "performance",
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "power_mode", "performance"),
                        setattr(cfg, "power_save_mode", False),
                        ov.set_power_mode("performance"),
                    )
                ),
                close_on_click=False,
            ),
            MenuEntry(
                key="power_eco",
                label="始终节能",
                kind="radio",
                checked_getter=lambda: cfg.power_mode == "eco",
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "power_mode", "eco"),
                        setattr(cfg, "power_save_mode", True),
                        ov.set_power_mode("eco"),
                    )
                ),
                close_on_click=False,
            ),
        ]

        def _decor_count_label() -> str:
            active = sum(
                1
                for flag in (
                    cfg.show_taskbar_lights,
                    cfg.show_taskbar_snow,
                    cfg.show_tree,
                    cfg.show_snowman,
                    cfg.show_window_icicles,
                    cfg.show_pomodoro_widget,
                    cfg.sleigh_easter_egg_enabled,
                    cfg.corner_frost_enabled,
                )
                if flag
            )
            return f"{active}/8"

        def _snooze_label() -> str:
            if hasattr(ov, "is_snoozed") and ov.is_snoozed():
                mins = max(1, int(round(ov.snooze_remaining_seconds() / 60.0)))
                return f"恢复下雪（余 {mins} 分钟）"
            return "稍后恢复免打扰..."

        def _snooze_value() -> str:
            if hasattr(ov, "is_snoozed") and ov.is_snoozed():
                return "立即恢复"
            return ""

        def _trigger_snooze() -> None:
            if hasattr(ov, "is_snoozed") and ov.is_snoozed():
                ov.cancel_snooze()
            elif self.on_open_snooze is not None:
                self.on_open_snooze()

        return [
            MenuEntry(
                key="toggle_pause",
                kind="action",
                label_getter=lambda: "继续下雪" if cfg.snow_paused else "暂停下雪",
                icon_getter=lambda: "play" if cfg.snow_paused else "pause",
                value_getter=lambda: "已暂停" if cfg.snow_paused else "",
                on_trigger=lambda: self._mutate(
                    lambda: (
                        setattr(cfg, "snow_paused", not cfg.snow_paused),
                        ov.set_snow_paused(cfg.snow_paused),
                    ),
                    close_menu=True,
                ),
                close_on_click=True,
            ),
            MenuEntry(
                key="snooze_picker",
                kind="action",
                icon="snooze",
                label_getter=_snooze_label,
                value_getter=_snooze_value,
                on_trigger=_trigger_snooze,
                close_on_click=True,
            ),
            MenuEntry(key="sep_top", kind="separator"),
            MenuEntry(
                key="snow_intensity",
                label="雪量",
                kind="submenu",
                icon="snow",
                value_getter=lambda: SNOW_INTENSITY_LABELS.get(cfg.snow_intensity, "中雪"),
                children=snow_children,
            ),
            MenuEntry(
                key="wind_mode",
                label="风力",
                kind="submenu",
                icon="wind",
                value_getter=lambda: WIND_MODE_LABELS.get(cfg.wind_mode, "微风"),
                children=wind_children,
            ),
            MenuEntry(key="sep_mid", kind="separator"),
            MenuEntry(
                key="decorations",
                label="桌面装饰",
                kind="submenu",
                icon="decor",
                value_getter=_decor_count_label,
                children=decor_children,
            ),
            MenuEntry(
                key="tree_position",
                label="圣诞树位置",
                kind="submenu",
                icon="pin",
                value_getter=lambda: TREE_POSITION_LABELS.get(cfg.tree_position_mode, "右下角"),
                children=pos_children,
            ),
            MenuEntry(key="sep_ops", kind="separator"),
            MenuEntry(
                key="interactions",
                label="互动",
                kind="submenu",
                icon="interact",
                children=interact_children,
            ),
            MenuEntry(
                key="settings",
                label="设置",
                kind="submenu",
                icon="settings",
                children=settings_children,
            ),
            MenuEntry(key="sep_quit", kind="separator"),
            MenuEntry(
                key="quit",
                label="退出",
                kind="action",
                icon="exit",
                danger=True,
                on_trigger=self.on_quit,
                close_on_click=True,
            ),
        ]

    def _screen_available_rect(self, pt: QPoint | None = None) -> QRect:
        screen = QGuiApplication.screenAt(pt) if pt is not None else None
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return QRect(0, 0, 1920, 1032)
        return screen.availableGeometry()

    def popup_at(self, anchor: QPoint, animate: bool = True) -> None:
        """Show the rounded tray menu anchored cleanly above `anchor` inside available screen."""
        self.close_submenu(animate=False)
        self.rebuild_layout()
        self._hovered_idx = -1
        self._highlighted_key = None
        self._sync_highlight_target(snap=True)

        avail = self._screen_available_rect(anchor)
        top_left = compute_popup_pos(anchor, self.card_size(), avail, self.SHADOW_MARGIN)
        self.move(top_left)
        self.show()
        self.assert_topmost()
        self.activateWindow()
        self.setFocus()
        self.play_fade_in(animate=animate, slide_dir=0)

        self._opened_at = time.monotonic()
        self._has_hovered_any = False
        self._deferred_hover_idx = -1
        self._safe_tri_timer.stop()
        self._safe_tri.reset()
        self._clear_armed()
        down_now = bool((_USER32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) or (_USER32.GetAsyncKeyState(VK_RBUTTON) & 0x8000))
        self._wait_button_release = down_now
        self._prev_buttons_down = down_now
        self._dismiss_timer.start()

    def is_any_visible(self) -> bool:
        return (self.isVisible() and not self._closing) or (
            self._submenu.isVisible() and not self._submenu._closing
        )

    def close_submenu(self, animate: bool = False) -> None:
        self._submenu_open_timer.stop()
        self._pending_submenu_row = None
        self._submenu_close_timer.stop()
        self._safe_tri_timer.stop()
        self._deferred_hover_idx = -1
        self._safe_tri.reset()
        self._active_submenu_key = None
        self._highlighted_key = None
        if self._submenu.isVisible():
            self._submenu.play_close(animate=animate)
        self._sync_highlight_target(snap=False)
        self.update()

    def close_all(self, animate: bool = True) -> None:
        self._dismiss_timer.stop()
        self._submenu_open_timer.stop()
        self._pending_submenu_row = None
        self.close_submenu(animate=animate)
        self._hovered_idx = -1
        self._sync_highlight_target(snap=False)
        if self.isVisible():
            self.play_close(animate=animate)

    def _cancel_submenu_close(self) -> None:
        self._submenu_close_timer.stop()

    def _close_submenu_if_unhovered(self) -> None:
        cur = QCursor.pos()
        if self._submenu.isVisible() and self._submenu.visible_card_global_rect().adjusted(-12, -8, 12, 8).contains(cur):
            return
        if self._hovered_idx >= 0 and self._rows[self._hovered_idx].entry.key == self._active_submenu_key:
            return
        self.close_submenu(animate=True)

    def refresh_display(self) -> None:
        """Refresh labels, values, and checkmarks if visible."""
        if self.isVisible():
            self.rebuild_layout()
        if self._submenu.isVisible():
            self._submenu.update()

    def _open_pending_submenu(self) -> None:
        if self._pending_submenu_row is not None and not self._closing:
            idx = self._pending_submenu_row
            self._pending_submenu_row = None
            self._open_submenu_for_row(idx, animate=True)

    def _open_submenu_for_row(self, row_idx: int, animate: bool = True) -> None:
        if row_idx < 0 or row_idx >= len(self._rows):
            return
        row = self._rows[row_idx]
        entry = row.entry
        if entry.kind != "submenu" or not entry.children:
            return

        self._submenu_open_timer.stop()
        self._pending_submenu_row = None
        self._submenu_close_timer.stop()
        if self._active_submenu_key == entry.key and self._submenu.isVisible() and not self._submenu._closing:
            return

        sub_w = 218 if entry.key in ("settings", "interactions") else 184
        self._submenu.set_entries(entry.children, min_width=sub_w)
        parent_card = self.visible_card_global_rect()
        row_rect = self.row_global_rect(row_idx)
        row_top = row_rect.top() if row_rect is not None else parent_card.top()
        avail = self._screen_available_rect(parent_card.center())

        pos = compute_submenu_pos(
            parent_card,
            row_top,
            self._submenu.card_size(),
            avail,
            self._submenu.SHADOW_MARGIN,
            self._submenu.CARD_PAD_Y,
        )
        sub_card_left = pos.x() + self._submenu.SHADOW_MARGIN
        slide_dir = 1 if sub_card_left >= parent_card.center().x() else -1
        self._submenu.move(pos)
        self._active_submenu_key = entry.key
        self._highlighted_key = entry.key
        self._sync_highlight_target(snap=(not animate))
        self._submenu.show()
        self._submenu.assert_topmost()
        self._submenu.play_fade_in(animate=animate, slide_dir=slide_dir)
        self.update()

    def open_submenu_by_key(self, key: str, animate: bool = False) -> bool:
        """Programmatically hover and open the submenu matching `key` (used for testing)."""
        for row in self._rows:
            if row.entry.key == key and row.entry.kind == "submenu":
                self._hovered_idx = row.index
                self._has_hovered_any = False
                self._sync_highlight_target(snap=(not animate))
                self._open_submenu_for_row(row.index, animate=animate)
                return True
        return False

    def _on_hover_changed(self, row_idx: int) -> None:
        self._submenu_open_timer.stop()
        self._pending_submenu_row = None
        if row_idx < 0:
            if self._submenu.isVisible():
                self._submenu_close_timer.start()
            return
        entry = self._rows[row_idx].entry
        if entry.kind == "submenu":
            if self._active_submenu_key == entry.key and self._submenu.isVisible() and not self._submenu._closing:
                self._submenu_close_timer.stop()
            else:
                self._pending_submenu_row = row_idx
                self._submenu_open_timer.start()
        elif self._submenu.isVisible():
            self._submenu_close_timer.start()

    def _activate_row(self, row_idx: int) -> None:
        if row_idx < 0 or row_idx >= len(self._rows):
            return
        entry = self._rows[row_idx].entry
        if entry.kind == "submenu":
            self._open_submenu_for_row(row_idx, animate=True)
            return
        if self._check_guarded_click(entry):
            return
        if entry.on_trigger is not None:
            entry.on_trigger()
        if entry.close_on_click:
            self.close_all(animate=True)
        else:
            self.rebuild_layout()

    def _should_hold_for_safe_triangle(self, idx: int, cur: QPoint, now: float) -> bool:
        if not (self._submenu.isVisible() and not self._submenu._closing):
            return False
        if self._active_submenu_key is None:
            return False
        active_idx = -1
        for row in self._rows:
            if row.entry.key == self._active_submenu_key:
                active_idx = row.index
                break
        if idx == active_idx:
            return False
        sub_g = self._submenu.visible_card_global_rect()
        return self._safe_tri.should_hold(
            float(cur.x()),
            float(cur.y()),
            float(sub_g.left()),
            float(sub_g.top()),
            float(sub_g.right()),
            float(sub_g.bottom()),
            now,
            max_hold=0.30,
        )

    def _commit_deferred_hover(self) -> None:
        self._safe_tri_timer.stop()
        if not self.isVisible() or self._closing:
            self._deferred_hover_idx = -1
            return
        cur = QCursor.pos()
        if self._submenu.isVisible() and self._submenu.visible_card_global_rect().contains(cur):
            self._deferred_hover_idx = -1
            return
        target_idx = self._deferred_hover_idx
        self._deferred_hover_idx = -1
        if self.visible_card_global_rect().contains(cur):
            fresh_idx = self._row_index_at(QPointF(self.mapFromGlobal(cur)))
            if fresh_idx >= 0:
                target_idx = fresh_idx
        if target_idx >= 0 and target_idx != self._hovered_idx:
            self._hovered_idx = target_idx
            self._sync_highlight_target(snap=False)
            self._on_hover_changed(target_idx)
            self.update()

    def _handle_pointer_row(self, idx: int, global_pt: QPoint) -> None:
        now = time.monotonic()
        self._safe_tri.record(float(global_pt.x()), float(global_pt.y()), now)
        if self._should_hold_for_safe_triangle(idx, global_pt, now):
            self._deferred_hover_idx = idx
            if not self._safe_tri_timer.isActive():
                self._safe_tri_timer.start()
            self._submenu_close_timer.stop()
            return
        self._deferred_hover_idx = -1
        self._safe_tri_timer.stop()
        super()._handle_pointer_row(idx, global_pt)

    def _sync_hover_from_cursor(self, cur: QPoint) -> None:
        if self._closing:
            return
        now = time.monotonic()
        self._safe_tri.record(float(cur.x()), float(cur.y()), now)

        in_root_card = self.visible_card_global_rect().contains(cur)
        in_sub_card = (
            self._submenu.isVisible()
            and not self._submenu._closing
            and self._submenu.visible_card_global_rect().contains(cur)
        )

        if in_root_card:
            self._has_hovered_any = True
            local_pt = QPointF(self.mapFromGlobal(cur))
            idx = self._row_index_at(local_pt)
            if self._should_hold_for_safe_triangle(idx, cur, now):
                self._deferred_hover_idx = idx
                if not self._safe_tri_timer.isActive():
                    self._safe_tri_timer.start()
                self._submenu_close_timer.stop()
                return
            self._deferred_hover_idx = -1
            self._safe_tri_timer.stop()
            if idx != self._hovered_idx:
                self._hovered_idx = idx
                self._sync_highlight_target(snap=False)
                self._on_hover_changed(idx)
                self.update()
            if self._submenu._hovered_idx != -1:
                self._submenu._hovered_idx = -1
                self._submenu._sync_highlight_target(snap=False)
                self._submenu.update()
            return

        if in_sub_card:
            self._has_hovered_any = True
            self._deferred_hover_idx = -1
            self._safe_tri_timer.stop()
            self._safe_tri.reset()
            if self._hovered_idx != -1:
                self._hovered_idx = -1
                self._sync_highlight_target(snap=False)
                self.update()
            self._cancel_submenu_close()
            sub_local = QPointF(self._submenu.mapFromGlobal(cur))
            sub_idx = self._submenu._row_index_at(sub_local)
            if sub_idx != self._submenu._hovered_idx:
                self._submenu._hovered_idx = sub_idx
                self._submenu._sync_highlight_target(snap=False)
                self._submenu.update()
            return

        if not self._has_hovered_any:
            return

        self._deferred_hover_idx = -1
        self._safe_tri_timer.stop()
        if self._hovered_idx != -1:
            self._hovered_idx = -1
            self._sync_highlight_target(snap=False)
            self.update()
        if self._submenu.isVisible() and self._submenu._hovered_idx != -1:
            self._submenu._hovered_idx = -1
            self._submenu._sync_highlight_target(snap=False)
            self._submenu.update()
        if self._submenu.isVisible() and not self._submenu._closing and not self._submenu_close_timer.isActive():
            if not self._submenu.visible_card_global_rect().adjusted(-12, -8, 12, 8).contains(cur):
                self._submenu_close_timer.start()

    def _poll_click_outside(self) -> None:
        if not self.isVisible():
            self._dismiss_timer.stop()
            return

        cur = QCursor.pos()
        self._sync_hover_from_cursor(cur)

        down_now = bool((_USER32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) or (_USER32.GetAsyncKeyState(VK_RBUTTON) & 0x8000))
        if self._wait_button_release:
            if not down_now:
                self._wait_button_release = False
            self._prev_buttons_down = down_now
            return

        if (time.monotonic() - self._opened_at) < 0.14:
            self._prev_buttons_down = down_now
            return

        clicked = down_now and not self._prev_buttons_down
        self._prev_buttons_down = down_now
        if not clicked:
            return

        in_root = self.visible_card_global_rect().contains(cur)
        in_sub = self._submenu.isVisible() and self._submenu.visible_card_global_rect().contains(cur)
        if not in_root and not in_sub:
            self.close_all()

    @staticmethod
    def _step_card_selection(card: _FloatingMenuCard, delta: int) -> None:
        valid = [row.index for row in card._rows if row.entry.is_interactive()]
        if not valid:
            return
        if card._hovered_idx in valid:
            pos = valid.index(card._hovered_idx)
            nxt = valid[(pos + delta) % len(valid)]
        else:
            nxt = valid[0] if delta > 0 else valid[-1]
        card._hovered_idx = nxt
        card._sync_highlight_target(snap=False)
        card.update()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        key = event.key()
        sub_active = self._submenu.isVisible() and not self._submenu._closing
        active_card: _FloatingMenuCard = self._submenu if sub_active else self

        if key == Qt.Key.Key_Up:
            self._step_card_selection(active_card, -1)
            event.accept()
            return
        if key == Qt.Key.Key_Down:
            self._step_card_selection(active_card, 1)
            event.accept()
            return
        if key == Qt.Key.Key_Right and not sub_active and self._hovered_idx >= 0:
            row = self._rows[self._hovered_idx]
            if row.entry.kind == "submenu":
                self._open_submenu_for_row(self._hovered_idx, animate=True)
                self._step_card_selection(self._submenu, 1)
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if sub_active:
                if self._submenu._hovered_idx >= 0:
                    self._submenu._activate_row(self._submenu._hovered_idx)
            elif self._hovered_idx >= 0:
                was_sub = self._rows[self._hovered_idx].entry.kind == "submenu"
                self._activate_row(self._hovered_idx)
                if was_sub and self._submenu.isVisible():
                    self._step_card_selection(self._submenu, 1)
            event.accept()
            return
        if key == Qt.Key.Key_Left and sub_active:
            parent_key = self._active_submenu_key
            self.close_submenu(animate=True)
            if parent_key is not None:
                for row in self._rows:
                    if row.entry.key == parent_key:
                        self._hovered_idx = row.index
                        self._sync_highlight_target(snap=False)
                        break
            event.accept()
            return
        if key == Qt.Key.Key_Escape:
            if sub_active:
                parent_key = self._active_submenu_key
                self.close_submenu(animate=True)
                if parent_key is not None:
                    for row in self._rows:
                        if row.entry.key == parent_key:
                            self._hovered_idx = row.index
                            self._sync_highlight_target(snap=False)
                            break
            else:
                self.close_all()
            event.accept()
            return
        super().keyPressEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        if self._submenu.isVisible() and self._deferred_hover_idx < 0:
            cur = QCursor.pos()
            if self._should_hold_for_safe_triangle(-1, cur, time.monotonic()):
                self._submenu_close_timer.start()
                QWidget.leaveEvent(self, event)
                return
        self._hovered_idx = -1
        self._sync_highlight_target(snap=False)
        if self._submenu.isVisible():
            self._submenu_close_timer.start()
        self.update()
        QWidget.leaveEvent(self, event)

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._dismiss_timer.stop()
        self._submenu_open_timer.stop()
        self._safe_tri_timer.stop()
        self._deferred_hover_idx = -1
        self._safe_tri.reset()
        self._clear_armed()
        self._pending_submenu_row = None
        self.close_submenu(animate=False)
        super().hideEvent(event)

    def get_geometry_info(self) -> dict[str, object]:
        """Return visible card coordinates and containment checks against screen availableGeometry."""
        avail = self._screen_available_rect()
        root_rect = self.visible_card_global_rect() if self.isVisible() else QRect()
        sub_rect = self._submenu.visible_card_global_rect() if self._submenu.isVisible() else QRect()
        root_inside = avail.contains(root_rect) if self.isVisible() else True
        sub_inside = avail.contains(sub_rect) if self._submenu.isVisible() else True
        return {
            "root_visible": self.isVisible(),
            "root_card_rect": [root_rect.x(), root_rect.y(), root_rect.width(), root_rect.height()],
            "submenu_visible": self._submenu.isVisible(),
            "submenu_key": self._active_submenu_key,
            "submenu_card_rect": [sub_rect.x(), sub_rect.y(), sub_rect.width(), sub_rect.height()],
            "available_rect": [avail.x(), avail.y(), avail.width(), avail.height()],
            "root_inside_available": root_inside,
            "submenu_inside_available": sub_inside,
            "fully_inside_available_screen": bool(root_inside and sub_inside),
            "highlight_y": round(self._hi_span.span[0], 2),
            "open_progress": round(self._open_spring.value, 3),
            "closing": self._closing,
            "armed_key": self._armed_key,
            "submenu_armed_key": self._submenu._armed_key,
        }


class GiftContextMenu(_FloatingMenuCard):
    """Compact rounded popup card shown on right-clicking a single gift box."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(entries=[], min_width=148, accept_focus=True, parent=parent)
        self._dismiss_timer = QTimer(self)
        self._dismiss_timer.setInterval(28)
        self._dismiss_timer.timeout.connect(self._poll_dismiss)
        self._opened_at: float = 0.0
        self._wait_release: bool = False
        self._prev_buttons_down: bool = False

    def popup_at(self, anchor: QPoint, on_remove: Callable[[], None]) -> None:
        self.set_entries(
            [
                MenuEntry(
                    key="remove_gift",
                    label="收起此礼盒",
                    kind="action",
                    danger=True,
                    on_trigger=on_remove,
                    close_on_click=True,
                )
            ],
            min_width=148,
        )
        self._sync_highlight_target(snap=True)
        screen = QGuiApplication.screenAt(anchor) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1032)
        self.move(compute_popup_pos(anchor, self.card_size(), avail, self.SHADOW_MARGIN))
        self.show()
        self.assert_topmost()
        self.activateWindow()
        self.play_fade_in(animate=True, slide_dir=0)

        self._opened_at = time.monotonic()
        down_now = bool((_USER32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) or (_USER32.GetAsyncKeyState(VK_RBUTTON) & 0x8000))
        self._wait_release = down_now
        self._prev_buttons_down = down_now
        self._dismiss_timer.start()

    def _activate_row(self, row_idx: int) -> None:
        if 0 <= row_idx < len(self._rows):
            entry = self._rows[row_idx].entry
            if entry.on_trigger is not None:
                entry.on_trigger()
        self.close_menu(animate=True)

    def close_menu(self, animate: bool = False) -> None:
        self._dismiss_timer.stop()
        self._hovered_idx = -1
        self._sync_highlight_target(snap=(not animate))
        if self.isVisible():
            self.play_close(animate=animate)

    def _poll_dismiss(self) -> None:
        if not self.isVisible() or self._closing:
            self._dismiss_timer.stop()
            return
        cur = QCursor.pos()
        if self.visible_card_global_rect().contains(cur):
            idx = self._row_index_at(QPointF(self.mapFromGlobal(cur)))
            if idx != self._hovered_idx:
                self._hovered_idx = idx
                self._sync_highlight_target(snap=False)
                self.update()
        elif self._hovered_idx != -1:
            self._hovered_idx = -1
            self._sync_highlight_target(snap=False)
            self.update()

        down_now = bool((_USER32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) or (_USER32.GetAsyncKeyState(VK_RBUTTON) & 0x8000))
        if self._wait_release:
            if not down_now:
                self._wait_release = False
            self._prev_buttons_down = down_now
            return
        if (time.monotonic() - self._opened_at) < 0.14:
            self._prev_buttons_down = down_now
            return
        clicked = down_now and not self._prev_buttons_down
        self._prev_buttons_down = down_now
        if clicked and not self.visible_card_global_rect().contains(cur):
            self.close_menu(animate=True)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        if event.key() == Qt.Key.Key_Escape:
            self.close_menu(animate=True)
            event.accept()
            return
        super().keyPressEvent(event)

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._dismiss_timer.stop()
        super().hideEvent(event)
