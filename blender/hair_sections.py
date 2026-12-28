# SPDX-License-Identifier: GPL-3.0-or-later
"""Closed strand sections. Offsets are fractions of full width and depth.

The order is significant: start on the right and travel over the lit face.
Do not recenter asymmetric backs or rescale the result of a transition.
"""
import math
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


def _custom(points):
    if not isinstance(points, (tuple, list)) or not 3 <= len(points) <= 64:
        raise ValueError("Supply 3 to 64 ordered section points without repeating the first point.")
    if any(not isinstance(p, (tuple, list)) or len(p) != 2 or
           any(type(c) not in (int, float) or not -1 <= c <= 1 for c in p) for p in points):
        raise ValueError("Use numeric (width, depth) offsets in [-1, 1].")
    ring = tuple(map(tuple, points))
    for coords in zip(*ring):
        if not math.isclose(max(coords)-min(coords), 1, abs_tol=1e-6):
            raise ValueError("Use unit spans on both axes. Set dimensions on the guide.")
    # Every edge must have all other points strictly on the same side.
    # This excludes repeated vertices, flat turns and crossing star polygons.
    area = sum(a[0]*b[1]-a[1]*b[0] for a, b in zip(ring, ring[1:]+ring[:1]))
    if area < 0:
        ring = (ring[0], *reversed(ring[1:]))
    for i, (a, b) in enumerate(zip(ring, ring[1:]+ring[:1])):
        for j, p in enumerate(ring):
            if j not in (i, (i+1) % len(ring)):
                cross = (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])
                if cross <= 1e-9:
                    raise ValueError("Use a strictly convex section with distinct vertices in perimeter order.")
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
    return tuple(result)


def landmarks(points):
    """Select rails once in section space, before the guide bends or twists."""
    indices = range(len(points))
    return dict(count=len(points), left=min(indices, key=lambda i: points[i][0]),
                right=max(indices, key=lambda i: points[i][0]),
                ridge=max(indices, key=lambda i: points[i][1]),
                back=min(indices, key=lambda i: points[i][1]))
