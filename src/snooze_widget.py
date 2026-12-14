"""DawnUI 07·36 Snooze Picker floating widget for timed do-not-disturb hibernation."""

from __future__ import annotations

from datetime import datetime, timedelta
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
    QPainterPath,
    QPen,
)
from PyQt6.QtWidgets import QWidget

from src.ui_motion import (
    SPRING_POP,
    SPRING_PRESS,
    SPRING_SLIDE,
    SpringPhysics,
    clamp,
    draw_soft_shadow,
    ease_in_cubic,
    lerp,
)

# Piecewise nonlinear timeline segments: (min_lo, min_hi, frac_lo, frac_hi, snap_step_min)
_RULER_SEGMENTS: tuple[tuple[float, float, float, float, float], ...] = (
    (15.0, 60.0, 0.00, 0.34, 15.0),
    (60.0, 120.0, 0.34, 0.58, 30.0),
    (120.0, 360.0, 0.58, 0.80, 60.0),
    (360.0, 960.0, 0.80, 1.00, 60.0),
)


class SnoozePickerPopup(QWidget):
    """Frameless cream-white nonlinear ruler picker (`DawnUI 07·36 Snooze Picker`)."""

    CANVAS_W = 340
    CANVAS_H = 216
    CARD_MARGIN = 18.0
    CARD_RADIUS = 16.0
    CLOSE_DURATION = 0.14

    snooze_requested = pyqtSignal(float)
    closed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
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

        self._selected_minutes: float = 30.0
        self._dragging_ruler: bool = False
        self._hover_target: str | None = None
        self._pressed_target: str | None = None
        self._closing: bool = False
        self._close_elapsed: float = 0.0

        self._open_sp = SpringPhysics(0.0, 0.0, stiffness=SPRING_POP[0], damping=SPRING_POP[1])
        self._thumb_frac_sp = SpringPhysics(
            self.x_frac_for_minutes(30.0),
            self.x_frac_for_minutes(30.0),
            stiffness=SPRING_SLIDE[0],
            damping=SPRING_SLIDE[1],
        )
        self._btn_scales: dict[str, SpringPhysics] = {
            "cta": SpringPhysics(1.0, 1.0, stiffness=SPRING_PRESS[0], damping=SPRING_PRESS[1]),
            "close": SpringPhysics(1.0, 1.0, stiffness=SPRING_PRESS[0], damping=SPRING_PRESS[1]),
        }

        self._anim_timer = QTimer(self)
        self._anim_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._on_tick)
        self._last_tick = time.perf_counter()

    @staticmethod
    def x_frac_for_minutes(mins: float) -> float:
        m = clamp(float(mins), 15.0, 960.0)
        for a, b, fa, fb, _ in _RULER_SEGMENTS:
            if m <= b:
                u = (m - a) / max(1e-6, b - a)
                return fa + (fb - fa) * clamp(u, 0.0, 1.0)
        return 1.0

    @staticmethod
    def minutes_for_x_frac(frac: float) -> float:
        f = clamp(float(frac), 0.0, 1.0)
        for a, b, fa, fb, step in _RULER_SEGMENTS:
            if f <= fb:
                u = (f - fa) / max(1e-6, fb - fa)
                raw = a + (b - a) * clamp(u, 0.0, 1.0)
                return clamp(round(raw / step) * step, 15.0, 960.0)
        return 960.0

    @staticmethod
    def preset_suggestions(now: datetime | None = None) -> list[tuple[str, float]]:
        cur = now if now is not None else datetime.now()
        tonight = cur.replace(hour=20, minute=0, second=0, microsecond=0)
        if tonight <= cur + timedelta(minutes=25):
            tonight += timedelta(days=1)
        tonight_m = clamp((tonight - cur).total_seconds() / 60.0, 30.0, 960.0)

        tomorrow_9 = (cur + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        tmrw_m = clamp((tomorrow_9 - cur).total_seconds() / 60.0, 120.0, 960.0)

        return [
            ("30 分", 30.0),
            ("1 小时", 60.0),
            ("2 小时", 120.0),
            ("今晚 20:00", float(round(tonight_m / 15.0) * 15.0)),
            ("明早 09:00", float(round(tmrw_m / 15.0) * 15.0)),
        ]

    def snap_minutes_for_x_frac(self, frac: float, now: datetime | None = None) -> float:
        """Convert normalized track `[0, 1]` to snapped minutes with magnetic attraction to suggestions."""
        raw_snapped = self.minutes_for_x_frac(frac)
        best = raw_snapped
        best_dist = 0.042
        for _lbl, m_val in self.preset_suggestions(now):
            pf = self.x_frac_for_minutes(m_val)
            d = abs(pf - frac)
            if d < best_dist:
                best_dist = d
                best = m_val
        return clamp(best, 15.0, 960.0)

    @staticmethod
    def estimated_resume_text(mins: float, now: datetime | None = None) -> str:
        cur = now if now is not None else datetime.now()
        target = cur + timedelta(minutes=float(mins))
        prefix = "次日 " if target.date() > cur.date() else ""
        if mins < 60:
            dur_lbl = f"{int(round(mins))} 分钟"
        elif abs(mins % 60) < 1e-3:
            dur_lbl = f"{int(round(mins // 60))} 小时"
        else:
            hrs = int(mins // 60)
            rem_m = int(round(mins % 60))
            dur_lbl = f"{hrs} 小时 {rem_m} 分"
        return f"安静 {dur_lbl} · 将于 {prefix}{target:%H:%M} 恢复"

    @property
    def selected_minutes(self) -> float:
        return self._selected_minutes

    def set_selected_minutes(self, mins: float, animate: bool = True) -> None:
        self._selected_minutes = clamp(float(mins), 15.0, 960.0)
        frac = self.x_frac_for_minutes(self._selected_minutes)
        if animate:
            self._thumb_frac_sp.set_target(frac)
            self._ensure_ticking()
        else:
            self._thumb_frac_sp.snap(frac)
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
            "ruler": QRectF(ix, card.top() + 62.0, iw, 36.0),
            "cta": QRectF(ix, card.bottom() - 46.0, iw, 34.0),
        }
        chips = self.preset_suggestions()
        gap = 5.0
        cw = (iw - gap * (len(chips) - 1)) / len(chips)
        for idx in range(len(chips)):
            rects[f"chip_{idx}"] = QRectF(ix + idx * (cw + gap), card.top() + 104.0, cw, 22.0)
        return rects

    def _hit_test(self, pos: QPointF) -> str | None:
        for k, r in self._layout().items():
            pad = 6.0 if k == "ruler" else 2.0
            if r.adjusted(-pad, -pad, pad, pad).contains(pos):
                return k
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

    def close_popup(self, animate: bool = True) -> None:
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

        self._thumb_frac_sp.step(dt)
        for sp in self._btn_scales.values():
            sp.step(dt)

        self.update()
        if (
            not self._closing
            and self._open_sp.is_settled()
            and self._thumb_frac_sp.is_settled()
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
        if hit == "ruler":
            self._dragging_ruler = True
            self._update_from_ruler_x(event.position().x())
        self._ensure_ticking()
        event.accept()

    def _update_from_ruler_x(self, local_x: float) -> None:
        rr = self._layout()["ruler"]
        x0 = rr.left() + 8.0
        span = max(20.0, rr.width() - 16.0)
        frac = clamp((local_x - x0) / span, 0.0, 1.0)
        mins = self.snap_minutes_for_x_frac(frac)
        self.set_selected_minutes(mins, animate=True)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if self._dragging_ruler and (event.buttons() & Qt.MouseButton.LeftButton):
            self._update_from_ruler_x(event.position().x())
            event.accept()
            return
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
        was_ruler = self._dragging_ruler
        self._dragging_ruler = False
        pressed = self._pressed_target
        self._pressed_target = None
        if was_ruler:
            self._ensure_ticking()
            event.accept()
            return

        rel = self._hit_test(event.position())
        if pressed is not None and rel == pressed:
            if rel == "close":
                self.close_popup(animate=True)
            elif rel == "cta":
                self.snooze_requested.emit(self._selected_minutes * 60.0)
                self.close_popup(animate=True)
            elif rel.startswith("chip_"):
                idx = int(rel.split("_")[1])
                chips = self.preset_suggestions()
                if 0 <= idx < len(chips):
                    self.set_selected_minutes(chips[idx][1], animate=True)
        self._ensure_ticking()
        event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        k = event.key()
        if k == Qt.Key.Key_Escape:
            self.close_popup(animate=True)
            event.accept()
            return
        if k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.snooze_requested.emit(self._selected_minutes * 60.0)
            self.close_popup(animate=True)
            event.accept()
            return
        if k in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            step = 15.0 if self._selected_minutes <= 60.0 else (30.0 if self._selected_minutes <= 120.0 else 60.0)
            delta = step if k == Qt.Key.Key_Right else -step
            self.set_selected_minutes(self._selected_minutes + delta, animate=True)
            event.accept()
            return
        super().keyPressEvent(event)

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

        # Header title & close button
        hfont = QFont("Microsoft YaHei UI", 10)
        hfont.setBold(True)
        painter.setFont(hfont)
        painter.setPen(QColor(47, 36, 29, 250))
        painter.drawText(QRectF(card.left() + 18.0, card.top() + 11.0, card.width() - 60.0, 22.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "🌙 稍后恢复飘雪")

        rfont = QFont("Microsoft YaHei UI", 8)
        rfont.setWeight(QFont.Weight.Medium)
        painter.setFont(rfont)
        painter.setPen(QColor(216, 78, 92, 245))
        painter.drawText(QRectF(card.left() + 18.0, card.top() + 34.0, card.width() - 36.0, 18.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.estimated_resume_text(self._selected_minutes))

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

        # Nonlinear ruler bar + night shading + thumb
        rr = layout["ruler"]
        x0 = rr.left() + 8.0
        x1 = rr.right() - 8.0
        span = max(20.0, x1 - x0)
        ty = rr.center().y() + 2.0

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(232, 222, 210, 235))
        painter.drawRoundedRect(QRectF(x0, ty - 3.0, span, 6.0), 3.0, 3.0)

        # Highlight nighttime block on ruler (`00:00..06:00` band)
        now_dt = datetime.now()
        night_start = (now_dt + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        night_end = night_start + timedelta(hours=6)
        n_m0 = clamp((night_start - now_dt).total_seconds() / 60.0, 15.0, 960.0)
        n_m1 = clamp((night_end - now_dt).total_seconds() / 60.0, 15.0, 960.0)
        if n_m1 > n_m0 + 15.0:
            nx0 = x0 + self.x_frac_for_minutes(n_m0) * span
            nx1 = x0 + self.x_frac_for_minutes(n_m1) * span
            painter.setBrush(QColor(135, 165, 210, 120))
            painter.drawRoundedRect(QRectF(nx0, ty - 3.0, max(2.0, nx1 - nx0), 6.0), 2.5, 2.5)

        t_frac = clamp(self._thumb_frac_sp.value, 0.0, 1.0)
        tx = x0 + t_frac * span
        painter.setBrush(QColor(240, 100, 114, 240))
        painter.drawRoundedRect(QRectF(x0, ty - 3.0, max(4.0, tx - x0), 6.0), 3.0, 3.0)

        # Segment ticks
        tick_pen = QPen(QColor(186, 168, 152, 200), 1.0)
        painter.setPen(tick_pen)
        for _a, _b, fa, fb, _ in _RULER_SEGMENTS:
            kx = x0 + fb * span
            painter.drawLine(QPointF(kx, ty - 7.5), QPointF(kx, ty - 4.0))

        # Magnetic notch dots + Thumb
        for _, sm in self.preset_suggestions(now_dt):
            mx = x0 + self.x_frac_for_minutes(sm) * span
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(240, 100, 114, 155))
            painter.drawEllipse(QPointF(mx, ty + 8.5), 2.0, 2.0)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(15, 23, 42, 42))
        painter.drawEllipse(QPointF(tx, ty + 1.2), 8.2, 8.2)
        painter.setPen(QPen(QColor(240, 100, 114), 1.8))
        painter.setBrush(QColor(255, 255, 255))
        painter.drawEllipse(QPointF(tx, ty), 7.2, 7.2)

        # Suggestion chips
        cfont = QFont("Microsoft YaHei UI", 7)
        cfont.setWeight(QFont.Weight.Medium)
        painter.setFont(cfont)
        for idx, (_lbl, m_val) in enumerate(self.preset_suggestions(now_dt)):
            cr_i = layout[f"chip_{idx}"]
            active = abs(self._selected_minutes - m_val) < 1.0
            hov = self._hover_target == f"chip_{idx}"
            painter.setPen(QPen(QColor(240, 100, 114, 175) if active else QColor(226, 214, 200, 210), 0.9))
            painter.setBrush(QColor(240, 100, 114, 245) if active else (QColor(255, 234, 237, 245) if hov else QColor(246, 240, 232, 235)))
            painter.drawRoundedRect(cr_i, 7.0, 7.0)
            painter.setPen(QColor(255, 255, 255) if active else QColor(88, 71, 60))
            painter.drawText(cr_i, Qt.AlignmentFlag.AlignCenter, _lbl)

        # Primary Coral CTA
        br = layout["cta"]
        bs = self._btn_scales["cta"].value
        bc = br.center()
        painter.save()
        painter.translate(bc)
        painter.scale(bs, bs)
        painter.translate(-bc)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(240, 100, 114, 248) if self._hover_target == "cta" else QColor(232, 86, 102, 245))
        painter.drawRoundedRect(br, 10.0, 10.0)
        bfont = QFont("Microsoft YaHei UI", 9)
        bfont.setBold(True)
        painter.setFont(bfont)
        painter.setPen(QColor(255, 255, 255))
        painter.drawText(br, Qt.AlignmentFlag.AlignCenter, "开始免打扰")
        painter.restore()

        painter.end()
