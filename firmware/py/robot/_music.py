"""Tune notation, as in the micro:bit music module: notes separated by spaces, each a letter
a-g with an optional # or b, an octave (default 4) and ":ticks" (default 4); "r" is a rest.
Ticks are TICK_MS long. parse() returns [(freq_hz, ms)], freq 0 for a rest."""

TICK_MS = 100
DEFAULT_OCTAVE = 4
DEFAULT_TICKS = 4
SEMITONES = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}


def note_freq(name, octave):
    """Equal-tempered frequency of e.g. ("c#", 5), from a4 = 440 Hz."""
    n = SEMITONES[name[0]] + (1 if name[1:] == "#" else -1 if name[1:] == "b" else 0)
    return round(440 * 2 ** ((octave - 4) + (n - 9) / 12))


def parse(text):
    notes = []
    for word in text.split():
        word, _, ticks = word.partition(":")
        ms = int(ticks or DEFAULT_TICKS) * TICK_MS
        if word == "r":
            notes.append((0, ms))
            continue
        name = word.rstrip("0123456789")
        octave = int(word[len(name):] or DEFAULT_OCTAVE)
        notes.append((note_freq(name, octave), ms))
    return notes
