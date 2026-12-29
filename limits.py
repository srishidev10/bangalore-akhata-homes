"""Price limits in lakh, shared by nobroker.py and sites.py."""
import math
import re

LOW, HIGH = 45, 150
HOUSE_HIGH = 170  # individual houses in or near Jayanagar and JP Nagar only
CENTRES = ((12.93, 77.583), (12.907, 77.585))
NAMED = re.compile(r"\bjaya ?nagar\b|\bj\W*p\W*nagar\b", re.I)


def highest(house, geo, area):
    """Within 3 km of either centre, or listed under either name."""
    near = geo and any(math.hypot((geo[0] - a) * 111.2, (geo[1] - b) * 108.4) <= 3 for a, b in CENTRES)
    return HOUSE_HIGH if house and (near or NAMED.search(area or "")) else HIGH
