# SPDX-License-Identifier: Apache-2.0
"""Optional CLI-only image work. Pillow is not a Local Core startup dependency."""
import json
import struct
from pathlib import Path

from server.project_store import _sha256_file
from server.services import InvalidInput
from server.services.skirt_weights import _glb
from server.services.expression_art import PRESETS

try:
    from PIL import Image, ImageDraw, ImageOps
except ImportError as exc:
    raise InvalidInput("设定图裁切与对照需要 Pillow，请使用已安装 Pillow 的 Python 环境。") from exc


def _open(path):
    with Image.open(path, formats=("PNG", "JPEG", "WEBP")) as image:
        if image.width * image.height > 32_000_000 or getattr(image, "is_animated", False):
            raise InvalidInput("请使用不超过 3200 万像素的静态图片。")
        return ImageOps.exif_transpose(image).convert("RGBA")


def crop(spec, out):
    if not isinstance(spec.get("file"), str) or set(spec).difference({"file", "crop"}):
        raise InvalidInput("每格指定 file，可选像素裁切框 crop。")
    source = Path(spec["file"])
    original = _sha256_file(source)
    im = _open(source)
    box = spec.get("crop", [0, 0, *im.size])
    if not (isinstance(box, list) and len(box) == 4 and all(type(v) is int for v in box)
            and 0 <= box[0] < box[2] <= im.width and 0 <= box[1] < box[3] <= im.height):
        raise InvalidInput("裁切框需在原图内，顺序为左、上、右、下。")
    im.crop(box).save(out)
    if original != _sha256_file(source):
        raise InvalidInput("原图已变化，请重新裁切。")
    return dict(source=source.name, original=original, crop=box)


def _sheet(root, art, drafts):
    sheet = Image.new("RGB", (4 * 400, 2 * 434), "#eff1f8")
    draw = ImageDraw.Draw(sheet)
    for i, key in enumerate(("neutral", *PRESETS)):
        item = art["neutral"] if i == 0 else drafts.get(key) or art["confirmed"].get(key)
        x, y = i % 4 * 400, i // 4 * 434
        state = "missing"
        if item:
            state = "neutral" if not i else "confirmed"
            if key in drafts:
                state = "draft" if art["neutral"] and item["neutral"] == art["neutral"]["sha256"] else "stale"
            im = _open(root / item["path"])
            im.thumbnail((392, 392), Image.Resampling.LANCZOS)
            sheet.paste(im, (x + (400-im.width)//2, y + (400-im.height)//2), im)
        draw.text((x + 12, y + 404), f"{key} / {state}", fill="#142548")
    return sheet


# Coordinate convention: one unit is the neutral pupil distance. X right, Y down.
UNIT, ORIGIN = 400, 480


def _point(point, size):
    if not (len(point) == 2 and all(type(n) in (float, int) and 0 <= n < lim for n, lim in zip(point, size))):
        raise InvalidInput("面部定位点超出图像。")
    return complex(*point)


def _aligned(spec, pose_file, neutral_file):
    neutral, pose = _open(neutral_file), _open(pose_file)
    left, right = [_point(p, neutral.size) for p in spec["pupils"]]
    center = _point(spec["nose"], neutral.size)
    axis = right - left
    if axis.real < 8:
        raise InvalidInput("中性瞳距不足，请按画面从左到右定位。")
    if "anchors" in spec:
        # Transfer the neutral IPD by two fixed, non-expressive landmarks when a grid cell is reframed.
        p, q = [_point(x, neutral.size) for x in spec["anchors"]]
        r, s = [_point(x, pose.size) for x in spec["pose_anchors"]]
        if min(abs(p-q),abs(r-s)) < 8:
            raise InvalidInput("需要两个分开的固定标志。")
        ratio = (s-r)/(q-p)
        center, axis = r + (center-p)*ratio, axis*ratio
    elif neutral.size != pose.size:
        raise InvalidInput("不同画幅请提供中性与目标上对应的两处固定标志。")
    offset = (_point(spec["pose_nose"], pose.size) - center) / axis
    # Reuse the neutral transform even if the generated face has drifted.
    v = axis / UNIT
    corner = center - complex(ORIGIN, ORIGIN) * v
    affine = (v.real, -v.imag, corner.real, v.imag, v.real, corner.imag)
    white = Image.new("RGBA", pose.size, "white")
    white.alpha_composite(pose)
    aligned = white.convert("RGB").transform((2*ORIGIN, 2*ORIGIN), Image.Transform.AFFINE, affine,
                                             resample=Image.Resampling.BICUBIC, fillcolor="white")
    return aligned, abs(offset)


def _trace(im, x, top, bottom, band):
    # Keep discrete runs separate. A second stroke or a clipped edge needs human review.
    runs = []
    for y in range(top, bottom+1):
        r, g, b = im.getpixel((x, y))
        signal = r - (g+b)/2 if band.get("red") else 255 - (299*r+587*g+114*b)/1000
        if signal >= band["threshold"]:
            if runs and runs[-1][1] == y-1:
                runs[-1][1] = y
            else:
                runs.append([y, y])
    if runs and band.get("outline") is True:
        # Explicitly requested outer bounds, e.g. separated upper lip and tongue.
        runs = [[runs[0][0],runs[-1][1]]]
    if len(runs) != 1 or runs[0][0] == top or runs[0][1] == bottom:
        return None
    return runs[0]


def _measure(images, bands, reliable):
    # Overlapping bands and neighbouring columns must never sample our own marks.
    samples = [im.copy() for im in images]
    lines = [ImageDraw.Draw(im) for im in images]
    result = {}
    if not isinstance(bands, dict) or not 1 <= len(bands) <= 30:
        raise InvalidInput("需要 1 至 30 个采样区域。")
    for label, band in bands.items():
        x1, y1, x2, y2 = [round(n*UNIT)+ORIGIN for n in band["box"]]
        n = band.get("columns", 16)
        if not (0 <= x1 < x2 < ORIGIN*2 and 0 <= y1 < y2 < ORIGIN*2 and 2 <= n <= 128
                and 0 < band["threshold"] < 256):
            raise InvalidInput("请检查采样范围、列数和阈值。")
        result[label] = rows = []
        for i in range(n):
            x = round(x1 + (x2-x1)*i/(n-1))
            row = dict(x=(x-ORIGIN)/UNIT)
            rows.append(row)
            if not reliable or i in band.get("skip", []):
                row["unverified"] = "alignment" if not reliable else "occluded"
                continue
            for name, im, draw in zip(("art", "model"), samples, lines):
                run = _trace(im, x, y1, y2, band)
                if run is None:
                    row["unverified"] = "missing, ambiguous or clipped"
                    draw.line((x,y1,x,y2), fill="#ffa300")
                    continue
                a,b = run
                row[name] = dict(height=(ORIGIN-(a+b)/2)/UNIT, thickness=(b-a+1)/UNIT,
                                 upper=(ORIGIN-a)/UNIT, lower=(ORIGIN-b)/UNIT)
                draw.line((x,a,x,b), fill="#12c39b" if name=="art" else "#ec5086", width=3)
            if "unverified" not in row:
                row["model_minus_art"] = {k: round(row["model"][k]-v, 5) for k,v in row["art"].items()}
    return result


def _compare(root, art, spec, out):
    key = spec["preset"]
    if key not in art["confirmed"]:
        raise InvalidInput("只能对照已确认且正面图仍匹配的目标。")
    target = art["confirmed"][key]
    # A Studio export can also be supplied explicitly when headless capture isn't available.
    expected = None
    warnings = []
    if "frames" in spec:
        manifest = Path(spec["frames"])
        batch = json.loads(manifest.read_bytes())
        warnings.extend(batch.get("cameraWarnings", []))
        rows = {row["key"]:row for row in batch["frames"] if row["yaw"] == 0 and
                ((row["key"] == "neutral" and row["weight"] == 0) or row["weight"] == 1)}
        expected = [rows[k]["sha256"] for k in (key, "neutral")]
        spec = dict(spec, vrm=batch["vrm"], sha256=batch["sha256"], camera=batch["camera"],
                    frame=str(manifest.parent / (key+".png")), neutral_frame=str(manifest.parent/"neutral.png"))
    vrm = Path(spec["vrm"])
    if _sha256_file(vrm) != spec["sha256"] or not spec["camera"]:
        raise InvalidInput("请核对 VRM 摘要与机位。")
    doc, _ = _glb(vrm.read_bytes())
    avatar = doc["extensions"]["VRMC_vrm"]
    if avatar.get("specVersion") != "1.0" or key not in avatar.get("expressions", {}).get("preset", {}):
        raise InvalidInput("送验 VRM 1.0 缺少对应表情。")
    frame, neutral = Path(spec["frame"]), Path(spec["neutral_frame"])
    hashes = [_sha256_file(p) for p in (frame, neutral)]
    if expected and hashes != expected:
        raise InvalidInput("截图与取景清单不一致。")
    a, da = _aligned(spec["art"], root / target["path"], root / art["neutral"]["path"])
    b, db = _aligned(spec["model"], frame, neutral)
    pair = Image.new("RGB", (a.width*2,a.height))
    pair.paste(a)
    pair.paste(b,(a.width,0))
    # Drift is a calibration warning only, never an acceptance threshold.
    reliable = max(da, db) <= 0.035 and spec.get("alignment_checked") is True
    bands = _measure([a,b], spec["bands"], reliable)
    if hashes != [_sha256_file(p) for p in (frame, neutral)] or _sha256_file(vrm) != spec["sha256"]:
        raise InvalidInput("截图或 VRM 已变化。")
    out.mkdir(parents=True)
    pair.save(out/"pair.png")
    Image.blend(a,b,0.5).save(out/"overlay.png")
    a.save(out/"art.png")
    b.save(out/"model.png")
    if not reliable:
        warnings.append("标定不稳，暂停数值比较。核对机位及鼻尖标注，画中参照点可能随表情变化。按确认图和修注复核局部，保留原帧。")
    warnings.append("眼线采样主要用于清晰闭眼。睁眼或遮挡时请看原图与分层，未测列不代表模型有误。")
    data = dict(inputs=spec, warnings=warnings, frame_sha256=hashes, target=target, neutral=art["neutral"],
                pair_sha256=_sha256_file(out/"pair.png"),
                nose_drift=[da,db], aligned=reliable, units="neutral IPD", bands=bands)
    (out/"measurements.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf8")
    return dict(aligned=reliable, warnings=warnings, unverified=sum("unverified" in r for rows in bands.values() for r in rows))


def render(root, art, drafts, body):
    if not body.get("out"):
        raise InvalidInput("请指定新的 --out 目录。")
    out = Path(body["out"]).resolve()
    result = {}
    if body["action"] == "sheet":
        sheet = _sheet(root, art, drafts)
        out.mkdir(parents=True)
        sheet.save(out/"sheet.png")
    else:
        try:
            spec = json.loads(Path(body["spec"]).read_bytes())
            result = _compare(root, art, spec, out)
        except (KeyError, TypeError, OverflowError, struct.error) as exc:
            raise InvalidInput(f"请核对 --spec 定位与采样数据。{exc}") from exc
    return dict(result, output=str(out), revision=body["expected_revision"])
