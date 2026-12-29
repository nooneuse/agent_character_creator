# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only section and strand estimates. Run with python3 -m blender.hair_budget [PLAN.json]."""
import argparse
import json
import math
from pathlib import Path
from sys import float_info

from .hair_sections import PROFILES, landmarks, profile_points, strand_section


def _chord(points, width, depth):
    """Use the same edge landmarks and flat-side midpoints as the flow check."""
    marks = landmarks(points)

    def edge(side):
        i = marks[side]
        j = marks.get("ties", {}).get(side, i)
        return tuple((a+b)/2 for a, b in zip(points[i], points[j]))

    # Scale before finding the direction. Changing aspect ratio changes the angle.
    left, right = edge("left"), edge("right")
    dx, dy = (right[0]-left[0])*width, (right[1]-left[1])*depth
    length = math.hypot(dx, dy)
    nx, ny = -dy/length, dx/length
    values = [x*width*nx + y*depth*ny for x, y in points]
    span = max(values)-min(values)
    if not (0 < length < math.inf and 0 < span < math.inf):
        raise ValueError("Change units so the chord measurements are finite and nonzero.")
    return dict(axes=dict(width="edge_chord", depth="ring_span_perpendicular_to_chord"),
                width=length, depth=span, angle_degrees=math.degrees(math.atan2(abs(dy), dx)))


def _measure(points, width, depth):
    x, y = zip(*points)
    area = abs(math.fsum(a[0]*b[1]-a[1]*b[0] for a, b in zip(points, points[1:]+points[:1])))/2
    result = dict(width=(max(x)-min(x))*width, depth=(max(y)-min(y))*depth, area=area*width*depth)
    if not all(0 < v < math.inf for v in result.values()):
        raise ValueError("Change units so the section measurements are finite and nonzero.")
    return dict(**result, axes=dict(width="local_width", depth="local_depth"),
                chord=_chord(points, width, depth))


def transition_report(profile, *, width=1, depth=1):
    """Compare local extents, area, edge chord, perpendicular span and unsigned angle."""
    if any(type(x) not in (int, float) or not 0 < x <= float_info.max for x in (width, depth)):
        raise ValueError("Use finite positive dimensions.")
    before = _measure(profile_points(profile), width, depth)
    result = {"before": before}
    for key, keep in (("cut", False), ("preserved", True)):
        ring = profile_points(profile, transition=True, preserve_size=keep)
        after = _measure(ring, width, depth)
        after["ratio"] = {k: after[k]/before[k] for k in ("width", "depth", "area")}
        result[key] = after
    return result


def _triangles(rows, points, closed, levels):
    sides = (rows-1)*(points if closed else points-1)
    if not levels:
        return 2*sides + (2*(points-2) if closed else 0)
    # First Catmull-Clark pass creates one quad per original face corner,
    # including both n-gon caps. Every later pass quarters each quad.
    quads = 4*sides + (2*points if closed else 0)
    return 2*quads*4**(levels-1)


def estimate_strand(rows, *, profile="standard", form="lock", levels=1,
                    transition=False, mirror=False, preserve_size=False):
    """Predict triangulated strand() geometry with its subdivision applied."""
    if type(rows) is not int or rows < 2 or type(levels) is not int or not 0 <= levels <= 3:
        raise ValueError("Use at least two rows and subdivision levels 0 to 3.")
    section = strand_section(profile, form=form, transition=transition, mirror=mirror, preserve_size=preserve_size)
    closed = form == "lock"
    if isinstance(section, str):
        points = {"standard": 8, "triangle": 3, "bevel": 10}[section] if closed else 5
    else:
        points = len(section)
    total = _triangles(rows, points, closed, levels)
    base = _triangles(rows, points//2, closed, levels) if transition else total
    return dict(rows=rows, points=points, levels=levels, triangles=total,
                transition_extra=total-base, extra_row=_triangles(rows+1, points, closed, levels)-total)


def plan_budget(items, *, reserved=0, target=None):
    """Count retained geometry once. A target is a planning aid, never a default cap."""
    if type(reserved) is not int or reserved < 0 or (target is not None and (type(target) is not int or target < 0)):
        raise ValueError("Use nonnegative triangle counts for reserved and target.")
    if not isinstance(items, list) or not items:
        raise ValueError("Provide at least one strand or group in items.")
    groups = []
    total, extra = reserved, 0
    for index, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Item {index} must be an object.")
        options = item.copy()
        name, count = options.pop("name", str(index)), options.pop("count", 1)
        if type(count) is not int or count < 1 or not isinstance(name, str) or not name.strip():
            raise ValueError(f"Check the name and positive integer count of item {index}.")
        try:
            unit = estimate_strand(**options)
        except (TypeError, ValueError) as error:
            raise ValueError(f"{name}: {error}") from error
        subtotal = count*unit["triangles"]
        groups.append(dict(name=name, count=count, unit=unit, subtotal=subtotal))
        total += subtotal
        extra += count*unit["transition_extra"]
    return dict(items=groups, reserved=reserved, triangles=total, transition_extra=extra,
                target=target, remaining=None if target is None else target-total)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", nargs="?", type=Path, help="JSON with items, optional reserved and target")
    parser.add_argument("--size", nargs=2, type=float, metavar=("WIDTH", "DEPTH"),
                        help="Measure sections at this full width and depth in the same units (default 1 1)")
    args = parser.parse_args()
    try:
        if args.plan:
            if args.size:
                parser.error("--size applies to section measurements only. Omit the budget plan.")
            plan = json.loads(args.plan.read_text(encoding="utf-8"))
            result = plan_budget(**plan)
        else:
            width, depth = args.size or (1, 1)
            result = {key: transition_report(key, width=width, depth=depth) for key in PROFILES}
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, TypeError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
