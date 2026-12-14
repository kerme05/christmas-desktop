"""Unified 60fps damped-spring physics, color easing, rolling odometer digits, and soft shadows."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter

# Preset spring pairs: (stiffness, damping) tuned for crisp 150ms-350ms rhythm.
SPRING_MORPH: tuple[float, float] = (300.0, 24.5)   # ~300ms fluid card expand/collapse (~4% overshoot)
SPRING_POP: tuple[float, float] = (420.0, 29.0)     # ~200ms menu / capsule pop-in
SPRING_SLIDE: tuple[float, float] = (380.0, 29.0)   # ~190ms liquid pill / menu highlight tracking
SPRING_PRESS: tuple[float, float] = (560.0, 32.0)   # ~150ms button 0.95x -> 1.0x tactile rebound
SPRING_GENTLE: tuple[float, float] = (220.0, 23.0)  # ~320ms gentle fade / hover drift
SPRING_SQUASH: tuple[float, float] = (360.0, 16.5)  # ~280ms Q-elastic gift & completion bounce


def clamp(value: float, lo: float, hi: float) -> float:
    """Clamp scalar `value` into `[lo, hi]`."""
    return lo if value < lo else (hi if value > hi else value)


def lerp(a: float, b: float, t: float) -> float:
    """Linearly interpolate between `a` and `b` using factor `t`."""
    return a + (b - a) * t


def ease_out_cubic(t: float) -> float:
    """Decelerating cubic ease on clamped `[0, 1]`."""
    u = 1.0 - clamp(t, 0.0, 1.0)
    return 1.0 - u * u * u


def ease_in_cubic(t: float) -> float:
    """Accelerating cubic ease on clamped `[0, 1]`."""
    u = clamp(t, 0.0, 1.0)
    return u * u * u


def lerp_color(c1: QColor, c2: QColor, t: float) -> QColor:
    """Smoothly interpolate RGBA channels between two QColors."""
    u = clamp(t, 0.0, 1.0)
    return QColor(
        int(round(lerp(c1.red(), c2.red(), u))),
        int(round(lerp(c1.green(), c2.green(), u))),
        int(round(lerp(c1.blue(), c2.blue(), u))),
        int(round(lerp(c1.alpha(), c2.alpha(), u))),
    )


@dataclass(slots=True)
class SpringPhysics:
    """Sub-stepped semi-implicit Euler damped harmonic spring for 60fps UI motion."""

    value: float = 0.0
    target: float = 0.0
    velocity: float = 0.0
    stiffness: float = 300.0
    damping: float = 24.5
    mass: float = 1.0
    precision: float = 1e-3

    def set_target(self, target: float) -> None:
        """Retarget smoothly mid-flight while preserving position and velocity."""
        self.target = float(target)

    def impulse(self, dv: float) -> None:
        """Apply an instantaneous velocity impulse."""
        self.velocity += float(dv)

    def snap(self, value: float) -> None:
        """Immediately jump to `value` with zero residual velocity."""
        v = float(value)
        self.value = v
        self.target = v
        self.velocity = 0.0

    def is_settled(self) -> bool:
        """Return True when both displacement and velocity are within precision thresholds."""
        return (
            abs(self.value - self.target) < self.precision
            and abs(self.velocity) < self.precision * 12.0
        )

    def step(self, dt: float) -> float:
        """Advance spring simulation over `dt` seconds with sub-stepping for stability."""
        safe_dt = clamp(float(dt), 0.0, 0.05)
        if safe_dt <= 0.0 or self.is_settled():
            if self.is_settled():
                self.value = self.target
                self.velocity = 0.0
            return self.value

        max_sub_dt = 1.0 / 120.0
        inv_mass = 1.0 / max(1e-4, self.mass)
        remaining = safe_dt

        while remaining > 1e-7:
            h = min(remaining, max_sub_dt)
            acc = (-self.stiffness * (self.value - self.target) - self.damping * self.velocity) * inv_mass
            self.velocity += acc * h
            self.value += self.velocity * h
            remaining -= h

        if self.is_settled():
            self.value = self.target
            self.velocity = 0.0
        return self.value


@dataclass(slots=True)
class _OdometerSlot:
    prev_char: str
    curr_char: str
    direction: int = 1
    spring: SpringPhysics = field(
        default_factory=lambda: SpringPhysics(1.0, 1.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1])
    )


class OdometerDisplay:
    """Crisp tabular vertical rolling digits without horizontal jitter."""

    def __init__(self, initial_text: str = "") -> None:
        self._text: str = ""
        self._slots: list[_OdometerSlot] = []
        if initial_text:
            self.set_text(initial_text, animate=False)

    @property
    def text(self) -> str:
        return self._text

    def set_text(self, text: str, animate: bool = True, direction: int = 1) -> None:
        new_text = str(text)
        dir_sign = -1 if int(direction) < 0 else 1
        if new_text == self._text and len(self._slots) == len(new_text):
            return

        if not animate or len(new_text) != len(self._text) or not self._slots:
            prev_text = self._text
            new_slots: list[_OdometerSlot] = []
            diff = len(new_text) - len(prev_text)
            for idx, ch in enumerate(new_text):
                old_idx = idx - diff
                old_ch = prev_text[old_idx] if (0 <= old_idx < len(prev_text)) else ""
                if animate and ch.isdigit() and old_ch != ch:
                    sp = SpringPhysics(0.0, 1.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1])
                    new_slots.append(_OdometerSlot(prev_char=old_ch or " ", curr_char=ch, direction=dir_sign, spring=sp))
                else:
                    sp = SpringPhysics(1.0, 1.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1])
                    new_slots.append(_OdometerSlot(prev_char=ch, curr_char=ch, direction=dir_sign, spring=sp))
            self._slots = new_slots
            self._text = new_text
            return

        for idx, ch in enumerate(new_text):
            slot = self._slots[idx]
            if slot.curr_char == ch:
                continue
            if ch.isdigit() or slot.curr_char.isdigit():
                slot.prev_char = slot.curr_char
                slot.curr_char = ch
                slot.direction = dir_sign
                slot.spring.snap(0.0)
                slot.spring.set_target(1.0)
            else:
                slot.prev_char = ch
                slot.curr_char = ch
                slot.direction = dir_sign
                slot.spring.snap(1.0)
        self._text = new_text

    def is_animating(self) -> bool:
        return any(not s.spring.is_settled() for s in self._slots)

    def update(self, dt: float) -> bool:
        animating = False
        for slot in self._slots:
            if not slot.spring.is_settled():
                slot.spring.step(dt)
                animating = True
        return animating

    @staticmethod
    def measure_width(text: str, font: QFont) -> float:
        fm = QFontMetrics(font)
        digit_adv = float(max(fm.horizontalAdvance(d) for d in "0123456789"))
        colon_adv = float(max(3, fm.horizontalAdvance(":")))
        total = 0.0
        for ch in text:
            if ch.isdigit():
                total += digit_adv
            elif ch == ":":
                total += colon_adv
            else:
                total += float(fm.horizontalAdvance(ch))
        return total

    def paint(
        self,
        painter: QPainter,
        rect: QRectF,
        font: QFont,
        color: QColor,
        align_center: bool = True,
        roll_distance: float = 8.0,
    ) -> None:
        if not self._slots or color.alpha() <= 2:
            return

        fm = QFontMetrics(font)
        digit_adv = float(max(fm.horizontalAdvance(d) for d in "0123456789"))
        colon_adv = float(max(3, fm.horizontalAdvance(":")))
        widths: list[float] = []
        total_w = 0.0
        for slot in self._slots:
            ch = slot.curr_char
            if ch.isdigit():
                w = digit_adv
            elif ch == ":":
                w = colon_adv
            else:
                w = float(max(2, fm.horizontalAdvance(ch)))
            widths.append(w)
            total_w += w

        x_cursor = rect.center().x() - total_w * 0.5 if align_center else rect.left()
        clip_op = Qt.ClipOperation.IntersectClip if painter.hasClipping() else Qt.ClipOperation.ReplaceClip
        base_alpha = color.alpha()

        painter.save()
        painter.setFont(font)

        for slot, w in zip(self._slots, widths):
            slot_rect = QRectF(x_cursor, rect.top(), w, rect.height())
            x_cursor += w

            p = slot.spring.value
            if slot.spring.is_settled() or slot.prev_char == slot.curr_char:
                painter.setPen(color)
                painter.drawText(slot_rect, Qt.AlignmentFlag.AlignCenter, slot.curr_char)
                continue

            painter.save()
            painter.setClipRect(slot_rect.adjusted(-1.0, 0.0, 1.0, 0.0), clip_op)

            out_alpha = clamp(1.0 - p, 0.0, 1.0)
            if out_alpha > 0.02 and slot.prev_char.strip():
                dy_out = -p * roll_distance * slot.direction
                c_out = QColor(color.red(), color.green(), color.blue(), int(round(base_alpha * out_alpha)))
                painter.setPen(c_out)
                painter.drawText(
                    slot_rect.translated(0.0, dy_out),
                    Qt.AlignmentFlag.AlignCenter,
                    slot.prev_char,
                )

            in_alpha = clamp(p, 0.0, 1.0)
            if in_alpha > 0.02:
                dy_in = (1.0 - p) * roll_distance * slot.direction
                c_in = QColor(color.red(), color.green(), color.blue(), int(round(base_alpha * in_alpha)))
                painter.setPen(c_in)
                painter.drawText(
                    slot_rect.translated(0.0, dy_in),
                    Qt.AlignmentFlag.AlignCenter,
                    slot.curr_char,
                )

            painter.restore()

        painter.restore()


def draw_soft_shadow(
    painter: QPainter,
    rect: QRectF,
    radius: float,
    opacity_mult: float = 1.0,
    max_spread: float = 14.0,
    y_offset: float = 3.0,
) -> None:
    """Paint 7 ultra-soft concentric rounded-rect shadow layers with zero harsh dark edges."""
    op = clamp(opacity_mult, 0.0, 1.0)
    if op <= 0.02:
        return

    # Pairs: (spread_fraction, y_fraction, base_alpha)
    layers = (
        (1.00, 1.00, 3),
        (0.80, 0.85, 5),
        (0.62, 0.70, 7),
        (0.46, 0.56, 10),
        (0.31, 0.42, 13),
        (0.18, 0.28, 15),
        (0.08, 0.16, 17),
    )

    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    for sp_f, y_f, base_a in layers:
        a = int(round(base_a * op))
        if a <= 0:
            continue
        spread = max_spread * sp_f
        dy = y_offset * y_f
        sr = rect.adjusted(-spread, -spread + dy, spread, spread + dy)
        r = radius + spread * 0.48
        painter.setBrush(QColor(15, 23, 42, a))
        painter.drawRoundedRect(sr, r, r)
    painter.restore()


class WormStretchSpring:
    """Dual-spring span with fast leading edge and trailing follow-through (DawnUI stretch)."""

    LEAD_STIFFNESS: float = 520.0
    LEAD_DAMPING: float = 30.0
    TRAIL_STIFFNESS: float = 280.0
    TRAIL_DAMPING: float = 23.0

    def __init__(self, start: float = 0.0, end: float = 0.0) -> None:
        self._start_sp = SpringPhysics(
            start, start, stiffness=self.LEAD_STIFFNESS, damping=self.LEAD_DAMPING
        )
        self._end_sp = SpringPhysics(
            end, end, stiffness=self.TRAIL_STIFFNESS, damping=self.TRAIL_DAMPING
        )

    @property
    def span(self) -> tuple[float, float]:
        """Current `(start, end)` values."""
        return (self._start_sp.value, self._end_sp.value)

    def set_span(self, start: float, end: float, snap: bool = False) -> None:
        """Retarget `[start, end]` assigning fast spring to leading edge and slow spring to trailing edge."""
        s = float(start)
        e = float(end)
        if snap:
            self._start_sp.snap(s)
            self._end_sp.snap(e)
            return

        prev_mid = 0.5 * (self._start_sp.value + self._end_sp.value)
        new_mid = 0.5 * (s + e)
        if new_mid >= prev_mid:
            self._end_sp.stiffness, self._end_sp.damping = self.LEAD_STIFFNESS, self.LEAD_DAMPING
            self._start_sp.stiffness, self._start_sp.damping = self.TRAIL_STIFFNESS, self.TRAIL_DAMPING
        else:
            self._start_sp.stiffness, self._start_sp.damping = self.LEAD_STIFFNESS, self.LEAD_DAMPING
            self._end_sp.stiffness, self._end_sp.damping = self.TRAIL_STIFFNESS, self.TRAIL_DAMPING
        self._start_sp.set_target(s)
        self._end_sp.set_target(e)

    def step(self, dt: float) -> tuple[float, float]:
        """Advance both edge springs and return current `(start, end)`."""
        return (self._start_sp.step(dt), self._end_sp.step(dt))

    def is_settled(self) -> bool:
        """Return True when both span boundaries have settled."""
        return self._start_sp.is_settled() and self._end_sp.is_settled()


class SafeTriangleGuard:
    """Safe-triangle pointer guard preventing diagonal submenu overshoot (DawnUI 07·08)."""

    def __init__(self, max_samples: int = 6) -> None:
        self._samples: deque[tuple[float, float, float]] = deque(maxlen=max(2, int(max_samples)))
        self._hold_started_at: float | None = None

    def record(self, x: float, y: float, now: float) -> None:
        """Record cursor coordinates `(x, y)` at monotonic timestamp `now`."""
        self._samples.append((float(x), float(y), float(now)))

    def reset(self) -> None:
        """Clear recorded samples and active hold timer."""
        self._samples.clear()
        self._hold_started_at = None

    @staticmethod
    def point_in_triangle(
        px: float,
        py: float,
        ax: float,
        ay: float,
        bx: float,
        by: float,
        cx: float,
        cy: float,
    ) -> bool:
        """Return True if point `(px, py)` lies inside or on triangle `ABC`."""

        def _sign(x1: float, y1: float, x2: float, y2: float, x3: float, y3: float) -> float:
            return (x1 - x3) * (y2 - y3) - (x2 - x3) * (y1 - y3)

        d1 = _sign(px, py, ax, ay, bx, by)
        d2 = _sign(px, py, bx, by, cx, cy)
        d3 = _sign(px, py, cx, cy, ax, ay)
        has_neg = (d1 < -1e-6) or (d2 < -1e-6) or (d3 < -1e-6)
        has_pos = (d1 > 1e-6) or (d2 > 1e-6) or (d3 > 1e-6)
        return not (has_neg and has_pos)

    def _pick_anchor(
        self,
        sub_left: float,
        sub_right: float,
        now: float,
    ) -> tuple[float, float, float] | None:
        if not self._samples:
            return None
        # Prefer an anchor from ~60-180ms ago outside submenu horizontal band.
        candidates = list(self._samples)
        for sx, sy, st in candidates:
            age = now - st
            if 0.04 <= age <= 0.22 and not (sub_left <= sx <= sub_right):
                return (sx, sy, st)
        for sx, sy, st in candidates:
            if not (sub_left <= sx <= sub_right):
                return (sx, sy, st)
        return candidates[0]

    def should_hold(
        self,
        cur_x: float,
        cur_y: float,
        sub_left: float,
        sub_top: float,
        sub_right: float,
        sub_bottom: float,
        now: float,
        max_hold: float = 0.30,
    ) -> bool:
        """Return True when pointer is heading toward the submenu inside the safe triangle."""
        if sub_left <= cur_x <= sub_right and sub_top <= cur_y <= sub_bottom:
            self._hold_started_at = None
            return False

        anchor = self._pick_anchor(sub_left, sub_right, now)
        if anchor is None:
            self._hold_started_at = None
            return False

        ax, ay, a_ts = anchor
        last_ts = self._samples[-1][2]
        if (now - last_ts) > max_hold:
            self._hold_started_at = None
            return False

        if ax <= sub_left:
            near_x = sub_left
        elif ax >= sub_right:
            near_x = sub_right
        else:
            near_x = sub_left if abs(ax - sub_left) <= abs(ax - sub_right) else sub_right

        pad = 8.0
        inside = self.point_in_triangle(
            cur_x,
            cur_y,
            ax,
            ay,
            near_x,
            sub_top - pad,
            near_x,
            sub_bottom + pad,
        )
        if not inside:
            self._hold_started_at = None
            return False

        if self._hold_started_at is None:
            self._hold_started_at = min(now, a_ts) if len(self._samples) == 1 else now
        if (now - self._hold_started_at) > max_hold:
            self._hold_started_at = None
            return False
        return True


class IntentTooltipTracker:
    """Velocity-gated hover-intent tooltip with warm-window sliding (DawnUI 07·19)."""

    SLOW_SPEED_PX: float = 75.0
    DWELL_TIME: float = 0.09
    COOL_TIME: float = 0.50

    def __init__(self) -> None:
        self._active_key: str | None = None
        self._dwell: float = 0.0
        self._cool_left: float = 0.0
        self._has_cursor: bool = False
        self._prev_x: float = 0.0
        self._prev_y: float = 0.0
        self._cx_init: bool = False
        self._opacity_sp = SpringPhysics(0.0, 0.0, stiffness=SPRING_POP[0], damping=SPRING_POP[1])
        self._cx_sp = SpringPhysics(0.0, 0.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1])

    def reset(self) -> None:
        """Immediately hide tooltip and clear warm/dwell timers."""
        self._active_key = None
        self._dwell = 0.0
        self._cool_left = 0.0
        self._has_cursor = False
        self._cx_init = False
        self._opacity_sp.snap(0.0)

    def is_animating(self) -> bool:
        """Return True while fade or horizontal slide springs are moving or tooltip is visible."""
        return (
            not self._opacity_sp.is_settled()
            or not self._cx_sp.is_settled()
            or self._active_key is not None
            or self._cool_left > 0.0
        )

    def update(
        self,
        target_key: str | None,
        target_cx: float,
        cursor_x: float,
        cursor_y: float,
        dt: float,
    ) -> tuple[str | None, float, float]:
        """Advance intent tracker by `dt` seconds and return `(active_key, opacity, center_x)`."""
        safe_dt = clamp(float(dt), 0.0001, 0.05)
        if self._has_cursor:
            speed = math.hypot(cursor_x - self._prev_x, cursor_y - self._prev_y) / safe_dt
        else:
            speed = 0.0
        self._prev_x = float(cursor_x)
        self._prev_y = float(cursor_y)
        self._has_cursor = True

        if target_key is None:
            self._dwell = 0.0
            if self._cool_left > 0.0:
                self._cool_left = max(0.0, self._cool_left - safe_dt)
            self._opacity_sp.set_target(0.0)
            if self._opacity_sp.value < 0.03 and self._cool_left <= 0.0:
                self._active_key = None
        else:
            is_warm = (self._active_key is not None) or (self._cool_left > 0.0)
            if is_warm:
                was_hidden = self._active_key is None
                self._active_key = target_key
                self._cool_left = self.COOL_TIME
                self._opacity_sp.set_target(1.0)
                if not self._cx_init or was_hidden:
                    self._cx_sp.snap(target_cx)
                    self._cx_init = True
                else:
                    self._cx_sp.set_target(target_cx)
            elif speed < self.SLOW_SPEED_PX:
                self._dwell += safe_dt
                if self._dwell >= self.DWELL_TIME:
                    self._active_key = target_key
                    self._cool_left = self.COOL_TIME
                    self._opacity_sp.set_target(1.0)
                    self._cx_sp.snap(target_cx)
                    self._cx_init = True
            else:
                self._dwell = max(0.0, self._dwell - safe_dt * 2.0)

        op = clamp(self._opacity_sp.step(safe_dt), 0.0, 1.0)
        cx = self._cx_sp.step(safe_dt)
        shown_key = self._active_key if op > 0.02 else None
        return (shown_key, op, cx)
