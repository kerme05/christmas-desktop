"""Generate compact animated preview GIFs for README and docs from real PyQt6 renderers."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image
from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QApplication

from src.atmosphere import ReindeerSleighController
from src.config import AppConfig
from src.decorations import FairyLightString, TaskbarIcicleDecoration
from src.gifts import PomodoroTimer
from src.hotkey_dialog import HotkeyRecorderDialog
from src.interaction import InteractionController
from src.pomodoro_widget import PomodoroWidget
from src.snow_engine import SnowEngine
from src.snow_physics import SnowPhysicsEngine, SurfaceInput, TASKBAR_SURFACE_ID
from src.snooze_widget import SnoozePickerPopup

OUT_DIR = ROOT / "docs" / "previews"
ASSETS_DIR = ROOT / "assets"
SCRATCH_DIR = Path(
    r"C:\Users\Admin（无密码）\.gemini\antigravity\brain\2a255dc5-e094-449e-8373-68a15380e9c8\scratch"
)

CANVAS_W = 960
CANVAS_H = 540
GIF_W = 640
GIF_H = 360


def _qimage_to_pil(qimg: QImage) -> Image.Image:
    converted = qimg.convertToFormat(QImage.Format.Format_RGBA8888)
    w, h = converted.width(), converted.height()
    ptr = converted.constBits()
    ptr.setsize(converted.sizeInBytes())
    rgb = Image.frombuffer("RGBA", (w, h), bytes(ptr), "raw", "RGBA", converted.bytesPerLine(), 1).convert("RGB")
    return rgb.resize((GIF_W, GIF_H), Image.Resampling.LANCZOS)


def _save_gif(frames: list[Image.Image], path: Path, fps: int = 12, colors: int = 144) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    paletted = [f.quantize(colors=colors, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.FLOYDSTEINBERG) for f in frames]
    duration_ms = max(40, round(1000 / fps))
    paletted[0].save(
        path,
        save_all=True,
        append_images=paletted[1:],
        duration=duration_ms,
        loop=0,
        optimize=True,
    )
    return path.stat().st_size


def _paint_winter_backdrop(painter: QPainter, w: float, h: float, taskbar_y: float) -> None:
    sky = QLinearGradient(0.0, 0.0, w * 0.4, h)
    sky.setColorAt(0.0, QColor(12, 22, 42))
    sky.setColorAt(0.52, QColor(18, 35, 58))
    sky.setColorAt(1.0, QColor(14, 27, 46))
    painter.fillRect(QRectF(0.0, 0.0, w, h), sky)

    glow = QRadialGradient(QPointF(w * 0.72, h * 0.25), w * 0.52)
    glow.setColorAt(0.0, QColor(42, 118, 128, 72))
    glow.setColorAt(0.55, QColor(36, 74, 112, 34))
    glow.setColorAt(1.0, QColor(12, 22, 42, 0))
    painter.fillRect(QRectF(0.0, 0.0, w, h), glow)

    # Frosted Windows 11 style taskbar bar
    painter.fillRect(QRectF(0.0, taskbar_y, w, h - taskbar_y), QColor(16, 22, 34, 232))
    painter.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
    painter.drawLine(QPointF(0.0, taskbar_y), QPointF(w, taskbar_y))


def _paint_mock_window(painter: QPainter, rect: QRectF, title: str, opacity: float = 1.0) -> None:
    if opacity <= 0.02:
        return
    painter.save()
    painter.setOpacity(opacity)
    painter.setPen(QPen(QColor(255, 255, 255, 42), 1.0))
    painter.setBrush(QColor(24, 34, 52, 235))
    painter.drawRoundedRect(rect, 10.0, 10.0)

    title_bar = QRectF(rect.left(), rect.top(), rect.width(), 30.0)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(33, 46, 70, 240))
    painter.drawRoundedRect(title_bar, 10.0, 10.0)
    painter.fillRect(QRectF(rect.left(), rect.top() + 18.0, rect.width(), 12.0), QColor(33, 46, 70, 240))

    painter.setPen(QColor(235, 242, 255, 235))
    f = QFont("Microsoft YaHei UI", 9)
    f.setBold(True)
    painter.setFont(f)
    painter.drawText(QRectF(rect.left() + 14.0, rect.top(), rect.width() - 60.0, 30.0), Qt.AlignmentFlag.AlignVCenter, title)

    painter.setPen(QColor(175, 192, 220, 200))
    painter.setFont(QFont("Microsoft YaHei UI", 9))
    painter.drawText(
        QRectF(rect.left() + 16.0, rect.top() + 44.0, rect.width() - 32.0, rect.height() - 56.0),
        Qt.TextFlag.TextWordWrap,
        "• 窗顶 Heightmap 平滑积雪与静置窗角冰凌\n• 快速拖拽触发惯性甩雪\n• 最小化窗口整块雪块断裂下砸并在任务栏溅散\n• 顶部金色驯鹿雪橇彩蛋与树底暖光融合",
    )
    painter.restore()


def capture_snow_physics_gif() -> tuple[int, Path]:
    taskbar_y = CANVAS_H - 44.0
    snow_engine = SnowEngine(float(CANVAS_W), float(CANVAS_H), particle_count=120, intensity="heavy", wind_mode="breeze")
    physics = SnowPhysicsEngine(screen_height=float(CANVAS_H), icicle_still_threshold=0.8)
    physics.set_window_snow_enabled(True)
    physics.set_taskbar_snow_enabled(True)
    physics.set_window_icicles_enabled(True)
    lights = FairyLightString()
    tb_icicles = TaskbarIcicleDecoration()
    sleigh = ReindeerSleighController(enabled=True, seed=7)
    interaction = InteractionController(
        assets_dir=ASSETS_DIR,
        snow_physics=physics,
        tree_height=168,
        tree_light_mode="warm_gold",
        tree_position_mode="bottom_right",
        sound_enabled=False,
        paint_builtin_pomodoro=False,
    )
    interaction.update(0.05, float(CANVAS_W), taskbar_y, allow_companion_timer=False)
    interaction.gift_manager.drop_new_gift("companion")
    interaction.gift_manager.drop_new_gift("companion")
    for _ in range(28):
        interaction.gift_manager.update(0.04, interaction.tree.center_x, interaction.tree.draw_w, taskbar_y, False)

    win_x, win_y, win_w, win_h = 110.0, 145.0, 390.0, 175.0
    win_id = 1001
    win_visible = True
    vanished_set: set[int] = set()

    tb_surf = SurfaceInput(
        surface_id=TASKBAR_SURFACE_ID,
        x_left=0.0,
        x_right=float(CANVAS_W),
        y_top=taskbar_y,
        visible_spans=[(0.0, float(CANVAS_W))],
        is_static=True,
    )

    # Pre-warm snow pile & icicles on window top
    for step in range(42):
        surfaces = [SurfaceInput(win_id, win_x, win_x + win_w, win_y, [(win_x, win_x + win_w)], False)]
        physics.sync_surfaces(surfaces, tb_surf, lambda sid: sid in vanished_set, 0.05)
        pile = physics.piles.get(win_id)
        if pile is not None and step < 18:
            mid = len(pile.heights)
            for idx in range(mid):
                pile.heights[idx] = min(13.0, pile.heights[idx] + 0.55)
            pile._cache_dirty = True
        snow_engine.update(0.05, hit_tester=physics.try_catch_flake)
        physics.update(0.05, wind_vx=snow_engine.current_wind)
        lights.update(0.05)
        interaction.update(0.05, float(CANVAS_W), taskbar_y, allow_companion_timer=False)

    sleigh.trigger_flyby(float(CANVAS_W))

    frames: list[Image.Image] = []
    mid_saved = False
    total_frames = 44
    for frame in range(total_frames):
        sim_dt = 0.083
        if 10 <= frame <= 13:
            win_x += 24.0
            win_y -= 4.0
        elif 23 <= frame:
            win_visible = False
            vanished_set.add(win_id)
        if frame == 29:
            interaction.trigger_tree_shake()

        surfaces = (
            [SurfaceInput(win_id, win_x, win_x + win_w, win_y, [(win_x, win_x + win_w)], False)]
            if win_visible
            else []
        )
        # Advance physics & sleigh smoothly at 2 substeps
        for _ in range(2):
            sub_dt = sim_dt * 0.5
            physics.sync_surfaces(surfaces, tb_surf, lambda sid: sid in vanished_set, sub_dt)
            snow_engine.update(sub_dt, hit_tester=physics.try_catch_flake)
            physics.update(sub_dt, wind_vx=snow_engine.current_wind)
            lights.update(sub_dt)
            sleigh.update(sub_dt * 1.45, float(CANVAS_W), float(CANVAS_H))
            interaction.update(sub_dt, float(CANVAS_W), taskbar_y, allow_companion_timer=False)

        img = QImage(CANVAS_W, CANVAS_H, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        _paint_winter_backdrop(p, float(CANVAS_W), float(CANVAS_H), taskbar_y)
        if win_visible:
            _paint_mock_window(p, QRectF(win_x, win_y, win_w, win_h), "Explorer · 桌面积雪实验室")
        snow_engine.paint(p, dpr=1.0, alpha_mult=1.0)
        sleigh.paint(p, float(CANVAS_W), float(CANVAS_H), glow_mult=1.05)
        physics.paint(p, dpr=1.0)
        tb_icicles.paint(p, float(CANVAS_W), taskbar_y, dpr=1.0, tree_center_x=interaction.tree.center_x)
        lights.paint(p, float(CANVAS_W), taskbar_y, dpr=1.0, glow_mult=1.05)
        interaction.paint(p, dpr=1.0, show_taskbar_snow=True, glow_mult=1.05, warm_mult=1.1)
        p.end()

        if frame == 12:
            SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
            img.save(str(SCRATCH_DIR / "preview_snow_drag.png"))
        elif frame == 25 and not mid_saved:
            SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
            img.save(str(SCRATCH_DIR / "preview_snow_mid.png"))
            mid_saved = True
        frames.append(_qimage_to_pil(img))

    out_path = OUT_DIR / "snow_physics.gif"
    size = _save_gif(frames, out_path, fps=12, colors=128)
    return size, out_path


def capture_pomodoro_dawnui_gif() -> tuple[int, Path]:
    today = datetime.now()
    stamps = [(today - timedelta(days=d)).strftime("%Y-%m-%d") for d in (0, 1, 2, 4, 5)]
    cfg = AppConfig(
        ambient_fireplace=0.62,
        ambient_wind=0.35,
        ambient_musicbox=0.48,
        focus_sessions_completed=6,
        focus_total_minutes=150,
        daily_stamps=stamps,
        opened_note_history=[
            "💌 给今天的自己：做完这轮记得伸伸懒腰 ☕",
            "下雪天最适合安心推进手头的小作品 ❄",
            "一杯热茶和窗外的雪光都在陪你发光 ✨",
            "慢慢来，每一分钟专注都在认真算数",
        ],
        next_self_note="继续保持这份松弛感~",
    )
    timer = PomodoroTimer(duration_seconds=1500.0)
    pw = PomodoroWidget(timer=timer, cfg=cfg)
    sp = SnoozePickerPopup()
    sp._open_sp.snap(1.0)
    sp._open_sp.set_target(1.0)
    sp.set_selected_minutes(60.0, animate=False)
    hd = HotkeyRecorderDialog(cfg=cfg)
    hd._open_sp.snap(0.0)
    hd._open_sp.set_target(0.0)
    snow = SnowEngine(float(CANVAS_W), float(CANVAS_H), particle_count=75, intensity="medium", wind_mode="breeze")

    frames: list[Image.Image] = []
    total_frames = 52
    mid_saved = False

    for frame in range(total_frames):
        if frame == 3:
            pw.expand(animate=True)
        elif frame == 10:
            pw.set_custom_minutes(45, animate=True)
        elif frame == 16:
            pw.switch_tab("sound", animate=True)
        elif 18 <= frame <= 25:
            fp_v = 62.0 + (frame - 18) * 3.5
            st = pw._vernier_tracks["fireplace"]
            st.value = st.raw = min(100.0, fp_v)
            pw._active_vernier = "fireplace"
        elif frame == 26:
            pw._active_vernier = None
            pw.switch_tab("journal", animate=True)
            hd._open_sp.snap(0.15)
            hd._open_sp.set_target(1.0)
        elif 28 <= frame <= 44:
            pw._fisheye_hover = True
            pw._fisheye_focus_sp.set_target(float(((frame - 28) // 5) % 4))

        if frame == 8:
            sp.set_selected_minutes(120.0, animate=True)
        elif frame == 16:
            sp.set_selected_minutes(240.0, animate=True)

        if frame == 34:
            hd._saved_flash_slot = "hotkey_pomodoro"
            hd._saved_flash_until = 9999999999.0

        # Step widget animations cleanly without showing native windows
        for _ in range(4):
            pw._on_tick(0.02)
            sp._thumb_frac_sp.step(0.02)
            sp._open_sp.step(0.02)
            hd._open_sp.step(0.02)
            hd._shake_sp.step(0.02)
            snow.update(0.02)

        img = QImage(CANVAS_W, CANVAS_H, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        _paint_winter_backdrop(p, float(CANVAS_W), float(CANVAS_H), CANVAS_H - 42.0)
        snow.paint(p, dpr=1.0, alpha_mult=0.85)

        # Render fixed-canvas PomodoroWidget on left
        pw.render(p, QPoint(56, 62))

        # Render SnoozePickerPopup (first half) or HotkeyRecorderDialog (second half) on right
        if frame < 26:
            sp.render(p, QPoint(500, 152))
            badge_txt = "DawnUI 07·36 夜间免打扰拾取器"
        else:
            hd.render(p, QPoint(490, 108))
            badge_txt = "DawnUI 07·16 自定义全局快捷键录制"

        p.setPen(QColor(235, 244, 255, 215))
        f = QFont("Microsoft YaHei UI", 10)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(56.0, 26.0, 420.0, 26.0), Qt.AlignmentFlag.AlignLeft, "固定画布三页签番茄钟 + 白噪音游标 + 鱼眼手账")
        p.drawText(QRectF(492.0, 26.0, 420.0, 26.0), Qt.AlignmentFlag.AlignLeft, badge_txt)
        p.end()

        if frame == 24 or frame == 38:
            SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
            tag = "preview_pomo_sound_snooze.png" if frame == 24 else "preview_pomo_mid.png"
            img.save(str(SCRATCH_DIR / tag))
            if frame == 38:
                mid_saved = True
        frames.append(_qimage_to_pil(img))

    if not mid_saved:
        SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
        frames[-1].save(str(SCRATCH_DIR / "preview_pomo_mid.png"))

    pw.close()
    sp.close()
    hd.close()

    out_path = OUT_DIR / "pomodoro_dawnui.gif"
    size = _save_gif(frames, out_path, fps=12, colors=128)
    return size, out_path


def main() -> int:
    app = QApplication.instance() or QApplication([])
    _ = app
    s1, p1 = capture_snow_physics_gif()
    s2, p2 = capture_pomodoro_dawnui_gif()
    print(f"Generated {p1.name}: {s1 / 1024:.1f} KB")
    print(f"Generated {p2.name}: {s2 / 1024:.1f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
