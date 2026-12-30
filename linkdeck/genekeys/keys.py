"""The 64 keys: names, and their places on the wheel."""

# key: (Shadow, Gift, Siddhi), the names Richard Rudd gives each key in "Gene Keys".
NAMES = {
    1: ("Entropy", "Freshness", "Beauty"), 2: ("Dislocation", "Orientation", "Unity"),
    3: ("Chaos", "Innovation", "Innocence"), 4: ("Intolerance", "Understanding", "Forgiveness"),
    5: ("Impatience", "Patience", "Timelessness"), 6: ("Conflict", "Diplomacy", "Peace"),
    7: ("Division", "Guidance", "Virtue"), 8: ("Mediocrity", "Style", "Exquisiteness"),
    9: ("Inertia", "Determination", "Invincibility"), 10: ("Self-Obsession", "Naturalness", "Being"),
    11: ("Obscurity", "Idealism", "Light"), 12: ("Vanity", "Discrimination", "Purity"),
    13: ("Discord", "Discernment", "Empathy"), 14: ("Compromise", "Competence", "Bounteousness"),
    15: ("Dullness", "Magnetism", "Florescence"), 16: ("Indifference", "Versatility", "Mastery"),
    17: ("Opinion", "Far-Sightedness", "Omniscience"), 18: ("Judgement", "Integrity", "Perfection"),
    19: ("Co-Dependence", "Sensitivity", "Sacrifice"), 20: ("Superficiality", "Self-Assurance", "Presence"),
    21: ("Control", "Authority", "Valour"), 22: ("Dishonour", "Graciousness", "Grace"),
    23: ("Complexity", "Simplicity", "Quintessence"), 24: ("Addiction", "Invention", "Silence"),
    25: ("Constriction", "Acceptance", "Universal Love"), 26: ("Pride", "Artfulness", "Invisibility"),
    27: ("Selfishness", "Altruism", "Selflessness"), 28: ("Purposelessness", "Totality", "Immortality"),
    29: ("Half-Heartedness", "Commitment", "Devotion"), 30: ("Desire", "Lightness", "Rapture"),
    31: ("Arrogance", "Leadership", "Humility"), 32: ("Failure", "Preservation", "Veneration"),
    33: ("Forgetting", "Mindfulness", "Revelation"), 34: ("Force", "Strength", "Majesty"),
    35: ("Hunger", "Adventure", "Boundlessness"), 36: ("Turbulence", "Humanity", "Compassion"),
    37: ("Weakness", "Equality", "Tenderness"), 38: ("Struggle", "Perseverance", "Honour"),
    39: ("Provocation", "Dynamism", "Liberation"), 40: ("Exhaustion", "Resolve", "Divine Will"),
    41: ("Fantasy", "Anticipation", "Emanation"), 42: ("Expectation", "Detachment", "Celebration"),
    43: ("Deafness", "Insight", "Epiphany"), 44: ("Interference", "Teamwork", "Synarchy"),
    45: ("Dominance", "Synergy", "Communion"), 46: ("Seriousness", "Delight", "Ecstasy"),
    47: ("Oppression", "Transmutation", "Transfiguration"), 48: ("Inadequacy", "Resourcefulness", "Wisdom"),
    49: ("Reaction", "Revolution", "Rebirth"), 50: ("Corruption", "Equilibrium", "Harmony"),
    51: ("Agitation", "Initiative", "Awakening"), 52: ("Stress", "Restraint", "Stillness"),
    53: ("Immaturity", "Expansion", "Superabundance"), 54: ("Greed", "Aspiration", "Ascension"),
    55: ("Victimisation", "Freedom", "Freedom"), 56: ("Distraction", "Enrichment", "Intoxication"),
    57: ("Unease", "Intuition", "Clarity"), 58: ("Dissatisfaction", "Vitality", "Bliss"),
    59: ("Dishonesty", "Intimacy", "Transparency"), 60: ("Limitation", "Realism", "Justice"),
    61: ("Psychosis", "Inspiration", "Sanctity"), 62: ("Intellect", "Precision", "Impeccability"),
    63: ("Doubt", "Inquiry", "Truth"), 64: ("Confusion", "Imagination", "Illumination"),
}

# The keys in the order they sit around the zodiac. The first starts at 2°00' Aquarius,
# which is 302° along the ecliptic from the March equinox; each key covers 5.625°
# (360 / 64) and each of its six lines 0.9375°.
WHEEL = (41, 19, 13, 49, 30, 55, 37, 63, 22, 36, 25, 17, 21, 51, 42, 3, 27, 24, 2, 23, 8, 20, 16, 35, 45, 12, 15,
         52, 39, 53, 62, 56, 31, 33, 7, 4, 29, 59, 40, 64, 47, 6, 46, 18, 48, 57, 32, 50, 28, 44, 1, 43, 14, 34, 9,
         5, 26, 11, 10, 58, 38, 54, 61, 60)
WHEEL_START = 302.0
KEY_SPAN = 360 / 64
LINE_SPAN = KEY_SPAN / 6
PLACE = {key: i for i, key in enumerate(WHEEL)}


def at(longitude):
    """(key, line) for a place on the ecliptic, in degrees."""
    along = (longitude - WHEEL_START) % 360
    return WHEEL[int(along // KEY_SPAN) % 64], int(along % KEY_SPAN // LINE_SPAN) + 1


def near_edge(longitude, margin=0.02):
    """True when the place is so close to the next line that a minute of birth time could move it."""
    into = (longitude - WHEEL_START) % LINE_SPAN
    return min(into, LINE_SPAN - into) < margin


def opposite(key):
    """The key straight across the wheel: where the Earth is when the Sun is in `key`."""
    return WHEEL[(PLACE[key] + 32) % 64]


def gift(key):
    return NAMES[key][1]


def shadow(key):
    return NAMES[key][0]
