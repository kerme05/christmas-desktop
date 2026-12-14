"""Companion gift box collection, floating note cards, and minimalist Pomodoro timer."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)

from src.decorations import AlphaSprite, CelebrationSparkle, SoundPlayer
from src.ui_motion import (
    SPRING_SLIDE,
    SPRING_SQUASH,
    SpringPhysics,
    clamp,
    ease_out_cubic,
    lerp,
)

DEFAULT_GIFT_NOTES: tuple[str, ...] = (
    "热可可已就位，今天也辛苦啦 ☕",
    "检测到认真生活，奖励一颗冬日好运星 ✨",
    "窗外雪落得很慢，但好心情已经签收 ❄️",
    "圣诞树说：你今天的专注值已经满格 🎄",
    "别忘了伸个懒腰，肩膀也要过冬节~",
    "叮咚！一份来自驯鹿快递的小小惊喜 🦌",
    "把忙碌折叠起来，放进这个蝴蝶结里 🎀",
    "喝口温水，眨眨眼，屏幕外的世界也很温暖 💛",
    "如果今天有点累，就允许自己偷偷松口气吧 ☁️",
    "雪人刚刚悄悄给你比了个耶 ⛄",
    "祝你今天的代码一遍过，报表零返工 ✨",
    "冬夜很长，但手边的台灯一直亮着为你加油 🕯️",
    "正在打包一捧刚出炉的幸运雪花送给你 🌨️",
    "小提示：再忙也要按时吃饭哦 🍲",
    "今日宜：慢一点、暖一点、开心多一点 🧣",
    "刚刚路过的一片雪花，其实在给你点赞 👍",
    "圣诞老人备注：这位的愿望清单优先派送 📜",
    "允许自己偶尔放空五分钟，也是很好的休息 🌙",
    "愿你今晚的梦里也有温暖琥珀色的灯串 ✨",
    "辛苦啦！今天的你也在闪闪发光呢 🌟",
    "系统提示：检测到可爱人类，好运率 +99% 🎁",
    "手凉了的话，记得搓搓手再继续出发 🧤",
    "每一份微小坚持，都会在冬天悄悄开花 🌸",
    "哪怕只是完成一件小事，也值得一个小礼盒 🎉",
    "祝你岁岁常欢愉，万事皆顺意 🔔",
)

# Staggered ground slots around tree base: (offset_x_in_tree_w, baseline_y_offset_px, paint_order)
_GIFT_SLOTS: tuple[tuple[float, float], ...] = (
    (-0.35, 1.5),
    (0.35, 1.5),
    (-0.49, 0.2),
    (0.51, 0.2),
    (-0.17, 3.2),
    (0.17, 3.2),
)

_VARIANT_FALLBACK_SPECS: tuple[tuple[int, int, tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]], ...] = (
    (35, 38, (206, 44, 52), (168, 28, 36), (242, 194, 72)),    # Crimson + Gold
    (35, 36, (34, 108, 70), (22, 76, 48), (248, 238, 214)),    # Emerald + Cream
    (33, 34, (246, 236, 216), (218, 204, 180), (210, 46, 54)), # Cream + Ruby
)


def _build_fallback_gift_image(variant: int) -> QImage:
    """Procedural 2.5D stylized gift box sprite fallback if assets/gifts/*.png is absent."""
    idx = variant % len(_VARIANT_FALLBACK_SPECS)
    w, h, box_top, box_bot, rib_col = _VARIANT_FALLBACK_SPECS[idx]
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)

    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    bow_h = h * 0.30
    lid_y = bow_h - 1.0
    lid_h = h * 0.21
    body_y = lid_y + lid_h - 2.0
    body_h = h - body_y - 1.0

    outline = QPen(QColor(68, 42, 34, 235), 1.1)
    # Main body
    grad_b = QLinearGradient(QPointF(0.0, body_y), QPointF(0.0, body_y + body_h))
    grad_b.setColorAt(0.0, QColor(*box_top))
    grad_b.setColorAt(1.0, QColor(*box_bot))
    p.setPen(outline)
    p.setBrush(grad_b)
    p.drawRoundedRect(QRectF(3.0, body_y, w - 6.0, body_h), 4.0, 4.0)

    # Vertical ribbon on body
    rib_w = max(5.0, w * 0.20)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(*rib_col))
    p.drawRect(QRectF(w * 0.5 - rib_w * 0.5, body_y, rib_w, body_h - 0.5))

    # Lid
    grad_l = QLinearGradient(QPointF(0.0, lid_y), QPointF(0.0, lid_y + lid_h))
    grad_l.setColorAt(0.0, QColor(*box_top).lighter(112))
    grad_l.setColorAt(1.0, QColor(*box_top))
    p.setPen(outline)
    p.setBrush(grad_l)
    p.drawRoundedRect(QRectF(1.5, lid_y, w - 3.0, lid_h), 3.0, 3.0)

    # Ribbon across lid + cute bow loops
    p.setBrush(QColor(*rib_col).lighter(108))
    p.drawRect(QRectF(w * 0.5 - rib_w * 0.5, lid_y, rib_w, lid_h))

    cx = w * 0.5
    p.setPen(outline)
    p.setBrush(QColor(*rib_col).lighter(112))
    p.drawEllipse(QPointF(cx - 5.2, bow_h * 0.52), 5.6, 4.0)
    p.drawEllipse(QPointF(cx + 5.2, bow_h * 0.52), 5.6, 4.0)
    p.drawEllipse(QPointF(cx, bow_h * 0.58), 2.8, 2.8)
    p.end()
    return img


@dataclass(slots=True)
class GiftItem:
    """Interactive miniature gift box resting beside the Christmas tree base."""

    gift_id: int
    slot: int
    variant: int
    y_offset: float = 0.0
    vy: float = 0.0
    landed: bool = True
    bounce_elapsed: float = 1.0
    hover_lift: float = 0.0
    wiggle_active: bool = False
    wiggle_elapsed: float = 0.0
    scale_x_spring: SpringPhysics = field(
        default_factory=lambda: SpringPhysics(1.0, 1.0, stiffness=SPRING_SQUASH[0], damping=SPRING_SQUASH[1])
    )
    scale_y_spring: SpringPhysics = field(
        default_factory=lambda: SpringPhysics(1.0, 1.0, stiffness=SPRING_SQUASH[0], damping=SPRING_SQUASH[1])
    )
    rot_spring: SpringPhysics = field(
        default_factory=lambda: SpringPhysics(0.0, 0.0, stiffness=SPRING_SQUASH[0], damping=SPRING_SQUASH[1])
    )
    hover_spring: SpringPhysics = field(
        default_factory=lambda: SpringPhysics(0.0, 0.0, stiffness=SPRING_SLIDE[0], damping=SPRING_SLIDE[1])
    )

    WIGGLE_DURATION = 0.62
    BOUNCE_DURATION = 0.42

    def trigger_click_squash(self) -> None:
        """Apply immediate horizontal squash + spring rebound on gift click."""
        self.wiggle_active = True
        self.wiggle_elapsed = 0.0
        self.scale_x_spring.snap(1.08)
        self.scale_x_spring.velocity = 0.8
        self.scale_x_spring.set_target(1.0)
        self.scale_y_spring.snap(0.90)
        self.scale_y_spring.velocity = -0.9
        self.scale_y_spring.set_target(1.0)
        self.rot_spring.impulse(135.0)
        self.rot_spring.set_target(0.0)

    def update(self, dt: float, is_hovered: bool) -> None:
        safe_dt = max(0.0, float(dt))
        if not self.landed:
            self.vy += 820.0 * safe_dt
            self.y_offset += self.vy * safe_dt
            if self.y_offset >= 0.0:
                self.y_offset = 0.0
                self.vy = 0.0
                self.landed = True
                self.bounce_elapsed = 0.0
                self.scale_x_spring.snap(1.12)
                self.scale_x_spring.set_target(1.0)
                self.scale_y_spring.snap(0.88)
                self.scale_y_spring.set_target(1.0)
        elif self.bounce_elapsed < self.BOUNCE_DURATION:
            self.bounce_elapsed = min(self.BOUNCE_DURATION, self.bounce_elapsed + safe_dt)

        target_lift = -4.5 if (is_hovered and self.landed) else 0.0
        self.hover_spring.set_target(target_lift)
        self.hover_lift = self.hover_spring.step(safe_dt)

        self.scale_x_spring.step(safe_dt)
        self.scale_y_spring.step(safe_dt)
        self.rot_spring.step(safe_dt)

        if self.wiggle_active:
            self.wiggle_elapsed += safe_dt
            if self.wiggle_elapsed >= self.WIGGLE_DURATION:
                self.wiggle_active = False
                self.wiggle_elapsed = 0.0

    def transform_params(self) -> tuple[float, float, float, float]:
        """Return `(dy, rot_deg, scale_x, scale_y)` around bottom-center pivot."""
        dy = self.y_offset + self.hover_lift
        rot = self.rot_spring.value
        sx = self.scale_x_spring.value
        sy = self.scale_y_spring.value

        if self.wiggle_active:
            p = self.wiggle_elapsed / self.WIGGLE_DURATION
            hop = 6.5 * abs(math.sin(math.pi * 1.4 * p)) * math.exp(-2.4 * p)
            dy -= hop

        return (dy, rot, sx, sy)


@dataclass(slots=True)
class FloatingNote:
    """Warm semi-transparent floating message note displayed when opening a gift."""

    text: str
    anchor_x: float
    anchor_y: float
    elapsed: float = 0.0
    duration: float = 4.2

    def update(self, dt: float) -> bool:
        self.elapsed += max(0.0, float(dt))
        return self.elapsed < self.duration

    def alpha_factor(self) -> float:
        if self.elapsed < 0.28:
            return ease_out_cubic(self.elapsed / 0.28)
        if self.elapsed > self.duration - 0.58:
            return ease_out_cubic((self.duration - self.elapsed) / 0.58)
        return 1.0

    def paint(self, painter: QPainter, screen_width: float, opacity_mult: float = 1.0) -> None:
        a = self.alpha_factor() * clamp(opacity_mult, 0.0, 1.0)
        if a <= 0.02:
            return

        font = QFont("Microsoft YaHei UI", 9)
        font.setWeight(QFont.Weight.Medium)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(self.text)
        th = fm.height()

        card_w = tw + 24.0
        card_h = th + 13.0
        in_p = ease_out_cubic(min(1.0, self.elapsed / 0.28))
        rise = 10.0 * in_p
        scale = lerp(0.94, 1.0, in_p)
        if self.elapsed > self.duration - 0.58:
            exit_p = clamp((self.elapsed - (self.duration - 0.58)) / 0.58, 0.0, 1.0)
            rise += 6.0 * ease_out_cubic(exit_p)

        cx = max(card_w * 0.5 + 10.0, min(screen_width - card_w * 0.5 - 10.0, self.anchor_x))
        cy_bottom = max(card_h + 10.0, self.anchor_y - rise)
        rect = QRectF(cx - card_w * 0.5, cy_bottom - card_h, card_w, card_h)
        rc = rect.center()

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        if abs(scale - 1.0) > 1e-3:
            painter.translate(rc)
            painter.scale(scale, scale)
            painter.translate(-rc)

        # Multi-layer soft ambient shadow
        painter.setPen(Qt.PenStyle.NoPen)
        for spread, dy_s, alpha_s in ((6.0, 2.2, 6), (3.5, 1.6, 12), (1.5, 0.8, 18)):
            painter.setBrush(QColor(22, 18, 14, int(alpha_s * a)))
            painter.drawRoundedRect(rect.adjusted(-spread, -spread + dy_s, spread, spread + dy_s), 10.5 + spread * 0.35, 10.5 + spread * 0.35)

        # Warm parchment note body + amber hairline border
        painter.setPen(QPen(QColor(232, 184, 110, int(205 * a)), 1.0))
        painter.setBrush(QColor(255, 249, 236, int(244 * a)))
        painter.drawRoundedRect(rect, 10.0, 10.0)

        painter.setFont(font)
        painter.setPen(QColor(74, 46, 27, int(250 * a)))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text)
        painter.restore()


class PomodoroTimer:
    """Focus & break countdown timer backing both the custom widget and tray controls."""

    BANNER_DURATION = 3.6

    def __init__(
        self,
        duration_seconds: float = 1500.0,
        break_duration_seconds: float = 300.0,
        auto_break: bool = False,
        label: str = "",
    ) -> None:
        self.duration_seconds = max(1.0, float(duration_seconds))
        self.break_duration_seconds = max(1.0, float(break_duration_seconds))
        self.auto_break = bool(auto_break)
        self.label = str(label).strip()[:24]
        self.mode: str = "focus"  # "focus" | "break"
        self.remaining_seconds = self.duration_seconds
        self.state: str = "idle"  # "idle" | "running" | "paused"
        self.completion_banner_elapsed: float = -1.0
        self.last_event: str = ""

    def set_duration_seconds(self, seconds: float) -> None:
        self.duration_seconds = max(1.0, float(seconds))
        if self.state == "idle" and self.mode == "focus":
            self.remaining_seconds = self.duration_seconds

    def set_custom_minutes(self, minutes: float) -> None:
        clamped_min = max(1.0, min(180.0, float(minutes)))
        self.set_duration_seconds(clamped_min * 60.0)

    def set_auto_break(self, enabled: bool) -> None:
        self.auto_break = bool(enabled)

    def set_label(self, label: str) -> None:
        self.label = str(label).strip()[:24]

    def progress(self) -> float:
        """Elapsed fraction in `[0.0, 1.0]` for the active phase."""
        if self.state == "idle":
            return 0.0
        total = self.break_duration_seconds if self.mode == "break" else self.duration_seconds
        if total <= 0.0:
            return 0.0
        return clamp(1.0 - self.remaining_seconds / total, 0.0, 1.0)

    def start(self) -> None:
        self.mode = "focus"
        self.remaining_seconds = self.duration_seconds
        self.state = "running"
        self.completion_banner_elapsed = -1.0
        self.last_event = ""

    def start_break(self) -> None:
        self.mode = "break"
        self.remaining_seconds = self.break_duration_seconds
        self.state = "running"
        self.last_event = ""

    def pause(self) -> None:
        if self.state == "running":
            self.state = "paused"

    def resume(self) -> None:
        if self.state == "paused":
            self.state = "running"

    def toggle_start_pause(self) -> str:
        if self.state == "idle":
            self.start()
        elif self.state == "running":
            self.pause()
        else:
            self.resume()
        return self.state

    def reset(self) -> None:
        self.mode = "focus"
        self.state = "idle"
        self.remaining_seconds = self.duration_seconds
        self.completion_banner_elapsed = -1.0
        self.last_event = ""

    def update(self, dt: float) -> bool:
        """Advance timer; return True once when a focus phase completes."""
        safe_dt = max(0.0, float(dt))
        if self.completion_banner_elapsed >= 0.0:
            self.completion_banner_elapsed += safe_dt
            if self.completion_banner_elapsed >= self.BANNER_DURATION:
                self.completion_banner_elapsed = -1.0

        if self.state != "running":
            return False

        self.remaining_seconds = max(0.0, self.remaining_seconds - safe_dt)
        if self.remaining_seconds <= 0.0:
            if self.mode == "focus":
                self.completion_banner_elapsed = 0.0
                self.last_event = "focus_completed"
                if self.auto_break:
                    self.mode = "break"
                    self.remaining_seconds = self.break_duration_seconds
                    self.state = "running"
                else:
                    self.state = "idle"
                    self.remaining_seconds = self.duration_seconds
                return True
            self.mode = "focus"
            self.state = "idle"
            self.remaining_seconds = self.duration_seconds
            self.last_event = "break_completed"
            return False
        return False

    def formatted_time(self) -> str:
        total = max(0, math.ceil(self.remaining_seconds))
        mins, secs = divmod(total, 60)
        return f"{mins:02d}:{secs:02d}"

    def paint(
        self,
        painter: QPainter,
        tree_center_x: float,
        tree_top_y: float,
        screen_width: float,
    ) -> None:
        if self.state == "idle" and self.completion_banner_elapsed < 0.0:
            return

        if self.completion_banner_elapsed >= 0.0:
            remain_f = max(0.0, 1.0 - max(0.0, self.completion_banner_elapsed - 2.8) / 0.8)
            alpha = min(1.0, self.completion_banner_elapsed / 0.22) * remain_f
            label = "专注完成 · 掉落新礼盒 ✨"
            dot_col = QColor(122, 232, 162, int(245 * alpha))
        elif self.state == "running":
            alpha = 1.0
            label = f"专注 {self.formatted_time()}"
            dot_col = QColor(255, 198, 92, 245)
        else:
            alpha = 0.90
            label = f"暂停 {self.formatted_time()}"
            dot_col = QColor(175, 188, 205, 225)

        if alpha <= 0.02:
            return

        font = QFont("Microsoft YaHei UI", 8)
        font.setBold(True)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(label)
        th = fm.height()

        pill_w = tw + 26.0
        pill_h = th + 8.0
        pill_x = max(10.0, min(screen_width - pill_w - 10.0, tree_center_x - pill_w * 0.5))
        pill_y = max(10.0, tree_top_y - pill_h - 8.0)
        rect = QRectF(pill_x, pill_y, pill_w, pill_h)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(255, 214, 128, int(125 * alpha)), 1.0))
        painter.setBrush(QColor(18, 24, 34, int(188 * alpha)))
        painter.drawRoundedRect(rect, pill_h * 0.5, pill_h * 0.5)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(dot_col)
        painter.drawEllipse(QPointF(pill_x + 11.0, rect.center().y()), 3.0, 3.0)

        painter.setFont(font)
        painter.setPen(QColor(246, 250, 255, int(242 * alpha)))
        painter.drawText(
            QRectF(pill_x + 17.0, pill_y, pill_w - 22.0, pill_h),
            Qt.AlignmentFlag.AlignCenter,
            label,
        )
        painter.restore()


class GiftManager:
    """Manages tree-side companion gift boxes, drop/click physics, stardust, and warm notes."""

    MAX_GIFTS = 6

    def __init__(
        self,
        assets_dir: Path,
        sound: SoundPlayer,
        drop_interval_seconds: float = 3600.0,
        notes: list[str] | None = None,
        opened_note_history: list[str] | None = None,
        next_self_note: str = "",
        on_gifts_changed: Callable[[], None] | None = None,
        on_note_opened: Callable[[str], None] | None = None,
        on_self_note_consumed: Callable[[], None] | None = None,
        seed: int | None = None,
    ) -> None:
        gifts_dir = assets_dir / "gifts"
        fallback_sizes = ((35, 38), (35, 36), (33, 34))
        self.sprites: list[AlphaSprite] = [
            AlphaSprite.from_png_or_fallback(
                gifts_dir / f"gift_{idx + 1}.png",
                lambda _w, _h, v=idx: _build_fallback_gift_image(v),
                fallback_sizes[idx],
            )
            for idx in range(3)
        ]
        self.sound = sound
        self.drop_interval_seconds = max(0.5, float(drop_interval_seconds))
        self.notes: list[str] = [n for n in (notes or DEFAULT_GIFT_NOTES) if isinstance(n, str) and n.strip()]
        if not self.notes:
            self.notes = list(DEFAULT_GIFT_NOTES)
        self._on_gifts_changed = on_gifts_changed
        self._on_note_opened = on_note_opened
        self._on_self_note_consumed = on_self_note_consumed
        self._rng = random.Random(seed)

        self.gifts: list[GiftItem] = []
        self._next_id: int = 1
        self.idle_elapsed: float = 0.0
        self.hovered_gift_id: int | None = None
        self.active_note: FloatingNote | None = None
        self._sparkles: list[CelebrationSparkle] = []
        self._note_deck: list[str] = []

        self.opened_note_history: list[str] = []
        if opened_note_history:
            seen: set[str] = set()
            for item in opened_note_history:
                if isinstance(item, str):
                    cleaned = item.strip()
                    if cleaned and cleaned not in seen:
                        seen.add(cleaned)
                        self.opened_note_history.append(cleaned)
                        if len(self.opened_note_history) >= 30:
                            break
        self.next_self_note: str = str(next_self_note).strip()[:40]

        self.gift_open_count: int = 0
        self.last_note_text: str | None = None

    def set_next_self_note(self, text: str) -> None:
        self.next_self_note = str(text).strip()[:40]

    def _record_opened_note(self, text: str) -> None:
        cleaned = text.strip()
        if not cleaned:
            return
        self.opened_note_history = [n for n in self.opened_note_history if n != cleaned]
        self.opened_note_history.insert(0, cleaned)
        if len(self.opened_note_history) > 30:
            self.opened_note_history = self.opened_note_history[:30]

    def flash_note_preview(self, text: str, anchor_x: float, anchor_y: float) -> None:
        """Display an existing journal note as a warm floating card at `(anchor_x, anchor_y)`."""
        cleaned = str(text).strip()
        if not cleaned:
            return
        self.active_note = FloatingNote(text=cleaned, anchor_x=anchor_x, anchor_y=anchor_y)
        self.last_note_text = cleaned

    def load_from_config(self, entries: list[dict[str, int]]) -> None:
        """Restore previously collected gifts directly in their slots without drop delay."""
        self.gifts.clear()
        used_slots: set[int] = set()
        for item in entries:
            if not isinstance(item, dict):
                continue
            slot = item.get("slot")
            variant = item.get("variant")
            if not isinstance(slot, int) or not isinstance(variant, int):
                continue
            if not (0 <= slot < self.MAX_GIFTS) or slot in used_slots:
                continue
            used_slots.add(slot)
            self.gifts.append(
                GiftItem(
                    gift_id=self._next_id,
                    slot=slot,
                    variant=variant % len(self.sprites),
                    y_offset=0.0,
                    vy=0.0,
                    landed=True,
                    bounce_elapsed=GiftItem.BOUNCE_DURATION,
                )
            )
            self._next_id += 1
            if len(self.gifts) >= self.MAX_GIFTS:
                break

    def to_config_list(self) -> list[dict[str, int]]:
        return [{"slot": g.slot, "variant": g.variant} for g in sorted(self.gifts, key=lambda x: x.slot)]

    def set_drop_interval_seconds(self, seconds: float) -> None:
        self.drop_interval_seconds = max(0.5, float(seconds))

    def _notify_changed(self) -> None:
        if self._on_gifts_changed is not None:
            self._on_gifts_changed()

    def _gift_rect(
        self,
        gift: GiftItem,
        tree_cx: float,
        tree_w: float,
        taskbar_y: float,
    ) -> tuple[float, float, float, float]:
        sp = self.sprites[gift.variant % len(self.sprites)]
        dx_frac, dy_off = _GIFT_SLOTS[gift.slot % len(_GIFT_SLOTS)]
        cx = tree_cx + dx_frac * tree_w
        base_y = taskbar_y + dy_off + gift.y_offset + gift.hover_lift
        w = float(sp.width)
        h = float(sp.height)
        return (cx - w * 0.5, base_y - h, w, h)

    def gift_probe_point(
        self,
        gift_id: int,
        tree_cx: float,
        tree_w: float,
        taskbar_y: float,
    ) -> tuple[float, float] | None:
        for g in self.gifts:
            if g.gift_id == gift_id:
                x, y, w, h = self._gift_rect(g, tree_cx, tree_w, taskbar_y)
                return (x + w * 0.5, y + h * 0.55)
        return None

    def drop_new_gift(self, source: str = "companion") -> GiftItem | None:
        """Spawn a falling gift into the first available slot beside the tree (max 6)."""
        used = {g.slot for g in self.gifts}
        free_slots = [s for s in range(self.MAX_GIFTS) if s not in used]
        if not free_slots:
            return None
        slot = free_slots[0]
        variant = (slot + self._rng.randint(0, 2)) % len(self.sprites) if source == "pomodoro" else (slot % len(self.sprites))
        item = GiftItem(
            gift_id=self._next_id,
            slot=slot,
            variant=variant,
            y_offset=-155.0,
            vy=22.0,
            landed=False,
            bounce_elapsed=0.0,
        )
        self._next_id += 1
        self.gifts.append(item)
        self._notify_changed()
        return item

    def remove_gift(self, gift_id: int) -> bool:
        before = len(self.gifts)
        self.gifts = [g for g in self.gifts if g.gift_id != gift_id]
        if len(self.gifts) == before:
            return False
        if self.hovered_gift_id == gift_id:
            self.hovered_gift_id = None
        self._notify_changed()
        return True

    def clear_all_gifts(self) -> None:
        if not self.gifts and self.active_note is None:
            return
        self.gifts.clear()
        self.hovered_gift_id = None
        self.active_note = None
        self._notify_changed()

    def hit_test(
        self,
        lx: float,
        ly: float,
        tree_cx: float,
        tree_w: float,
        taskbar_y: float,
        threshold: int = 20,
    ) -> int | None:
        """Pixel-exact alpha hit-testing over landed gifts (topmost slot first)."""
        for gift in sorted(self.gifts, key=lambda g: g.slot, reverse=True):
            sp = self.sprites[gift.variant % len(self.sprites)]
            gx, gy, gw, gh = self._gift_rect(gift, tree_cx, tree_w, taskbar_y)
            if sp.is_opaque(lx - gx, ly - gy, gw, gh, threshold=threshold):
                return gift.gift_id
        return None

    def _next_note_text(self) -> str:
        if not self._note_deck:
            self._note_deck = list(self.notes)
            self._rng.shuffle(self._note_deck)
        return self._note_deck.pop()

    def trigger_open_gift(
        self,
        gift_id: int,
        tree_cx: float,
        tree_w: float,
        taskbar_y: float,
    ) -> str | None:
        target = next((g for g in self.gifts if g.gift_id == gift_id), None)
        if target is None:
            return None

        target.trigger_click_squash()

        gx, gy, gw, gh = self._gift_rect(target, tree_cx, tree_w, taskbar_y)
        cx = gx + gw * 0.5
        cy = gy + gh * 0.30

        palette = (
            QColor(255, 224, 118),
            QColor(255, 244, 186),
            QColor(255, 194, 92),
        )
        for _ in range(18):
            ang = self._rng.uniform(-math.pi * 0.92, -math.pi * 0.08)
            spd = self._rng.uniform(45.0, 145.0)
            max_l = self._rng.uniform(0.45, 0.92)
            self._sparkles.append(
                CelebrationSparkle(
                    x=cx + self._rng.uniform(-10.0, 10.0),
                    y=cy + self._rng.uniform(-6.0, 6.0),
                    vx=math.cos(ang) * spd,
                    vy=math.sin(ang) * spd - 12.0,
                    size=self._rng.uniform(3.2, 5.6),
                    kind="star",
                    color=self._rng.choice(palette),
                    life=max_l,
                    max_life=max_l,
                    angle=self._rng.uniform(0.0, 360.0),
                    rot_speed=self._rng.uniform(-180.0, 180.0),
                )
            )

        self.sound.play("chime.mp3", volume=0.45)
        self_note = self.next_self_note.strip()
        if self_note:
            text = f"💌 给今天的自己：{self_note}"
            self.next_self_note = ""
            if self._on_self_note_consumed is not None:
                self._on_self_note_consumed()
        else:
            text = self._next_note_text()

        self._record_opened_note(text)
        self.active_note = FloatingNote(text=text, anchor_x=cx, anchor_y=gy - 8.0)
        self.gift_open_count += 1
        self.last_note_text = text
        if self._on_note_opened is not None:
            self._on_note_opened(text)
        return text

    def update(
        self,
        dt: float,
        tree_cx: float,
        tree_w: float,
        taskbar_y: float,
        allow_idle_timer: bool = True,
    ) -> None:
        safe_dt = max(0.0, float(dt))
        if allow_idle_timer and len(self.gifts) < self.MAX_GIFTS:
            self.idle_elapsed += safe_dt
            if self.idle_elapsed >= self.drop_interval_seconds:
                self.idle_elapsed -= self.drop_interval_seconds
                self.drop_new_gift("companion")
        else:
            self.idle_elapsed = 0.0

        for gift in self.gifts:
            gift.update(safe_dt, is_hovered=(gift.gift_id == self.hovered_gift_id))

        if self.active_note is not None:
            if not self.active_note.update(safe_dt):
                self.active_note = None

        if self._sparkles:
            self._sparkles = [sp for sp in self._sparkles if sp.update(safe_dt)]

    def paint(
        self,
        painter: QPainter,
        tree_cx: float,
        tree_w: float,
        taskbar_y: float,
        screen_width: float,
        opacity_mult: float = 1.0,
        include_foreground: bool = True,
    ) -> None:
        if opacity_mult <= 0.02:
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        for gift in sorted(self.gifts, key=lambda g: g.slot):
            sp = self.sprites[gift.variant % len(self.sprites)]
            gx, gy, gw, gh = self._gift_rect(gift, tree_cx, tree_w, taskbar_y)
            cx = gx + gw * 0.5
            dx_frac, dy_off = _GIFT_SLOTS[gift.slot % len(_GIFT_SLOTS)]
            ground_y = taskbar_y + dy_off

            # Soft contact shadow anchored on taskbar snow
            fall_scale = max(0.35, 1.0 - abs(gift.y_offset) / 170.0)
            shadow_alpha = int(75 * fall_scale * opacity_mult)
            if shadow_alpha > 2:
                painter.save()
                painter.setPen(Qt.PenStyle.NoPen)
                sh_grad = QRadialGradient(QPointF(0.0, 0.0), gw * 0.45)
                sh_grad.setColorAt(0.0, QColor(24, 42, 72, shadow_alpha))
                sh_grad.setColorAt(1.0, QColor(24, 42, 72, 0))
                painter.translate(cx, ground_y - 1.0)
                painter.scale(1.0, 0.25)
                painter.setBrush(sh_grad)
                painter.drawEllipse(QPointF(0.0, 0.0), gw * 0.45, gw * 0.45)
                painter.restore()

            # Subtle warm highlight glow on hover
            if gift.gift_id == self.hovered_gift_id and gift.landed:
                painter.save()
                painter.setPen(Qt.PenStyle.NoPen)
                glow = QRadialGradient(QPointF(cx, gy + gh * 0.5), max(gw, gh) * 0.80)
                glow.setColorAt(0.0, QColor(255, 226, 130, int(95 * opacity_mult)))
                glow.setColorAt(1.0, QColor(255, 226, 130, 0))
                painter.setBrush(glow)
                painter.drawEllipse(QPointF(cx, gy + gh * 0.5), max(gw, gh) * 0.80, max(gw, gh) * 0.80)
                painter.restore()

            _dy, rot, sx, sy = gift.transform_params()
            painter.save()
            painter.setOpacity(opacity_mult)
            painter.translate(cx, ground_y + _dy)
            if abs(rot) > 1e-4:
                painter.rotate(rot)
            painter.scale(sx, sy)
            painter.drawPixmap(
                QRectF(-gw * 0.5, -gh, gw, gh),
                sp.pixmap,
                QRectF(0.0, 0.0, sp.width, sp.height),
            )
            painter.restore()

        if include_foreground:
            for sp in self._sparkles:
                sp.paint(painter)

            if self.active_note is not None:
                self.active_note.paint(painter, screen_width, opacity_mult=opacity_mult)

        painter.restore()

    def paint_foreground(
        self,
        painter: QPainter,
        screen_width: float,
        opacity_mult: float = 1.0,
    ) -> None:
        """Render sparkles and warm floating notes above all foreground decorations."""
        if opacity_mult <= 0.02 or (not self._sparkles and self.active_note is None):
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for sp in self._sparkles:
            sp.paint(painter)
        if self.active_note is not None:
            self.active_note.paint(painter, screen_width, opacity_mult=opacity_mult)
        painter.restore()
