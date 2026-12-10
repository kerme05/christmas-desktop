"""Unified 60fps damped-spring physics, color easing, rolling odometer digits, and soft shadows."""

from __future__ import annotations

from dataclasses import dataclass, field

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

    def set_text(self, text: str, animate: bool = True) -> None:
        new_text = str(text)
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
                    new_slots.append(_OdometerSlot(prev_char=old_ch or " ", curr_char=ch, spring=sp))
                else:
                    sp = SpringPhysics(1.0, 1.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1])
                    new_slots.append(_OdometerSlot(prev_char=ch, curr_char=ch, spring=sp))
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
                slot.spring.snap(0.0)
                slot.spring.set_target(1.0)
            else:
                slot.prev_char = ch
                slot.curr_char = ch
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
                dy_out = -p * roll_distance
                c_out = QColor(color.red(), color.green(), color.blue(), int(round(base_alpha * out_alpha)))
                painter.setPen(c_out)
                painter.drawText(
                    slot_rect.translated(0.0, dy_out),
                    Qt.AlignmentFlag.AlignCenter,
                    slot.prev_char,
                )

            in_alpha = clamp(p, 0.0, 1.0)
            if in_alpha > 0.02:
                dy_in = (1.0 - p) * roll_distance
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
