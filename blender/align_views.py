# SPDX-License-Identifier: GPL-3.0-or-later
"""Reusable Blender headless utility for reference image mirroring, neck cleanup, and 2x4 alignment."""

from __future__ import annotations

import argparse
import os
import sys
from typing import Dict, List, Tuple

import bpy
import numpy as np


def _load_topdown(path: str) -> np.ndarray:
    """Load an image as top-down RGB float32 [0, 1] preserving raw sRGB byte values via Non-Color."""
    img = bpy.data.images.load(path, check_existing=False)
    img.colorspace_settings.name = "Non-Color"
    w, h = img.size
    arr = np.array(img.pixels[:], dtype=np.float32).reshape((h, w, 4))
    bpy.data.images.remove(img)
    return arr[::-1, :, :3].copy()


def _save_topdown(arr_rgb: np.ndarray, path: str) -> None:
    """Save a top-down RGB float32 array as a lossless PNG without linear/sRGB shift."""
    out_dir = os.path.dirname(os.path.abspath(path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    h, w, _ = arr_rgb.shape
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[:, :, :3] = np.clip(arr_rgb, 0.0, 1.0)
    rgba_bl = rgba[::-1, :, :].copy()
    img = bpy.data.images.new(os.path.basename(path), width=w, height=h, alpha=False)
    img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(rgba_bl.ravel())
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def _resize_bilinear(arr: np.ndarray, new_h: int, new_w: int) -> np.ndarray:
    h, w, _ = arr.shape
    if h == new_h and w == new_w:
        return arr.copy()
    ys = np.linspace(0, h - 1, new_h, dtype=np.float32)
    xs = np.linspace(0, w - 1, new_w, dtype=np.float32)
    y0 = np.floor(ys).astype(np.int32)
    x0 = np.floor(xs).astype(np.int32)
    y1 = np.minimum(y0 + 1, h - 1)
    x1 = np.minimum(x0 + 1, w - 1)
    wy = (ys - y0)[:, None, None]
    wx = (xs - x0)[None, :, None]
    out = (
        arr[y0[:, None], x0[None, :]] * (1.0 - wy) * (1.0 - wx)
        + arr[y0[:, None], x1[None, :]] * (1.0 - wy) * wx
        + arr[y1[:, None], x0[None, :]] * wy * (1.0 - wx)
        + arr[y1[:, None], x1[None, :]] * wy * wx
    )
    return out.astype(np.float32)


def _find_collar_and_neck(arr: np.ndarray) -> Tuple[int, int, int, int]:
    h, w, _ = arr.shape
    xc0, xc1 = int(w * 0.40), int(w * 0.60)
    roi = arr[:, xc0:xc1, :]
    fg = roi.min(axis=2) < 0.94
    ys_fg = np.where(fg.any(axis=1))[0]
    y_fg_top = int(ys_fg[0])

    dark_collar = (roi.max(axis=2) < 0.42) & (roi[:, :, 2] >= roi[:, :, 0] - 0.03)
    ys_col = np.where(dark_collar[: int(h * 0.28), :].any(axis=1))[0]
    y_collar_top = int(ys_col[0])
    xs_at_collar = np.where(dark_collar[min(h - 1, y_collar_top + 4), :])[0] + xc0
    return y_fg_top, y_collar_top, int(xs_at_collar.min()), int(xs_at_collar.max())


def cmd_mirror(args: argparse.Namespace) -> None:
    arr = _load_topdown(args.input)
    _save_topdown(arr[:, ::-1, :].copy(), args.output)
    print(f"Mirrored {args.input} -> {args.output} ({arr.shape[1]}x{arr.shape[0]})")


def cmd_transplant_neck(args: argparse.Namespace) -> None:
    """Replace residual head/jaw above dark collar on body_back using body_front's flat neck cut."""
    body_front = _load_topdown(args.front)
    body_back = _load_topdown(args.back)
    h, w, _ = body_back.shape

    bf_top, bf_col, bf_cx0, bf_cx1 = _find_collar_and_neck(body_front)
    bb_top, bb_col, _, _ = _find_collar_and_neck(body_back)

    front_neck_row = body_front[max(0, bf_col - 4), :, :]
    xs_fn = np.where(front_neck_row.min(axis=1) < 0.94)[0]
    fn_x0, fn_x1 = int(xs_fn[0]), int(xs_fn[-1])

    xc0, xc1 = int(w * 0.40), int(w * 0.60)
    dark = (body_back.max(axis=2) < 0.42) & (body_back[:, :, 2] >= body_back[:, :, 0] - 0.03)
    xs_cm = np.where(dark[min(h - 1, bb_col + 4), xc0:xc1])[0] + xc0
    bb_neck_cx = 0.5 * (xs_cm.min() + xs_cm.max())
    bb_collar_w = xs_cm.max() - xs_cm.min()

    collar_top_per_x = np.full(w, bb_col + 12, dtype=np.int32)
    for x in range(max(0, int(xs_cm.min()) - 4), min(w, int(xs_cm.max()) + 5)):
        ys = np.where(dark[max(0, bb_col - 4) : min(h, bb_col + 15), x])[0]
        if len(ys) > 0:
            collar_top_per_x[x] = max(0, bb_col - 4) + int(ys[0])

    out = body_back.copy()
    out[0 : max(0, bb_top - 4), :, :] = 1.0
    for y in range(max(0, bb_top - 4), min(h, bb_col + 8)):
        for x in range(int(w * 0.35), int(w * 0.65)):
            if y < collar_top_per_x[x]:
                out[y, x, :] = 1.0

    bf_neck_slice = body_front[max(0, bf_top - 2) : bf_col + 1, max(0, fn_x0 - 2) : fn_x1 + 3, :]
    scale = float(np.clip(bb_collar_w / max(1, (bf_cx1 - bf_cx0)), 0.85, 1.15))
    new_h = max(10, int(round(bf_neck_slice.shape[0] * scale)))
    new_w = max(10, int(round(bf_neck_slice.shape[1] * scale)))
    neck_patch = _resize_bilinear(bf_neck_slice, new_h, new_w)

    paste_x0 = int(round(bb_neck_cx - new_w / 2.0))
    paste_y1 = int(np.median(collar_top_per_x[int(xs_cm.min()) : int(xs_cm.max()) + 1])) + 2
    paste_y0 = paste_y1 - new_h
    for py in range(new_h):
        ty = paste_y0 + py
        if ty < 0 or ty >= h:
            continue
        for px in range(new_w):
            tx = paste_x0 + px
            if tx < 0 or tx >= w or ty >= collar_top_per_x[tx]:
                continue
            val = neck_patch[py, px, :]
            if val.min() < 0.98:
                out[ty, tx, :] = val

    _save_topdown(out, args.output)
    print(f"Transplanted flat neck onto {args.output}")


def _normalize_to_canvas(arr: np.ndarray, width: int, height: int, pad: float) -> np.ndarray:
    fg = arr.min(axis=2) < 0.96
    ys, xs = np.where(fg)
    if len(ys) == 0:
        return np.ones((height, width, 3), dtype=np.float32)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    crop = arr[y0:y1, x0:x1, :]
    ch, cw, _ = crop.shape

    avail_h = height * (1.0 - 2.0 * pad)
    avail_w = width * (1.0 - 2.0 * pad)
    scale = min(avail_h / ch, avail_w / cw)
    nh = max(1, int(round(ch * scale)))
    nw = max(1, int(round(cw * scale)))
    resized = _resize_bilinear(crop, nh, nw)

    canvas = np.ones((height, width, 3), dtype=np.float32)
    py0 = int(round(height * pad + (avail_h - nh) * 0.5))
    px0 = int(round((width - nw) * 0.5))
    canvas[py0 : py0 + nh, px0 : px0 + nw, :] = resized
    return canvas


def cmd_align(args: argparse.Namespace) -> None:
    os.makedirs(args.out_dir, exist_ok=True)
    norm_views: Dict[str, np.ndarray] = {}
    for spec in args.view:
        if "=" not in spec:
            raise ValueError(f"Invalid --view {spec!r}; expected SLOT=PATH")
        slot, src = spec.split("=", 1)
        arr = _load_topdown(src)
        norm = _normalize_to_canvas(arr, width=args.width, height=args.height, pad=args.pad)
        norm_views[slot] = norm
        out_path = os.path.join(args.out_dir, f"{slot}.png")
        _save_topdown(norm, out_path)
        print(f"Aligned {slot} -> {out_path}")

    if args.overview:
        tw = max(64, args.width // 2)
        th = max(64, args.height // 2)
        order: List[Tuple[str, int, int]] = [
            ("head_front", 0, 0),
            ("head_left", 0, 1),
            ("head_back", 0, 2),
            ("head_right", 0, 3),
            ("body_front", 1, 0),
            ("body_left", 1, 1),
            ("body_back", 1, 2),
            ("body_right", 1, 3),
        ]
        grid = np.ones((th * 2, tw * 4, 3), dtype=np.float32)
        for name, r, c in order:
            if name in norm_views:
                grid[r * th : (r + 1) * th, c * tw : (c + 1) * tw, :] = _resize_bilinear(norm_views[name], th, tw)
        grid[th - 1 : th + 1, :, :] = 0.85
        for c in range(1, 4):
            grid[:, c * tw - 1 : c * tw + 1, :] = 0.85
        _save_topdown(grid, args.overview)
        print(f"Saved overview -> {args.overview}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Orthographic reference image utilities")
    sub = parser.add_subparsers(dest="command", required=True)

    p_m = sub.add_parser("mirror")
    p_m.add_argument("--input", required=True)
    p_m.add_argument("--output", required=True)
    p_m.set_defaults(func=cmd_mirror)

    p_n = sub.add_parser("transplant-neck")
    p_n.add_argument("--front", required=True)
    p_n.add_argument("--back", required=True)
    p_n.add_argument("--output", required=True)
    p_n.set_defaults(func=cmd_transplant_neck)

    p_a = sub.add_parser("align")
    p_a.add_argument("--view", action="append", required=True, help="SLOT=PATH (repeatable)")
    p_a.add_argument("--out-dir", required=True)
    p_a.add_argument("--overview", default="")
    p_a.add_argument("--width", type=int, default=900)
    p_a.add_argument("--height", type=int, default=1200)
    p_a.add_argument("--pad", type=float, default=0.04)
    p_a.set_defaults(func=cmd_align)

    return parser


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
