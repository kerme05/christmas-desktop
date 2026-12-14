"""DawnUI 07·16 Hotkey Recorder floating dialog for customizable Win32 global hotkeys."""

from __future__ import annotations

from dataclasses import dataclass
import time

import win32con
import win32gui
from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPen,
)
from PyQt6.QtWidgets import QWidget

from src.config import AppConfig
from src.ui_motion import (
    SPRING_POP,
    SPRING_PRESS,
    SPRING_SQUASH,
    SpringPhysics,
    clamp,
    draw_soft_shadow,
    ease_in_cubic,
    lerp,
)

HOTKEY_DEFAULTS: dict[str, str] = {
    "hotkey_snowman": "Ctrl+Shift+S",
    "hotkey_debug": "Ctrl+Shift+D",
    "hotkey_pomodoro": "Ctrl+Shift+P",
}

_SLOT_SPECS: tuple[tuple[str, str, str], ...] = (
    ("hotkey_snowman", "滚雪球堆雪人", "Ctrl+Shift+S"),
    ("hotkey_debug", "调试窗口红线", "Ctrl+Shift+D"),
    ("hotkey_pomodoro", "显示 / 隐藏番茄钟", "Ctrl+Shift+P"),
)

_MODIFIER_ORDER: tuple[str, ...] = ("Ctrl", "Alt", "Shift")

_SPECIAL_KEY_NAMES: dict[int, str] = {
    int(Qt.Key.Key_Space): "Space",
    int(Qt.Key.Key_Tab): "Tab",
    int(Qt.Key.Key_Home): "Home",
    int(Qt.Key.Key_End): "End",
    int(Qt.Key.Key_Insert): "Insert",
    int(Qt.Key.Key_Delete): "Delete",
    int(Qt.Key.Key_PageUp): "PgUp",
    int(Qt.Key.Key_PageDown): "PgDn",
    int(Qt.Key.Key_Up): "Up",
    int(Qt.Key.Key_Down): "Down",
    int(Qt.Key.Key_Left): "Left",
    int(Qt.Key.Key_Right): "Right",
    int(Qt.Key.Key_Plus): "Plus",
    int(Qt.Key.Key_Minus): "Minus",
    int(Qt.Key.Key_BracketLeft): "[",
    int(Qt.Key.Key_BracketRight): "]",
    int(Qt.Key.Key_Semicolon): ";",
    int(Qt.Key.Key_Comma): ",",
    int(Qt.Key.Key_Period): ".",
    int(Qt.Key.Key_Slash): "/",
    int(Qt.Key.Key_Backslash): "\\",
    int(Qt.Key.Key_QuoteLeft): "`",
}


def qt_key_name(key: int) -> str | None:
    """Convert Qt key enum value into canonical hotkey cap label (or None for modifiers)."""
    if key in (
        int(Qt.Key.Key_Control),
        int(Qt.Key.Key_Shift),
        int(Qt.Key.Key_Alt),
        int(Qt.Key.Key_Meta),
        int(Qt.Key.Key_unknown),
    ):
        return None
    if int(Qt.Key.Key_A) <= key <= int(Qt.Key.Key_Z):
        return chr(ord("A") + (key - int(Qt.Key.Key_A)))
    if int(Qt.Key.Key_0) <= key <= int(Qt.Key.Key_9):
        return chr(ord("0") + (key - int(Qt.Key.Key_0)))
    if int(Qt.Key.Key_F1) <= key <= int(Qt.Key.Key_F12):
        return f"F{key - int(Qt.Key.Key_F1) + 1}"
    return _SPECIAL_KEY_NAMES.get(key)


def qt_modifiers_list(mods: Qt.KeyboardModifier) -> list[str]:
    out: list[str] = []
    if mods & Qt.KeyboardModifier.ControlModifier:
        out.append("Ctrl")
    if mods & Qt.KeyboardModifier.AltModifier:
        out.append("Alt")
    if mods & Qt.KeyboardModifier.ShiftModifier:
        out.append("Shift")
    return out


def format_hotkey_combo(mods: list[str] | set[str], main_key: str) -> str:
    ordered_mods = [m for m in _MODIFIER_ORDER if m in mods]
    return "+".join([*ordered_mods, main_key]) if main_key else "+".join(ordered_mods)


@dataclass(slots=True)
class ValidationResult:
    ok: bool
    combo: str
    message: str
    clash_slot: str | None = None


class HotkeyRecorderDialog(QWidget):
    """Floating DawnUI 07·16 hotkey recorder: sunk live keycaps, release-commit & clash guard."""

    CANVAS_W = 356
    CANVAS_H = 304
    CARD_MARGIN = 18.0
    CARD_RADIUS = 16.0
    CLOSE_DURATION = 0.14

    hotkeys_changed = pyqtSignal(dict)
    closed = pyqtSignal()

    def __init__(self, cfg: AppConfig, parent: QWidget | None = None) -> None:
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        super().__init__(parent, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setFixedSize(self.CANVAS_W, self.CANVAS_H)

        self.cfg = cfg
        self._recording_slot: str | None = None
        self._held_mods: set[str] = set()
        self._held_key: str | None = None
        self._cand_mods: set[str] = set()
        self._cand_key: str | None = None

        self._status_msg: str = "点击右侧热键框后按组合键，全部松开自动保存"
        self._status_is_error: bool = False
        self._clash_slot: str | None = None
        self._saved_flash_slot: str | None = None
        self._saved_flash_until: float = 0.0

        self._hover_target: str | None = None
        self._pressed_target: str | None = None
        self._closing: bool = False
        self._close_elapsed: float = 0.0

        self._open_sp = SpringPhysics(0.0, 0.0, stiffness=SPRING_POP[0], damping=SPRING_POP[1])
        self._shake_sp = SpringPhysics(0.0, 0.0, stiffness=SPRING_SQUASH[0], damping=SPRING_SQUASH[1])
        self._btn_scales: dict[str, SpringPhysics] = {
            "reset_defaults": SpringPhysics(1.0, 1.0, stiffness=SPRING_PRESS[0], damping=SPRING_PRESS[1]),
            "done": SpringPhysics(1.0, 1.0, stiffness=SPRING_PRESS[0], damping=SPRING_PRESS[1]),
            "close": SpringPhysics(1.0, 1.0, stiffness=SPRING_PRESS[0], damping=SPRING_PRESS[1]),
        }

        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._on_tick)
        self._last_tick = time.perf_counter()

    def current_bindings(self) -> dict[str, str]:
        return {slot: str(getattr(self.cfg, slot, default)) for slot, _, default in _SLOT_SPECS}

    @staticmethod
    def validate_candidate(
        mods: list[str] | set[str],
        main_key: str,
        bindings: dict[str, str],
        target_slot: str,
    ) -> ValidationResult:
        """Validate combo modifiers and cross-slot uniqueness (DawnUI 07·16)."""
        if not main_key:
            return ValidationResult(False, "", "请按下一个主键（如字母、数字或 F1–F12）")
        is_fn = main_key.startswith("F") and main_key[1:].isdigit()
        mod_set = set(mods)
        if not is_fn and (not mod_set or mod_set == {"Shift"}):
            return ValidationResult(False, "", "请配合 Ctrl 或 Alt 修饰键使用")

        combo = format_hotkey_combo(mod_set, main_key)
        for slot, label, _ in _SLOT_SPECS:
            if slot == target_slot:
                continue
            if bindings.get(slot, "").lower() == combo.lower():
                return ValidationResult(False, combo, f"冲突：已被「{label}」占用", clash_slot=slot)

        return ValidationResult(True, combo, f"✓ 已保存 {combo}")

    def begin_recording(self, slot: str) -> None:
        if slot not in HOTKEY_DEFAULTS:
            return
        self._recording_slot = slot
        self._held_mods.clear()
        self._held_key = None
        self._cand_mods.clear()
        self._cand_key = None
        self._clash_slot = None
        self._status_is_error = False
        self._status_msg = "请按住修饰键与主键，全部松开保存（Backspace 清空 / Esc 取消）"
        self.setFocus()
        self._ensure_ticking()
        self.update()

    def clear_slot(self, slot: str) -> None:
        if slot not in HOTKEY_DEFAULTS:
            return
        setattr(self.cfg, slot, "")
        self._recording_slot = None
        self._held_mods.clear()
        self._held_key = None
        self._clash_slot = None
        self._status_is_error = False
        self._status_msg = "已清空该快捷键"
        self.hotkeys_changed.emit(self.current_bindings())
        self.update()

    def reset_defaults(self) -> None:
        for slot, default in HOTKEY_DEFAULTS.items():
            setattr(self.cfg, slot, default)
        self._recording_slot = None
        self._held_mods.clear()
        self._held_key = None
        self._clash_slot = None
        self._status_is_error = False
        self._status_msg = "✓ 已恢复默认快捷键"
        self.hotkeys_changed.emit(self.current_bindings())
        self.update()

    def _finalize_candidate(self) -> None:
        slot = self._recording_slot
        if slot is None or self._cand_key is None:
            return
        res = self.validate_candidate(self._cand_mods, self._cand_key, self.current_bindings(), slot)
        self._cand_mods.clear()
        self._cand_key = None
        if not res.ok:
            self._status_is_error = True
            self._status_msg = res.message
            self._clash_slot = res.clash_slot
            self._shake_sp.impulse(6.5)
            self._ensure_ticking()
            self.update()
            return

        setattr(self.cfg, slot, res.combo)
        self._recording_slot = None
        self._clash_slot = None
        self._status_is_error = False
        self._status_msg = res.message
        self._saved_flash_slot = slot
        self._saved_flash_until = time.monotonic() + 0.9
        self.hotkeys_changed.emit(self.current_bindings())
        self._ensure_ticking()
        self.update()

    def _card_rect(self) -> QRectF:
        m = self.CARD_MARGIN
        return QRectF(m, m, self.CANVAS_W - m * 2.0, self.CANVAS_H - m * 2.0)

    def _layout(self) -> dict[str, QRectF]:
        card = self._card_rect()
        ix = card.left() + 18.0
        iw = card.width() - 36.0
        rects: dict[str, QRectF] = {
            "close": QRectF(card.right() - 34.0, card.top() + 12.0, 22.0, 22.0),
            "reset_defaults": QRectF(ix, card.bottom() - 44.0, 108.0, 32.0),
            "done": QRectF(ix + 116.0, card.bottom() - 44.0, iw - 116.0, 32.0),
        }
        for idx, (slot, _, _) in enumerate(_SLOT_SPECS):
            ry = card.top() + 50.0 + idx * 46.0
            rects[f"row_{slot}"] = QRectF(ix, ry, iw, 38.0)
            rects[f"well_{slot}"] = QRectF(ix + 112.0, ry + 3.0, iw - 112.0, 32.0)
        return rects

    def _hit_test(self, pos: QPointF) -> str | None:
        layout = self._layout()
        for k in ("close", "reset_defaults", "done"):
            if layout[k].adjusted(-2.0, -2.0, 2.0, 2.0).contains(pos):
                return k
        for slot, _, _ in _SLOT_SPECS:
            if layout[f"well_{slot}"].contains(pos) or layout[f"row_{slot}"].contains(pos):
                return f"slot_{slot}"
        return None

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

    def popup_at(self, anchor: QPoint | None = None, animate: bool = True) -> None:
        pt = anchor if anchor is not None else QPoint(960, 540)
        screen = QGuiApplication.screenAt(pt) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1032)
        cx = max(avail.left() + self.CANVAS_W // 2 + 8, min(avail.right() - self.CANVAS_W // 2 - 8, pt.x()))
        cy = max(avail.top() + self.CANVAS_H + 8, min(avail.bottom() - 8, pt.y()))
        self.move(int(cx - self.CANVAS_W * 0.5), int(cy - self.CANVAS_H))

        self._recording_slot = None
        self._held_mods.clear()
        self._held_key = None
        self._clash_slot = None
        self._status_is_error = False
        self._status_msg = "点击右侧热键框后按组合键，全部松开自动保存"
        self._closing = False
        self._close_elapsed = 0.0
        if animate:
            self._open_sp.snap(0.0)
            self._open_sp.set_target(1.0)
        else:
            self._open_sp.snap(1.0)
        self.show()
        self.assert_topmost()
        self.activateWindow()
        self.setFocus()
        self._ensure_ticking()
        self.update()

    def close_dialog(self, animate: bool = True) -> None:
        self._recording_slot = None
        self._held_mods.clear()
        self._held_key = None
        if not animate or not self.isVisible():
            self._closing = False
            self._anim_timer.stop()
            self.hide()
            self.closed.emit()
            return
        if self._closing:
            return
        self._closing = True
        self._close_elapsed = 0.0
        self._ensure_ticking()

    def _ensure_ticking(self) -> None:
        if not self._anim_timer.isActive():
            self._last_tick = time.perf_counter()
            self._anim_timer.start()

    def _on_tick(self) -> None:
        now = time.perf_counter()
        dt = clamp(now - self._last_tick, 0.001, 0.05)
        self._last_tick = now

        if self._closing:
            self._close_elapsed += dt
            if self._close_elapsed >= self.CLOSE_DURATION:
                self._closing = False
                self._anim_timer.stop()
                self.hide()
                self.closed.emit()
                return
        else:
            self._open_sp.step(dt)

        self._shake_sp.step(dt)
        for sp in self._btn_scales.values():
            sp.step(dt)

        if self._saved_flash_slot is not None and time.monotonic() >= self._saved_flash_until:
            self._saved_flash_slot = None

        self.update()
        if (
            not self._closing
            and self._recording_slot is None
            and self._saved_flash_slot is None
            and self._open_sp.is_settled()
            and self._shake_sp.is_settled()
            and all(sp.is_settled() for sp in self._btn_scales.values())
        ):
            self._anim_timer.stop()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        hit = self._hit_test(event.position())
        self._pressed_target = hit
        if hit in self._btn_scales:
            self._btn_scales[hit].set_target(0.95)
        self._ensure_ticking()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        hit = self._hit_test(event.position())
        if hit != self._hover_target:
            self._hover_target = hit
            self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return
        for sp in self._btn_scales.values():
            sp.set_target(1.0)
        pressed = self._pressed_target
        self._pressed_target = None
        rel = self._hit_test(event.position())
        if pressed is not None and rel == pressed:
            if rel in ("close", "done"):
                self.close_dialog(animate=True)
            elif rel == "reset_defaults":
                self.reset_defaults()
            elif rel.startswith("slot_"):
                slot = rel.replace("slot_", "", 1)
                self.begin_recording(slot)
        self._ensure_ticking()
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        k = event.key()
        if self._recording_slot is None:
            if k == Qt.Key.Key_Escape:
                self.close_dialog(animate=True)
                event.accept()
                return
            super().keyPressEvent(event)
            return

        if k == Qt.Key.Key_Escape:
            self._recording_slot = None
            self._held_mods.clear()
            self._held_key = None
            self._cand_mods.clear()
            self._cand_key = None
            self._clash_slot = None
            self._status_is_error = False
            self._status_msg = "已取消录制"
            self.update()
            event.accept()
            return

        if k in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete) and not event.modifiers():
            self.clear_slot(self._recording_slot)
            event.accept()
            return

        if event.isAutoRepeat():
            event.accept()
            return

        mods = set(qt_modifiers_list(event.modifiers()))
        if k == int(Qt.Key.Key_Control):
            mods.add("Ctrl")
        elif k == int(Qt.Key.Key_Alt):
            mods.add("Alt")
        elif k == int(Qt.Key.Key_Shift):
            mods.add("Shift")

        self._held_mods = mods
        kname = qt_key_name(k)
        if kname is not None:
            self._held_key = kname
            self._cand_mods = set(mods)
            self._cand_key = kname
        self.update()
        event.accept()

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        if self._recording_slot is None:
            super().keyReleaseEvent(event)
            return
        if event.isAutoRepeat():
            event.accept()
            return

        k = event.key()
        mods = set(qt_modifiers_list(event.modifiers()))
        if k == int(Qt.Key.Key_Control):
            mods.discard("Ctrl")
        elif k == int(Qt.Key.Key_Alt):
            mods.discard("Alt")
        elif k == int(Qt.Key.Key_Shift):
            mods.discard("Shift")
        self._held_mods = mods

        kname = qt_key_name(k)
        if kname is not None and kname == self._held_key:
            self._held_key = None

        if self._cand_key is not None and not self._held_mods and self._held_key is None:
            self._finalize_candidate()
        self.update()
        event.accept()

    @staticmethod
    def _paint_keycap(
        painter: QPainter,
        x: float,
        y: float,
        label: str,
        held: bool = False,
        saved: bool = False,
    ) -> float:
        font = QFont("Microsoft YaHei UI", 8)
        font.setBold(True)
        fm = QFontMetrics(font)
        w = max(24.0, float(fm.horizontalAdvance(label)) + 12.0)
        h = 20.0
        dy = 1.6 if held else 0.0
        rect = QRectF(x, y + dy, w, h)

        # Bottom 3D lip
        if not held:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(210, 196, 182, 235) if not saved else QColor(216, 78, 92, 210))
            painter.drawRoundedRect(rect.translated(0.0, 2.0), 5.0, 5.0)

        painter.setPen(QPen(QColor(240, 100, 114, 210) if (held or saved) else QColor(218, 204, 188, 230), 1.0))
        painter.setBrush(
            QColor(240, 100, 114, 248)
            if saved
            else (QColor(255, 234, 237, 250) if held else QColor(255, 253, 249, 252))
        )
        painter.drawRoundedRect(rect, 5.0, 5.0)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255) if saved else (QColor(200, 38, 56) if held else QColor(68, 52, 42)))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
        return w

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        if self._closing:
            cp = ease_in_cubic(self._close_elapsed / self.CLOSE_DURATION)
            alpha = clamp(1.0 - cp, 0.0, 1.0)
            sc = lerp(1.0, 0.95, cp)
            dy = 4.0 * cp
        else:
            op = self._open_sp.value
            alpha = clamp(op * 1.35, 0.0, 1.0)
            sc = lerp(0.93, 1.0, op)
            dy = 8.0 * (1.0 - op)

        if alpha <= 0.02:
            painter.end()
            return

        card = self._card_rect()
        layout = self._layout()
        painter.setOpacity(alpha)
        pivot = card.center()
        painter.translate(pivot.x(), pivot.y() + dy)
        painter.scale(sc, sc)
        painter.translate(-pivot)

        draw_soft_shadow(painter, card, self.CARD_RADIUS, opacity_mult=alpha, max_spread=13.0, y_offset=3.2)

        grad = QLinearGradient(card.topLeft(), card.bottomLeft())
        grad.setColorAt(0.0, QColor(255, 252, 247, 252))
        grad.setColorAt(1.0, QColor(252, 246, 238, 252))
        painter.setPen(QPen(QColor(232, 220, 205, 225), 1.0))
        painter.setBrush(grad)
        painter.drawRoundedRect(card, self.CARD_RADIUS, self.CARD_RADIUS)

        # Header
        hfont = QFont("Microsoft YaHei UI", 10)
        hfont.setBold(True)
        painter.setFont(hfont)
        painter.setPen(QColor(47, 36, 29, 250))
        painter.drawText(QRectF(card.left() + 18.0, card.top() + 13.0, card.width() - 60.0, 24.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "⌨️ 自定义全局快捷键")

        cr = layout["close"]
        cs = self._btn_scales["close"].value
        cc = cr.center()
        painter.save()
        painter.translate(cc)
        painter.scale(cs, cs)
        painter.translate(-cc)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 228, 231, 245) if self._hover_target == "close" else QColor(236, 226, 214, 185))
        painter.drawEllipse(cr)
        xpen = QPen(QColor(220, 48, 66) if self._hover_target == "close" else QColor(112, 92, 78), 1.4)
        xpen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(xpen)
        painter.drawLine(QPointF(cc.x() - 3.2, cc.y() - 3.2), QPointF(cc.x() + 3.2, cc.y() + 3.2))
        painter.drawLine(QPointF(cc.x() + 3.2, cc.y() - 3.2), QPointF(cc.x() - 3.2, cc.y() + 3.2))
        painter.restore()

        # 3 Hotkey Rows
        lfont = QFont("Microsoft YaHei UI", 9)
        lfont.setWeight(QFont.Weight.Medium)
        bindings = self.current_bindings()

        for slot, label, _ in _SLOT_SPECS:
            rr = layout[f"row_{slot}"]
            wr = layout[f"well_{slot}"]
            is_rec = self._recording_slot == slot
            is_clash = self._clash_slot == slot
            is_saved = self._saved_flash_slot == slot
            is_hov = self._hover_target == f"slot_{slot}"

            if is_clash:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(255, 228, 231, 230))
                painter.drawRoundedRect(rr.adjusted(-4.0, 0.0, 4.0, 0.0), 8.0, 8.0)

            painter.setFont(lfont)
            painter.setPen(QColor(200, 38, 56) if is_clash else QColor(58, 44, 34))
            painter.drawText(QRectF(rr.left(), rr.top(), 108.0, rr.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)

            shake_dx = self._shake_sp.value if is_rec else 0.0
            wr_s = wr.translated(shake_dx, 0.0)
            border_c = QColor(240, 100, 114, 240) if is_rec else (QColor(218, 200, 184, 230) if is_hov else QColor(228, 218, 206, 215))
            painter.setPen(QPen(border_c, 1.3 if is_rec else 1.0))
            painter.setBrush(QColor(255, 249, 246, 250) if is_rec else QColor(246, 240, 232, 235))
            painter.drawRoundedRect(wr_s, 8.0, 8.0)

            if is_rec:
                pulse = 0.45 + 0.55 * (0.5 + 0.5 * time.monotonic() * 4.0 % 1.0)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(240, 100, 114, int(235 * clamp(pulse, 0.35, 1.0))))
                painter.drawEllipse(QPointF(wr_s.left() + 9.0, wr_s.center().y()), 2.8, 2.8)

                parts: list[tuple[str, bool]] = []
                active_mods = self._cand_mods if self._cand_key else self._held_mods
                for m in _MODIFIER_ORDER:
                    if m in active_mods:
                        parts.append((m, m in self._held_mods))
                active_k = self._cand_key or self._held_key
                if active_k:
                    parts.append((active_k, active_k == self._held_key))

                if parts:
                    kx = wr_s.left() + 18.0
                    ky = wr_s.center().y() - 10.5
                    for txt, is_held in parts:
                        kw = self._paint_keycap(painter, kx, ky, txt, held=is_held, saved=False)
                        kx += kw + 4.0
                else:
                    painter.setFont(QFont("Microsoft YaHei UI", 8))
                    painter.setPen(QColor(156, 141, 128))
                    painter.drawText(wr_s.adjusted(16.0, 0.0, -6.0, 0.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "请按下组合键...")
            else:
                combo = bindings.get(slot, "")
                if combo:
                    keys = [p.strip() for p in combo.split("+") if p.strip()]
                    kx = wr_s.left() + 8.0
                    ky = wr_s.center().y() - 10.5
                    for txt in keys:
                        kw = self._paint_keycap(painter, kx, ky, txt, held=False, saved=is_saved)
                        kx += kw + 4.0
                else:
                    painter.setFont(QFont("Microsoft YaHei UI", 8))
                    painter.setPen(QColor(168, 152, 138))
                    painter.drawText(wr_s, Qt.AlignmentFlag.AlignCenter, "未设置（点击录制）")

        # Status line
        sfont = QFont("Microsoft YaHei UI", 7)
        painter.setFont(sfont)
        painter.setPen(QColor(210, 46, 66) if self._status_is_error else QColor(122, 104, 92))
        painter.drawText(QRectF(card.left() + 18.0, card.top() + 190.0, card.width() - 36.0, 20.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._status_msg)

        # Bottom buttons: reset defaults & done
        for key, label, primary in (("reset_defaults", "恢复默认", False), ("done", "完成", True)):
            br = layout[key]
            bs = self._btn_scales[key].value
            bc = br.center()
            painter.save()
            painter.translate(bc)
            painter.scale(bs, bs)
            painter.translate(-bc)
            if primary:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(240, 100, 114, 248) if self._hover_target == key else QColor(232, 86, 102, 245))
                painter.drawRoundedRect(br, 10.0, 10.0)
                bfont = QFont("Microsoft YaHei UI", 9)
                bfont.setBold(True)
                painter.setFont(bfont)
                painter.setPen(QColor(255, 255, 255))
            else:
                painter.setPen(QPen(QColor(226, 214, 200, 215), 1.0))
                painter.setBrush(QColor(243, 236, 228, 240))
                painter.drawRoundedRect(br, 10.0, 10.0)
                painter.setFont(QFont("Microsoft YaHei UI", 8))
                painter.setPen(QColor(94, 77, 66))
            painter.drawText(br, Qt.AlignmentFlag.AlignCenter, label)
            painter.restore()

        painter.end()
