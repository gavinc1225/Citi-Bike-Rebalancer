"""Where a plan may start: Jersey City / Hoboken land, never across the Hudson or out in the bay.

Red-team finding R2: the old check was a lat/lng box (40.6-40.85, -74.2 to -73.9) that also covers Manhattan,
Brooklyn and open water. Walking distance is straight-line, so a start in Battery Park City got
"walk 1.6 km to Exchange Pl" - across the river.

The polygon's east side follows the New Jersey waterfront (Hudson River, then Upper New York Bay down to the
Kill Van Kull) with roughly 100-200 m of slack into the water. The other sides stay as generous as the old box,
so inland starts away from the stations still get an explained empty plan rather than a refusal.
Vertices are approximate (hand-placed from the map); every station lies inside with margin (see the tests).
"""

from __future__ import annotations

# (lat, lng), clockwise from the north-west corner.
SERVICE_AREA: list[tuple[float, float]] = [
    (40.850, -74.200),
    (40.850, -73.955),  # Hudson west shore, Fort Lee / Edgewater
    (40.800, -73.985),
    (40.775, -74.008),  # Weehawken
    (40.762, -74.020),
    (40.745, -74.0235),  # Hoboken, Castle Point
    (40.737, -74.026),
    (40.727, -74.0295),  # Newport
    (40.716, -74.031),  # Exchange Place
    (40.708, -74.0355),  # Paulus Hook / Morris Canal
    (40.700, -74.043),  # Liberty State Park, east shore
    (40.690, -74.050),
    (40.680, -74.064),  # Caven Point
    (40.665, -74.076),  # Bayonne waterfront
    (40.650, -74.090),  # Kill Van Kull
    (40.650, -74.200),
]


def in_service_area(lat: float, lng: float, polygon: list[tuple[float, float]] = SERVICE_AREA) -> bool:
    """Ray casting point-in-polygon on (lat, lng); fine at this scale."""
    inside = False
    n = len(polygon)
    for i in range(n):
        (y1, x1), (y2, x2) = polygon[i], polygon[(i + 1) % n]
        if (y1 > lat) != (y2 > lat) and lng < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            inside = not inside
    return inside
