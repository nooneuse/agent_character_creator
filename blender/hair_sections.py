# SPDX-License-Identifier: GPL-3.0-or-later
"""Closed strand sections. Offsets are fractions of full width and depth.

The order is significant: start on the right and travel over the lit face.
Do not recenter asymmetric backs or rescale the result of a transition.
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


def profile_points(profile, *, transition=False):
    """Get an authored profile or validate a custom loop. Return immutable CCW points."""
    if type(transition) is not bool:
        raise ValueError("Use True or False for transition.")
    if isinstance(profile, str):
        if profile not in PROFILES:
            raise ValueError("Choose " + ", ".join(PROFILES) + " or pass a custom section.")
        points = PROFILES[profile]
    else:
        points = _custom(profile)
    if not transition:
        return points
    # One asymmetric pass around the ring. Move each corner toward its
    # predecessor, then take the midpoint of the ORIGINAL outgoing edge.
    result = []
    for i, point in enumerate(points):
        prev, nxt = points[i-1], points[(i+1) % len(points)]
        result.append(tuple(.15*a+.85*b for a, b in zip(prev, point)))
        result.append(tuple(.5*(a+b) for a, b in zip(point, nxt)))
    return _simple(tuple(result)) if not isinstance(profile, str) else tuple(result)


def landmarks(points):
    """Select rails once in section space, before the guide bends or twists."""
    indices = range(len(points))
    return dict(count=len(points), left=min(indices, key=lambda i: points[i][0]),
                right=max(indices, key=lambda i: points[i][0]),
                ridge=max(indices, key=lambda i: points[i][1]),
                back=min(indices, key=lambda i: points[i][1]))
