"""Comparing two profiles: what two people share, and what they could do with it.

Two kinds of link are counted, both read straight off the wheel:

  shared   both people have the same key somewhere in their profile;
  pair     one has a key and the other has the key straight across the wheel from it
           (the two keys that the Sun and the Earth always hold together).

The wording of the suggestions is LinkDeck's own, built from the names of the Gifts and
Shadows. It is a prompt for a conversation, not a reading from the Gene Keys teachings.
"""
from . import keys
from .profile import GROUPS, SPHERE_GROUP, SPHERE_TITLE

SHARED, PAIR = 3, 2          # points for a link; +1 when the lines match too, +1 for the same sphere
GROUP_VERB = {"do": "Do", "relate": "Relate", "build": "Build"}


def _by_key(prof):
    out = {}
    for s in prof["spheres"]:
        out.setdefault(s["key"], []).append(s)
    return out


def links(a, b):
    """Every link between profile a and profile b, strongest first."""
    mine, theirs = _by_key(a), _by_key(b)
    found = []
    for key, mine_here in mine.items():
        for kind, other in (("shared", key), ("pair", keys.opposite(key))):
            if other not in theirs:
                continue
            theirs_here = theirs[other]
            points = SHARED if kind == "shared" else PAIR
            same_line = any(x["line"] == y["line"] for x in mine_here for y in theirs_here)
            same_sphere = kind == "shared" and any(x["id"] == y["id"] for x in mine_here for y in theirs_here)
            found.append({
                "kind": kind, "key_a": key, "key_b": other,
                "spheres_a": [s["id"] for s in mine_here], "spheres_b": [s["id"] for s in theirs_here],
                "same_line": same_line, "same_sphere": same_sphere,
                "points": points + same_line + same_sphere,
            })
    return sorted(found, key=lambda l: (-l["points"], l["key_a"]))


def score(found):
    return sum(l["points"] for l in found)


def _spheres(ids):
    return " and ".join(SPHERE_TITLE[i] for i in ids)


def _groups(link):
    """Which parts of life a link touches, most practical first: build, do, relate."""
    touched = {SPHERE_GROUP[i] for i in link["spheres_a"] + link["spheres_b"]}
    return [g for g in ("build", "do", "relate") if g in touched]


def describe(link, name_a, name_b):
    """One link in a sentence."""
    ka, kb = link["key_a"], link["key_b"]
    if link["kind"] == "shared":
        text = ("You both carry Key %d, %s: %s in %s, %s in %s." % (
            ka, keys.gift(ka), name_a, _spheres(link["spheres_a"]), name_b, _spheres(link["spheres_b"])))
        if link["same_line"]:
            text += " Same line too."
        return text
    return ("%s's Key %d, %s (%s), sits straight across the wheel from %s's Key %d, %s (%s): "
            "each holds the half the other is missing." % (
                name_a, ka, keys.gift(ka), _spheres(link["spheres_a"]),
                name_b, kb, keys.gift(kb), _spheres(link["spheres_b"])))


def _gifts(prof, group):
    seen = []
    for s in prof["spheres"]:
        if SPHERE_GROUP[s["id"]] == group and keys.gift(s["key"]) not in seen:
            seen.append(keys.gift(s["key"]))
    return seen


def together(a, b, name_a, name_b, found=None):
    """What two people could do, build and watch for. Returns a list of {title, lines}."""
    found = links(a, b) if found is None else found
    parts = []
    for group in ("do", "build", "relate"):
        lines = []
        for link in found:
            if _groups(link)[0] != group:      # each link is listed once, under its most practical side
                continue
            ka, kb = link["key_a"], link["key_b"]
            if link["kind"] == "shared":
                lines.append("A common strength in %s (Key %d). Start from something you would both "
                             "do without being asked." % (keys.gift(ka), ka))
            else:
                lines.append("%s brings %s, %s brings %s (Keys %d and %d). Split the work along that line."
                             % (name_a, keys.gift(ka), name_b, keys.gift(kb), ka, kb))
        ga, gb = _gifts(a, group), _gifts(b, group)
        lines.append("Between you: %s from %s; %s from %s." % (", ".join(ga), name_a, ", ".join(gb), name_b))
        parts.append({"title": "%s together" % GROUP_VERB[group], "about": GROUPS[group], "lines": lines})
    watch = []
    for link in found:
        ka, kb = link["key_a"], link["key_b"]
        if link["kind"] == "shared":
            watch.append("%s, doubled: the Shadow of the key you share (Key %d)." % (keys.shadow(ka), ka))
        else:
            watch.append("%s meeting %s: the Shadows of Keys %d and %d can set each other off."
                         % (keys.shadow(ka), keys.shadow(kb), ka, kb))
    if watch:
        parts.append({"title": "Watch for", "about": "The same keys at their worst", "lines": watch})
    return parts
