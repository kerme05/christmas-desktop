"""Interactive controllers: two-stage hold-and-roll snowman builder & pixel-exact click-through."""

from __future__ import annotations

import math
import random
from enum import Enum
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

from src.decorations import (
    AlphaSprite,
    CelebrationSparkle,
    ChristmasTreeDecoration,
    CompletedSnowmanDecoration,
    SoundPlayer,
    _build_fallback_snowman_image,
)
from src.gifts import GiftManager, PomodoroTimer
from src.snow_physics import SnowPhysicsEngine, SnowSprayParticle
from src.ui_motion import (
    SPRING_GENTLE,
    SPRING_POP,
    SPRING_SLIDE,
    SpringPhysics,
    clamp,
    ease_out_cubic,
    lerp,
)


class SnowmanState(str, Enum):
    """State machine phases for rolling and completing the snowman."""

    IDLE = "idle"
    ROLLING_BASE = "rolling_base"
    ROLLING_BODY = "rolling_body"
    COMPLETED = "completed"


class SnowmanBuilder:
    """Two-stage interactive snowball-rolling builder with floating progress pill capsule."""

    START_RADIUS = 12.0
    BASE_MAX_RADIUS = 28.0
    BASE_ROLL_DISTANCE = 390.0
    BODY_MAX_RADIUS = 22.0
    BODY_ROLL_DISTANCE = 320.0
    CAPSULE_OFFSET_Y = 16.0
    COMPLETION_RING_DURATION = 0.65

    def __init__(
        self,
        assets_dir: Path,
        sound: SoundPlayer,
        seed: int | None = None,
        on_completed: Callable[[float], None] | None = None,
    ) -> None:
        self.snowman_sprite = AlphaSprite.from_png_or_fallback(
            assets_dir / "snowman.png",
            _build_fallback_snowman_image,
            (97, 110),
        )
        self.sound = sound
        self._rng = random.Random(seed)
        self._on_completed = on_completed

        self.state: SnowmanState = SnowmanState.IDLE
        self.base_progress: float = 0.0
        self.body_progress: float = 0.0

        self.ball_x: float = 800.0
        self.ball_y: float = 1000.0
        self.ball_radius: float = self.START_RADIUS
        self.roll_angle: float = 0.0

        self.locked_base_x: float | None = None
        self.locked_base_radius: float = self.BASE_MAX_RADIUS
        self.completed_snowman: CompletedSnowmanDecoration | None = None

        self._capsule_fade: float = 0.0
        self._capsule_alpha_spring = SpringPhysics(0.0, 0.0, stiffness=SPRING_POP[0], damping=SPRING_POP[1])
        self._capsule_scale_spring = SpringPhysics(0.88, 0.88, stiffness=SPRING_POP[0], damping=SPRING_POP[1])
        self._display_progress_spring = SpringPhysics(0.0, 0.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1])
        self._completion_ring_elapsed: float = -1.0
        self._completion_ring_x: float = 0.0
        self._completion_ring_y: float = 0.0
        self._sparkles: list[CelebrationSparkle] = []

        # Deterministic snow dimples rendered inside the rolling snowball to convey rotation.
        self._dimples = [
            (
                self._rng.uniform(0.18, 0.78),
                self._rng.uniform(0.0, math.tau),
                self._rng.uniform(0.10, 0.17),
                self._rng.randint(35, 65),
            )
            for _ in range(7)
        ]

    def start(self, screen_width: float, taskbar_y: float, tree_left_x: float) -> None:
        """Start or reset the snowball-rolling mini-game on the taskbar snow strip."""
        self.state = SnowmanState.ROLLING_BASE
        self.base_progress = 0.0
        self.body_progress = 0.0
        self.ball_radius = self.START_RADIUS
        self.ball_x = max(160.0, min(screen_width - 160.0, tree_left_x - 140.0))
        self.ball_y = taskbar_y - self.ball_radius - 2.0
        self.roll_angle = 0.0
        self.locked_base_x = None
        self.completed_snowman = None
        self._capsule_fade = 1.0
        self._display_progress_spring.snap(0.0)
        self._capsule_alpha_spring.snap(0.0)
        self._capsule_alpha_spring.set_target(1.0)
        self._capsule_scale_spring.snap(0.86)
        self._capsule_scale_spring.set_target(1.0)
        self._completion_ring_elapsed = -1.0

    def ensure_completed_visible(
        self,
        screen_width: float,
        taskbar_y: float,
        tree_rect: tuple[float, float, float, float],
        tree_mode: str,
        saved_x: float | None = None,
    ) -> None:
        """Spawn the completed snowman neatly beside the tree when currently idle."""
        if self.state != SnowmanState.IDLE:
            return
        if saved_x is not None:
            cx = float(saved_x)
        elif tree_mode == "bottom_left":
            cx = tree_rect[2] + 62.0
        else:
            cx = tree_rect[0] - 68.0
        cx = max(60.0, min(screen_width - 60.0, cx))
        dec = CompletedSnowmanDecoration(self.snowman_sprite, cx, taskbar_y + 2.0)
        dec._appear_elapsed = CompletedSnowmanDecoration.APPEAR_DURATION
        self.completed_snowman = dec
        self.state = SnowmanState.COMPLETED
        self._capsule_fade = 0.0

    def update(self, dt: float, screen_width: float, taskbar_y: float) -> None:
        safe_dt = max(0.0, float(dt))
        if self.state in (SnowmanState.ROLLING_BASE, SnowmanState.ROLLING_BODY):
            self.ball_x = max(self.ball_radius + 14.0, min(screen_width - self.ball_radius - 14.0, self.ball_x))
            self.ball_y = taskbar_y - self.ball_radius - 2.0
            raw_prog = self.base_progress if self.state == SnowmanState.ROLLING_BASE else self.body_progress
            self._display_progress_spring.set_target(raw_prog)
            self._capsule_alpha_spring.set_target(1.0)
            self._capsule_scale_spring.set_target(1.0)
        elif self.state == SnowmanState.COMPLETED:
            if self.completed_snowman is not None:
                self.completed_snowman.update_layout(screen_width, taskbar_y)
                self.completed_snowman.update(safe_dt)
            self._display_progress_spring.set_target(1.0)
            if self._capsule_fade > 0.0:
                self._capsule_fade = max(0.0, self._capsule_fade - safe_dt / 0.75)
            if self._capsule_fade > 0.35:
                self._capsule_alpha_spring.set_target(1.0)
                self._capsule_scale_spring.set_target(1.0)
            else:
                self._capsule_alpha_spring.set_target(0.0)
                self._capsule_scale_spring.set_target(0.90)
        else:
            self._capsule_alpha_spring.set_target(0.0)

        self._capsule_alpha_spring.step(safe_dt)
        self._capsule_scale_spring.step(safe_dt)
        self._display_progress_spring.step(safe_dt)

        if self._completion_ring_elapsed >= 0.0:
            self._completion_ring_elapsed += safe_dt
            if self._completion_ring_elapsed >= self.COMPLETION_RING_DURATION:
                self._completion_ring_elapsed = -1.0

        if self._sparkles:
            self._sparkles = [sp for sp in self._sparkles if sp.update(safe_dt)]

    def hotzone_radius(self) -> float:
        """Expanded interactive grab radius around the active snowball."""
        return max(self.ball_radius + 16.0, 30.0)

    def hit_test_snowball(self, lx: float, ly: float) -> bool:
        if self.state not in (SnowmanState.ROLLING_BASE, SnowmanState.ROLLING_BODY):
            return False
        return math.hypot(lx - self.ball_x, ly - self.ball_y) <= self.hotzone_radius()

    def hit_test_snowman(self, lx: float, ly: float) -> bool:
        if self.state != SnowmanState.COMPLETED or self.completed_snowman is None:
            return False
        return self.completed_snowman.hit_test(lx, ly, threshold=20)

    def on_drag_delta(
        self,
        dx: float,
        screen_width: float,
        taskbar_y: float,
        snow_physics: SnowPhysicsEngine | None = None,
    ) -> bool:
        """Advance rolling snowball horizontally; return True if a stage transition occurred."""
        if self.state not in (SnowmanState.ROLLING_BASE, SnowmanState.ROLLING_BODY):
            return False

        old_x = self.ball_x
        min_x = self.ball_radius + 14.0
        max_x = screen_width - self.ball_radius - 14.0
        self.ball_x = max(min_x, min(max_x, self.ball_x + dx))
        actual_dx = self.ball_x - old_x
        if abs(actual_dx) < 1e-4:
            return False

        self.roll_angle += actual_dx / max(8.0, self.ball_radius)

        if snow_physics is not None and abs(actual_dx) >= 1.5 and len(snow_physics.spray) < 360:
            for _ in range(self._rng.randint(1, 2)):
                snow_physics.spray.append(
                    SnowSprayParticle(
                        x=self.ball_x - math.copysign(self.ball_radius * 0.45, actual_dx),
                        y=taskbar_y - self._rng.uniform(0.5, 4.0),
                        vx=-actual_dx * self._rng.uniform(2.5, 5.5) + self._rng.uniform(-24.0, 24.0),
                        vy=-self._rng.uniform(24.0, 68.0),
                        radius=self._rng.uniform(1.4, 2.7),
                        life=self._rng.uniform(0.24, 0.48),
                        max_life=0.48,
                        initial_alpha=self._rng.uniform(180.0, 235.0),
                    )
                )

        if self.state == SnowmanState.ROLLING_BASE:
            self.base_progress = min(1.0, self.base_progress + abs(actual_dx) / self.BASE_ROLL_DISTANCE)
            self.ball_radius = self.START_RADIUS + (self.BASE_MAX_RADIUS - self.START_RADIUS) * self.base_progress
            self.ball_y = taskbar_y - self.ball_radius - 2.0

            if self.base_progress >= 1.0:
                self.locked_base_x = self.ball_x
                self.locked_base_radius = self.BASE_MAX_RADIUS
                self._spawn_sparkles(self.locked_base_x, taskbar_y - self.locked_base_radius, count=14)

                # Transition to stage 2 (body) and spawn the second starter snowball beside the base.
                self.state = SnowmanState.ROLLING_BODY
                self.body_progress = 0.0
                self.ball_radius = self.START_RADIUS
                offset = -82.0 if self.locked_base_x > screen_width * 0.45 else 82.0
                self.ball_x = max(40.0, min(screen_width - 40.0, self.locked_base_x + offset))
                self.ball_y = taskbar_y - self.ball_radius - 2.0
                self.roll_angle = 0.0
                self._display_progress_spring.snap(0.0)
                self._capsule_scale_spring.impulse(1.8)
                return True
            return False

        # Stage 2: ROLLING_BODY
        self.body_progress = min(1.0, self.body_progress + abs(actual_dx) / self.BODY_ROLL_DISTANCE)
        self.ball_radius = self.START_RADIUS + (self.BODY_MAX_RADIUS - self.START_RADIUS) * self.body_progress
        self.ball_y = taskbar_y - self.ball_radius - 2.0

        if self.body_progress >= 1.0:
            final_x = self.locked_base_x if self.locked_base_x is not None else self.ball_x
            self.state = SnowmanState.COMPLETED
            self.completed_snowman = CompletedSnowmanDecoration(self.snowman_sprite, final_x, taskbar_y + 2.0)
            self._capsule_fade = 1.0
            self._display_progress_spring.set_target(1.0)
            self._capsule_scale_spring.impulse(2.0)
            self._completion_ring_elapsed = 0.0
            self._completion_ring_x = final_x
            self._completion_ring_y = taskbar_y - 52.0
            self._spawn_sparkles(final_x, taskbar_y - 54.0, count=34)
            self.sound.play("chime.mp3", volume=0.50)
            if self._on_completed is not None:
                self._on_completed(final_x)
            return True
        return False

    def trigger_snowman_bounce(self) -> None:
        if self.state != SnowmanState.COMPLETED or self.completed_snowman is None:
            return
        self.completed_snowman.trigger_bounce()
        self._spawn_sparkles(
            self.completed_snowman.center_x,
            self.completed_snowman.bottom_y - self.completed_snowman.draw_h * 0.65,
            count=9,
            flakes_only=True,
        )

    def _spawn_sparkles(self, cx: float, cy: float, count: int = 24, flakes_only: bool = False) -> None:
        palette = (
            QColor(255, 240, 150),
            QColor(255, 255, 255),
            QColor(180, 228, 255),
        )
        for _ in range(count):
            ang = self._rng.uniform(-math.pi * 0.95, -math.pi * 0.05)
            spd = self._rng.uniform(45.0, 175.0)
            max_l = self._rng.uniform(0.55, 1.15)
            kind = "flake" if (flakes_only or self._rng.random() < 0.45) else "star"
            self._sparkles.append(
                CelebrationSparkle(
                    x=cx + self._rng.uniform(-22.0, 22.0),
                    y=cy + self._rng.uniform(-20.0, 18.0),
                    vx=math.cos(ang) * spd,
                    vy=math.sin(ang) * spd - 20.0,
                    size=self._rng.uniform(3.2, 6.2) if kind == "star" else self._rng.uniform(2.8, 5.0),
                    kind=kind,
                    color=QColor(246, 252, 255) if kind == "flake" else self._rng.choice(palette),
                    life=max_l,
                    max_life=max_l,
                    angle=self._rng.uniform(0.0, 360.0),
                    rot_speed=self._rng.uniform(-160.0, 160.0),
                )
            )

    def _paint_snowball(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        radius: float,
        roll_angle: float,
    ) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Soft ground contact shadow
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(22, 40, 68, 55))
        painter.drawEllipse(QPointF(cx, cy + radius - 1.5), radius * 0.85, max(2.2, radius * 0.22))

        grad = QRadialGradient(QPointF(cx - radius * 0.28, cy - radius * 0.30), radius * 1.25)
        grad.setColorAt(0.0, QColor(255, 255, 255, 255))
        grad.setColorAt(0.62, QColor(238, 247, 255, 252))
        grad.setColorAt(1.0, QColor(196, 218, 242, 248))

        painter.setPen(QPen(QColor(145, 178, 214, 130), 1.0))
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(cx, cy), radius, radius)

        # Clipped rotating dimple texture inside the sphere
        clip = QPainterPath()
        clip.addEllipse(QPointF(cx, cy), radius - 0.8, radius - 0.8)
        painter.setClipPath(clip)
        painter.setPen(Qt.PenStyle.NoPen)
        for dist_f, base_ang, size_f, alpha in self._dimples:
            ang = base_ang + roll_angle
            dx = math.cos(ang) * dist_f * radius
            dy = math.sin(ang) * dist_f * radius
            painter.setBrush(QColor(175, 202, 232, alpha))
            painter.drawEllipse(QPointF(cx + dx, cy + dy), radius * size_f, radius * size_f * 0.85)

        painter.restore()

    def _paint_capsule(
        self,
        painter: QPainter,
        cx: float,
        ball_top_y: float,
        screen_width: float,
        text: str,
        alpha_mult: float = 1.0,
        progress: float | None = None,
    ) -> None:
        eff_alpha = clamp(alpha_mult * self._capsule_alpha_spring.value, 0.0, 1.0)
        if eff_alpha <= 0.02:
            return
        font = QFont("Microsoft YaHei UI", 9)
        font.setBold(True)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        th = fm.height()

        pill_w = tw + 24.0
        pill_h = th + (15.0 if progress is not None else 11.0)
        pill_x = max(10.0, min(screen_width - pill_w - 10.0, cx - pill_w * 0.5))
        pill_y = max(8.0, ball_top_y - self.CAPSULE_OFFSET_Y - pill_h)
        rect = QRectF(pill_x, pill_y, pill_w, pill_h)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        sc = max(0.7, self._capsule_scale_spring.value)
        pivot = QPointF(rect.center().x(), rect.bottom())
        painter.translate(pivot)
        painter.scale(sc, sc)
        painter.translate(-pivot)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(15, 23, 42, int(48 * eff_alpha)))
        painter.drawRoundedRect(rect.adjusted(-2.5, 0.5, 2.5, 3.0), pill_h * 0.52, pill_h * 0.52)

        painter.setPen(QPen(QColor(215, 236, 255, int(125 * eff_alpha)), 1.0))
        painter.setBrush(QColor(18, 24, 34, int(222 * eff_alpha)))
        painter.drawRoundedRect(rect, pill_h * 0.5, pill_h * 0.5)

        painter.setFont(font)
        painter.setPen(QColor(246, 250, 255, int(250 * eff_alpha)))
        text_rect = QRectF(pill_x, pill_y + 1.0, pill_w, pill_h - (6.0 if progress is not None else 0.0))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, text)

        if progress is not None:
            track_r = QRectF(pill_x + 11.0, rect.bottom() - 5.2, pill_w - 22.0, 2.8)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, int(42 * eff_alpha)))
            painter.drawRoundedRect(track_r, 1.4, 1.4)
            p_val = clamp(progress, 0.0, 1.0)
            if p_val > 0.01:
                fill_r = QRectF(track_r.left(), track_r.top(), max(3.5, track_r.width() * p_val), track_r.height())
                pgrad = QLinearGradient(fill_r.topLeft(), fill_r.topRight())
                pgrad.setColorAt(0.0, QColor(172, 224, 255, int(245 * eff_alpha)))
                pgrad.setColorAt(1.0, QColor(255, 236, 178, int(252 * eff_alpha)))
                painter.setBrush(pgrad)
                painter.drawRoundedRect(fill_r, 1.4, 1.4)

        painter.restore()

    def _paint_completion_ring(self, painter: QPainter) -> None:
        if self._completion_ring_elapsed < 0.0:
            return
        p = clamp(self._completion_ring_elapsed / self.COMPLETION_RING_DURATION, 0.0, 1.0)
        eased = ease_out_cubic(p)
        ring_a = clamp((1.0 - p) * 0.85, 0.0, 1.0)
        if ring_a <= 0.02:
            return

        r = lerp(18.0, 94.0, eased)
        center = QPointF(self._completion_ring_x, self._completion_ring_y)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        halo = QRadialGradient(center, r + 14.0)
        halo.setColorAt(0.0, QColor(255, 248, 224, 0))
        halo.setColorAt(clamp(r / (r + 14.0) - 0.14, 0.0, 1.0), QColor(255, 246, 210, 0))
        halo.setColorAt(clamp(r / (r + 14.0), 0.0, 1.0), QColor(255, 244, 200, int(115 * ring_a)))
        halo.setColorAt(1.0, QColor(220, 238, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(center, r + 14.0, r + 14.0)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 248, 220, int(225 * ring_a)), lerp(3.2, 1.1, p)))
        painter.drawEllipse(center, r, r)
        painter.restore()

    def paint(
        self,
        painter: QPainter,
        screen_width: float,
        is_hovered: bool = False,
        is_dragging: bool = False,
    ) -> None:
        if self.state == SnowmanState.ROLLING_BODY and self.locked_base_x is not None:
            base_cy = self.ball_y + self.ball_radius - self.locked_base_radius
            self._paint_snowball(painter, self.locked_base_x, base_cy, self.locked_base_radius, 0.4)

        if self.state in (SnowmanState.ROLLING_BASE, SnowmanState.ROLLING_BODY):
            # Invisible alpha=2 layered hit-pad ensuring OS hit-testing reliably catches clicks in hotzone.
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 2))
            painter.drawEllipse(QPointF(self.ball_x, self.ball_y), self.hotzone_radius(), self.hotzone_radius())

            if is_hovered or is_dragging:
                halo_r = self.ball_radius + 11.0
                halo = QRadialGradient(QPointF(self.ball_x, self.ball_y), halo_r)
                halo.setColorAt(0.45, QColor(205, 238, 255, 115 if is_dragging else 85))
                halo.setColorAt(1.0, QColor(205, 238, 255, 0))
                painter.setBrush(halo)
                painter.drawEllipse(QPointF(self.ball_x, self.ball_y), halo_r, halo_r)
                painter.setPen(QPen(QColor(220, 242, 255, 195 if is_dragging else 155), 1.6))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(self.ball_x, self.ball_y), self.ball_radius + 2.5, self.ball_radius + 2.5)
            painter.restore()

            self._paint_snowball(painter, self.ball_x, self.ball_y, self.ball_radius, self.roll_angle)
            smooth_p = clamp(self._display_progress_spring.value, 0.0, 1.0)
            if self.state == SnowmanState.ROLLING_BASE:
                pct = min(99, round(smooth_p * 100)) if self.base_progress < 1.0 else 100
                label = f"底座 {pct}% · 松手可续滚"
            else:
                pct = min(99, round(smooth_p * 100)) if self.body_progress < 1.0 else 100
                label = f"身体 {pct}% · 松手可续滚"
            self._paint_capsule(
                painter,
                self.ball_x,
                self.ball_y - self.ball_radius,
                screen_width,
                label,
                1.0,
                progress=smooth_p,
            )

        elif self.state == SnowmanState.COMPLETED:
            if self.completed_snowman is not None:
                self.completed_snowman.paint(painter)
                self._paint_completion_ring(painter)
                if self._capsule_alpha_spring.value > 0.02:
                    top_y = self.completed_snowman.bottom_y - self.completed_snowman.draw_h
                    self._paint_capsule(
                        painter,
                        self.completed_snowman.center_x,
                        top_y + 10.0,
                        screen_width,
                        "堆雪人完成 ✨",
                        self._capsule_fade if self._capsule_fade > 0.0 else 1.0,
                        progress=self._display_progress_spring.value,
                    )

        for sp in self._sparkles:
            sp.paint(painter)


class InteractionController:
    """Coordinates tree/snowman interactions, drag locking, and pixel-exact click-through."""

    def __init__(
        self,
        assets_dir: Path,
        snow_physics: SnowPhysicsEngine,
        tree_height: int = 200,
        tree_light_mode: str = "warm_gold",
        tree_position_mode: str = "bottom_right",
        tree_custom_x: float | None = None,
        show_tree: bool = True,
        show_snowman: bool = True,
        sound_enabled: bool = True,
        snowman_completed_x: float | None = None,
        alt_ghost_tree_enabled: bool = True,
        gift_drop_interval_seconds: float = 3600.0,
        pomodoro_seconds: float = 1500.0,
        pomodoro_label: str = "",
        pomodoro_auto_break: bool = False,
        paint_builtin_pomodoro: bool = True,
        collected_gifts: list[dict[str, int]] | None = None,
        gift_notes: list[str] | None = None,
        opened_note_history: list[str] | None = None,
        next_self_note: str = "",
        on_tree_moved: Callable[[float], None] | None = None,
        on_snowman_completed: Callable[[float], None] | None = None,
        on_gifts_changed: Callable[[], None] | None = None,
        on_note_opened: Callable[[str], None] | None = None,
        on_self_note_consumed: Callable[[], None] | None = None,
        on_pomodoro_changed: Callable[[], None] | None = None,
        on_pomodoro_completed: Callable[[], None] | None = None,
        trace_input: bool = False,
        parent=None,
        seed: int | None = None,
    ) -> None:
        self.assets_dir = assets_dir
        self.snow_physics = snow_physics
        self.trace_input = bool(trace_input)
        self.show_tree = bool(show_tree)
        self.show_snowman = bool(show_snowman)
        self.alt_ghost_tree_enabled = bool(alt_ghost_tree_enabled)
        self.paint_builtin_pomodoro = bool(paint_builtin_pomodoro)
        self.tree_ghost_active: bool = False
        self._saved_snowman_x = float(snowman_completed_x) if snowman_completed_x is not None else None
        self._snowman_has_custom_x = snowman_completed_x is not None
        self._on_tree_moved = on_tree_moved
        self._on_snowman_completed = on_snowman_completed
        self._on_pomodoro_changed = on_pomodoro_changed
        self._on_pomodoro_completed = on_pomodoro_completed

        self.sound = SoundPlayer(assets_dir / "sfx", parent=parent, enabled=sound_enabled)
        self.tree = ChristmasTreeDecoration(
            assets_dir / "tree.png",
            target_height=tree_height,
            light_mode=tree_light_mode,
            lights_json_path=assets_dir / "tree_lights.json",
            seed=seed,
        )
        if tree_custom_x is not None:
            self.tree._custom_center_x = float(tree_custom_x)
        if tree_position_mode in ("bottom_right", "bottom_left", "draggable"):
            self.tree.set_position_mode(tree_position_mode)

        self.snowman_builder = SnowmanBuilder(
            assets_dir,
            self.sound,
            seed=seed,
            on_completed=self._handle_snowman_completed,
        )
        self.gift_manager = GiftManager(
            assets_dir,
            self.sound,
            drop_interval_seconds=gift_drop_interval_seconds,
            notes=gift_notes,
            opened_note_history=opened_note_history,
            next_self_note=next_self_note,
            on_gifts_changed=on_gifts_changed,
            on_note_opened=on_note_opened,
            on_self_note_consumed=on_self_note_consumed,
            seed=seed,
        )
        if collected_gifts:
            self.gift_manager.load_from_config(collected_gifts)
        self.pomodoro = PomodoroTimer(
            duration_seconds=pomodoro_seconds,
            auto_break=pomodoro_auto_break,
            label=pomodoro_label,
        )

        self.hover_target: str | None = None
        self._active_drag_target: str | None = None
        self._active_gift_id: int | None = None
        self._hovered_gift_id: int | None = None
        self._external_lbutton_held: bool = False
        self._press_x: float = 0.0
        self._press_y: float = 0.0
        self._last_x: float = 0.0
        self._drag_distance: float = 0.0
        self._missing_lbutton_frames: int = 0

        self._screen_width: float = 1707.0
        self._taskbar_y: float = 1018.0
        self._ghost_badge_alpha = SpringPhysics(
            0.0, 0.0, stiffness=SPRING_GENTLE[0], damping=SPRING_GENTLE[1]
        )

        # Telemetry
        self.tree_shake_count: int = 0
        self.last_shake_particle_count: int = 0
        self.snowman_bounce_count: int = 0

    @property
    def is_dragging_snowball(self) -> bool:
        return self._active_drag_target == "snowball"

    @property
    def is_dragging_active(self) -> bool:
        return self._active_drag_target in ("snowball", "tree")

    def _trace(self, msg: str) -> None:
        if self.trace_input:
            print(f"[INPUT] {msg}", flush=True)

    def _handle_snowman_completed(self, final_x: float) -> None:
        self._saved_snowman_x = float(final_x)
        self._snowman_has_custom_x = True
        if self._on_snowman_completed is not None:
            self._on_snowman_completed(float(final_x))

    def set_tree_height(self, height: int) -> None:
        self.tree.set_target_height(height)

    def set_tree_light_mode(self, mode: str) -> None:
        self.tree.set_light_mode(mode)

    def set_show_tree(self, visible: bool) -> None:
        self.show_tree = bool(visible)
        if not self.show_tree and self._active_drag_target in ("tree", "tree_click"):
            self._active_drag_target = None
        if not self.show_tree and self.hover_target == "tree":
            self.hover_target = None

    def set_show_snowman(self, visible: bool) -> None:
        self.show_snowman = bool(visible)
        if self.show_snowman:
            if self.snowman_builder.state == SnowmanState.IDLE:
                self.snowman_builder.ensure_completed_visible(
                    self._screen_width,
                    self._taskbar_y,
                    self.tree.bounding_rect(),
                    self.tree.position_mode,
                    saved_x=self._saved_snowman_x,
                )
        else:
            if self._active_drag_target in ("snowball", "snowman_click"):
                self._active_drag_target = None
            if self.hover_target in ("snowball", "snowman"):
                self.hover_target = None

    def set_sound_enabled(self, enabled: bool) -> None:
        self.sound.set_enabled(enabled)

    def set_alt_ghost_tree_enabled(self, enabled: bool) -> None:
        self.alt_ghost_tree_enabled = bool(enabled)
        if not self.alt_ghost_tree_enabled:
            self.tree_ghost_active = False

    def trigger_tree_shake(self) -> None:
        """Public trigger to shake the tree and scatter canopy snow."""
        if not self.show_tree:
            return
        self._trigger_tree_shake()

    def update(self, dt: float, screen_width: float, taskbar_y: float, allow_companion_timer: bool = True) -> None:
        self._screen_width = max(100.0, float(screen_width))
        self._taskbar_y = float(taskbar_y)
        self.tree.update_layout(self._screen_width, self._taskbar_y)
        self.tree.update(dt, ghost_active=self.tree_ghost_active)
        self._ghost_badge_alpha.set_target(1.0 if (self.tree_ghost_active and self.show_tree) else 0.0)
        self._ghost_badge_alpha.step(dt)
        if self.show_snowman and self.snowman_builder.state == SnowmanState.IDLE:
            self.snowman_builder.ensure_completed_visible(
                self._screen_width,
                self._taskbar_y,
                self.tree.bounding_rect(),
                self.tree.position_mode,
                saved_x=self._saved_snowman_x,
            )
        self.snowman_builder.update(dt, self._screen_width, self._taskbar_y)

        if self.pomodoro.update(dt):
            self.sound.play("chime.mp3", volume=0.55)
            self.gift_manager.drop_new_gift("pomodoro")
            if self._on_pomodoro_completed is not None:
                self._on_pomodoro_completed()
            if self._on_pomodoro_changed is not None:
                self._on_pomodoro_changed()

        self.gift_manager.update(
            dt,
            self.tree.center_x,
            self.tree.draw_w,
            self._taskbar_y,
            allow_idle_timer=(allow_companion_timer and self.show_tree),
        )

    def start_snowman_builder(self) -> None:
        self.show_snowman = True
        tree_left, _, _, _ = self.tree.bounding_rect()
        self.snowman_builder.start(self._screen_width, self._taskbar_y, tree_left)

    def set_tree_position_mode(self, mode: str) -> None:
        self.tree.set_position_mode(mode)
        self.tree.update_layout(self._screen_width, self._taskbar_y)
        if (
            not self._snowman_has_custom_x
            and self.snowman_builder.state == SnowmanState.COMPLETED
            and self.snowman_builder.completed_snowman is not None
        ):
            t_left, _, t_right, _ = self.tree.bounding_rect()
            cx = t_right + 62.0 if mode == "bottom_left" else t_left - 68.0
            cx = max(60.0, min(self._screen_width - 60.0, cx))
            self.snowman_builder.completed_snowman.center_x = cx

    def hit_test(self, lx: float, ly: float) -> str | None:
        self._hovered_gift_id = None
        if self.show_snowman and self.snowman_builder.hit_test_snowball(lx, ly):
            return "snowball"
        if self.show_tree:
            gid = self.gift_manager.hit_test(lx, ly, self.tree.center_x, self.tree.draw_w, self._taskbar_y, threshold=20)
            if gid is not None:
                self._hovered_gift_id = gid
                return "gift"
        if self.show_snowman and self.snowman_builder.hit_test_snowman(lx, ly):
            return "snowman"
        if self.show_tree and self.tree.hit_test(lx, ly, threshold=20):
            return "tree"
        return None

    def poll_cursor(
        self,
        lx: float,
        ly: float,
        lbutton_down: bool,
        alt_down: bool = False,
    ) -> tuple[bool, str | None, bool]:
        """Return `(desired_click_through, hover_target, force_release_needed)`."""
        if self._active_drag_target is not None:
            self.tree_ghost_active = False
            if lbutton_down:
                self._missing_lbutton_frames = 0
                self.hover_target = self._active_drag_target
                return (False, self._active_drag_target, False)

            self._missing_lbutton_frames += 1
            if self._missing_lbutton_frames >= 4:
                self._trace(f"failsafe_release target={self._active_drag_target}")
                return (True, None, True)
            return (False, self._active_drag_target, False)

        if self.alt_ghost_tree_enabled and alt_down and self.show_tree:
            gx1, gy1, gx2, gy2 = self.tree.expanded_bounding_rect(pad=26.0)
            if gx1 <= lx <= gx2 and gy1 <= ly <= gy2:
                self.tree_ghost_active = True
                self.hover_target = None
                self.gift_manager.hovered_gift_id = None
                return (True, None, False)
        self.tree_ghost_active = False

        if not lbutton_down:
            self._external_lbutton_held = False
        elif self.hover_target is None:
            # Left button was pressed outside interactive items: do not hijack external desktop drags.
            self._external_lbutton_held = True

        if self._external_lbutton_held:
            self.hover_target = None
            self.gift_manager.hovered_gift_id = None
            return (True, None, False)

        hit = self.hit_test(lx, ly)
        self.gift_manager.hovered_gift_id = self._hovered_gift_id if hit == "gift" else None
        if hit != self.hover_target:
            self._trace(f"hover={hit} pos=({lx:.1f},{ly:.1f})")
        self.hover_target = hit
        return (hit is None, hit, False)

    def on_mouse_press(self, lx: float, ly: float) -> Qt.CursorShape | None:
        hit = self.hit_test(lx, ly)
        self.hover_target = hit
        self._press_x = lx
        self._press_y = ly
        self._last_x = lx
        self._drag_distance = 0.0
        self._missing_lbutton_frames = 0
        self._active_gift_id = None

        if hit == "snowball":
            self._active_drag_target = "snowball"
            self._trace(f"press target=snowball pos=({lx:.1f},{ly:.1f})")
            return Qt.CursorShape.ClosedHandCursor
        if hit == "gift":
            self._active_drag_target = "gift_click"
            self._active_gift_id = self._hovered_gift_id
            self._trace(f"press target=gift id={self._active_gift_id} pos=({lx:.1f},{ly:.1f})")
            return Qt.CursorShape.PointingHandCursor
        if hit == "tree":
            if self.tree.position_mode == "draggable":
                self._active_drag_target = "tree"
                self._trace(f"press target=tree_drag pos=({lx:.1f},{ly:.1f})")
                return Qt.CursorShape.ClosedHandCursor
            self._active_drag_target = "tree_click"
            self._trace(f"press target=tree_click pos=({lx:.1f},{ly:.1f})")
            return Qt.CursorShape.PointingHandCursor
        if hit == "snowman":
            self._active_drag_target = "snowman_click"
            self._trace(f"press target=snowman pos=({lx:.1f},{ly:.1f})")
            return Qt.CursorShape.PointingHandCursor
        return None

    def on_right_click(self, lx: float, ly: float) -> int | None:
        """Return opaque gift_id under cursor for right-click single-gift removal menu."""
        if not self.show_tree or self.tree_ghost_active:
            return None
        return self.gift_manager.hit_test(lx, ly, self.tree.center_x, self.tree.draw_w, self._taskbar_y, threshold=20)

    def on_mouse_move(self, lx: float, ly: float) -> bool:
        """Advance active drag; return True if a snowball stage transition occurred."""
        if self._active_drag_target is None:
            return False
        dx = lx - self._last_x
        self._last_x = lx
        self._drag_distance += math.hypot(dx, 0.0)

        if self._active_drag_target == "snowball":
            stage_changed = self.snowman_builder.on_drag_delta(
                dx,
                self._screen_width,
                self._taskbar_y,
                snow_physics=self.snow_physics,
            )
            if abs(dx) > 0.1:
                self._trace(
                    f"drag target=snowball dx={dx:.1f} state={self.snowman_builder.state.value} "
                    f"base={self.snowman_builder.base_progress:.2f} body={self.snowman_builder.body_progress:.2f}"
                )
            if stage_changed:
                self._active_drag_target = None
                return True
        elif self._active_drag_target == "tree" and self.tree.position_mode == "draggable":
            self.tree.set_custom_x(self.tree.center_x + dx, self._screen_width)
            if abs(dx) > 0.01 and self._on_tree_moved is not None:
                self._on_tree_moved(self.tree.center_x)
        return False

    def on_mouse_release(self, lx: float, ly: float) -> None:
        target = self._active_drag_target
        gift_id = self._active_gift_id
        self._active_drag_target = None
        self._active_gift_id = None
        self._missing_lbutton_frames = 0
        if target is not None:
            self._trace(f"release target={target} pos=({lx:.1f},{ly:.1f})")
        if target == "gift_click" and gift_id is not None and math.hypot(lx - self._press_x, ly - self._press_y) < 10.0:
            self.gift_manager.trigger_open_gift(gift_id, self.tree.center_x, self.tree.draw_w, self._taskbar_y)
        elif target in ("tree_click", "tree") and self._drag_distance < 6.0:
            self._trigger_tree_shake()
        elif target == "snowman_click" and math.hypot(lx - self._press_x, ly - self._press_y) < 10.0:
            self.snowman_builder.trigger_snowman_bounce()
            self.snowman_bounce_count += 1

    def _trigger_tree_shake(self) -> None:
        pts = self.tree.trigger_shake()
        spawned = self.snow_physics.spawn_tree_shake_snow(pts)
        self.tree_shake_count += 1
        self.last_shake_particle_count = spawned
        self.sound.play("shake_snow.mp3", volume=0.45)

    def desired_cursor_shape(self) -> Qt.CursorShape:
        if self._active_drag_target in ("snowball", "tree"):
            return Qt.CursorShape.ClosedHandCursor
        if self.hover_target == "snowball":
            return Qt.CursorShape.OpenHandCursor
        if self.hover_target == "tree" and self.tree.position_mode == "draggable":
            return Qt.CursorShape.OpenHandCursor
        if self.hover_target in ("tree", "snowman", "gift"):
            return Qt.CursorShape.PointingHandCursor
        return Qt.CursorShape.ArrowCursor

    def paint(
        self,
        painter: QPainter,
        dpr: float = 1.0,
        show_taskbar_snow: bool = True,
        glow_mult: float = 1.0,
        warm_mult: float = 1.0,
    ) -> None:
        if self.show_tree:
            self.tree.paint(
                painter,
                dpr=dpr,
                show_snow_mound=show_taskbar_snow,
                glow_mult=glow_mult,
                warm_mult=warm_mult,
            )
            self.gift_manager.paint(
                painter,
                self.tree.center_x,
                self.tree.draw_w,
                self._taskbar_y,
                self._screen_width,
                opacity_mult=self.tree.current_opacity,
                include_foreground=False,
            )
        if self.show_snowman:
            self.snowman_builder.paint(
                painter,
                self._screen_width,
                is_hovered=(self.hover_target == "snowball"),
                is_dragging=self.is_dragging_snowball,
            )
        self.gift_manager.paint_foreground(
            painter,
            self._screen_width,
            opacity_mult=self.tree.current_opacity if self.show_tree else 1.0,
        )
        if self.paint_builtin_pomodoro:
            t_left, t_top, _, _ = self.tree.bounding_rect()
            pomo_cx = self.tree.center_x if self.show_tree else (self._screen_width - 110.0)
            pomo_top = t_top if self.show_tree else (self._taskbar_y - 24.0)
            self.pomodoro.paint(painter, pomo_cx, pomo_top, self._screen_width)

        badge_a = clamp(self._ghost_badge_alpha.value, 0.0, 1.0)
        if badge_a > 0.02 and self.show_tree:
            _, t_top, _, _ = self.tree.bounding_rect()
            self._paint_shortcut_reveal_badge(painter, self.tree.center_x, t_top, badge_a)

    @staticmethod
    def _paint_shortcut_reveal_badge(painter: QPainter, cx: float, tree_top: float, alpha: float) -> None:
        """Render DawnUI-inspired keycap shortcut badge above tree when Alt-ghosting."""
        a = clamp(alpha, 0.0, 1.0)
        if a <= 0.02:
            return
        kfont = QFont("Microsoft YaHei UI", 8)
        kfont.setBold(True)
        lfont = QFont("Microsoft YaHei UI", 8)
        lfont.setWeight(QFont.Weight.Medium)
        fm_l = QFontMetrics(lfont)

        key_txt = "Alt"
        desc_txt = "穿透树后图标"
        key_w = 26.0
        desc_w = float(fm_l.horizontalAdvance(desc_txt))
        pill_w = 10.0 + key_w + 6.0 + desc_w + 10.0
        pill_h = 24.0
        px = max(8.0, cx - pill_w * 0.5)
        py = max(12.0, tree_top - 34.0 - (1.0 - a) * 5.0)
        pill_r = QRectF(px, py, pill_w, pill_h)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(255, 240, 206, int(92 * a)), 1.0))
        painter.setBrush(QColor(18, 25, 36, int(234 * a)))
        painter.drawRoundedRect(pill_r, 8.0, 8.0)

        cap_r = QRectF(pill_r.left() + 8.0, pill_r.top() + 3.5, key_w, 17.0)
        painter.setPen(QPen(QColor(255, 232, 185, int(130 * a)), 0.9))
        painter.setBrush(QColor(255, 255, 255, int(34 * a)))
        painter.drawRoundedRect(cap_r, 4.5, 4.5)

        painter.setFont(kfont)
        painter.setPen(QColor(255, 238, 198, int(250 * a)))
        painter.drawText(cap_r, Qt.AlignmentFlag.AlignCenter, key_txt)

        painter.setFont(lfont)
        painter.setPen(QColor(240, 244, 250, int(245 * a)))
        painter.drawText(
            QRectF(cap_r.right() + 6.0, pill_r.top(), desc_w + 4.0, pill_h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            desc_txt,
        )
        painter.restore()

    def get_stats(self) -> dict[str, object]:
        opaque_pt, trans_corner = self.tree.get_probe_points()
        sb = self.snowman_builder
        snowman_probe = sb.completed_snowman.get_opaque_probe() if sb.completed_snowman is not None else None
        return {
            "show_tree": self.show_tree,
            "show_snowman": self.show_snowman,
            "sound_enabled": self.sound.enabled,
            "hover_target": self.hover_target,
            "active_drag_target": self._active_drag_target,
            "is_dragging_snowball": self.is_dragging_snowball,
            "tree_mode": self.tree.position_mode,
            "tree_height": self.tree.target_height,
            "tree_light_mode": self.tree.light_mode,
            "tree_rect": [round(v, 1) for v in self.tree.bounding_rect()],
            "tree_opaque_sample": [round(opaque_pt[0], 1), round(opaque_pt[1], 1)],
            "tree_transparent_corner": [round(trans_corner[0], 1), round(trans_corner[1], 1)],
            "tree_shake_count": self.tree_shake_count,
            "tree_sway_active": self.tree.is_swaying(),
            "last_shake_particle_count": self.last_shake_particle_count,
            "used_tree_fallback": self.tree.sprite.used_fallback,
            "used_snowman_fallback": sb.snowman_sprite.used_fallback,
            "snowman_state": sb.state.value,
            "base_progress": round(sb.base_progress, 3),
            "body_progress": round(sb.body_progress, 3),
            "snowball_pos": (
                [round(sb.ball_x, 1), round(sb.ball_y, 1)]
                if sb.state in (SnowmanState.ROLLING_BASE, SnowmanState.ROLLING_BODY)
                else None
            ),
            "snowball_radius": round(sb.ball_radius, 1),
            "snowball_hotzone_radius": (
                round(sb.hotzone_radius(), 1)
                if sb.state in (SnowmanState.ROLLING_BASE, SnowmanState.ROLLING_BODY)
                else None
            ),
            "locked_base_x": round(sb.locked_base_x, 1) if sb.locked_base_x is not None else None,
            "snowman_pos": [round(snowman_probe[0], 1), round(snowman_probe[1], 1)] if snowman_probe else None,
            "snowman_bounce_count": self.snowman_bounce_count,
            "snowman_bounce_active": (
                sb.completed_snowman.is_bouncing() if sb.completed_snowman is not None else False
            ),
            "alt_ghost_tree_enabled": self.alt_ghost_tree_enabled,
            "tree_ghost_active": self.tree_ghost_active,
            "tree_opacity": round(self.tree.current_opacity, 3),
            "gift_count": len(self.gift_manager.gifts),
            "gift_slots": [g.slot for g in self.gift_manager.gifts],
            "gift_open_count": self.gift_manager.gift_open_count,
            "active_note_text": self.gift_manager.active_note.text if self.gift_manager.active_note else None,
            "pomodoro_state": self.pomodoro.state,
            "pomodoro_remaining": round(self.pomodoro.remaining_seconds, 1),
        }
