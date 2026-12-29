# SPDX-License-Identifier: GPL-3.0-or-later
"""Closed strand sections. Offsets are fractions of full width and depth.

The library starts on the right and travels over the lit face before mirroring.
Keep the original offsets and cut dimensions unless preserve_size is requested.
"""
from types import MappingProxyType


PROFILES = MappingProxyType({
    "fan": ((.5, -.22), (.46, -.06), (.29, .20), (.04, .48), (-.07, .53), (-.30, .37),
            (-.45, .12), (-.5, -.13), (-.45, -.32), (-.21, -.45), (.18, -.47), (.43, -.38)),
    "offset": ((.5, -.09), (.43, .15), (.17, .44), (.035, .52), (-.23, .39),
               (-.43, .19), (-.5, -.09), (-.36, -.34), (.02, -.48), (.39, -.29)),
    "dart": ((.5, -.18), (.28, .24), (-.08, .57), (-.42, .19), (-.5, -.16), (-.20, -.43), (.31, -.36)),
    "slim": ((.5, -.23), (.04, .62), (-.5, -.15), (-.08, -.38)),
    "fine": ((.5, -.34), (-.08, .66), (-.5, -.34)),
})


def _simple(ring):
    """Check perimeter order, allowing a recessed back. Coordinates are near unit scale."""
    eps = 1e-10

    def turn(a, b, p):
        cross = (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])
        return 0 if abs(cross) <= eps else (1 if cross > 0 else -1)

    edges = list(zip(ring, ring[1:]+ring[:1]))
    for i, (a, b) in enumerate(edges):
        if turn(ring[i-1], a, b) == 0:
            raise ValueError("Avoid repeated vertices and flat or reversed corners.")
        for j in range(i+2, len(edges)):
            if i == 0 and j == len(edges)-1:
                continue
            c, d = edges[j]
            if any(max(x, y)+eps < min(u, v) or max(u, v)+eps < min(x, y)
                   for x, y, u, v in zip(a, b, c, d)):
                continue
            if turn(a, b, c)*turn(a, b, d) <= 0 and turn(c, d, a)*turn(c, d, b) <= 0:
                raise ValueError("Section edges must not cross or touch.")
    return ring


def _custom(points):
    if not isinstance(points, (tuple, list)) or not 3 <= len(points) <= 64:
        raise ValueError("Supply 3 to 64 ordered section points without repeating the first point.")
    if any(not isinstance(p, (tuple, list)) or len(p) != 2 or
           any(type(c) not in (int, float) or not -1e12 <= c <= 1e12 for c in p) for p in points):
        raise ValueError("Use finite numeric (width, depth) offsets within ±1e12.")
    # Preserve the guide origin, including a deliberately shallow back.
    spans = []
    for coords in zip(*points):
        lo, hi = min(coords), max(coords)
        if not lo <= 0 <= hi or hi == lo:
            raise ValueError("Each axis needs a positive span containing zero.")
        spans.append(hi-lo)
    ring = _simple(tuple((x/spans[0], y/spans[1]) for x, y in points))
    area = sum(a[0]*b[1]-a[1]*b[0] for a, b in zip(ring, ring[1:]+ring[:1]))
    if area < 0:
        ring = (ring[0], *reversed(ring[1:]))
    return ring


def _restore_bounds(original, cut):
    """Map each local extent back onto the uncut interval, including its offset."""
    axes = []
    for src, dst in zip(zip(*cut), zip(*original)):
        lo, hi = min(src), max(src)
        if hi <= lo:
            raise ValueError("Cannot restore a collapsed section.")
        start = min(dst)
        scale = (max(dst)-start)/(hi-lo)
        axes.append([start+(v-lo)*scale for v in src])
    return tuple(zip(*axes))


def profile_points(profile, *, transition=False, mirror=False, preserve_size=False):
    """Get an authored profile or validate a custom loop. Return immutable CCW points."""
    if type(transition) is not bool or type(mirror) is not bool:
        raise ValueError("Use True or False for transition and mirror.")
    if type(preserve_size) is not bool or (preserve_size and not transition):
        raise ValueError("Use preserve_size=True only with transition=True.")
    if isinstance(profile, str):
        if profile not in PROFILES:
            raise ValueError("Choose " + ", ".join(PROFILES) + " or pass a custom section.")
        points = PROFILES[profile]
    else:
        points = _custom(profile)
    if transition:
        cut = _transition(points)
        points = _restore_bounds(points, cut) if preserve_size else cut
        if not isinstance(profile, str):
            _simple(points)
    if mirror:
        # Reflection reverses winding. Keep vertex zero paired and restore CCW.
        # Both the asymmetric cut and optional compensation precede reflection.
        points = tuple((-u, v) for u, v in (points[0], *reversed(points[1:])))
    return points


def strand_section(profile, *, form, transition, mirror, preserve_size):
    """Resolve the same section and option constraints for planning and lofting."""
    if isinstance(profile, str) and profile in ("standard", "triangle", "bevel"):
        if form != "lock" and not (form == "sheet" and profile == "standard"):
            raise ValueError("Use standard for sheets or choose a closed lock.")
        if any(flag is not False for flag in (transition, mirror, preserve_size)):
            raise ValueError("Use transition, mirror and preserve_size with a library or custom section.")
        return profile
    if form != "lock":
        raise ValueError("Library and custom sections require form='lock'.")
    return profile_points(profile, transition=transition, mirror=mirror, preserve_size=preserve_size)


def _transition(points):
    # One asymmetric pass around the ring. Move each corner toward its
    # predecessor, then take the midpoint of the ORIGINAL outgoing edge.
    result = []
    for i, point in enumerate(points):
        prev, nxt = points[i-1], points[(i+1) % len(points)]
        result.append(tuple(.15*a+.85*b for a, b in zip(prev, point)))
        result.append(tuple(.5*(a+b) for a, b in zip(point, nxt)))
    return tuple(result)


def landmarks(points):
    """Fix landmarks in section space. A flat extreme spans two bounding rails."""
    result = dict(count=len(points))
    for name, axis, extreme in (("left", 0, min), ("right", 0, max),
                                ("ridge", 1, max), ("back", 1, min)):
        value = extreme(p[axis] for p in points)
        # Order ties by position, independent of which corner starts the loop.
        edges = sorted((i for i, p in enumerate(points) if p[axis] == value),
                       key=lambda i: points[i][1-axis])
        result[name] = edges[0]
        if len(edges) > 1:
            result.setdefault("ties", {})[name] = edges[-1]
    return result
