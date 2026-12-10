"""Asset quality control, background removal, edge defringing, and scaling pipeline.

Processes raw illustrations in `assets/raw/` and outputs desktop-ready
transparent PNG sprites to `assets/`:
- `tree.png`: height ~360px
- `snowman.png`: height ~110px
"""

from __future__ import annotations

import argparse
import io
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ASSETS_CONFIG: list[tuple[str, str, str, int]] = [
    ("tree", "tree_raw.png", "tree.png", 380),
    ("snowman", "snowman_raw.png", "snowman.png", 110),
]

GIFT_ASSETS_CONFIG: list[tuple[str, str, str, int]] = [
    ("gift_1", "gift_1_raw.png", "gifts/gift_1.png", 38),
    ("gift_2", "gift_2_raw.png", "gifts/gift_2.png", 36),
    ("gift_3", "gift_3_raw.png", "gifts/gift_3.png", 34),
]

_REMBG_REMOVE = None


def inspect_transparency(img: Image.Image) -> dict[str, Any]:
    """Inspect alpha channel corners, perimeter ring, and overall opacity."""
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8)
    h, w = arr.shape[:2]

    cs = max(1, min(8, h, w))
    corners = np.concatenate(
        [
            arr[:cs, :cs].reshape(-1, 4),
            arr[:cs, w - cs :].reshape(-1, 4),
            arr[h - cs :, :cs].reshape(-1, 4),
            arr[h - cs :, w - cs :].reshape(-1, 4),
        ],
        axis=0,
    )

    bw = max(1, min(2, h, w))
    border_mask = np.zeros((h, w), dtype=bool)
    border_mask[:bw, :] = True
    border_mask[h - bw :, :] = True
    border_mask[:, :bw] = True
    border_mask[:, w - bw :] = True
    border_pixels = arr[border_mask]

    alpha = arr[:, :, 3]
    corner_alpha = corners[:, 3]
    border_alpha = border_pixels[:, 3]

    corner_transparent_ratio = float(np.mean(corner_alpha <= 10))
    corner_mean_alpha = float(np.mean(corner_alpha))
    border_transparent_ratio = float(np.mean(border_alpha <= 10))
    overall_transparent_ratio = float(np.mean(alpha <= 15))
    overall_fg_ratio = float(np.mean(alpha > 15))

    is_true_transparent = (
        corner_mean_alpha <= 5.0
        and corner_transparent_ratio >= 0.95
        and border_transparent_ratio >= 0.90
        and overall_transparent_ratio >= 0.15
        and overall_fg_ratio >= 0.03
    )

    bg_diagnosis = "true_transparent"
    if not is_true_transparent:
        min_alpha = int(np.min(alpha))
        if min_alpha >= 250:
            c_mean_rgb = float(np.mean(corners[:, :3]))
            b_rgb = border_pixels[:, :3].astype(np.float32)
            b_sat = np.max(b_rgb, axis=1) - np.min(b_rgb, axis=1)
            b_gray = np.mean(b_rgb, axis=1)
            low_sat_ratio = float(np.mean(b_sat < 20.0))
            gray_std = float(np.std(b_gray))
            transitions = float(np.mean(np.abs(np.diff(b_gray)) > 12.0)) if len(b_gray) > 1 else 0.0

            if low_sat_ratio >= 0.80 and gray_std > 12.0 and transitions > 0.01:
                bg_diagnosis = "opaque_checkerboard"
            elif c_mean_rgb > 235.0:
                bg_diagnosis = "opaque_white"
            elif c_mean_rgb < 25.0:
                bg_diagnosis = "opaque_black"
            else:
                bg_diagnosis = "opaque_colored_or_textured"
        else:
            bg_diagnosis = "partial_alpha_dirty_border"

    return {
        "width": w,
        "height": h,
        "corner_transparent_ratio": corner_transparent_ratio,
        "corner_mean_alpha": corner_mean_alpha,
        "border_transparent_ratio": border_transparent_ratio,
        "overall_transparent_ratio": overall_transparent_ratio,
        "overall_fg_ratio": overall_fg_ratio,
        "is_true_transparent": is_true_transparent,
        "bg_diagnosis": bg_diagnosis,
    }


def ensure_rembg():
    """Import rembg.remove, auto-installing onnxruntime + rembg if missing."""
    global _REMBG_REMOVE
    if _REMBG_REMOVE is not None:
        return _REMBG_REMOVE

    try:
        from rembg import remove  # type: ignore

        _REMBG_REMOVE = remove
        return _REMBG_REMOVE
    except ImportError:
        print("[INFO] `rembg` not found. Installing `onnxruntime` and `rembg` via pip...")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "onnxruntime", "rembg"],
            check=True,
        )
        from rembg import remove  # type: ignore

        _REMBG_REMOVE = remove
        return _REMBG_REMOVE


def remove_background_with_rembg(img: Image.Image) -> Image.Image:
    """Run rembg background removal and return an RGBA PIL Image."""
    remove_fn = ensure_rembg()
    result = remove_fn(img.convert("RGBA"))
    if isinstance(result, Image.Image):
        return result.convert("RGBA")
    if isinstance(result, (bytes, bytearray)):
        return Image.open(io.BytesIO(result)).convert("RGBA")
    raise TypeError(f"Unexpected rembg return type: {type(result)!r}")


def defringe_and_clean_edges(
    img: Image.Image,
    alpha_threshold: int = 15,
    rembg_applied: bool = False,
) -> Image.Image:
    """Remove stray specks and decontaminate 1px foreground edge RGB using interior colors."""
    arr = np.asarray(img.convert("RGBA"), dtype=np.uint8).copy()
    rgb = arr[:, :, :3].astype(np.float32)
    alpha = arr[:, :, 3].astype(np.float32)

    alpha[alpha <= alpha_threshold] = 0.0

    # Remove tiny isolated background specks while preserving star tips and twigs.
    fg_mask_u8 = (alpha > alpha_threshold).astype(np.uint8)
    total_fg = int(np.sum(fg_mask_u8))
    if total_fg > 0:
        num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(fg_mask_u8, connectivity=8)
        for lbl in range(1, num_labels):
            area = int(stats[lbl, cv2.CC_STAT_AREA])
            if area < 20 and area < 0.0005 * total_fg:
                alpha[labels == lbl] = 0.0

    fg = alpha > alpha_threshold
    solid = alpha >= 235.0
    if int(np.sum(solid)) > 50:
        kernel = np.ones((3, 3), dtype=np.float32)
        known = solid.copy()
        rgb_fill = rgb * known[..., None]
        for _ in range(6):
            counts = cv2.filter2D(known.astype(np.float32), -1, kernel, borderType=cv2.BORDER_CONSTANT)
            sums = cv2.filter2D(rgb_fill, -1, kernel, borderType=cv2.BORDER_CONSTANT)
            fill_mask = (~known) & (counts > 0.0)
            if not np.any(fill_mask):
                break
            rgb_fill[fill_mask] = sums[fill_mask] / counts[fill_mask, None]
            known |= fill_mask

        eroded = cv2.erode(fg.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        outer_1px = fg & (~eroded)

        if rembg_applied:
            replace_mask = outer_1px & known
            rgb[replace_mask] = rgb_fill[replace_mask]
            alpha[outer_1px] = np.round(alpha[outer_1px] * 0.85)
            alpha[alpha <= alpha_threshold] = 0.0

            fg_after = alpha > alpha_threshold
            semi = fg_after & (~outer_1px) & (alpha < 235.0) & known
            if np.any(semi):
                w = (1.0 - alpha[semi] / 235.0)[:, None]
                rgb[semi] = rgb[semi] * (1.0 - w) + rgb_fill[semi] * w
        else:
            semi_outer = outer_1px & (alpha < 220.0) & known
            if np.any(semi_outer):
                w = (0.6 * (1.0 - alpha[semi_outer] / 220.0))[:, None]
                rgb[semi_outer] = rgb[semi_outer] * (1.0 - w) + rgb_fill[semi_outer] * w

    rgb[alpha == 0.0] = 0.0

    out = np.empty_like(arr)
    out[:, :, :3] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    out[:, :, 3] = np.clip(np.round(alpha), 0, 255).astype(np.uint8)
    return Image.fromarray(out, mode="RGBA")


def tight_crop_and_resize(
    img: Image.Image,
    target_height: int,
    alpha_threshold: int = 15,
) -> Image.Image:
    """Tight-crop by alpha > threshold and resize with premultiplied-alpha Lanczos."""
    arr = np.asarray(img.convert("RGBA"), dtype=np.uint8)
    ys, xs = np.where(arr[:, :, 3] > alpha_threshold)
    if len(ys) == 0 or len(xs) == 0:
        raise ValueError("Image contains no foreground pixels above alpha threshold.")

    cropped = arr[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    crop_h, crop_w = cropped.shape[:2]
    target_width = max(1, round(crop_w * (target_height / crop_h)))

    a_f = cropped[:, :, 3].astype(np.float32) / 255.0
    resized_rgb_premul: list[np.ndarray] = []
    for c in range(3):
        ch_premul = cropped[:, :, c].astype(np.float32) * a_f
        ch_img = Image.fromarray(ch_premul, mode="F").resize(
            (target_width, target_height), Image.Resampling.LANCZOS
        )
        resized_rgb_premul.append(np.asarray(ch_img, dtype=np.float32))

    a_img = Image.fromarray(a_f, mode="F").resize(
        (target_width, target_height), Image.Resampling.LANCZOS
    )
    a_r = np.clip(np.asarray(a_img, dtype=np.float32), 0.0, 1.0)
    alpha_u8 = np.clip(np.round(a_r * 255.0), 0, 255).astype(np.uint8)

    out = np.zeros((target_height, target_width, 4), dtype=np.uint8)
    valid = a_r > 1e-4
    for c in range(3):
        ch = np.zeros((target_height, target_width), dtype=np.float32)
        ch[valid] = resized_rgb_premul[c][valid] / a_r[valid]
        out[:, :, c] = np.clip(np.round(ch), 0, 255).astype(np.uint8)

    out[:, :, 3] = alpha_u8
    dead = out[:, :, 3] <= 5
    out[dead] = 0

    # Ensure bottom alignment has no empty trailing transparent row from resampling.
    while out.shape[0] > 1 and int(np.max(out[-1, :, 3])) <= 5:
        out = out[:-1, :, :]

    return Image.fromarray(out, mode="RGBA")


def tighten_edge_fringe(img: Image.Image, is_tree: bool = False, alpha_threshold: int = 15) -> Image.Image:
    """Post-resize outer-1px RGB decontamination and tree halo tightening for dark wallpapers."""
    arr = np.asarray(img.convert("RGBA"), dtype=np.uint8).copy()
    rgb = arr[:, :, :3].astype(np.float32)
    alpha = arr[:, :, 3].astype(np.float32)

    fg = alpha > alpha_threshold
    solid = alpha >= 235.0
    if int(np.sum(solid)) > 30:
        kernel = np.ones((3, 3), dtype=np.float32)
        known = solid.copy()
        rgb_fill = rgb * known[..., None]
        for _ in range(4):
            counts = cv2.filter2D(known.astype(np.float32), -1, kernel, borderType=cv2.BORDER_CONSTANT)
            sums = cv2.filter2D(rgb_fill, -1, kernel, borderType=cv2.BORDER_CONSTANT)
            fill_mask = (~known) & (counts > 0.0)
            if not np.any(fill_mask):
                break
            rgb_fill[fill_mask] = sums[fill_mask] / counts[fill_mask, None]
            known |= fill_mask

        eroded = cv2.erode(fg.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
        outer_1px = fg & (~eroded)
        semi_outer = outer_1px & (alpha < 230.0) & known
        if np.any(semi_outer):
            w = (0.85 * (1.0 - alpha[semi_outer] / 230.0))[:, None]
            rgb[semi_outer] = rgb[semi_outer] * (1.0 - w) + rgb_fill[semi_outer] * w

        if is_tree:
            alpha[outer_1px & (alpha < 85.0)] = 0.0
            mid_fringe = outer_1px & (alpha >= 85.0) & (alpha < 180.0)
            alpha[mid_fringe] = np.round(alpha[mid_fringe] * 0.78)

    rgb[alpha == 0.0] = 0.0
    out = np.empty_like(arr)
    out[:, :, :3] = np.clip(np.round(rgb), 0, 255).astype(np.uint8)
    out[:, :, 3] = np.clip(np.round(alpha), 0, 255).astype(np.uint8)
    return Image.fromarray(out, mode="RGBA")


def count_pale_outer_edge_pixels(img: Image.Image) -> int:
    """Count outer semi-transparent pixels that appear pale/gray over pure #000000."""
    arr = np.asarray(img.convert("RGBA"), dtype=np.uint8)
    alpha = arr[:, :, 3]
    fg = alpha > 5
    eroded = cv2.erode(fg.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    outer = fg & (~eroded) & (alpha < 180)
    if not np.any(outer):
        return 0
    rgb = arr[:, :, :3].astype(np.float32)
    premul_lum = np.mean(rgb, axis=2) * (alpha.astype(np.float32) / 255.0)
    sat = np.max(rgb, axis=2) - np.min(rgb, axis=2)
    pale_mask = outer & (premul_lum > 70.0) & (sat < 35.0)
    return int(np.sum(pale_mask))


def _generate_arc_fallback_bulbs(alpha: np.ndarray) -> list[dict[str, float]]:
    """Generate 16 fallback bulbs along 4 gently sagging arcs inside opaque tree foliage."""
    h, w = alpha.shape
    bulbs: list[dict[str, float]] = []
    arc_rows = (0.26, 0.42, 0.58, 0.74)
    per_row = 4
    for row_idx, v_base in enumerate(arc_rows):
        y_px = min(h - 1, max(0, int(round(v_base * h))))
        xs = np.where(alpha[y_px, :] > 120)[0]
        if len(xs) < 10:
            continue
        x_l = float(xs[0])
        x_r = float(xs[-1])
        span = x_r - x_l
        x_start = x_l + span * 0.14
        x_end = x_r - span * 0.14
        if x_end <= x_start:
            continue
        for j in range(per_row):
            t = (j + 0.5) / per_row
            u = (x_start + t * (x_end - x_start)) / w
            sag = 0.032 * math.sin(math.pi * t)
            v = min(0.86, v_base + sag + (0.012 if (row_idx + j) % 2 == 0 else -0.008))
            bulbs.append({"u": round(u, 4), "v": round(v, 4), "radius": 0.036})
    return bulbs


def extract_tree_lights(tree_img: Image.Image, out_json: Path) -> dict[str, Any]:
    """Locate star topper and warm fairy light bulb centroids in normalized (u, v) coordinates."""
    arr = np.asarray(tree_img.convert("RGBA"), dtype=np.uint8)
    h, w = arr.shape[:2]
    r = arr[:, :, 0].astype(np.int16)
    g = arr[:, :, 1].astype(np.int16)
    b = arr[:, :, 2].astype(np.int16)
    a = arr[:, :, 3]

    # 1. Star topper centroid inside top 18% band, middle 50% width.
    y_star_max = max(4, int(round(0.18 * h)))
    x_star_min = int(round(0.25 * w))
    x_star_max = int(round(0.75 * w))
    star_region = np.zeros((h, w), dtype=bool)
    star_region[:y_star_max, x_star_min:x_star_max] = True
    star_gold = star_region & (a > 120) & (r > 180) & (g > 135) & ((r - b) > 40)
    if int(np.sum(star_gold)) < 12:
        star_gold = (np.arange(h)[:, None] < int(round(0.13 * h))) & (a > 120)
    sy, sx = np.where(star_gold)
    star_u = float(np.mean(sx) / w) if len(sx) > 0 else 0.5
    star_v = float(np.mean(sy) / h) if len(sy) > 0 else 0.075
    star_info = {"u": round(star_u, 4), "v": round(star_v, 4), "radius": 0.065}

    # 2. Warm glowing fairy bulbs on tree body (high R/G luminance, strong warm yellow excess).
    total_fg = max(1, int(np.sum(a > 15)))
    y_body_min = int(round(0.16 * h))
    y_body_max = int(round(0.88 * h))
    body_mask = np.zeros((h, w), dtype=bool)
    body_mask[y_body_min:y_body_max, :] = True

    max_rgb = np.maximum(np.maximum(r, g), b)
    warm_bulb_mask = (
        body_mask
        & (a > 150)
        & (r >= 222)
        & (g >= 182)
        & (max_rgb >= 228)
        & ((r - b) >= 34)
        & ((g - b) >= 16)
    )

    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats(
        warm_bulb_mask.astype(np.uint8),
        connectivity=8,
    )
    candidates: list[tuple[float, float, float]] = []
    max_comp_area = max(18.0, 0.008 * total_fg)
    for lbl in range(1, num_labels):
        area = float(stats[lbl, cv2.CC_STAT_AREA])
        if area < 4.0 or area > max_comp_area:
            continue
        cx, cy = centroids[lbl]
        comp_pixels = labels == lbl
        score = float(np.mean(r[comp_pixels] + g[comp_pixels] - b[comp_pixels]))
        candidates.append((score, float(cx), float(cy)))

    # Deduplicate nearby spots keeping brightest warm cluster.
    candidates.sort(key=lambda item: item[0], reverse=True)
    min_dist = 0.055 * min(w, h)
    min_dist2 = min_dist * min_dist
    kept: list[tuple[float, float]] = []
    for _score, cx, cy in candidates:
        if all(((cx - kx) ** 2 + (cy - ky) ** 2) >= min_dist2 for kx, ky in kept):
            kept.append((cx, cy))
            if len(kept) >= 22:
                break

    if len(kept) >= 8:
        bulbs = [
            {"u": round(cx / w, 4), "v": round(cy / h, 4), "radius": 0.036}
            for cx, cy in sorted(kept, key=lambda pt: (round(pt[1] / (0.12 * h)), pt[0]))
        ]
        method = "auto_detected"
    else:
        bulbs = _generate_arc_fallback_bulbs(a)
        method = "arc_fallback"

    payload: dict[str, Any] = {
        "source": "tree.png",
        "image_size": [w, h],
        "extraction_method": method,
        "star": star_info,
        "bulbs": bulbs,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def _make_checkerboard(width: int, height: int, tile: int = 12) -> Image.Image:
    """Create an RGB checkerboard background for visual transparency inspection."""
    yy, xx = np.indices((height, width))
    board = (((xx // tile) + (yy // tile)) % 2) == 0
    rgb = np.empty((height, width, 3), dtype=np.uint8)
    rgb[board] = (204, 204, 204)
    rgb[~board] = (153, 153, 153)
    return Image.fromarray(rgb, mode="RGB")


def generate_qc_preview(
    outputs: list[tuple[str, Path]],
    preview_path: Path,
    alpha_threshold: int = 15,
    tree_lights: dict[str, Any] | None = None,
) -> None:
    """Render a side-by-side QC sheet over pure black, checkerboard, light bg, and tree light map."""
    loaded: list[tuple[str, Image.Image]] = []
    for name, path in outputs:
        loaded.append((name, Image.open(path).convert("RGBA")))

    if not loaded:
        return

    pad = 24
    gap = 28
    header_h = 36
    label_h = 26

    content_w = sum(im.width for _, im in loaded) + gap * (len(loaded) - 1)
    max_h = max(im.height for _, im in loaded)

    panel_w = max(360, content_w + pad * 2)
    panel_h = max_h + pad * 2 + label_h

    backgrounds: list[tuple[str, tuple[int, int, int] | None, str]] = [
        ("Pure Black (#000000)", (0, 0, 0), "sprites"),
        ("Checkerboard (Alpha Check)", None, "sprites"),
        ("Light Background (#F2F2F2)", (242, 242, 242), "sprites"),
    ]
    if tree_lights is not None:
        backgrounds.append(("Tree Lights Map", (0, 0, 0), "lights"))

    canvas_w = len(backgrounds) * panel_w + (len(backgrounds) - 1) * 12
    canvas_h = header_h + panel_h
    canvas = Image.new("RGB", (canvas_w, canvas_h), (24, 26, 32))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    for idx, (bg_title, bg_color, mode) in enumerate(backgrounds):
        x0 = idx * (panel_w + 12)
        draw.text((x0 + 10, 10), bg_title, fill=(235, 238, 245), font=font)

        if bg_color is None:
            panel = _make_checkerboard(panel_w, panel_h, tile=12)
        else:
            panel = Image.new("RGB", (panel_w, panel_h), bg_color)

        panel_draw = ImageDraw.Draw(panel)
        baseline_y = panel_h - pad - label_h
        text_color = (230, 234, 240) if bg_color == (0, 0, 0) else (25, 28, 34)

        if mode == "sprites":
            cur_x = (panel_w - content_w) // 2
            for name, sprite in loaded:
                paste_y = baseline_y - sprite.height
                panel.paste(sprite, (cur_x, paste_y), sprite)
                caption = f"{name}.png ({sprite.width}x{sprite.height})"
                panel_draw.text((cur_x, baseline_y + 6), caption, fill=text_color, font=font)
                cur_x += sprite.width + gap
        else:
            tree_sprite = next((im for n, im in loaded if n == "tree"), loaded[0][1])
            tx = (panel_w - tree_sprite.width) // 2
            ty = baseline_y - tree_sprite.height
            panel.paste(tree_sprite, (tx, ty), tree_sprite)

            star = tree_lights.get("star") if tree_lights else None
            if star:
                sx = tx + star["u"] * tree_sprite.width
                sy = ty + star["v"] * tree_sprite.height
                sr = 10
                panel_draw.ellipse((sx - sr, sy - sr, sx + sr, sy + sr), outline=(255, 230, 90), width=2)

            bulbs = tree_lights.get("bulbs", []) if tree_lights else []
            for b_item in bulbs:
                bx = tx + b_item["u"] * tree_sprite.width
                by = ty + b_item["v"] * tree_sprite.height
                br = 6
                panel_draw.ellipse((bx - br, by - br, bx + br, by + br), outline=(80, 240, 255), width=2)

            method = tree_lights.get("extraction_method", "?") if tree_lights else "?"
            caption = f"lights: 1 star + {len(bulbs)} bulbs ({method})"
            panel_draw.text((tx, baseline_y + 6), caption, fill=text_color, font=font)

        canvas.paste(panel, (x0, header_h))

    preview_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(preview_path, format="PNG")
    print(f"[INFO] QC preview saved to: {preview_path}")


def process_assets(
    raw_dir: Path,
    out_dir: Path,
    force_rembg: bool = False,
    preview_out: Path | None = None,
    alpha_threshold: int = 15,
) -> int:
    """Process all configured raw images and print a detailed QC report."""
    out_dir.mkdir(parents=True, exist_ok=True)
    reports: list[dict[str, Any]] = []
    preview_items: list[tuple[str, Path]] = []

    for idx, (name, raw_filename, out_filename, target_height) in enumerate([*ASSETS_CONFIG, *GIFT_ASSETS_CONFIG]):
        is_optional_gift = idx >= len(ASSETS_CONFIG)
        raw_path = raw_dir / raw_filename
        out_path = out_dir / out_filename

        if not raw_path.exists():
            if is_optional_gift:
                print(f"[INFO] Optional gift raw asset not found, skipping: {raw_path}")
                continue
            print(f"[ERROR] Missing raw asset: {raw_path}", file=sys.stderr)
            return 1
        out_path.parent.mkdir(parents=True, exist_ok=True)

        raw_img = Image.open(raw_path).convert("RGBA")
        inspection = inspect_transparency(raw_img)

        rembg_applied = False
        if force_rembg or not inspection["is_true_transparent"]:
            reason = "forced" if force_rembg else inspection["bg_diagnosis"]
            print(f"[INFO] {raw_filename}: running rembg ({reason})...")
            working_img = remove_background_with_rembg(raw_img)
            rembg_applied = True
            alpha_status = f"FIXED via rembg ({reason})"
        else:
            working_img = raw_img
            alpha_status = "PASS (true alpha)"

        cleaned_img = defringe_and_clean_edges(
            working_img,
            alpha_threshold=alpha_threshold,
            rembg_applied=rembg_applied,
        )
        final_img = tight_crop_and_resize(
            cleaned_img,
            target_height=target_height,
            alpha_threshold=alpha_threshold,
        )
        final_img = tighten_edge_fringe(
            final_img,
            is_tree=(name == "tree"),
            alpha_threshold=alpha_threshold,
        )

        final_img.save(out_path, format="PNG", optimize=True)
        final_arr = np.asarray(final_img, dtype=np.uint8)
        final_alpha = final_arr[:, :, 3]
        transparent_pct = float(np.mean(final_alpha <= alpha_threshold) * 100.0)
        bottom_opaque_px = int(np.sum(final_alpha[-1, :] > alpha_threshold))
        pale_edge_px = count_pale_outer_edge_pixels(final_img)
        file_bytes = out_path.stat().st_size

        reports.append(
            {
                "name": name,
                "raw_size": f"{inspection['width']}x{inspection['height']}",
                "final_size": f"{final_img.width}x{final_img.height}",
                "alpha_status": alpha_status,
                "transparent_pct": transparent_pct,
                "bottom_opaque_px": bottom_opaque_px,
                "pale_edge_px": pale_edge_px,
                "file_bytes": file_bytes,
                "out_path": str(out_path),
            }
        )
        preview_items.append((name, out_path))

    tree_lights_data: dict[str, Any] | None = None
    tree_out_path = out_dir / "tree.png"
    if tree_out_path.exists():
        tree_lights_data = extract_tree_lights(Image.open(tree_out_path), out_dir / "tree_lights.json")
        print(
            f"[INFO] Extracted tree lights -> {out_dir / 'tree_lights.json'} "
            f"(method={tree_lights_data['extraction_method']}, bulbs={len(tree_lights_data['bulbs'])})"
        )

    if preview_out is not None:
        generate_qc_preview(
            preview_items,
            preview_out,
            alpha_threshold=alpha_threshold,
            tree_lights=tree_lights_data,
        )

    print("\n=== Asset Quality Control Report ===")
    for item in reports:
        kb = item["file_bytes"] / 1024.0
        print(
            f"- {item['name']:7s} | raw: {item['raw_size']:>11s} -> final: {item['final_size']:>9s} "
            f"| alpha: {item['alpha_status']} "
            f"| transparent: {item['transparent_pct']:5.1f}% "
            f"| bottom_fg_px: {item['bottom_opaque_px']} "
            f"| pale_black_edge_px: {item['pale_edge_px']} "
            f"| size: {kb:6.1f} KB ({item['file_bytes']} B) "
            f"| path: {item['out_path']}"
        )

    return 0


def parse_args() -> argparse.Namespace:
    project_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Clean, inspect, crop, and scale raw Christmas assets.")
    parser.add_argument(
        "--raw-dir",
        type=Path,
        default=project_root / "assets" / "raw",
        help="Directory containing raw PNG assets.",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=project_root / "assets",
        help="Output directory for cleaned PNG assets.",
    )
    parser.add_argument(
        "--force-rembg",
        action="store_true",
        help="Force rembg background removal even if corners pass transparency check.",
    )
    parser.add_argument(
        "--preview-out",
        type=Path,
        default=None,
        help="Optional path to save a multi-background QC preview image.",
    )
    parser.add_argument(
        "--alpha-threshold",
        type=int,
        default=15,
        help="Alpha threshold for tight cropping and foreground detection (default: 15).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    raise SystemExit(
        process_assets(
            raw_dir=args.raw_dir,
            out_dir=args.out_dir,
            force_rembg=args.force_rembg,
            preview_out=args.preview_out,
            alpha_threshold=args.alpha_threshold,
        )
    )
