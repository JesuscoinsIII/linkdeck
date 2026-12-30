"""From a birth time to the eleven spheres of a Gene Keys profile.

Each sphere is the key and line that one body (Sun, Earth, Moon, Venus, Mars, Jupiter) stood
in, either at birth or at the "design" moment: the earlier time, about three months before
birth, when the Sun was 88° of the zodiac behind where it stood at birth.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ..vendor import astronomy
from . import keys

# id, title, group, body, moment. The Core is also the Vocation, and the Brand is the Life's Work again.
SPHERES = (
    ("lifes_work", "Life's Work", "do", "Sun", "birth"),
    ("evolution", "Evolution", "do", "Earth", "birth"),
    ("radiance", "Radiance", "do", "Sun", "design"),
    ("purpose", "Purpose", "do", "Earth", "design"),
    ("attraction", "Attraction", "relate", "Moon", "design"),
    ("iq", "IQ", "relate", "Venus", "birth"),
    ("eq", "EQ", "relate", "Mars", "birth"),
    ("sq", "SQ", "relate", "Venus", "design"),
    ("core", "Core / Vocation", "build", "Mars", "design"),
    ("culture", "Culture", "build", "Jupiter", "design"),
    ("pearl", "Pearl", "build", "Jupiter", "birth"),
)
# The three groups are the three sequences of the profile, under plain names.
GROUPS = {"do": "Activation: what you are here to do", "relate": "Venus: how you relate",
          "build": "Pearl: what you build and how you prosper"}
SPHERE_TITLE = {s[0]: s[1] for s in SPHERES}
SPHERE_GROUP = {s[0]: s[2] for s in SPHERES}
DESIGN_ARC = 88.0
YEARS = (1800, 2100)


def longitude(body, when):
    """Where a body stands along the zodiac as seen from Earth, in degrees, at an astronomy.Time."""
    if body == "Sun":
        return astronomy.SunPosition(when).elon
    if body == "Earth":
        return (astronomy.SunPosition(when).elon + 180) % 360
    if body == "Moon":
        return astronomy.EclipticGeoMoon(when).lon
    return astronomy.Ecliptic(astronomy.GeoVector(astronomy.Body[body], when, True)).elon


def _time(utc):
    return astronomy.Time.Make(utc.year, utc.month, utc.day, utc.hour, utc.minute, utc.second)


def design_time(birth):
    """The moment before `birth` (an astronomy.Time) when the Sun was 88° further back."""
    target = (astronomy.SunPosition(birth).elon - DESIGN_ARC) % 360
    found = astronomy.SearchSunLongitude(target, birth.AddDays(-100), 20)
    if found is None:
        raise ValueError("Could not find the design time for this date.")
    return found


def to_utc(date, time, zone):
    """Clock time at the place of birth -> UTC. `date` is YYYY-MM-DD, `time` HH:MM, `zone` like Europe/Paris."""
    try:
        local = datetime.strptime("%s %s" % (date, time), "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(zone))
    except (ValueError, KeyError, OSError):
        raise ValueError("Give the date as YYYY-MM-DD, the time as HH:MM and a time zone like Europe/Paris.") from None
    if not YEARS[0] <= local.year <= YEARS[1]:
        raise ValueError("The year has to be between %d and %d." % YEARS)
    return local.astimezone(timezone.utc)


def _places(utc):
    birth = _time(utc)
    design = design_time(birth)
    moment = {"birth": birth, "design": design}
    return {sid: longitude(body, moment[when]) for sid, _t, _g, body, when in SPHERES}, design


def profile(date, time="12:00", zone="UTC", time_known=True):
    """The profile for a birth. Returns {"spheres": [{id, key, line, unsure}, ...], "birth_utc", "design_utc"}.

    `unsure` is "" when the result is firm, "line" when the line could differ, and "key" when even
    the key could: either the body is within a hair of a boundary, or the birth time is not known
    (then noon is used, and anything that changes during that day is marked).
    """
    utc = to_utc(date, time if time_known else "12:00", zone)
    places, design = _places(utc)
    spans = [places]
    if not time_known:
        spans += [_places(utc + timedelta(hours=h))[0] for h in (-12, 12)]
    spheres = []
    for sid, _title, _group, _body, _when in SPHERES:
        key, line = keys.at(places[sid])
        seen = {keys.at(p[sid]) for p in spans}
        unsure = "key" if len({k for k, _l in seen}) > 1 else "line" if len(seen) > 1 else ""
        if not unsure and keys.near_edge(places[sid]):
            unsure = "line"
        spheres.append({"id": sid, "key": key, "line": line, "unsure": unsure})
    return {"spheres": spheres, "birth_utc": utc.strftime("%Y-%m-%d %H:%M"),
            "design_utc": design.Utc().strftime("%Y-%m-%d %H:%M")}
