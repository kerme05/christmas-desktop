"""Cute winter custom Pomodoro widget with dynamic-island damped-spring morphing."""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import math
import time
from typing import Callable

import win32con
import win32gui
from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QRadialGradient,
)
from PyQt6.QtWidgets import QLineEdit, QWidget

from src.config import AppConfig
from src.gifts import DEFAULT_GIFT_NOTES, PomodoroTimer
from src.ui_motion import (
    SPRING_GENTLE,
    SPRING_MORPH,
    SPRING_POP,
    SPRING_PRESS,
    SPRING_SLIDE,
    SPRING_SQUASH,
    IntentTooltipTracker,
    OdometerDisplay,
    SpringPhysics,
    WormStretchSpring,
    clamp,
    draw_soft_shadow,
    ease_out_cubic,
    lerp,
    lerp_color,
)

PRESET_MINUTES: tuple[int, ...] = (15, 25, 45, 60)
DEFAULT_POMODORO_MINUTES: int = 25
TAG_LIMIT: int = 24
TAG_WARN_AT: int = 18
SELF_NOTE_LIMIT: int = 40

POMO_TABS: tuple[tuple[str, str], ...] = (
    ("focus", "⏱ 专注"),
    ("sound", "🎵 声景"),
    ("journal", "📖 手账"),
)

_VERNIER_TRACKS: tuple[tuple[str, str, str], ...] = (
    ("fireplace", "🔥 壁炉木柴", "ambient_fireplace"),
    ("wind", "🌬️ 窗外风雪", "ambient_wind"),
    ("musicbox", "🎶 轻柔八音盒", "ambient_musicbox"),
)
_VERNIER_RATES: tuple[float, ...] = (1.0, 0.5, 0.25, 0.1)
_VERNIER_LABELS: tuple[str, ...] = ("1×", "0.5×", "0.25×", "0.1×")


@dataclass(slots=True)
class _VernierTrackState:
    key: str
    label: str
    cfg_attr: str
    value: float = 0.0
    raw: float = 0.0
    fine_decimals: bool = False
    zone: int = 0
    spring: SpringPhysics = field(
        default_factory=lambda: SpringPhysics(0.0, 0.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1])
    )
    overshoot_sp: SpringPhysics = field(
        default_factory=lambda: SpringPhysics(0.0, 0.0, stiffness=SPRING_SQUASH[0], damping=SPRING_SQUASH[1])
    )
    loupe_sp: SpringPhysics = field(
        default_factory=lambda: SpringPhysics(0.0, 0.0, stiffness=SPRING_POP[0], damping=SPRING_POP[1])
    )

_STEPPER_GEARS: tuple[int, int, int] = (1, 5, 25)
_HOLD_DELAY: float = 0.38
_GEAR_SHIFT_SECONDS: tuple[float, float] = (_HOLD_DELAY + 0.90, _HOLD_DELAY + 2.10)
_GEAR_RATES: dict[int, float] = {1: 0.13, 5: 0.11, 25: 0.12}


def _eval_safe_arithmetic(expr: str) -> float | None:
    """Evaluate basic numeric/arithmetic strings (+, -, *, /) via AST whitelist."""
    cleaned = expr.strip()
    if not cleaned:
        return None
    try:
        tree = ast.parse(cleaned, mode="eval")
    except SyntaxError:
        return None

    def _visit(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            val = float(node.value)
            if not math.isfinite(val):
                raise ValueError("non-finite")
            return val
        if isinstance(node, ast.UnaryOp):
            operand = _visit(node.operand)
            if isinstance(node.op, ast.UAdd):
                return +operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise ValueError("unsupported unary")
        if isinstance(node, ast.BinOp):
            left = _visit(node.left)
            right = _visit(node.right)
            if isinstance(node.op, ast.Add):
                res = left + right
            elif isinstance(node.op, ast.Sub):
                res = left - right
            elif isinstance(node.op, ast.Mult):
                res = left * right
            elif isinstance(node.op, ast.Div):
                if abs(right) < 1e-9:
                    raise ValueError("div0")
                res = left / right
            else:
                raise ValueError("unsupported binop")
            if not math.isfinite(res):
                raise ValueError("non-finite")
            return res
        raise ValueError("unsupported syntax")

    try:
        return _visit(tree)
    except Exception:
        return None


class PomodoroWidget(QWidget):
    """Fixed-canvas desktop Pomodoro pill that morphs fluidly into a cream custom card."""

    CANVAS_W = 356
    CANVAS_H = 406
    ANCHOR_CX = 178.0
    ANCHOR_BOTTOM = 378.0

    COLLAPSED_W = 168.0
    COLLAPSED_HOVER_W = 268.0
    COLLAPSED_H = 66.0
    COLLAPSED_RADIUS = 20.0

    EXPANDED_W = 300.0
    EXPANDED_H = 344.0
    EXPANDED_RADIUS = 16.0

    settings_changed = pyqtSignal()
    position_changed = pyqtSignal(float, float)
    state_changed = pyqtSignal()
    visibility_changed = pyqtSignal(bool)

    def __init__(
        self,
        timer: PomodoroTimer,
        cfg: AppConfig,
        on_toggle_focus: Callable[[], None] | None = None,
        on_reset_focus: Callable[[], None] | None = None,
        on_ambient_changed: Callable[[str, float], None] | None = None,
        on_ambient_preview_toggled: Callable[[bool], None] | None = None,
        on_replay_note: Callable[[str], None] | None = None,
        on_self_note_saved: Callable[[str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        super().__init__(parent, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setMouseTracking(True)

        # Fixed canvas size set ONCE so window edges never jump or flicker during morphs.
        self.setFixedSize(self.CANVAS_W, self.CANVAS_H)

        self.timer = timer
        self.cfg = cfg
        self._on_toggle_focus = on_toggle_focus
        self._on_reset_focus = on_reset_focus
        self._on_ambient_changed = on_ambient_changed
        self._on_ambient_preview_toggled = on_ambient_preview_toggled
        self._on_replay_note = on_replay_note
        self._on_self_note_saved = on_self_note_saved

        self._active_tab: str = "focus"  # "focus" | "sound" | "journal"
        self._expanded: bool = False
        self._collapsing: bool = False
        self._collapse_content_alpha: float = 0.0
        self._hovered_pill: bool = False
        self._hover_target: str | None = None
        self._pressed_target: str | None = None

        self._drag_candidate: bool = False
        self._dragging: bool = False
        self._drag_start_global: QPoint = QPoint()
        self._drag_start_pos: QPoint = QPoint()

        self._hidden_for_fullscreen: bool = False
        self._user_hiding: bool = False
        self._power_save: bool = False
        self._bell_shake_phase: float = 0.0
        self._sheen_phase: float = 0.0

        # Instrumentation verifying zero resize()/move() occurs during animation ticks.
        self._in_anim_tick: bool = False
        self._anim_resize_count: int = 0
        self._anim_move_count: int = 0
        self._morph_settled_frames: int = 0

        # Springs (all 150ms-350ms responsive damped dynamics)
        self._morph_spring = SpringPhysics(0.0, 0.0, stiffness=SPRING_MORPH[0], damping=SPRING_MORPH[1])
        self._hover_spring = SpringPhysics(0.0, 0.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1])
        self._progress_spring = SpringPhysics(
            timer.progress(), timer.progress(), stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1]
        )
        self._bounce_spring = SpringPhysics(0.0, 0.0, stiffness=SPRING_SQUASH[0], damping=SPRING_SQUASH[1])
        self._fullscreen_opacity = SpringPhysics(1.0, 1.0, stiffness=SPRING_GENTLE[0], damping=SPRING_GENTLE[1])
        self._vis_opacity = SpringPhysics(1.0, 1.0, stiffness=SPRING_POP[0], damping=SPRING_POP[1])

        init_min = max(1, min(180, int(round(timer.duration_seconds / 60.0))))
        preset_idx = PRESET_MINUTES.index(init_min) if init_min in PRESET_MINUTES else 1
        self._preset_span = WormStretchSpring(float(preset_idx), float(preset_idx) + 1.0)
        self._preset_active_alpha = SpringPhysics(
            1.0 if init_min in PRESET_MINUTES else 0.0,
            1.0 if init_min in PRESET_MINUTES else 0.0,
            stiffness=SPRING_SLIDE[0],
            damping=SPRING_SLIDE[1],
        )
        self._break_toggle_spring = SpringPhysics(
            1.0 if timer.auto_break else 0.0,
            1.0 if timer.auto_break else 0.0,
            stiffness=SPRING_SLIDE[0],
            damping=SPRING_SLIDE[1],
        )
        self._sound_auto_spring = SpringPhysics(
            1.0 if cfg.ambient_auto_with_focus else 0.0,
            1.0 if cfg.ambient_auto_with_focus else 0.0,
            stiffness=SPRING_SLIDE[0],
            damping=SPRING_SLIDE[1],
        )
        self._tab_span = WormStretchSpring(0.0, 1.0)
        self._vernier_tracks: dict[str, _VernierTrackState] = {}
        for k, lbl, attr in _VERNIER_TRACKS:
            init_v = clamp(float(getattr(cfg, attr, 0.0)) * 100.0, 0.0, 100.0)
            self._vernier_tracks[k] = _VernierTrackState(
                key=k,
                label=lbl,
                cfg_attr=attr,
                value=init_v,
                raw=init_v,
                spring=SpringPhysics(init_v, init_v, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1]),
            )
        self._active_vernier: str | None = None
        self._vernier_last_x: float = 0.0
        self._vernier_hold_loupe_until: float = 0.0
        self._ambient_previewing: bool = False

        self._fisheye_hover: bool = False
        self._fisheye_focus_sp = SpringPhysics(0.0, 0.0, stiffness=280.0, damping=27.0)
        self._fisheye_selected: int = 0
        self._self_note_saved_banner: float = 0.0
        is_non_default = 1.0 if init_min != DEFAULT_POMODORO_MINUTES else 0.0
        self._reset_dot_spring = SpringPhysics(
            is_non_default, is_non_default, stiffness=SPRING_POP[0], damping=SPRING_POP[1]
        )
        self._reset_dot_hover_spring = SpringPhysics(
            0.0, 0.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1]
        )
        self._scrub_hover_spring = SpringPhysics(
            0.0, 0.0, stiffness=SPRING_GENTLE[0], damping=SPRING_GENTLE[1]
        )
        self._limit_bounce_spring = SpringPhysics(
            0.0, 0.0, stiffness=SPRING_SQUASH[0], damping=SPRING_SQUASH[1]
        )

        self._hold_btn: str | None = None
        self._hold_elapsed: float = 0.0
        self._hold_accum: float = 0.0
        self._hold_gear: int = 1
        self._hold_gear_progress: float = 0.0
        self._hold_shift_held: bool = False

        self._scrub_candidate: bool = False
        self._scrubbing: bool = False
        self._scrub_start_x: float = 0.0
        self._scrub_start_mins: int = init_min
        self._scrub_shift: bool = False
        self._scrub_ruler_offset: float = 0.0

        self._intent_tip = IntentTooltipTracker()
        self._intent_state: tuple[str | None, float, float] = (None, 0.0, 0.0)

        self._btn_scales: dict[str, SpringPhysics] = {
            key: SpringPhysics(1.0, 1.0, stiffness=SPRING_PRESS[0], damping=SPRING_PRESS[1])
            for key in (
                "mini_toggle",
                "mini_reset",
                "mini_expand",
                "mini_hide",
                "collapse",
                "hide_widget",
                "minus",
                "plus",
                "cta_primary",
                "cta_stop",
                "sound_preview",
                "sound_mute_all",
                "seal_note",
            )
        }

        self._timer_odo = OdometerDisplay(timer.formatted_time())
        self._minutes_odo = OdometerDisplay(str(init_min))
        self._custom_minutes: int = init_min

        self._label_edit: QLineEdit | None = None
        self._minutes_edit: QLineEdit | None = None

        self._label_edit = self._build_transparent_input(max_len=TAG_LIMIT)
        self._label_edit.setPlaceholderText("专注小标签（如：写代码，可留空）")
        self._label_edit.setText(timer.label)
        self._label_edit.textEdited.connect(self._on_label_edited)
        self._label_edit.editingFinished.connect(self._on_label_finished)
        self._label_edit.hide()

        self._minutes_edit = self._build_transparent_input(max_len=16)
        self._minutes_edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        f_min_edit = QFont("Microsoft YaHei UI", 16)
        f_min_edit.setBold(True)
        self._minutes_edit.setFont(f_min_edit)
        self._minutes_edit.editingFinished.connect(self._commit_minutes_edit)
        self._minutes_edit.returnPressed.connect(self._commit_minutes_edit)
        self._minutes_edit.installEventFilter(self)
        self._minutes_edit.hide()

        self._self_note_edit = self._build_transparent_input(max_len=SELF_NOTE_LIMIT)
        self._self_note_edit.setPlaceholderText("写一句给下次专注结束的自己...")
        self._self_note_edit.setText(cfg.next_self_note)
        self._self_note_edit.returnPressed.connect(self._commit_self_note)
        self._self_note_edit.editingFinished.connect(self._sync_self_note_draft)
        self._self_note_edit.hide()

        self._tick_timer = QTimer(self)
        self._tick_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._tick_timer.setInterval(16)
        self._tick_timer.timeout.connect(self._on_tick)
        self._last_tick = time.perf_counter()

    def _build_transparent_input(self, max_len: int) -> QLineEdit:
        ed = QLineEdit(self)
        ed.setFrame(False)
        ed.setMaxLength(max_len)
        ed.setAutoFillBackground(False)
        pal = ed.palette()
        pal.setColor(QPalette.ColorRole.Base, QColor(0, 0, 0, 0))
        pal.setColor(QPalette.ColorRole.Window, QColor(0, 0, 0, 0))
        pal.setColor(QPalette.ColorRole.Text, QColor(58, 44, 34))
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor(156, 141, 128))
        ed.setPalette(pal)
        ed.setStyleSheet(
            "QLineEdit { background: transparent; border: none; padding: 0px; "
            "color: #3A2C22; selection-background-color: #F4A8B0; selection-color: #2A1E17; }"
        )
        return ed

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if watched is self._minutes_edit and event.type() == event.Type.KeyPress:
            if isinstance(event, QKeyEvent) and event.key() == Qt.Key.Key_Escape:
                self._minutes_edit.hide()
                self.update()
                return True
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        if self._in_anim_tick:
            self._anim_resize_count += 1
        super().resizeEvent(event)

    def moveEvent(self, event) -> None:  # type: ignore[override]
        if self._in_anim_tick:
            self._anim_move_count += 1
        super().moveEvent(event)

    def _ensure_ticking(self) -> None:
        if not self._tick_timer.isActive():
            self._last_tick = time.perf_counter()
            self._tick_timer.start()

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
        self._ensure_ticking()

    def _screen_available_rect(self) -> QRect:
        screen = QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()
        if screen is None:
            return QRect(0, 0, 1920, 1032)
        return screen.availableGeometry()

    def anchor_point(self) -> tuple[float, float]:
        """Return screen-space bottom-center anchor `(x, y)` of the card."""
        return (float(self.x()) + self.ANCHOR_CX, float(self.y()) + self.ANCHOR_BOTTOM)

    def place_at_anchor(self, anchor_x: float, anchor_y: float) -> None:
        """Clamp and move fixed canvas so its card bottom-center sits at `(anchor_x, anchor_y)`."""
        avail = self._screen_available_rect()
        top_left_x = int(round(anchor_x - self.ANCHOR_CX))
        top_left_y = int(round(anchor_y - self.ANCHOR_BOTTOM))

        min_x = avail.left() + 8 - int(self.ANCHOR_CX - self.EXPANDED_W * 0.5)
        max_x = avail.right() - 8 - int(self.ANCHOR_CX + self.EXPANDED_W * 0.5)
        min_y = avail.top() + 12 - int(self.ANCHOR_BOTTOM - self.EXPANDED_H)
        max_y = avail.bottom() - 8 - int(self.ANCHOR_BOTTOM)

        clamped_x = max(min_x, min(max_x, top_left_x))
        clamped_y = max(min_y, min(max_y, top_left_y))
        self.move(clamped_x, clamped_y)

    def place_default(self, tree_rect: tuple[float, float, float, float]) -> None:
        """Position widget diagonally upper-left of the Christmas tree (or restore saved anchor)."""
        avail = self._screen_available_rect()
        if self.cfg.pomodoro_x is not None and self.cfg.pomodoro_y is not None:
            self.place_at_anchor(self.cfg.pomodoro_x, self.cfg.pomodoro_y)
            return

        t_left, t_top, _, _ = tree_rect
        default_ax = max(avail.left() + 170.0, t_left - 44.0)
        default_ay = max(avail.top() + 336.0, t_top + 18.0)
        if default_ax > avail.right() - 165.0:
            default_ax = float(avail.right() - 165)
        self.place_at_anchor(default_ax, default_ay)

    def set_power_save(self, eco: bool) -> None:
        self._power_save = bool(eco)
        self._tick_timer.setInterval(33 if self._power_save else 16)

    def show_widget(
        self,
        animate: bool = True,
        expand_card: bool = False,
        update_config: bool = True,
    ) -> None:
        """Show the Pomodoro widget smoothly and optionally persist visibility."""
        self._user_hiding = False
        if update_config:
            self.cfg.show_pomodoro_widget = True
            self.visibility_changed.emit(True)
            self.settings_changed.emit()

        if not self._hidden_for_fullscreen:
            if animate and not self.isVisible():
                self._vis_opacity.snap(0.0)
                self._vis_opacity.set_target(1.0)
                self.setWindowOpacity(0.0)
                self.show()
                self.assert_topmost()
            elif animate:
                self._vis_opacity.set_target(1.0)
                self.show()
                self.assert_topmost()
            else:
                self._vis_opacity.snap(1.0)
                self.setWindowOpacity(clamp(self._fullscreen_opacity.value, 0.0, 1.0))
                self.show()
                self.assert_topmost()
        self._ensure_ticking()
        if expand_card:
            self.expand(animate=animate)

    def hide_widget(self, animate: bool = True, update_config: bool = True) -> None:
        """Close/hide the Pomodoro widget cleanly with spring fade and config persistence."""
        self._minutes_edit.hide()
        self._label_edit.hide()
        self._self_note_edit.hide()
        if self.hasFocus():
            self.clearFocus()
        self._hovered_pill = False
        self._hover_target = None
        self._hover_spring.set_target(0.0)
        self.unsetCursor()

        if update_config:
            self.cfg.show_pomodoro_widget = False
            self.visibility_changed.emit(False)
            self.settings_changed.emit()

        if animate and self.isVisible():
            self._user_hiding = True
            self._vis_opacity.set_target(0.0)
            self._ensure_ticking()
            self.update()
        else:
            self._user_hiding = False
            self._expanded = False
            self._collapsing = False
            self._morph_spring.snap(0.0)
            self._vis_opacity.snap(0.0)
            self.hide()
        self.state_changed.emit()

    def expand(self, animate: bool = True) -> None:
        self._user_hiding = False
        self._expanded = True
        self._collapsing = False
        self._collapse_content_alpha = 1.0
        self._sync_minutes_display(animate=False)
        if not animate:
            self._morph_spring.snap(1.0)
            self._vis_opacity.snap(1.0)
        else:
            self._morph_spring.set_target(1.0)
            self._vis_opacity.set_target(1.0)
        if not self.isVisible() and not self._hidden_for_fullscreen:
            self.setWindowOpacity(clamp(self._fullscreen_opacity.value * self._vis_opacity.value, 0.0, 1.0))
            self.show()
            self.assert_topmost()
        self._ensure_ticking()
        self.update()
        self.state_changed.emit()

    def collapse(self, animate: bool = True) -> None:
        self._minutes_edit.hide()
        self._label_edit.hide()
        self._self_note_edit.hide()
        if self.hasFocus():
            self.clearFocus()
        self._expanded = False
        if not animate:
            self._collapsing = False
            self._collapse_content_alpha = 0.0
            self._morph_spring.snap(0.0)
        else:
            if self._morph_spring.value > 0.25:
                self._collapsing = True
                self._collapse_content_alpha = 1.0
            else:
                self._collapsing = False
                self._collapse_content_alpha = 0.0
                self._morph_spring.set_target(0.0)
        self._ensure_ticking()
        self.update()
        self.state_changed.emit()

    def toggle_expanded(self) -> bool:
        if self._expanded:
            self.collapse(animate=True)
        else:
            self.expand(animate=True)
        return self._expanded

    def is_expanded(self) -> bool:
        return self._expanded

    def _sync_minutes_display(self, animate: bool = True, direction: int = 1) -> None:
        mins = self._custom_minutes
        self._minutes_odo.set_text(str(mins), animate=animate, direction=direction)
        if mins in PRESET_MINUTES:
            idx = float(PRESET_MINUTES.index(mins))
            self._preset_span.set_span(idx, idx + 1.0, snap=(not animate))
            self._preset_active_alpha.set_target(1.0)
        else:
            self._preset_active_alpha.set_target(0.0)
        self._reset_dot_spring.set_target(1.0 if mins != DEFAULT_POMODORO_MINUTES else 0.0)

    def set_preset_minutes(self, mins: int, animate: bool = True) -> None:
        self.set_custom_minutes(int(mins), animate=animate)

    def set_custom_minutes(self, mins: int, animate: bool = True) -> None:
        prev = self._custom_minutes
        clamped = max(1, min(180, int(round(mins))))
        dir_sign = -1 if clamped < prev else 1
        self._custom_minutes = clamped
        self.cfg.pomodoro_minutes = float(clamped)
        self.timer.set_custom_minutes(float(clamped))
        self._sync_minutes_display(animate=animate, direction=dir_sign)
        if self.timer.state == "idle":
            self._timer_odo.set_text(self.timer.formatted_time(), animate=animate, direction=dir_sign)
        self._ensure_ticking()
        self.update()
        self.settings_changed.emit()

    def _step_minutes_by_gear(self, sign: int, gear: int, snap_to_gear: bool = False) -> bool:
        cur = self._custom_minutes
        if snap_to_gear and gear > 1:
            if sign > 0:
                nxt = ((cur // gear) + 1) * gear
            else:
                nxt = ((cur - 1) // gear) * gear
        else:
            nxt = cur + sign * gear
        clamped = max(1, min(180, nxt))
        if (sign > 0 and cur >= 180) or (sign < 0 and cur <= 1) or clamped == cur:
            self._limit_bounce_spring.impulse(float(sign) * 5.0)
            self._ensure_ticking()
            return False
        self.set_custom_minutes(clamped, animate=True)
        return True

    def advance_stepper_hold(self, dt: float) -> None:
        """Advance multi-gear long-press stepper (`x1 -> x5 -> x25` rounded to gear multiples)."""
        if self._hold_btn not in ("minus", "plus"):
            return
        sign = -1 if self._hold_btn == "minus" else 1
        prev_gear = self._hold_gear
        self._hold_elapsed += dt

        if self._hold_elapsed < _HOLD_DELAY:
            self._hold_gear = 1
            self._hold_gear_progress = 0.0
            return

        if self._hold_elapsed >= _GEAR_SHIFT_SECONDS[1]:
            new_gear = _STEPPER_GEARS[2]
            self._hold_gear_progress = 1.0
        elif self._hold_elapsed >= _GEAR_SHIFT_SECONDS[0]:
            new_gear = _STEPPER_GEARS[1]
            span = _GEAR_SHIFT_SECONDS[1] - _GEAR_SHIFT_SECONDS[0]
            self._hold_gear_progress = clamp((self._hold_elapsed - _GEAR_SHIFT_SECONDS[0]) / span, 0.0, 1.0)
        else:
            new_gear = _STEPPER_GEARS[0]
            span = _GEAR_SHIFT_SECONDS[0] - _HOLD_DELAY
            self._hold_gear_progress = clamp((self._hold_elapsed - _HOLD_DELAY) / span, 0.0, 1.0)

        self._hold_gear = new_gear
        if new_gear != prev_gear:
            self._hold_accum = 0.0
            self._step_minutes_by_gear(sign, new_gear, snap_to_gear=True)
            return

        rate = _GEAR_RATES[new_gear]
        self._hold_accum += dt
        if self._hold_accum >= rate:
            self._hold_accum -= rate
            self._step_minutes_by_gear(sign, new_gear, snap_to_gear=False)

    def _clear_hold_state(self) -> None:
        self._hold_btn = None
        self._hold_elapsed = 0.0
        self._hold_accum = 0.0
        self._hold_gear = 1
        self._hold_gear_progress = 0.0
        self._hold_shift_held = False

    def switch_tab(self, tab_key: str, animate: bool = True) -> None:
        """Switch expanded card tab among `'focus'`, `'sound'`, and `'journal'`."""
        valid = [t[0] for t in POMO_TABS]
        if tab_key not in valid:
            return
        if tab_key != self._active_tab:
            self._minutes_edit.hide()
            self._label_edit.hide()
            self._self_note_edit.hide()
            if self.hasFocus():
                self.clearFocus()
            self._active_tab = tab_key
            idx = float(valid.index(tab_key))
            self._tab_span.set_span(idx, idx + 1.0, snap=(not animate))
            self._ensure_ticking()
            self.update()

    def refresh_journal(self) -> None:
        """Refresh journal display after focus completions or gift openings."""
        if not self._self_note_edit.hasFocus():
            self._self_note_edit.setText(self.cfg.next_self_note)
        self.update()

    @staticmethod
    def vernier_zone(dy: float) -> int:
        """Map vertical distance from track to Vernier precision gear index (0..3)."""
        d = abs(float(dy))
        if d < 14.0:
            return 0
        if d < 26.0:
            return 1
        if d < 38.0:
            return 2
        return 3

    @staticmethod
    def fisheye_weights(focus_idx: float, count: int, gain: float = 4.6, sigma: float = 1.65) -> list[float]:
        """Compute Furnas Gaussian degree-of-interest weights for fisheye list rows."""
        return [1.0 + gain * math.exp(-(((i - focus_idx) / sigma) ** 2)) for i in range(max(0, count))]

    def _journal_items(self) -> list[str]:
        if self.cfg.opened_note_history:
            return list(self.cfg.opened_note_history[:16])
        return list(DEFAULT_GIFT_NOTES[:6])

    def _fisheye_centre_y(self, list_rect: QRectF, phi: float, n: int) -> float:
        if n <= 0:
            return list_rect.top()
        weights = self.fisheye_weights(phi, n)
        total_w = sum(weights)
        if total_w <= 1e-6:
            return list_rect.top()
        above = 0.0
        for i, w in enumerate(weights):
            above += w * clamp(phi + 0.5 - float(i), 0.0, 1.0)
        return list_rect.top() + (above / total_w) * list_rect.height()

    def _fisheye_index_at_y(self, list_rect: QRectF, y: float, n: int) -> float:
        if n <= 1:
            return 0.0
        a = 0.0
        b = float(n - 1)
        if y <= self._fisheye_centre_y(list_rect, a, n):
            return a
        if y >= self._fisheye_centre_y(list_rect, b, n):
            return b
        for _ in range(18):
            mid = 0.5 * (a + b)
            if self._fisheye_centre_y(list_rect, mid, n) < y:
                a = mid
            else:
                b = mid
        return 0.5 * (a + b)

    def _sync_self_note_draft(self) -> None:
        cleaned = self._self_note_edit.text().strip()[:SELF_NOTE_LIMIT]
        if cleaned != self.cfg.next_self_note:
            self.cfg.next_self_note = cleaned
            if self._on_self_note_saved is not None:
                self._on_self_note_saved(cleaned)
            self.settings_changed.emit()

    def _commit_self_note(self) -> None:
        cleaned = self._self_note_edit.text().strip()[:SELF_NOTE_LIMIT]
        self.cfg.next_self_note = cleaned
        self._self_note_saved_banner = 1.6 if cleaned else 0.0
        if self._on_self_note_saved is not None:
            self._on_self_note_saved(cleaned)
        self.settings_changed.emit()
        self._ensure_ticking()
        self.update()

    def _commit_vernier_track(self, key: str) -> None:
        st = self._vernier_tracks.get(key)
        if st is None:
            return
        res = 0.1 if st.fine_decimals else 1.0
        st.value = clamp(round(st.value / res) * res, 0.0, 100.0)
        st.raw = st.value
        st.spring.set_target(st.value)
        setattr(self.cfg, st.cfg_attr, round(st.value / 100.0, 4))
        if self._on_ambient_changed is not None:
            self._on_ambient_changed(key, st.value / 100.0)
        self.settings_changed.emit()

    def set_sound_auto_with_focus(self, enabled: bool) -> None:
        val = bool(enabled)
        self.cfg.ambient_auto_with_focus = val
        self._sound_auto_spring.set_target(1.0 if val else 0.0)
        if self._on_ambient_changed is not None:
            self._on_ambient_changed("__auto__", 1.0 if val else 0.0)
        self.settings_changed.emit()
        self._ensure_ticking()
        self.update()

    def set_auto_break(self, enabled: bool) -> None:
        val = bool(enabled)
        self.cfg.pomodoro_auto_break = val
        self.timer.set_auto_break(val)
        self._break_toggle_spring.set_target(1.0 if val else 0.0)
        self._ensure_ticking()
        self.update()
        self.settings_changed.emit()

    def _on_label_edited(self, text: str) -> None:
        cleaned = text.strip()[:24]
        self.cfg.pomodoro_label = cleaned
        self.timer.set_label(cleaned)
        self.update()

    def _on_label_finished(self) -> None:
        self.cfg.pomodoro_label = self._label_edit.text().strip()[:24]
        self.timer.set_label(self.cfg.pomodoro_label)
        self.settings_changed.emit()

    def _commit_minutes_edit(self) -> None:
        txt = self._minutes_edit.text().strip()
        self._minutes_edit.hide()
        if txt:
            val = _eval_safe_arithmetic(txt)
            if val is not None and 1.0 <= val <= 180.0:
                self.set_custom_minutes(int(round(val)), animate=True)
            else:
                self._limit_bounce_spring.impulse(7.0)
                self._ensure_ticking()
        self.update()

    def trigger_completion_celebration(self) -> None:
        """Triggered when a focus countdown completes: gentle spring hop & bell swing."""
        self._bounce_spring.snap(0.0)
        self._bounce_spring.velocity = 9.5
        self._bounce_spring.set_target(0.0)
        self._bell_shake_phase = 1.0
        self._timer_odo.set_text(self.timer.formatted_time(), animate=True)
        self._ensure_ticking()
        self.update()

    def fade_out_for_fullscreen(self) -> None:
        self._hidden_for_fullscreen = True
        self._fullscreen_opacity.set_target(0.0)
        self._ensure_ticking()

    def fade_in_from_fullscreen(self) -> None:
        self._hidden_for_fullscreen = False
        if self.cfg.show_pomodoro_widget and not self._user_hiding:
            self._vis_opacity.snap(1.0)
            self.setWindowOpacity(max(0.0, self._fullscreen_opacity.value))
            if not self.isVisible():
                self.show()
                self.assert_topmost()
            self._fullscreen_opacity.set_target(1.0)
            self._ensure_ticking()

    def current_card_rect(self) -> QRectF:
        m = self._morph_spring.value
        hv = self._hover_spring.value * clamp(1.0 - m * 2.5, 0.0, 1.0)
        collapsed_w = lerp(self.COLLAPSED_W, self.COLLAPSED_HOVER_W, hv)
        w = lerp(collapsed_w, self.EXPANDED_W, m)
        h = lerp(self.COLLAPSED_H, self.EXPANDED_H, m)
        bounce_dy = -max(-4.0, self._bounce_spring.value * 9.0)
        left = self.ANCHOR_CX - w * 0.5
        top = self.ANCHOR_BOTTOM - h + bounce_dy
        return QRectF(left, top, w, h)

    def is_cursor_over_card(self, global_pt: QPoint) -> bool:
        if not self.isVisible() or self._user_hiding:
            return False
        local_pt = QPointF(self.mapFromGlobal(global_pt))
        return self.current_card_rect().adjusted(-6.0, -10.0, 6.0, 4.0).contains(local_pt)

    # ---- Interactive layout hitboxes inside current_card_rect() ----

    def _collapsed_button_rects(self, card: QRectF) -> dict[str, QRectF]:
        cy = card.top() + (card.height() - 10.0) * 0.5
        right = card.right() - 11.0
        btn_d = 20.0
        gap = 5.0
        return {
            "mini_hide": QRectF(right - btn_d, cy - btn_d * 0.5, btn_d, btn_d),
            "mini_expand": QRectF(right - btn_d * 2.0 - gap, cy - btn_d * 0.5, btn_d, btn_d),
            "mini_reset": QRectF(right - btn_d * 3.0 - gap * 2.0, cy - btn_d * 0.5, btn_d, btn_d),
            "mini_toggle": QRectF(right - btn_d * 4.0 - gap * 3.0, cy - btn_d * 0.5, btn_d, btn_d),
        }

    def _expanded_layout(self, card: QRectF) -> dict[str, QRectF]:
        left = card.left()
        top = card.top()
        inner_x = left + 18.0
        inner_w = card.width() - 36.0
        y_head = top + 12.0
        y_tabs = top + 49.0

        rects: dict[str, QRectF] = {
            "header": QRectF(left, top, card.width(), 46.0),
            "collapse": QRectF(card.right() - 70.0, y_head + 3.0, 24.0, 24.0),
            "hide_widget": QRectF(card.right() - 40.0, y_head + 3.0, 24.0, 24.0),
            "tab_bar": QRectF(inner_x, y_tabs, inner_w, 28.0),
        }
        tab_w = inner_w / 3.0
        for idx, (tkey, _) in enumerate(POMO_TABS):
            rects[f"tab_{tkey}"] = QRectF(inner_x + idx * tab_w, y_tabs, tab_w, 28.0)

        if self._active_tab == "focus":
            y_preset = top + 86.0
            y_stepper = top + 130.0
            y_label = top + 185.0
            y_break = top + 228.0
            y_cta = top + 282.0
            rects.update(
                {
                    "preset_bar": QRectF(inner_x, y_preset, inner_w, 34.0),
                    "minus": QRectF(inner_x, y_stepper + 6.0, 34.0, 34.0),
                    "plus": QRectF(inner_x + inner_w - 34.0, y_stepper + 6.0, 34.0, 34.0),
                    "minutes_center": QRectF(inner_x + 42.0, y_stepper, inner_w - 84.0, 46.0),
                    "reset_dot": QRectF(inner_x + inner_w - 58.0, y_stepper + 2.0, 18.0, 18.0),
                    "label_box": QRectF(inner_x, y_label, inner_w, 34.0),
                    "break_row": QRectF(inner_x, y_break, inner_w, 30.0),
                    "break_switch": QRectF(inner_x + inner_w - 38.0, y_break + 4.5, 38.0, 21.0),
                }
            )
            seg_w = inner_w / 4.0
            for i in range(4):
                rects[f"preset_{i}"] = QRectF(inner_x + i * seg_w, y_preset, seg_w, 34.0)

            if self.timer.state == "idle":
                rects["cta_primary"] = QRectF(inner_x, y_cta, inner_w, 44.0)
            else:
                stop_w = 82.0
                gap = 10.0
                rects["cta_primary"] = QRectF(inner_x, y_cta, inner_w - stop_w - gap, 44.0)
                rects["cta_stop"] = QRectF(inner_x + inner_w - stop_w, y_cta, stop_w, 44.0)

        elif self._active_tab == "sound":
            row_ys = (top + 108.0, top + 158.0, top + 208.0)
            for (tk, _, _), ry in zip(_VERNIER_TRACKS, row_ys):
                rects[f"vernier_row_{tk}"] = QRectF(inner_x, ry, inner_w, 44.0)
                rects[f"vernier_track_{tk}"] = QRectF(inner_x + 6.0, ry + 26.0, inner_w - 12.0, 16.0)
            y_auto = top + 262.0
            rects["sound_auto_row"] = QRectF(inner_x, y_auto, inner_w, 28.0)
            rects["sound_auto_switch"] = QRectF(inner_x + inner_w - 38.0, y_auto + 3.5, 38.0, 21.0)
            rects["sound_preview"] = QRectF(inner_x, top + 296.0, inner_w - 86.0, 34.0)
            rects["sound_mute_all"] = QRectF(inner_x + inner_w - 78.0, top + 296.0, 78.0, 34.0)

        else:  # "journal"
            rects["journal_stats"] = QRectF(inner_x, top + 84.0, inner_w, 46.0)
            rects["fisheye_list"] = QRectF(inner_x, top + 134.0, inner_w, 118.0)
            rects["self_note_box"] = QRectF(inner_x, top + 286.0, inner_w - 64.0, 34.0)
            rects["seal_note"] = QRectF(inner_x + inner_w - 56.0, top + 286.0, 56.0, 34.0)

        return rects

    def _hit_test(self, local_pos: QPointF) -> str | None:
        if self._user_hiding:
            return None
        card = self.current_card_rect()
        if not card.adjusted(-2.0, -8.0, 2.0, 2.0).contains(local_pos):
            return None

        if self._morph_spring.value < 0.25 or self._collapsing:
            if not self._expanded and self._hover_spring.value > 0.35 and not self._collapsing:
                for name, r in self._collapsed_button_rects(card).items():
                    if r.adjusted(-2.0, -2.0, 2.0, 2.0).contains(local_pos):
                        return name
            return "pill_body"

        if self._morph_spring.value >= 0.72:
            layout = self._expanded_layout(card)
            ordered_keys = (
                "hide_widget",
                "collapse",
                "tab_focus",
                "tab_sound",
                "tab_journal",
                "preset_0",
                "preset_1",
                "preset_2",
                "preset_3",
                "minus",
                "plus",
                "reset_dot",
                "minutes_center",
                "label_box",
                "break_switch",
                "break_row",
                "cta_primary",
                "cta_stop",
                "vernier_track_fireplace",
                "vernier_track_wind",
                "vernier_track_musicbox",
                "sound_auto_switch",
                "sound_auto_row",
                "sound_preview",
                "sound_mute_all",
                "fisheye_list",
                "seal_note",
                "self_note_box",
                "header",
            )
            for key in ordered_keys:
                if key == "reset_dot" and self._custom_minutes == DEFAULT_POMODORO_MINUTES and self._reset_dot_spring.value < 0.15:
                    continue
                r = layout.get(key)
                if r is not None and r.contains(local_pos):
                    return key
            return "card_body"
        return "card_body"

    def _sync_child_inputs(self, card: QRectF, exp_alpha: float) -> None:
        show_panel = (
            self._expanded
            and not self._collapsing
            and not self._dragging
            and self._morph_spring.value >= 0.88
            and exp_alpha >= 0.85
        )
        layout = self._expanded_layout(card)

        show_label = show_panel and self._active_tab == "focus" and "label_box" in layout
        if show_label:
            lr = layout["label_box"]
            target_geom = QRect(int(round(lr.left() + 12)), int(round(lr.top() + 5)), int(round(lr.width() - 40)), 24)
            if self._label_edit.geometry() != target_geom:
                self._label_edit.setGeometry(target_geom)
            if not self._label_edit.isVisible():
                self._label_edit.show()
        elif self._label_edit.isVisible():
            self._label_edit.hide()

        if self._minutes_edit.isVisible():
            if not show_label or "minutes_center" not in layout:
                self._minutes_edit.hide()
            else:
                mr = layout["minutes_center"]
                m_geom = QRect(int(round(mr.center().x() - 42)), int(round(mr.top() + 7)), 60, 30)
                if self._minutes_edit.geometry() != m_geom:
                    self._minutes_edit.setGeometry(m_geom)

        show_self_note = show_panel and self._active_tab == "journal" and "self_note_box" in layout
        if show_self_note:
            sr = layout["self_note_box"]
            s_geom = QRect(int(round(sr.left() + 10)), int(round(sr.top() + 5)), int(round(sr.width() - 20)), 24)
            if self._self_note_edit.geometry() != s_geom:
                self._self_note_edit.setGeometry(s_geom)
            if not self._self_note_edit.isVisible():
                self._self_note_edit.show()
        elif self._self_note_edit.isVisible():
            self._self_note_edit.hide()

    # ---- Mouse Input Events ----

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._hovered_pill = True
        if not self._expanded:
            self._hover_spring.set_target(1.0)
        self._ensure_ticking()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        if not self._dragging and not self._scrubbing and self._active_vernier is None:
            self._hovered_pill = False
            self._hover_target = None
            self._fisheye_hover = False
            self._fisheye_focus_sp.set_target(float(self._fisheye_selected))
            self._hover_spring.set_target(0.0)
            self._reset_dot_hover_spring.set_target(0.0)
            self._scrub_hover_spring.set_target(0.0)
            self._intent_tip.reset()
            self._intent_state = (None, 0.0, 0.0)
            self.unsetCursor()
            self._ensure_ticking()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        target = self._hit_test(event.position())
        if target is None:
            event.ignore()
            return

        shift_held = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._pressed_target = target
        if target in self._btn_scales:
            self._btn_scales[target].set_target(0.95)

        if target.startswith("vernier_track_"):
            tkey = target.replace("vernier_track_", "", 1)
            st = self._vernier_tracks.get(tkey)
            if st is not None:
                layout = self._expanded_layout(self.current_card_rect())
                tr = layout[target]
                x0 = tr.left() + 8.0
                span_w = max(40.0, tr.width() - 16.0)
                thumb_x = x0 + (st.spring.value / 100.0) * span_w
                on_thumb = abs(event.position().x() - thumb_x) < 13.0
                if not on_thumb:
                    st.fine_decimals = False
                    st.value = st.raw = clamp(round((event.position().x() - x0) / span_w * 100.0), 0.0, 100.0)
                    st.spring.set_target(st.value)
                    setattr(self.cfg, st.cfg_attr, round(st.value / 100.0, 4))
                    if self._on_ambient_changed is not None:
                        self._on_ambient_changed(tkey, st.value / 100.0)
                else:
                    st.raw = st.value = st.spring.value
                    st.spring.snap(st.value)
                self._active_vernier = tkey
                self._vernier_last_x = event.position().x()
                st.zone = 0
                st.loupe_sp.set_target(0.0)
                self._drag_candidate = False
                self._scrub_candidate = False
        elif target in ("minus", "plus"):
            sign = -1 if target == "minus" else 1
            step = 5 if shift_held else 1
            self._step_minutes_by_gear(sign, step, snap_to_gear=False)
            self._hold_btn = target
            self._hold_elapsed = 0.0
            self._hold_accum = 0.0
            self._hold_gear = 1
            self._hold_gear_progress = 0.0
            self._hold_shift_held = shift_held
            self._drag_candidate = False
            self._scrub_candidate = False
        elif target == "minutes_center":
            self._scrub_candidate = True
            self._scrubbing = False
            self._scrub_start_x = event.position().x()
            self._scrub_start_mins = self._custom_minutes
            self._scrub_shift = shift_held
            self._scrub_ruler_offset = 0.0
            self._drag_candidate = False
        elif target in ("pill_body", "header", "card_body"):
            self._drag_candidate = True
            self._dragging = False
            self._drag_start_global = event.globalPosition().toPoint()
            self._drag_start_pos = self.pos()
            self._scrub_candidate = False
        else:
            self._drag_candidate = False
            self._scrub_candidate = False

        self._ensure_ticking()
        self.update()
        event.accept()

    def _apply_hover_cursor(self, new_hover: str | None) -> None:
        if new_hover in (
            "mini_toggle",
            "mini_reset",
            "mini_expand",
            "mini_hide",
            "collapse",
            "hide_widget",
            "tab_focus",
            "tab_sound",
            "tab_journal",
            "preset_0",
            "preset_1",
            "preset_2",
            "preset_3",
            "minus",
            "plus",
            "reset_dot",
            "break_switch",
            "break_row",
            "sound_auto_switch",
            "sound_auto_row",
            "sound_preview",
            "sound_mute_all",
            "fisheye_list",
            "seal_note",
            "cta_primary",
            "cta_stop",
        ) or (new_hover and new_hover.startswith("vernier_track_")):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        elif new_hover == "minutes_center":
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        elif new_hover in ("label_box", "self_note_box"):
            self.setCursor(Qt.CursorShape.IBeamCursor)
        elif new_hover in ("pill_body", "header"):
            self.setCursor(Qt.CursorShape.PointingHandCursor if new_hover == "pill_body" else Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()

    def sync_hover_from_cursor(self, global_pt: QPoint) -> bool:
        """Poll hover state from global cursor so unfocused layered windows respond immediately."""
        if not self.isVisible() or self._dragging or self._user_hiding:
            return False
        local_pos = QPointF(self.mapFromGlobal(global_pt))
        in_card = self.current_card_rect().adjusted(-4.0, -8.0, 4.0, 4.0).contains(local_pos)
        if in_card or self._hovered_pill:
            self._hovered_pill = in_card
            if not self._expanded:
                target = 1.0 if in_card else 0.0
                if abs(self._hover_spring.target - target) > 1e-4:
                    self._hover_spring.set_target(target)
                    self._ensure_ticking()
            new_hover = self._hit_test(local_pos) if in_card else None
            if self._active_tab == "journal" and new_hover == "fisheye_list":
                layout = self._expanded_layout(self.current_card_rect())
                fl_r = layout.get("fisheye_list")
                items = self._journal_items()
                if fl_r is not None and items:
                    self._fisheye_hover = True
                    self._fisheye_focus_sp.set_target(self._fisheye_index_at_y(fl_r, local_pos.y(), len(items)))
                    self._ensure_ticking()
            elif self._fisheye_hover:
                self._fisheye_hover = False
                self._fisheye_focus_sp.set_target(float(self._fisheye_selected))
                self._ensure_ticking()
            if new_hover != self._hover_target:
                self._hover_target = new_hover
                self._reset_dot_hover_spring.set_target(1.0 if new_hover == "reset_dot" else 0.0)
                self._scrub_hover_spring.set_target(1.0 if (new_hover == "minutes_center" or self._scrubbing) else 0.0)
                self._apply_hover_cursor(new_hover)
                self._ensure_ticking()
                self.update()
        return in_card

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if self._active_vernier is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            st = self._vernier_tracks.get(self._active_vernier)
            layout = self._expanded_layout(self.current_card_rect())
            tr = layout.get(f"vernier_track_{self._active_vernier}")
            if st is not None and tr is not None:
                span_w = max(40.0, tr.width() - 16.0)
                dy = abs(event.position().y() - tr.center().y())
                st.zone = self.vernier_zone(dy)
                rate = _VERNIER_RATES[st.zone]
                dx = event.position().x() - self._vernier_last_x
                self._vernier_last_x = event.position().x()
                st.raw = clamp(st.raw + (dx / span_w) * 100.0 * rate, -12.0, 112.0)
                st.fine_decimals = st.zone > 0
                st.value = clamp(st.raw, 0.0, 100.0)
                over = st.raw - st.value
                st.overshoot_sp.snap(
                    math.copysign(1.0, over) * 6.5 * (1.0 - math.exp(-abs(over) * span_w / 700.0)) if abs(over) > 0.05 else 0.0
                )
                st.spring.snap(st.value)
                st.loupe_sp.set_target(1.0 if st.zone > 0 else 0.0)
                if st.zone > 0:
                    self._vernier_hold_loupe_until = time.monotonic() + 0.75
                setattr(self.cfg, st.cfg_attr, round(st.value / 100.0, 4))
                if self._on_ambient_changed is not None:
                    self._on_ambient_changed(self._active_vernier, st.value / 100.0)
                self._ensure_ticking()
                self.update()
                event.accept()
                return

        if self._scrub_candidate and (event.buttons() & Qt.MouseButton.LeftButton):
            dx = event.position().x() - self._scrub_start_x
            if not self._scrubbing and abs(dx) >= 4.0:
                self._scrubbing = True
                self._pressed_target = None
                self._scrub_hover_spring.set_target(1.0)
                self.setCursor(Qt.CursorShape.SizeHorCursor)
            if self._scrubbing:
                shift_now = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
                step_unit = 5 if (self._scrub_shift or shift_now) else 1
                delta_steps = int(round(dx / 4.0)) * step_unit
                self._scrub_ruler_offset = dx
                target_mins = max(1, min(180, self._scrub_start_mins + delta_steps))
                if target_mins != self._custom_minutes:
                    self.set_custom_minutes(target_mins, animate=True)
                else:
                    self.update()
                event.accept()
                return

        if self._drag_candidate and (event.buttons() & Qt.MouseButton.LeftButton):
            gpos = event.globalPosition().toPoint()
            delta = gpos - self._drag_start_global
            if not self._dragging and (abs(delta.x()) + abs(delta.y())) >= 4:
                self._dragging = True
                self._label_edit.hide()
                self._minutes_edit.hide()
                self._self_note_edit.hide()
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragging:
                new_tl = self._drag_start_pos + delta
                self.place_at_anchor(new_tl.x() + self.ANCHOR_CX, new_tl.y() + self.ANCHOR_BOTTOM)
                event.accept()
                return

        in_card = self.current_card_rect().adjusted(-2.0, -8.0, 2.0, 2.0).contains(event.position())
        self._hovered_pill = in_card
        self._hover_spring.set_target(1.0 if (in_card and not self._expanded) else 0.0)
        new_hover = self._hit_test(event.position())
        if self._active_tab == "journal" and new_hover == "fisheye_list":
            layout = self._expanded_layout(self.current_card_rect())
            fl_r = layout.get("fisheye_list")
            items = self._journal_items()
            if fl_r is not None and items:
                self._fisheye_hover = True
                self._fisheye_focus_sp.set_target(self._fisheye_index_at_y(fl_r, event.position().y(), len(items)))
                self._ensure_ticking()
        elif self._fisheye_hover:
            self._fisheye_hover = False
            self._fisheye_focus_sp.set_target(float(self._fisheye_selected))
            self._ensure_ticking()

        if new_hover != self._hover_target:
            self._hover_target = new_hover
            self._reset_dot_hover_spring.set_target(1.0 if new_hover == "reset_dot" else 0.0)
            self._scrub_hover_spring.set_target(1.0 if (new_hover == "minutes_center" or self._scrubbing) else 0.0)
            self._apply_hover_cursor(new_hover)
            self._ensure_ticking()
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() != Qt.MouseButton.LeftButton:
            super().mouseReleaseEvent(event)
            return

        for sp in self._btn_scales.values():
            sp.set_target(1.0)

        was_dragging = self._dragging
        was_scrubbing = self._scrubbing
        was_holding_stepper = self._hold_btn is not None
        was_vernier = self._active_vernier
        pressed = self._pressed_target

        self._drag_candidate = False
        self._dragging = False
        self._scrub_candidate = False
        self._scrubbing = False
        self._scrub_ruler_offset = 0.0
        self._active_vernier = None
        self._clear_hold_state()
        self._pressed_target = None

        if was_vernier is not None:
            st = self._vernier_tracks.get(was_vernier)
            if st is not None:
                st.overshoot_sp.set_target(0.0)
                st.loupe_sp.set_target(0.0)
                self._commit_vernier_track(was_vernier)
            self._apply_hover_cursor(self._hit_test(event.position()))
            self._ensure_ticking()
            event.accept()
            return

        if was_dragging:
            ax, ay = self.anchor_point()
            self.cfg.pomodoro_x = round(ax, 2)
            self.cfg.pomodoro_y = round(ay, 2)
            self.position_changed.emit(ax, ay)
            self.setCursor(Qt.CursorShape.PointingHandCursor if not self._expanded else Qt.CursorShape.ArrowCursor)
            self._ensure_ticking()
            event.accept()
            return

        if was_scrubbing or was_holding_stepper:
            self._apply_hover_cursor(self._hit_test(event.position()))
            self._ensure_ticking()
            self.update()
            event.accept()
            return

        release_target = self._hit_test(event.position())
        if pressed is not None and release_target == pressed:
            self._activate_target(
                release_target,
                shift_held=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier),
                local_pos=event.position(),
            )
        self._ensure_ticking()
        self.update()
        event.accept()

    def _activate_target(self, target: str, shift_held: bool = False, local_pos: QPointF | None = None) -> None:
        if target in ("pill_body", "mini_expand"):
            self.expand(animate=True)
            return
        if target == "collapse":
            self.collapse(animate=True)
            return
        if target in ("mini_hide", "hide_widget"):
            self.hide_widget(animate=True, update_config=True)
            return
        if target.startswith("tab_"):
            self.switch_tab(target.replace("tab_", "", 1), animate=True)
            return
        if target in ("mini_toggle", "cta_primary"):
            if self._on_toggle_focus is not None:
                self._on_toggle_focus()
            else:
                self.timer.toggle_start_pause()
            self._timer_odo.set_text(self.timer.formatted_time(), animate=True)
            self.state_changed.emit()
            return
        if target in ("mini_reset", "cta_stop"):
            if self._on_reset_focus is not None:
                self._on_reset_focus()
            else:
                self.timer.reset()
            self._timer_odo.set_text(self.timer.formatted_time(), animate=True)
            self.state_changed.emit()
            return
        if target.startswith("preset_"):
            idx = int(target.split("_")[1])
            self.set_preset_minutes(PRESET_MINUTES[idx], animate=True)
            return
        if target == "reset_dot":
            self.set_custom_minutes(DEFAULT_POMODORO_MINUTES, animate=True)
            return
        if target == "minus":
            step = 5 if shift_held else 1
            self._step_minutes_by_gear(-1, step, snap_to_gear=False)
            return
        if target == "plus":
            step = 5 if shift_held else 1
            self._step_minutes_by_gear(1, step, snap_to_gear=False)
            return
        if target == "minutes_center":
            self._open_minutes_editor()
            return
        if target == "label_box":
            self.activateWindow()
            self._label_edit.show()
            self._label_edit.setFocus()
            return
        if target == "self_note_box":
            self.activateWindow()
            self._self_note_edit.show()
            self._self_note_edit.setFocus()
            return
        if target == "seal_note":
            self._commit_self_note()
            return
        if target in ("break_switch", "break_row"):
            self.set_auto_break(not self.cfg.pomodoro_auto_break)
            return
        if target in ("sound_auto_switch", "sound_auto_row"):
            self.set_sound_auto_with_focus(not self.cfg.ambient_auto_with_focus)
            return
        if target == "sound_preview":
            self._ambient_previewing = not self._ambient_previewing
            if self._ambient_previewing and all(st.value < 1.0 for st in self._vernier_tracks.values()):
                # Turn on a gentle cozy fireplace default when previewing from all-zero
                st = self._vernier_tracks["fireplace"]
                st.value = st.raw = 45.0
                st.spring.set_target(45.0)
                setattr(self.cfg, st.cfg_attr, 0.45)
                if self._on_ambient_changed is not None:
                    self._on_ambient_changed("fireplace", 0.45)
                self.settings_changed.emit()
            if self._on_ambient_preview_toggled is not None:
                self._on_ambient_preview_toggled(self._ambient_previewing)
            self.update()
            return
        if target == "sound_mute_all":
            self._ambient_previewing = False
            for k, st in self._vernier_tracks.items():
                st.value = st.raw = 0.0
                st.spring.set_target(0.0)
                setattr(self.cfg, st.cfg_attr, 0.0)
                if self._on_ambient_changed is not None:
                    self._on_ambient_changed(k, 0.0)
            if self._on_ambient_preview_toggled is not None:
                self._on_ambient_preview_toggled(False)
            self.settings_changed.emit()
            self.update()
            return
        if target == "fisheye_list":
            items = self._journal_items()
            if items and local_pos is not None:
                fl_r = self._expanded_layout(self.current_card_rect()).get("fisheye_list")
                if fl_r is not None:
                    idx = int(round(self._fisheye_index_at_y(fl_r, local_pos.y(), len(items))))
                    idx = max(0, min(len(items) - 1, idx))
                    self._fisheye_selected = idx
                    self._fisheye_focus_sp.set_target(float(idx))
                    if self._on_replay_note is not None:
                        self._on_replay_note(items[idx])
            return

    def _open_minutes_editor(self) -> None:
        self.activateWindow()
        self._sync_child_inputs(self.current_card_rect(), 1.0)
        mr = self._expanded_layout(self.current_card_rect())["minutes_center"]
        self._minutes_edit.setGeometry(QRect(int(round(mr.center().x() - 42)), int(round(mr.top() + 7)), 60, 30))
        self._minutes_edit.setText(str(self._custom_minutes))
        self._minutes_edit.show()
        self._minutes_edit.setFocus()
        self._minutes_edit.selectAll()

    # ---- 60fps Frame Update ----

    def _on_tick(self, dt_override: float | None = None) -> None:
        now = time.perf_counter()
        raw_dt = (now - self._last_tick) if dt_override is None else float(dt_override)
        dt = clamp(raw_dt, 0.001, 0.05)
        self._last_tick = now

        self._in_anim_tick = True
        try:
            self._vis_opacity.step(dt)
            if not self._hidden_for_fullscreen and not self._fullscreen_opacity.is_settled():
                self._fullscreen_opacity.step(dt)
            elif self._hidden_for_fullscreen and self.isVisible():
                self._fullscreen_opacity.step(dt)

            eff_win_op = clamp(self._fullscreen_opacity.value * self._vis_opacity.value, 0.0, 1.0)
            if self.isVisible() and abs(self.windowOpacity() - eff_win_op) > 1e-3:
                self.setWindowOpacity(eff_win_op)

            if self._hidden_for_fullscreen and self.isVisible() and self._fullscreen_opacity.value <= 0.02:
                self.hide()
            elif self._user_hiding and self._vis_opacity.value <= 0.02:
                self._user_hiding = False
                self._expanded = False
                self._collapsing = False
                self._morph_spring.snap(0.0)
                self._vis_opacity.snap(0.0)
                self.hide()
                self._tick_timer.stop()
                return

            if self._collapsing:
                # Phase 1: fast 100ms fade-out of expanded content before collapsing outer shell
                self._collapse_content_alpha = max(0.0, self._collapse_content_alpha - dt / 0.10)
                if self._collapse_content_alpha <= 0.12:
                    self._collapsing = False
                    self._morph_spring.set_target(0.0)

            self._morph_spring.step(dt)
            self._hover_spring.step(dt)
            self._bounce_spring.step(dt)
            self._preset_span.step(dt)
            self._tab_span.step(dt)
            self._preset_active_alpha.step(dt)
            self._break_toggle_spring.step(dt)
            self._sound_auto_spring.step(dt)
            self._fisheye_focus_sp.step(dt)
            for st in self._vernier_tracks.values():
                st.spring.step(dt)
                st.overshoot_sp.step(dt)
                st.loupe_sp.step(dt)
            if self._self_note_saved_banner > 0.0:
                self._self_note_saved_banner = max(0.0, self._self_note_saved_banner - dt)
            self._reset_dot_spring.step(dt)
            self._reset_dot_hover_spring.step(dt)
            self._scrub_hover_spring.step(dt)
            self._limit_bounce_spring.step(dt)
            self.advance_stepper_hold(dt)
            for sp in self._btn_scales.values():
                sp.step(dt)

            self._progress_spring.set_target(self.timer.progress())
            self._progress_spring.step(dt)

            new_t = self.timer.formatted_time()
            if new_t != self._timer_odo.text:
                self._timer_odo.set_text(new_t, animate=True)
            self._timer_odo.update(dt)
            self._minutes_odo.update(dt)

            if self.timer.state == "running":
                self._sheen_phase = (self._sheen_phase + dt) % 8.5
            else:
                self._sheen_phase = 0.0

            if self._bell_shake_phase > 0.0:
                self._bell_shake_phase = max(0.0, self._bell_shake_phase - dt / 0.85)

            if self._hover_spring.value > 0.05 and not self._dragging:
                cur_local = QPointF(self.mapFromGlobal(QCursor.pos()))
                if not self.current_card_rect().adjusted(-6.0, -10.0, 6.0, 4.0).contains(cur_local):
                    self._hovered_pill = False
                    self._hover_target = None
                    self._hover_spring.set_target(0.0)
                    self.unsetCursor()

            if not self._expanded and not self._collapsing and self._hover_spring.value > 0.35:
                cur_local = QPointF(self.mapFromGlobal(QCursor.pos()))
                t_key = (
                    self._hover_target
                    if self._hover_target in ("mini_toggle", "mini_reset", "mini_expand", "mini_hide")
                    else None
                )
                t_cx = (
                    self._collapsed_button_rects(self.current_card_rect())[t_key].center().x()
                    if t_key is not None
                    else 0.0
                )
                self._intent_state = self._intent_tip.update(
                    t_key, t_cx, float(cur_local.x()), float(cur_local.y()), dt
                )
            elif self._intent_tip.is_animating():
                self._intent_tip.reset()
                self._intent_state = (None, 0.0, 0.0)

            still_moving = (
                self._collapsing
                or self._user_hiding
                or self._hold_btn is not None
                or self.timer.state == "running"
                or self._bell_shake_phase > 0.0
                or not self._morph_spring.is_settled()
                or not self._hover_spring.is_settled()
                or not self._bounce_spring.is_settled()
                or not self._preset_span.is_settled()
                or not self._tab_span.is_settled()
                or not self._preset_active_alpha.is_settled()
                or not self._break_toggle_spring.is_settled()
                or not self._sound_auto_spring.is_settled()
                or not self._fisheye_focus_sp.is_settled()
                or self._active_vernier is not None
                or self._self_note_saved_banner > 0.0
                or any(
                    (not s.spring.is_settled() or not s.overshoot_sp.is_settled() or not s.loupe_sp.is_settled())
                    for s in self._vernier_tracks.values()
                )
                or not self._reset_dot_spring.is_settled()
                or not self._reset_dot_hover_spring.is_settled()
                or not self._scrub_hover_spring.is_settled()
                or not self._limit_bounce_spring.is_settled()
                or self._intent_tip.is_animating()
                or not self._progress_spring.is_settled()
                or not self._fullscreen_opacity.is_settled()
                or not self._vis_opacity.is_settled()
                or self._timer_odo.is_animating()
                or self._minutes_odo.is_animating()
                or any(not sp.is_settled() for sp in self._btn_scales.values())
            )
            self.update()
            if not still_moving and not self._hovered_pill and not self._expanded:
                self._tick_timer.stop()
        finally:
            self._in_anim_tick = False

    # ---- Painting ----

    def paintEvent(self, event) -> None:  # type: ignore[override]
        card = self.current_card_rect()
        m = self._morph_spring.value
        m_clamped = clamp(m, 0.0, 1.0)
        radius = lerp(self.COLLAPSED_RADIUS, self.EXPANDED_RADIUS, m_clamped)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        vis_op = clamp(self._vis_opacity.value, 0.0, 1.0)
        if vis_op < 0.995:
            vscale = lerp(0.92, 1.0, vis_op)
            vcenter = card.center()
            painter.translate(vcenter)
            painter.scale(vscale, vscale)
            painter.translate(-vcenter)

        # 1. Restrained multi-layer ambient shadow inside fixed canvas (zero hard dark edges)
        draw_soft_shadow(
            painter,
            card,
            radius,
            opacity_mult=lerp(0.85, 1.0, m_clamped),
            max_spread=lerp(11.0, 15.0, m_clamped),
            y_offset=lerp(2.5, 4.0, m_clamped),
        )

        # 2. Fluid glass-to-cream shell background & border interpolation
        top_fill = lerp_color(QColor(26, 34, 48, 214), QColor(255, 252, 247, 250), m_clamped)
        bot_fill = lerp_color(QColor(18, 24, 36, 226), QColor(252, 246, 238, 250), m_clamped)
        border_col = lerp_color(QColor(255, 246, 232, 76), QColor(232, 220, 205, 220), m_clamped)

        shell_grad = QLinearGradient(card.topLeft(), card.bottomLeft())
        shell_grad.setColorAt(0.0, top_fill)
        shell_grad.setColorAt(1.0, bot_fill)
        painter.setPen(QPen(border_col, 1.05))
        painter.setBrush(shell_grad)
        painter.drawRoundedRect(card, radius, radius)

        # Subtle inner warm top specular edge
        inner_shine_a = int(round(lerp(24, 70, m_clamped)))
        painter.setPen(QPen(QColor(255, 255, 255, inner_shine_a), 0.9))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(card.adjusted(1.0, 1.0, -1.0, -1.0), max(2.0, radius - 1.0), max(2.0, radius - 1.0))

        # 3. Cartoon fluffy winter snow cap hugging the morphing top rim
        self._paint_snow_cap(painter, card)

        # 4. Cross-faded internal contents (staggered on expand, fast-out on collapse)
        collapsed_alpha = clamp(1.0 - m_clamped * 3.8, 0.0, 1.0)
        if self._collapsing:
            expanded_alpha = self._collapse_content_alpha
        elif self._expanded or m > 0.35:
            expanded_alpha = clamp((m_clamped - 0.38) / 0.35, 0.0, 1.0)
        else:
            expanded_alpha = 0.0

        self._sync_child_inputs(card, expanded_alpha)

        if collapsed_alpha > 0.02:
            self._paint_collapsed_content(painter, card, collapsed_alpha)
            self._paint_intent_tooltip(painter, card, collapsed_alpha)

        if expanded_alpha > 0.02:
            self._paint_expanded_content(painter, card, m_clamped)

        painter.end()

    def _paint_intent_tooltip(self, painter: QPainter, card: QRectF, alpha: float) -> None:
        tip_key, tip_op, tip_cx = self._intent_state
        eff_a = alpha * tip_op
        if tip_key is None or eff_a <= 0.02:
            return
        labels = {
            "mini_toggle": "暂停专注" if self.timer.state == "running" else "开始专注",
            "mini_reset": "重置计时",
            "mini_expand": "自定义时长",
            "mini_hide": "关闭挂件",
        }
        text = labels.get(tip_key, "")
        if not text:
            return
        font = QFont("Microsoft YaHei UI", 8)
        font.setWeight(QFont.Weight.Medium)
        fm = QFontMetrics(font)
        tw = float(fm.horizontalAdvance(text)) + 16.0
        th = 22.0
        cx = clamp(tip_cx, tw * 0.5 + 8.0, self.CANVAS_W - tw * 0.5 - 8.0)
        y_bot = card.top() - 12.0 + (1.0 - tip_op) * 3.0
        rect = QRectF(cx - tw * 0.5, y_bot - th, tw, th)

        painter.save()
        painter.setPen(QPen(QColor(255, 244, 224, int(72 * eff_a)), 0.9))
        painter.setBrush(QColor(22, 30, 44, int(238 * eff_a)))
        painter.drawRoundedRect(rect, 7.0, 7.0)

        ptr = QPainterPath()
        px = clamp(tip_cx, rect.left() + 8.0, rect.right() - 8.0)
        ptr.moveTo(QPointF(px - 4.0, rect.bottom()))
        ptr.lineTo(QPointF(px + 4.0, rect.bottom()))
        ptr.lineTo(QPointF(px, rect.bottom() + 4.5))
        ptr.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPath(ptr)

        painter.setFont(font)
        painter.setPen(QColor(255, 248, 236, int(248 * eff_a)))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()

    def _paint_snow_cap(self, painter: QPainter, card: QRectF) -> None:
        """Draw plump hand-painted storybook snow cap along card top edge."""
        x0 = card.left() + 11.0
        x1 = card.right() - 11.0
        span = max(24.0, x1 - x0)
        top_y = card.top()

        def pt(u: float, dy: float) -> QPointF:
            return QPointF(x0 + span * u, top_y + dy)

        path = QPainterPath()
        path.moveTo(pt(0.00, 1.8))
        path.cubicTo(pt(0.08, -6.2), pt(0.22, -7.8), pt(0.34, -4.6))
        path.cubicTo(pt(0.45, -8.5), pt(0.60, -8.8), pt(0.71, -4.8))
        path.cubicTo(pt(0.82, -7.4), pt(0.93, -5.8), pt(1.00, 1.8))
        path.cubicTo(pt(0.94, 4.4), pt(0.84, 2.2), pt(0.75, 4.0))
        path.cubicTo(pt(0.64, 5.4), pt(0.54, 1.8), pt(0.43, 3.6))
        path.cubicTo(pt(0.32, 5.2), pt(0.18, 2.0), pt(0.08, 4.2))
        path.cubicTo(pt(0.03, 4.4), pt(0.01, 3.2), pt(0.00, 1.8))
        path.closeSubpath()

        painter.save()
        # Faint cool underside cast shadow on top of pill
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(22, 38, 64, 42))
        painter.drawPath(path.translated(0.0, 1.8))

        grad = QLinearGradient(QPointF(x0, top_y - 9.0), QPointF(x0, top_y + 5.5))
        grad.setColorAt(0.0, QColor(255, 255, 255, 252))
        grad.setColorAt(0.68, QColor(242, 248, 255, 250))
        grad.setColorAt(1.0, QColor(212, 229, 248, 246))
        painter.setPen(QPen(QColor(200, 222, 244, 190), 0.9))
        painter.setBrush(grad)
        painter.drawPath(path)

        # Soft snow top highlight arc
        painter.setPen(QPen(QColor(255, 255, 255, 210), 1.0))
        painter.drawLine(pt(0.14, -5.0), pt(0.27, -5.5))
        painter.drawLine(pt(0.49, -6.2), pt(0.63, -6.0))
        painter.restore()

    def _paint_cute_icon(self, painter: QPainter, cx: float, cy: float, size: float, alpha: float) -> None:
        """Draw cute warm-gold Christmas bell (focus) or steaming cocoa mug (break)."""
        a = clamp(alpha, 0.0, 1.0)
        if a <= 0.02:
            return
        painter.save()
        painter.translate(cx, cy)
        if self._bell_shake_phase > 0.0:
            ang = 18.0 * self._bell_shake_phase * math.sin(self._bell_shake_phase * math.tau * 3.0)
            painter.rotate(ang)
        s = size / 22.0
        painter.scale(s, s)

        if self.timer.mode == "break":
            # Cute steaming hot cocoa mug
            painter.setPen(QPen(QColor(210, 128, 86, int(230 * a)), 1.2))
            painter.setBrush(QColor(238, 122, 102, int(245 * a)))
            painter.drawRoundedRect(QRectF(-7.0, -3.5, 12.5, 11.5), 3.2, 3.2)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawArc(QRectF(4.0, -1.5, 5.2, 7.0), -90 * 16, 180 * 16)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(115, 68, 44, int(235 * a)))
            painter.drawEllipse(QPointF(-0.8, -3.2), 5.4, 2.0)
            steam_pen = QPen(QColor(255, 245, 232, int(190 * a)), 1.2)
            steam_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(steam_pen)
            painter.drawLine(QPointF(-3.0, -6.2), QPointF(-2.2, -9.5))
            painter.drawLine(QPointF(1.2, -6.6), QPointF(2.0, -9.8))
        else:
            # Cute warm golden bell with tiny coral-red bow accent
            bell = QPainterPath()
            bell.moveTo(QPointF(0.0, -7.8))
            bell.cubicTo(QPointF(-5.5, -7.5), QPointF(-6.8, -1.0), QPointF(-8.2, 4.5))
            bell.lineTo(QPointF(8.2, 4.5))
            bell.cubicTo(QPointF(6.8, -1.0), QPointF(5.5, -7.5), QPointF(0.0, -7.8))
            bell.closeSubpath()

            grad = QLinearGradient(QPointF(-6.0, -7.0), QPointF(6.0, 5.0))
            grad.setColorAt(0.0, QColor(255, 235, 148, int(250 * a)))
            grad.setColorAt(0.6, QColor(246, 188, 72, int(250 * a)))
            grad.setColorAt(1.0, QColor(214, 142, 36, int(248 * a)))
            painter.setPen(QPen(QColor(186, 118, 28, int(185 * a)), 1.0))
            painter.setBrush(grad)
            painter.drawPath(bell)

            # Bell clapper
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(218, 136, 36, int(240 * a)))
            painter.drawEllipse(QPointF(0.0, 5.6), 2.3, 2.3)

            # Tiny festive bow dot on top
            painter.setBrush(QColor(238, 86, 98, int(245 * a)))
            painter.drawEllipse(QPointF(-2.6, -7.8), 2.3, 1.6)
            painter.drawEllipse(QPointF(2.6, -7.8), 2.3, 1.6)
            painter.drawEllipse(QPointF(0.0, -7.8), 1.4, 1.4)

        painter.restore()

    def _paint_collapsed_content(self, painter: QPainter, card: QRectF, alpha: float) -> None:
        hv = self._hover_spring.value
        body_mid_y = card.top() + (card.height() - 10.0) * 0.5

        # Left icon
        self._paint_cute_icon(painter, card.left() + 23.0, body_mid_y + 1.0, 21.0, alpha)

        # Countdown digits + subtitle positioned stably on the left-center so hover buttons never squeeze text
        text_left = card.left() + 41.0
        text_right = card.right() - 12.0 - hv * 102.0
        text_w = max(72.0, text_right - text_left)

        num_font = QFont("Microsoft YaHei UI", 14)
        num_font.setBold(True)
        num_rect = QRectF(text_left, card.top() + 9.0, text_w, 25.0)
        self._timer_odo.paint(
            painter,
            num_rect,
            num_font,
            QColor(250, 252, 255, int(248 * alpha)),
            align_center=True,
            roll_distance=7.0,
        )

        # Subtitle line
        if self.timer.label:
            sub = self.timer.label
        elif self.timer.mode == "break":
            sub = "休息时光 ☕"
        elif self.timer.state == "running":
            sub = "专注进行中"
        elif self.timer.state == "paused":
            sub = "已暂停"
        else:
            sub = "点击展开 · 专注"

        sub_font = QFont("Microsoft YaHei UI", 7)
        sub_font.setWeight(QFont.Weight.Medium)
        fm_sub = QFontMetrics(sub_font)
        elided_sub = fm_sub.elidedText(sub, Qt.TextElideMode.ElideRight, int(text_w))
        painter.save()
        painter.setFont(sub_font)
        painter.setPen(QColor(232, 214, 186, int(218 * alpha)))
        painter.drawText(
            QRectF(text_left, card.top() + 33.5, text_w, 16.0),
            Qt.AlignmentFlag.AlignCenter,
            elided_sub,
        )
        painter.restore()

        # 4 Hover circular action buttons (Play/Pause, Reset, Expand, Close/Hide)
        btn_alpha = alpha * clamp(hv, 0.0, 1.0)
        if btn_alpha > 0.03:
            btns = self._collapsed_button_rects(card)
            slide_dx = (1.0 - hv) * 6.0
            for key, r in btns.items():
                br = r.translated(slide_dx, 0.0)
                bscale = self._btn_scales[key].value
                is_hov = self._hover_target == key
                painter.save()
                bc = br.center()
                painter.translate(bc)
                painter.scale(bscale, bscale)
                painter.translate(-bc)

                if key == "mini_hide" and is_hov:
                    painter.setPen(QPen(QColor(255, 200, 206, int(145 * btn_alpha)), 0.9))
                    painter.setBrush(QColor(240, 100, 114, int(175 * btn_alpha)))
                else:
                    bg_a = int((86 if is_hov else 52) * btn_alpha)
                    painter.setPen(QPen(QColor(255, 244, 224, int(92 * btn_alpha)), 0.9))
                    painter.setBrush(QColor(255, 255, 255, bg_a))
                painter.drawEllipse(br)

                ic_col = QColor(255, 252, 252, int(250 * btn_alpha)) if (key == "mini_hide" and is_hov) else QColor(255, 245, 228, int(245 * btn_alpha))
                pen = QPen(ic_col, 1.45)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                if key == "mini_toggle":
                    if self.timer.state == "running":
                        painter.drawLine(QPointF(bc.x() - 2.0, bc.y() - 3.0), QPointF(bc.x() - 2.0, bc.y() + 3.0))
                        painter.drawLine(QPointF(bc.x() + 2.0, bc.y() - 3.0), QPointF(bc.x() + 2.0, bc.y() + 3.0))
                    else:
                        tri = QPainterPath()
                        tri.moveTo(QPointF(bc.x() - 2.2, bc.y() - 3.4))
                        tri.lineTo(QPointF(bc.x() + 3.6, bc.y()))
                        tri.lineTo(QPointF(bc.x() - 2.2, bc.y() + 3.4))
                        tri.closeSubpath()
                        painter.setBrush(ic_col)
                        painter.drawPath(tri)
                elif key == "mini_reset":
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawArc(QRectF(bc.x() - 3.6, bc.y() - 3.6, 7.2, 7.2), 40 * 16, 280 * 16)
                    painter.drawLine(QPointF(bc.x() + 1.5, bc.y() - 4.0), QPointF(bc.x() + 3.4, bc.y() - 2.4))
                elif key == "mini_expand":
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(ic_col)
                    for dx_dot in (-3.4, 0.0, 3.4):
                        painter.drawEllipse(QPointF(bc.x() + dx_dot, bc.y()), 1.25, 1.25)
                elif key == "mini_hide":
                    painter.drawLine(QPointF(bc.x() - 3.0, bc.y() - 3.0), QPointF(bc.x() + 3.0, bc.y() + 3.0))
                    painter.drawLine(QPointF(bc.x() + 3.0, bc.y() - 3.0), QPointF(bc.x() - 3.0, bc.y() + 3.0))
                painter.restore()

        # Bottom warm-gold rounded progress track + periodic diagonal sheen + glowing snowflake tip
        track_rect = QRectF(card.left() + 14.0, card.bottom() - 8.5, card.width() - 28.0, 3.5)
        prog = clamp(self._progress_spring.value, 0.0, 1.0)
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, int(40 * alpha)))
        painter.drawRoundedRect(track_rect, 1.75, 1.75)

        if prog > 0.005:
            fill_w = max(4.0, track_rect.width() * prog)
            fill_rect = QRectF(track_rect.left(), track_rect.top(), fill_w, track_rect.height())
            fgrad = QLinearGradient(fill_rect.topLeft(), fill_rect.topRight())
            if self.timer.mode == "break":
                fgrad.setColorAt(0.0, QColor(102, 212, 166, int(245 * alpha)))
                fgrad.setColorAt(1.0, QColor(186, 246, 216, int(250 * alpha)))
            else:
                fgrad.setColorAt(0.0, QColor(246, 178, 86, int(245 * alpha)))
                fgrad.setColorAt(1.0, QColor(255, 228, 152, int(252 * alpha)))
            painter.setBrush(fgrad)
            painter.drawRoundedRect(fill_rect, 1.75, 1.75)

            # Diagonal soft light sweep every ~8.5s while running
            if self.timer.state == "running" and self._sheen_phase < 1.25:
                sp = self._sheen_phase / 1.25
                clip = QPainterPath()
                clip.addRoundedRect(fill_rect, 1.75, 1.75)
                painter.save()
                painter.setClipPath(clip)
                sx = lerp(fill_rect.left() - 22.0, fill_rect.right() + 22.0, sp)
                sgrad = QLinearGradient(QPointF(sx - 14.0, fill_rect.top()), QPointF(sx + 14.0, fill_rect.bottom()))
                sgrad.setColorAt(0.0, QColor(255, 255, 255, 0))
                sgrad.setColorAt(0.5, QColor(255, 255, 255, int(135 * alpha)))
                sgrad.setColorAt(1.0, QColor(255, 255, 255, 0))
                painter.setBrush(sgrad)
                painter.drawRect(fill_rect)
                painter.restore()

            # Glowing tiny 6-arm snowflake tracking the tip
            tip_x = track_rect.left() + fill_w
            tip_y = track_rect.center().y()
            glow = QRadialGradient(QPointF(tip_x, tip_y), 7.5)
            glow.setColorAt(0.0, QColor(255, 242, 185, int(175 * alpha)))
            glow.setColorAt(1.0, QColor(255, 232, 160, 0))
            painter.setBrush(glow)
            painter.drawEllipse(QPointF(tip_x, tip_y), 7.5, 7.5)

            sf_pen = QPen(QColor(255, 252, 240, int(245 * alpha)), 1.0)
            sf_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(sf_pen)
            painter.translate(tip_x, tip_y)
            painter.rotate(prog * 180.0)
            for k in range(3):
                ang = math.radians(k * 60.0)
                dx = math.sin(ang) * 3.1
                dy = math.cos(ang) * 3.1
                painter.drawLine(QPointF(-dx, -dy), QPointF(dx, dy))
        painter.restore()

    def _stagger_section(self, morph_v: float, start_at: float) -> tuple[float, float]:
        """Return `(section_alpha, y_lift_px)` with staggered entrance or fast collapse fade."""
        if self._collapsing:
            a = self._collapse_content_alpha
            return (a, (1.0 - a) * 4.0)
        p = clamp((morph_v - start_at) / 0.24, 0.0, 1.0)
        eased = ease_out_cubic(p)
        return (eased, (1.0 - eased) * 6.0)

    def _paint_expanded_content(self, painter: QPainter, card: QRectF, morph_v: float) -> None:
        layout = self._expanded_layout(card)

        # Row 0: Header (stagger 0.40)
        a0, dy0 = self._stagger_section(morph_v, 0.40)
        if a0 > 0.02:
            painter.save()
            painter.translate(0.0, dy0)
            self._paint_cute_icon(painter, card.left() + 29.0, card.top() + 27.0, 20.0, a0)

            tfont = QFont("Microsoft YaHei UI", 10)
            tfont.setBold(True)
            painter.setFont(tfont)
            painter.setPen(QColor(47, 36, 29, int(248 * a0)))
            painter.drawText(
                QRectF(card.left() + 45.0, card.top() + 15.0, 110.0, 24.0),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "冬日专注钟",
            )

            badge_text = "休息中" if self.timer.mode == "break" else ("专注中" if self.timer.state == "running" else self.timer.formatted_time())
            bfont = QFont("Microsoft YaHei UI", 8)
            bfont.setWeight(QFont.Weight.Medium)
            painter.setFont(bfont)
            badge_bg = QColor(232, 248, 238, int(230 * a0)) if self.timer.mode == "break" else QColor(255, 234, 237, int(240 * a0))
            badge_fg = QColor(42, 138, 92, int(245 * a0)) if self.timer.mode == "break" else QColor(216, 66, 82, int(248 * a0))
            badge_r = QRectF(card.left() + 132.0, card.top() + 17.5, 52.0, 20.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(badge_bg)
            painter.drawRoundedRect(badge_r, 10.0, 10.0)
            painter.setPen(badge_fg)
            painter.drawText(badge_r, Qt.AlignmentFlag.AlignCenter, badge_text)

            # Top-right: collapse-to-pill (▾) & close/hide widget (×)
            col_r = layout["collapse"]
            col_s = self._btn_scales["collapse"].value
            col_c = col_r.center()
            painter.save()
            painter.translate(col_c)
            painter.scale(col_s, col_s)
            painter.translate(-col_c)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(236, 226, 214, int((235 if self._hover_target == "collapse" else 175) * a0)))
            painter.drawEllipse(col_r)
            cpen = QPen(QColor(112, 92, 78, int(240 * a0)), 1.55)
            cpen.setCapStyle(Qt.PenCapStyle.RoundCap)
            cpen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(cpen)
            painter.drawLine(QPointF(col_c.x() - 3.8, col_c.y() - 1.5), QPointF(col_c.x(), col_c.y() + 2.3))
            painter.drawLine(QPointF(col_c.x(), col_c.y() + 2.3), QPointF(col_c.x() + 3.8, col_c.y() - 1.5))
            painter.restore()

            hr = layout["hide_widget"]
            hs = self._btn_scales["hide_widget"].value
            hc = hr.center()
            hov_hide = self._hover_target == "hide_widget"
            painter.save()
            painter.translate(hc)
            painter.scale(hs, hs)
            painter.translate(-hc)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(
                QColor(255, 228, 231, int(248 * a0))
                if hov_hide
                else QColor(236, 226, 214, int(175 * a0))
            )
            painter.drawEllipse(hr)
            xpen = QPen(
                QColor(220, 48, 66, int(250 * a0)) if hov_hide else QColor(112, 92, 78, int(240 * a0)),
                1.5,
            )
            xpen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(xpen)
            painter.drawLine(QPointF(hc.x() - 3.5, hc.y() - 3.5), QPointF(hc.x() + 3.5, hc.y() + 3.5))
            painter.drawLine(QPointF(hc.x() + 3.5, hc.y() - 3.5), QPointF(hc.x() - 3.5, hc.y() + 3.5))
            painter.restore()
            painter.restore()

        # Segmented 3-Tab Bar with Worm-Stretch indicator
        atab, dyt = self._stagger_section(morph_v, 0.43)
        if atab > 0.02:
            painter.save()
            painter.translate(0.0, dyt)
            tbar = layout["tab_bar"]
            painter.setPen(QPen(QColor(230, 218, 204, int(195 * atab)), 1.0))
            painter.setBrush(QColor(244, 237, 228, int(242 * atab)))
            painter.drawRoundedRect(tbar, 9.5, 9.5)

            ts0, ts1 = self._tab_span.span
            tseg_w = tbar.width() / 3.0
            tp_l = tbar.left() + ts0 * tseg_w + 2.5
            tp_r = tbar.left() + ts1 * tseg_w - 2.5
            if tp_r < tp_l + 14.0:
                mid = 0.5 * (tp_l + tp_r)
                tp_l, tp_r = mid - 7.0, mid + 7.0
            tpill = QRectF(tp_l, tbar.top() + 2.5, tp_r - tp_l, tbar.height() - 5.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, int(248 * atab)))
            painter.drawRoundedRect(tpill, 7.5, 7.5)
            painter.setPen(QPen(QColor(240, 100, 114, int(65 * atab)), 0.8))
            painter.drawRoundedRect(tpill, 7.5, 7.5)

            t_center = 0.5 * (ts0 + ts1) - 0.5
            tb_font = QFont("Microsoft YaHei UI", 8)
            tb_font.setWeight(QFont.Weight.Medium)
            painter.setFont(tb_font)
            for idx, (tkey, tlabel) in enumerate(POMO_TABS):
                tr = layout[f"tab_{tkey}"]
                prox = clamp(1.0 - abs(t_center - float(idx)), 0.0, 1.0)
                tcol = lerp_color(QColor(122, 104, 92, int(235 * atab)), QColor(220, 56, 74, int(252 * atab)), prox)
                painter.setPen(tcol)
                painter.drawText(tr, Qt.AlignmentFlag.AlignCenter, tlabel)
            painter.restore()

        if self._active_tab == "sound":
            self._paint_sound_tab(painter, card, layout, morph_v)
            return
        if self._active_tab == "journal":
            self._paint_journal_tab(painter, card, layout, morph_v)
            return

        # Row 1: Preset Sliding Pill (stagger 0.47)
        a1, dy1 = self._stagger_section(morph_v, 0.47)
        if a1 > 0.02:
            painter.save()
            painter.translate(0.0, dy1)
            bar = layout["preset_bar"]
            painter.setPen(QPen(QColor(226, 214, 200, int(195 * a1)), 1.0))
            painter.setBrush(QColor(243, 236, 228, int(245 * a1)))
            painter.drawRoundedRect(bar, 11.0, 11.0)

            seg_w = bar.width() / 4.0
            s0, s1 = self._preset_span.span
            slider_center = 0.5 * (s0 + s1) - 0.5
            active_a = self._preset_active_alpha.value * a1
            if active_a > 0.02:
                pill_left = bar.left() + s0 * seg_w + 3.0
                pill_right = bar.left() + s1 * seg_w - 3.0
                if pill_right < pill_left + 12.0:
                    mid = 0.5 * (pill_left + pill_right)
                    pill_left = mid - 6.0
                    pill_right = mid + 6.0
                pill_r = QRectF(pill_left, bar.top() + 3.0, pill_right - pill_left, bar.height() - 6.0)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(240, 100, 114, int(36 * active_a)))
                painter.drawRoundedRect(pill_r.adjusted(-1.0, 1.5, 1.0, 2.5), 9.0, 9.0)
                painter.setBrush(QColor(240, 100, 114, int(248 * active_a)))
                painter.drawRoundedRect(pill_r, 8.5, 8.5)

            pfont = QFont("Microsoft YaHei UI", 8)
            pfont.setWeight(QFont.Weight.Medium)
            painter.setFont(pfont)
            for idx, mins in enumerate(PRESET_MINUTES):
                seg_r = layout[f"preset_{idx}"]
                prox = clamp(1.0 - abs(slider_center - float(idx)), 0.0, 1.0) * self._preset_active_alpha.value
                col = lerp_color(QColor(110, 93, 82, int(240 * a1)), QColor(255, 255, 255, int(252 * a1)), prox)
                painter.setPen(col)
                painter.drawText(seg_r, Qt.AlignmentFlag.AlignCenter, f"{mins} 分")
            painter.restore()

        # Row 2: Custom Duration Stepper, Multi-Gear Progress, Scrub Ruler & Reset Dot (stagger 0.54)
        a2, dy2 = self._stagger_section(morph_v, 0.54)
        if a2 > 0.02:
            painter.save()
            painter.translate(0.0, dy2)
            for key, sign in (("minus", "-"), ("plus", "+")):
                sr = layout[key]
                sc = sr.center()
                scale = self._btn_scales[key].value
                is_hov = self._hover_target == key
                painter.save()
                painter.translate(sc)
                painter.scale(scale, scale)
                painter.translate(-sc)
                painter.setPen(QPen(QColor(226, 214, 200, int(190 * a2)), 1.0))
                painter.setBrush(QColor(246, 240, 232, int((255 if is_hov else 235) * a2)) if not is_hov else QColor(255, 234, 237, int(245 * a2)))
                painter.drawRoundedRect(sr, 10.0, 10.0)

                sp_pen = QPen(QColor(220, 68, 84, int(245 * a2)) if is_hov else QColor(88, 71, 60, int(240 * a2)), 1.75)
                sp_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(sp_pen)
                painter.drawLine(QPointF(sc.x() - 4.5, sc.y()), QPointF(sc.x() + 4.5, sc.y()))
                if sign == "+":
                    painter.drawLine(QPointF(sc.x(), sc.y() - 4.5), QPointF(sc.x(), sc.y() + 4.5))

                # Long-press gear shift progress arc around held button
                if self._hold_btn == key and self._hold_gear_progress > 0.02:
                    ring_pen = QPen(QColor(240, 100, 114, int(235 * a2)), 2.1)
                    ring_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(ring_pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    arc_rect = sr.adjusted(-2.5, -2.5, 2.5, 2.5)
                    painter.drawArc(arc_rect, 90 * 16, -int(round(360.0 * self._hold_gear_progress * 16.0)))
                painter.restore()

            mr = layout["minutes_center"]
            if not self._minutes_edit.isVisible():
                scrub_a = clamp(max(self._scrub_hover_spring.value, 1.0 if self._scrubbing else 0.0), 0.0, 1.0) * a2
                if scrub_a > 0.03:
                    # Horizontal scrub tick ruler synced with delta
                    painter.save()
                    ruler_clip = QPainterPath()
                    ruler_clip.addRoundedRect(mr.adjusted(6.0, 2.0, -6.0, -1.0), 6.0, 6.0)
                    painter.setClipPath(ruler_clip)
                    shift_px = (self._custom_minutes * 8.0 + self._scrub_ruler_offset) % 10.0
                    tick_pen = QPen(QColor(216, 98, 110, int((135 if self._scrubbing else 85) * scrub_a)), 1.0)
                    painter.setPen(tick_pen)
                    tx = mr.left() + 8.0 - shift_px
                    idx_tick = 0
                    while tx < mr.right() - 8.0:
                        th = 5.5 if (idx_tick % 2 == 0) else 3.0
                        painter.drawLine(QPointF(tx, mr.bottom() - th), QPointF(tx, mr.bottom() - 0.5))
                        tx += 8.0
                        idx_tick += 1
                    painter.restore()

                mfont = QFont("Microsoft YaHei UI", 18)
                mfont.setBold(True)
                ufont = QFont("Microsoft YaHei UI", 9)
                ufont.setWeight(QFont.Weight.Medium)
                num_w = OdometerDisplay.measure_width(self._minutes_odo.text, mfont)
                unit_w = float(QFontMetrics(ufont).horizontalAdvance("分钟"))
                total_w = num_w + 5.0 + unit_w
                bounce_x = self._limit_bounce_spring.value
                sx = mr.center().x() - total_w * 0.5 + bounce_x

                self._minutes_odo.paint(
                    painter,
                    QRectF(sx, mr.top(), num_w, mr.height()),
                    mfont,
                    QColor(46, 34, 27, int(250 * a2)),
                    align_center=True,
                    roll_distance=8.0,
                )
                painter.setFont(ufont)
                painter.setPen(QColor(138, 121, 109, int(235 * a2)))
                painter.drawText(
                    QRectF(sx + num_w + 5.0, mr.top() + 5.0, unit_w + 4.0, mr.height() - 6.0),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    "分钟",
                )

                # Floating gear pill when auto-repeat shifts (`x1 / x5 / x25`)
                if self._hold_btn in ("minus", "plus") and self._hold_elapsed >= _HOLD_DELAY:
                    gfont = QFont("Microsoft YaHei UI", 7)
                    gfont.setBold(True)
                    g_rect = QRectF(mr.center().x() - 16.0, mr.top() - 7.0, 32.0, 14.0)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(240, 100, 114, int(235 * a2)))
                    painter.drawRoundedRect(g_rect, 7.0, 7.0)
                    painter.setFont(gfont)
                    painter.setPen(QColor(255, 255, 255, int(250 * a2)))
                    painter.drawText(g_rect, Qt.AlignmentFlag.AlignCenter, f"×{self._hold_gear}")
            else:
                painter.setPen(QPen(QColor(240, 100, 114, int(185 * a2)), 1.2))
                painter.setBrush(QColor(255, 255, 255, int(225 * a2)))
                painter.drawRoundedRect(mr.adjusted(20.0, 5.0, -20.0, -5.0), 9.0, 9.0)

            # Reset Dot (DawnUI 07·28): dot when != 25, expands to rewind arrow on hover
            dot_scale = clamp(self._reset_dot_spring.value, 0.0, 1.0)
            if dot_scale > 0.05:
                dr = layout["reset_dot"]
                dc = dr.center()
                hov_dot = clamp(self._reset_dot_hover_spring.value, 0.0, 1.0)
                radius_d = lerp(3.2, 8.0, hov_dot) * dot_scale
                painter.save()
                dot_bg = lerp_color(QColor(240, 100, 114, int(245 * a2)), QColor(255, 228, 231, int(250 * a2)), hov_dot)
                painter.setPen(Qt.PenStyle.NoPen if hov_dot < 0.3 else QPen(QColor(240, 100, 114, int(210 * hov_dot * a2)), 1.0))
                painter.setBrush(dot_bg)
                painter.drawEllipse(dc, radius_d, radius_d)
                if hov_dot > 0.25:
                    rpen = QPen(QColor(220, 48, 66, int(245 * hov_dot * a2)), 1.35)
                    rpen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    painter.setPen(rpen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawArc(QRectF(dc.x() - 4.0, dc.y() - 4.0, 8.0, 8.0), 45 * 16, 260 * 16)
                    painter.drawLine(QPointF(dc.x() - 4.3, dc.y() - 1.2), QPointF(dc.x() - 2.4, dc.y() - 3.6))
                    painter.drawLine(QPointF(dc.x() - 4.3, dc.y() - 1.2), QPointF(dc.x() - 1.8, dc.y() - 0.6))
                painter.restore()
            painter.restore()

        # Row 3: Focus Tag Input + Count Ring + Stretch-Knob Auto-Break Switch (stagger 0.61)
        a3, dy3 = self._stagger_section(morph_v, 0.61)
        if a3 > 0.02:
            painter.save()
            painter.translate(0.0, dy3)
            lr = layout["label_box"]
            focused = self._label_edit.hasFocus()
            bcol = QColor(240, 100, 114, int(175 * a3)) if focused else QColor(230, 221, 209, int(215 * a3))
            painter.setPen(QPen(bcol, 1.1 if focused else 1.0))
            painter.setBrush(QColor(246, 241, 234, int(245 * a3)))
            painter.drawRoundedRect(lr, 10.0, 10.0)

            if not self._label_edit.isVisible():
                lfont = QFont("Microsoft YaHei UI", 9)
                txt = self.timer.label or "专注小标签（如：写代码，可留空）"
                fg = QColor(58, 44, 34, int(245 * a3)) if self.timer.label else QColor(156, 141, 128, int(220 * a3))
                painter.setFont(lfont)
                painter.setPen(fg)
                painter.drawText(lr.adjusted(12.0, 0.0, -32.0, 0.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)

            # Focus Tag Character Count Ring (DawnUI 07·17)
            tag_cnt = len(self.timer.label)
            if tag_cnt > 0:
                rc = QPointF(lr.right() - 15.0, lr.center().y())
                rr = 6.2
                ratio = clamp(tag_cnt / float(TAG_LIMIT), 0.0, 1.0)
                if tag_cnt >= 23:
                    ring_col = QColor(232, 68, 84, int(245 * a3))
                elif tag_cnt >= TAG_WARN_AT:
                    ring_col = QColor(230, 138, 30, int(245 * a3))
                else:
                    ring_col = QColor(156, 141, 128, int(215 * a3))

                painter.save()
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(220, 208, 195, int(190 * a3)), 1.6))
                painter.drawEllipse(rc, rr, rr)
                arc_pen = QPen(ring_col, 1.8)
                arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(arc_pen)
                painter.drawArc(QRectF(rc.x() - rr, rc.y() - rr, rr * 2.0, rr * 2.0), 90 * 16, -int(round(ratio * 360.0 * 16.0)))
                if tag_cnt >= TAG_WARN_AT:
                    cfont = QFont("Microsoft YaHei UI", 6)
                    cfont.setBold(True)
                    painter.setFont(cfont)
                    painter.setPen(ring_col)
                    painter.drawText(QRectF(rc.x() - 7.0, rc.y() - 6.0, 14.0, 12.0), Qt.AlignmentFlag.AlignCenter, str(max(0, TAG_LIMIT - tag_cnt)))
                painter.restore()

            br = layout["break_row"]
            bfont = QFont("Microsoft YaHei UI", 9)
            painter.setFont(bfont)
            painter.setPen(QColor(85, 70, 59, int(242 * a3)))
            painter.drawText(
                QRectF(br.left(), br.top(), br.width() - 48.0, br.height()),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                "完成后自动开启 5 分钟休息",
            )

            sw = layout["break_switch"]
            bt = clamp(self._break_toggle_spring.value, 0.0, 1.0)
            track_col = lerp_color(QColor(223, 213, 202, int(240 * a3)), QColor(240, 100, 114, int(248 * a3)), bt)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(track_col)
            painter.drawRoundedRect(sw, sw.height() * 0.5, sw.height() * 0.5)

            knob_h = 17.0
            knob_stretch = clamp(
                abs(self._break_toggle_spring.velocity) * 0.45
                + (1.8 if self._pressed_target in ("break_switch", "break_row") else 0.0),
                0.0,
                3.8,
            )
            knob_w = knob_h + knob_stretch
            kx = lerp(sw.left() + 2.0, sw.right() - knob_w - 2.0, bt)
            ky = sw.center().y() - knob_h * 0.5
            painter.setBrush(QColor(15, 23, 42, int(28 * a3)))
            painter.drawRoundedRect(QRectF(kx, ky + 1.0, knob_w, knob_h), knob_h * 0.5, knob_h * 0.5)
            painter.setBrush(QColor(255, 255, 255, int(252 * a3)))
            painter.drawRoundedRect(QRectF(kx, ky, knob_w, knob_h), knob_h * 0.5, knob_h * 0.5)
            painter.restore()

        # Row 4: Primary Coral Action Button(s) (stagger 0.68)
        a4, dy4 = self._stagger_section(morph_v, 0.68)
        if a4 > 0.02:
            painter.save()
            painter.translate(0.0, dy4)
            cfont = QFont("Microsoft YaHei UI", 10)
            cfont.setBold(True)
            painter.setFont(cfont)

            cr = layout["cta_primary"]
            cs = self._btn_scales["cta_primary"].value
            cc = cr.center()
            hov_p = self._hover_target == "cta_primary"
            painter.save()
            painter.translate(cc)
            painter.scale(cs, cs)
            painter.translate(-cc)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(228, 83, 99, int(44 * a4)))
            painter.drawRoundedRect(cr.adjusted(-1.0, 2.0, 1.0, 3.5), 13.0, 13.0)

            cgrad = QLinearGradient(cr.topLeft(), cr.bottomRight())
            if hov_p:
                cgrad.setColorAt(0.0, QColor(246, 114, 126, int(252 * a4)))
                cgrad.setColorAt(1.0, QColor(234, 92, 108, int(252 * a4)))
            else:
                cgrad.setColorAt(0.0, QColor(242, 104, 118, int(250 * a4)))
                cgrad.setColorAt(1.0, QColor(228, 83, 99, int(250 * a4)))
            painter.setBrush(cgrad)
            painter.drawRoundedRect(cr, 12.0, 12.0)

            cta_label = "开始专注" if self.timer.state == "idle" else ("暂停" if self.timer.state == "running" else "继续")
            painter.setPen(QColor(255, 255, 255, int(252 * a4)))
            painter.drawText(cr, Qt.AlignmentFlag.AlignCenter, cta_label)
            painter.restore()

            sr = layout.get("cta_stop")
            if sr is not None:
                ss = self._btn_scales["cta_stop"].value
                sc = sr.center()
                hov_s = self._hover_target == "cta_stop"
                painter.save()
                painter.translate(sc)
                painter.scale(ss, ss)
                painter.translate(-sc)
                painter.setPen(QPen(QColor(226, 214, 200, int(210 * a4)), 1.0))
                painter.setBrush(QColor(243, 236, 228, int((255 if hov_s else 235) * a4)))
                painter.drawRoundedRect(sr, 12.0, 12.0)
                painter.setPen(QColor(94, 77, 66, int(245 * a4)))
                painter.drawText(sr, Qt.AlignmentFlag.AlignCenter, "结束")
                painter.restore()

            painter.restore()

    def _paint_sound_tab(self, painter: QPainter, card: QRectF, layout: dict[str, QRectF], morph_v: float) -> None:
        a, dy = self._stagger_section(morph_v, 0.46)
        if a <= 0.02:
            return
        painter.save()
        painter.translate(0.0, dy)

        inner_x = card.left() + 18.0
        inner_w = card.width() - 36.0
        hfont = QFont("Microsoft YaHei UI", 8)
        painter.setFont(hfont)
        painter.setPen(QColor(138, 121, 109, int(235 * a)))
        painter.drawText(QRectF(inner_x, card.top() + 84.0, inner_w, 16.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "冬日白噪音混音")
        sfont = QFont("Microsoft YaHei UI", 7)
        painter.setFont(sfont)
        painter.setPen(QColor(168, 148, 134, int(225 * a)))
        painter.drawText(QRectF(inner_x, card.top() + 84.0, inner_w, 16.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "↓ 下拉精调 0.1×")

        lfont = QFont("Microsoft YaHei UI", 9)
        lfont.setWeight(QFont.Weight.Medium)
        vfont = QFont("Consolas", 9)
        vfont.setBold(True)

        for tk, _, _ in _VERNIER_TRACKS:
            st = self._vernier_tracks[tk]
            rr = layout[f"vernier_row_{tk}"]
            tr = layout[f"vernier_track_{tk}"]
            is_active = self._active_vernier == tk

            painter.setFont(lfont)
            painter.setPen(QColor(58, 44, 34, int(245 * a)))
            painter.drawText(QRectF(rr.left(), rr.top(), rr.width() - 56.0, 20.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, st.label)

            val_txt = f"{st.value:.1f}%" if st.fine_decimals else f"{int(round(st.value))}%"
            painter.setFont(vfont)
            painter.setPen(QColor(220, 68, 84, int(248 * a)) if st.value > 0.5 else QColor(156, 141, 128, int(230 * a)))
            painter.drawText(QRectF(rr.left(), rr.top(), rr.width(), 20.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, val_txt)

            # Vernier slider track
            x0 = tr.left() + 8.0
            x1 = tr.right() - 8.0
            span_w = max(20.0, x1 - x0)
            cy = tr.center().y()
            ov = st.overshoot_sp.value
            disp_u = clamp(st.spring.value, 0.0, 100.0)
            tx = clamp(x0 + (disp_u / 100.0) * span_w + ov, x0 - 5.0, x1 + 5.0)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(232, 222, 210, int(235 * a)))
            painter.drawRoundedRect(QRectF(x0, cy - 2.2, span_w, 4.4), 2.2, 2.2)

            if disp_u > 0.5 or tx > x0:
                fill_w = max(0.0, tx - x0)
                fgrad = QLinearGradient(QPointF(x0, cy), QPointF(x0 + fill_w, cy))
                fgrad.setColorAt(0.0, QColor(245, 168, 118, int(240 * a)))
                fgrad.setColorAt(1.0, QColor(240, 100, 114, int(248 * a)))
                painter.setBrush(fgrad)
                painter.drawRoundedRect(QRectF(x0, cy - 2.2, fill_w, 4.4), 2.2, 2.2)

            # Vernier fine-rate loupe ticks when pulling away from track
            if is_active and st.zone > 0:
                loupe_r = QRectF(clamp(tx - 64.0, rr.left(), rr.right() - 128.0), cy + 7.0, 128.0, 15.0)
                painter.setPen(QPen(QColor(240, 100, 114, int(130 * a)), 0.9))
                painter.setBrush(QColor(255, 252, 248, int(248 * a)))
                painter.drawRoundedRect(loupe_r, 5.5, 5.5)
                painter.setFont(QFont("Consolas", 7))
                painter.setPen(QColor(220, 68, 84, int(250 * a)))
                painter.drawText(loupe_r.adjusted(5.0, 0.0, -5.0, 0.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"精调 {_VERNIER_LABELS[st.zone]}")
                # Miniature 9:10 vernier caliper ticks on right half of loupe
                t_pen = QPen(QColor(180, 148, 136, int(195 * a)), 0.9)
                painter.setPen(t_pen)
                for k in range(11):
                    kx = loupe_r.right() - 56.0 + k * 4.8 + ((st.value * 4.8) % 4.8 - 2.4) * 0.4
                    if loupe_r.left() + 44.0 <= kx <= loupe_r.right() - 4.0:
                        painter.drawLine(QPointF(kx, loupe_r.bottom() - (6.0 if k % 5 == 0 else 3.5)), QPointF(kx, loupe_r.bottom() - 1.5))

            # Knob with soft cast shadow
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(15, 23, 42, int(34 * a)))
            painter.drawEllipse(QPointF(tx, cy + 1.0), 6.8, 6.8)
            painter.setPen(QPen(QColor(240, 100, 114, int(225 * a)) if (is_active or self._hover_target == f"vernier_track_{tk}") else QColor(218, 204, 188, int(230 * a)), 1.4))
            painter.setBrush(QColor(255, 255, 255, int(252 * a)))
            painter.drawEllipse(QPointF(tx, cy), 6.2, 6.2)

        # Auto fade-in with focus switch
        ar = layout["sound_auto_row"]
        painter.setFont(QFont("Microsoft YaHei UI", 8))
        painter.setPen(QColor(85, 70, 59, int(242 * a)))
        painter.drawText(QRectF(ar.left(), ar.top(), ar.width() - 48.0, ar.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "专注时自动淡入声景")

        sw = layout["sound_auto_switch"]
        st_v = clamp(self._sound_auto_spring.value, 0.0, 1.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(lerp_color(QColor(223, 213, 202, int(240 * a)), QColor(240, 100, 114, int(248 * a)), st_v))
        painter.drawRoundedRect(sw, sw.height() * 0.5, sw.height() * 0.5)
        ks = clamp(abs(self._sound_auto_spring.velocity) * 0.45, 0.0, 3.6)
        kw = 17.0 + ks
        kx = lerp(sw.left() + 2.0, sw.right() - kw - 2.0, st_v)
        painter.setBrush(QColor(255, 255, 255, int(252 * a)))
        painter.drawRoundedRect(QRectF(kx, sw.center().y() - 8.5, kw, 17.0), 8.5, 8.5)

        # Preview / Mute-all buttons
        for bkey, label, primary in (
            ("sound_preview", "⏸ 停止试听" if self._ambient_previewing else "🎧 试听当前混音", True),
            ("sound_mute_all", "静音归零", False),
        ):
            br = layout[bkey]
            bs = self._btn_scales[bkey].value
            bc = br.center()
            painter.save()
            painter.translate(bc)
            painter.scale(bs, bs)
            painter.translate(-bc)
            painter.setPen(Qt.PenStyle.NoPen if primary else QPen(QColor(226, 214, 200, int(210 * a)), 1.0))
            if primary:
                painter.setBrush(QColor(240, 100, 114, int((252 if self._ambient_previewing else 235) * a)))
                painter.setFont(lfont)
                painter.drawRoundedRect(br, 10.0, 10.0)
                painter.setPen(QColor(255, 255, 255, int(250 * a)))
            else:
                painter.setBrush(QColor(243, 236, 228, int(240 * a)))
                painter.setFont(QFont("Microsoft YaHei UI", 8))
                painter.drawRoundedRect(br, 10.0, 10.0)
                painter.setPen(QColor(94, 77, 66, int(245 * a)))
            painter.drawText(br, Qt.AlignmentFlag.AlignCenter, label)
            painter.restore()

        painter.restore()

    def _paint_journal_tab(self, painter: QPainter, card: QRectF, layout: dict[str, QRectF], morph_v: float) -> None:
        a, dy = self._stagger_section(morph_v, 0.46)
        if a <= 0.02:
            return
        painter.save()
        painter.translate(0.0, dy)

        sr = layout["journal_stats"]
        sfont = QFont("Microsoft YaHei UI", 8)
        sfont.setWeight(QFont.Weight.Medium)
        painter.setFont(sfont)
        painter.setPen(QColor(74, 54, 42, int(246 * a)))
        stats_txt = f"累计专注 {self.cfg.focus_total_minutes} 分钟 · 已完成 {self.cfg.focus_sessions_completed} 次"
        painter.drawText(QRectF(sr.left(), sr.top(), sr.width(), 18.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, stats_txt)

        # 7-day Snowflake Check-in Stamps
        today = datetime.now().date()
        stamp_set = set(self.cfg.daily_stamps)
        cell_w = sr.width() / 7.0
        for idx in range(7):
            day_d = today - timedelta(days=6 - idx)
            day_str = day_d.strftime("%Y-%m-%d")
            cx = sr.left() + (idx + 0.5) * cell_w
            cy = sr.top() + 31.0
            has_stamp = day_str in stamp_set
            painter.setPen(QPen(QColor(240, 180, 72, int(225 * a)) if has_stamp else QColor(216, 204, 192, int(185 * a)), 1.0))
            painter.setBrush(QColor(255, 242, 204, int(245 * a)) if has_stamp else QColor(246, 241, 234, int(215 * a)))
            painter.drawEllipse(QPointF(cx, cy), 10.0, 10.0)
            if has_stamp:
                fpen = QPen(QColor(226, 136, 36, int(250 * a)), 1.25)
                fpen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(fpen)
                for k in range(3):
                    ang = math.radians(k * 60.0)
                    dx = math.sin(ang) * 4.5
                    dy_l = math.cos(ang) * 4.5
                    painter.drawLine(QPointF(cx - dx, cy - dy_l), QPointF(cx + dx, cy + dy_l))
            else:
                painter.setFont(QFont("Microsoft YaHei UI", 6))
                painter.setPen(QColor(156, 141, 128, int(220 * a)))
                painter.drawText(QRectF(cx - 10.0, cy - 7.0, 20.0, 14.0), Qt.AlignmentFlag.AlignCenter, str(day_d.day))

        # Furnas Gaussian Fisheye List (DawnUI 07·07) for Opened Gift Notes
        fl = layout["fisheye_list"]
        painter.setPen(QPen(QColor(226, 214, 200, int(215 * a)), 1.0))
        painter.setBrush(QColor(249, 244, 238, int(245 * a)))
        painter.drawRoundedRect(fl, 10.0, 10.0)

        items = self._journal_items()
        if items:
            clip = QPainterPath()
            clip.addRoundedRect(fl.adjusted(1.0, 1.0, -1.0, -1.0), 9.0, 9.0)
            painter.save()
            painter.setClipPath(clip)

            focus_idx = self._fisheye_focus_sp.value
            weights = self.fisheye_weights(focus_idx, len(items))
            sum_w = max(1e-5, sum(weights))
            y_cur = fl.top() + 3.0
            avail_h = max(20.0, fl.height() - 6.0)
            hot_idx = round(self._fisheye_focus_sp.target) if self._fisheye_hover else -1

            for i, text in enumerate(items):
                rh = (weights[i] / sum_w) * avail_h
                row_r = QRectF(fl.left() + 4.0, y_cur, fl.width() - 8.0, rh)
                y_cur += rh

                if i == hot_idx:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(255, 234, 237, int(235 * a)))
                    painter.drawRoundedRect(row_r, 6.0, 6.0)

                pt_size = clamp(rh * 0.48, 4.5, 9.2)
                if pt_size >= 6.4:
                    fade = clamp((pt_size - 6.4) / 2.0, 0.0, 1.0)
                    rfont = QFont("Microsoft YaHei UI", max(6, int(round(pt_size))))
                    rfont.setWeight(QFont.Weight.Bold if i == hot_idx else QFont.Weight.Normal)
                    fm = QFontMetrics(rfont)
                    elided = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(max(30.0, row_r.width() - 14.0)))
                    painter.setFont(rfont)
                    col = QColor(200, 44, 62, int(250 * a * fade)) if i == hot_idx else QColor(74, 58, 48, int(235 * a * fade))
                    painter.setPen(col)
                    painter.drawText(row_r.adjusted(8.0, 0.0, -6.0, 0.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided)
                elif rh >= 2.2:
                    tick_w = clamp(len(text) * 4.2, 22.0, row_r.width() * 0.46)
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(210, 195, 180, int(165 * a)))
                    painter.drawRoundedRect(QRectF(row_r.left() + 8.0, row_r.center().y() - 0.6, tick_w, 1.2), 0.6, 0.6)
            painter.restore()

        # Bottom Self-Note Box ("Leave a note for next focus reward")
        hint_r = QRectF(fl.left(), fl.bottom() + 8.0, fl.width(), 18.0)
        painter.setFont(QFont("Microsoft YaHei UI", 7))
        if self._self_note_saved_banner > 0.0:
            painter.setPen(QColor(42, 138, 92, int(245 * a)))
            painter.drawText(hint_r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "💌 已封存，下次专注结束拆礼盒时展示！")
        elif self.cfg.next_self_note:
            painter.setPen(QColor(216, 78, 94, int(240 * a)))
            painter.drawText(hint_r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"💌 待拆封纸条：{self.cfg.next_self_note}")
        else:
            painter.setPen(QColor(138, 121, 109, int(230 * a)))
            painter.drawText(hint_r, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "写一句给下次专注结束的自己（点击列表可重放旧纸条）：")

        nb = layout["self_note_box"]
        focused = self._self_note_edit.hasFocus()
        painter.setPen(QPen(QColor(240, 100, 114, int(185 * a)) if focused else QColor(230, 221, 209, int(215 * a)), 1.0))
        painter.setBrush(QColor(246, 241, 234, int(245 * a)))
        painter.drawRoundedRect(nb, 10.0, 10.0)
        if not self._self_note_edit.isVisible():
            painter.setFont(QFont("Microsoft YaHei UI", 8))
            txt = self.cfg.next_self_note or "写一句给下次专注结束的自己..."
            painter.setPen(QColor(58, 44, 34, int(240 * a)) if self.cfg.next_self_note else QColor(156, 141, 128, int(220 * a)))
            painter.drawText(nb.adjusted(10.0, 0.0, -10.0, 0.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, txt)

        sb = layout["seal_note"]
        ss = self._btn_scales["seal_note"].value
        sc = sb.center()
        painter.save()
        painter.translate(sc)
        painter.scale(ss, ss)
        painter.translate(-sc)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(240, 100, 114, int(242 * a)))
        painter.drawRoundedRect(sb, 10.0, 10.0)
        b_font = QFont("Microsoft YaHei UI", 8)
        b_font.setBold(True)
        painter.setFont(b_font)
        painter.setPen(QColor(255, 255, 255, int(250 * a)))
        painter.drawText(sb, Qt.AlignmentFlag.AlignCenter, "封存")
        painter.restore()

        painter.restore()

    def get_diagnostics(self) -> dict[str, object]:
        ax, ay = self.anchor_point()
        card = self.current_card_rect()
        return {
            "visible": self.isVisible(),
            "expanded": self._expanded,
            "active_tab": self._active_tab,
            "collapsing": self._collapsing,
            "morph_value": round(self._morph_spring.value, 3),
            "hover_value": round(self._hover_spring.value, 3),
            "preset_slider": round(self._preset_span.span[0], 3),
            "preset_active_alpha": round(self._preset_active_alpha.value, 3),
            "custom_minutes": self._custom_minutes,
            "hold_gear": self._hold_gear,
            "reset_dot_value": round(self._reset_dot_spring.value, 3),
            "tag_count": len(self.timer.label),
            "tag_warning": len(self.timer.label) >= TAG_WARN_AT,
            "sound_volumes": {k: round(st.value, 1) for k, st in self._vernier_tracks.items()},
            "focus_sessions_completed": self.cfg.focus_sessions_completed,
            "daily_stamps": list(self.cfg.daily_stamps),
            "opened_note_count": len(self.cfg.opened_note_history),
            "next_self_note": self.cfg.next_self_note,
            "auto_break": self.timer.auto_break,
            "label": self.timer.label,
            "timer_mode": self.timer.mode,
            "timer_state": self.timer.state,
            "formatted_time": self.timer.formatted_time(),
            "anchor": [round(ax, 1), round(ay, 1)],
            "canvas_size": [self.width(), self.height()],
            "card_rect_local": [round(card.x(), 1), round(card.y(), 1), round(card.width(), 1), round(card.height(), 1)],
            "anim_resize_count": self._anim_resize_count,
            "anim_move_count": self._anim_move_count,
            "user_hiding": self._user_hiding,
            "vis_opacity": round(self._vis_opacity.value, 3),
            "window_opacity": round(self.windowOpacity(), 3),
        }
