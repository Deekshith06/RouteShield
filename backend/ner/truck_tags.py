"""Interpret explicit OSM tags only; no value here certifies current truck access."""

from decimal import Decimal
import re


ACCESS_KEYS = ("hgv", "goods", "motor_vehicle", "vehicle", "access")
TRANSIT_DENIED = {"no", "private", "agricultural", "forestry", "customers", "delivery", "destination"}
HEIGHT_KEYS = ("maxheight", "maxheight:physical", "maxheight:hgv", "maxheight:goods")
WEIGHT_KEYS = ("maxweight", "maxweight:hgv", "maxweight:goods")
HEIGHT_UNITS = {"": "100", "m": "100", "metre": "100", "metres": "100", "meter": "100",
                "meters": "100", "ft": "30.48", "cm": "1"}
WEIGHT_UNITS = {"": "100", "t": "100", "tonne": "100", "tonnes": "100", "kg": ".1",
                "lb": ".045359237", "lbs": ".045359237", "st": "90.718474", "lt": "101.60469088"}


def dimension(text, height=False):
    """Read one plain value; floor to cm/10 kg rather than round a limit up."""
    if not isinstance(text, str) or len(text) > 64:
        return 0
    value = text.strip().lower()
    if height:
        ftin = re.fullmatch(r"""([0-9]+)\s*['′]\s*(?:([0-9]+(?:\.[0-9]+)?)\s*["″]?)?""", value)
        if ftin:
            whole_inches = Decimal(ftin[2] or "0")
            if whole_inches < 12:
                return min(2**31 - 1, int(Decimal(ftin[1]) * Decimal("30.48") + whole_inches * Decimal("2.54")))
            return 0
    number = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([a-z]*)", value)
    if not number:
        return 0
    units = HEIGHT_UNITS if height else WEIGHT_UNITS
    return min(2**31 - 1, int(Decimal(number[1]) * Decimal(units.get(number[2], "0"))))


def lower_limit(*values):
    return min((v for v in values if v), default=0)


def truck_limits(tags):
    """Conservative minima for transit HGVs; rated weight and axle loads are not gross actual weight."""
    height = lower_limit(*(dimension(tags.get(key), True) for key in HEIGHT_KEYS))
    weight = lower_limit(*(dimension(tags.get(key)) for key in WEIGHT_KEYS))
    return height, weight


def permitted(tags, suffix=""):
    """Keep general and direction-specific truck bans distinct."""
    for key in ACCESS_KEYS:
        value = tags.get(key + suffix)
        if isinstance(value, str) and value:
            return value.strip().lower() not in TRANSIT_DENIED
    return True


def exceeds(limit, quantity):
    # Avoid binary roundoff at an exactly equal centi-unit threshold.
    return bool(limit and quantity is not None and Decimal(str(quantity)) * 100 > limit)


def unsupported_truck_rule(tags):
    """Notice tags the freight profile cannot interpret, not a statement that they apply."""
    for key, value in tags.items():
        if key.startswith(("maxaxleload", "maxweightrating", "maxwidth", "maxlength", "hazmat")):
            return True
        if key.endswith(":conditional") and key.startswith(ACCESS_KEYS + ("oneway", "maxheight", "maxweight")):
            return True
        if key in (*HEIGHT_KEYS, *WEIGHT_KEYS) and not dimension(value, key in HEIGHT_KEYS):
            return True
        if key.startswith(("maxheight:", "maxweight:")) and key not in (*HEIGHT_KEYS, *WEIGHT_KEYS):
            return True
    return False
