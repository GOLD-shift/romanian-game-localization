"""Romanian text rules that hold for every game.

ș/ț take a COMMA below (U+0219/U+021B). The cedilla look-alikes ş/ţ (U+015F/U+0163) are different
code points, invisible when reading, and usually missing from game fonts -> always an error.
"""
import re

CEDILLA = {"ş": "ș", "ţ": "ț", "Ş": "Ș", "Ţ": "Ț"}
RO_SPECIAL = "ăâîșțĂÂÎȘȚ"
_CED_RX = re.compile("[şţŞŢ]")


def has_cedilla(s):
    return bool(_CED_RX.search(s))


def fix_cedilla(s):
    return _CED_RX.sub(lambda m: CEDILLA[m.group(0)], s)


def tidy_punctuation(s, tag_rx):
    """Fix punctuation the EN source gets wrong and translators copy (found on Metro, wave 1):
    '..' -> '…', '!,' / '?,' -> '!' / '?', '!..X' -> '!… X'. Never touches tags or edge spaces."""
    parts = re.split(f"({tag_rx.pattern})", s) if tag_rx else [s]
    # re.split with one capture group alternates text / tag
    for i in range(0, len(parts), 2):
        p = parts[i]
        p = re.sub(r"(?<!\.)\.\.(?!\.)", "…", p)
        p = re.sub(r"([!?]),", r"\1", p)
        p = re.sub(r"([!?…])(?=[A-ZĂÂÎȘȚa-zăâîșț])", r"\1 ", p)
        parts[i] = p
    return "".join(parts)
