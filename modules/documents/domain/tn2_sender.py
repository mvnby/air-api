"""Names of the proprietor on a TN-2 are distinct from an authorized representative."""

import re

from .party import INDIVIDUAL_ENTREPRENEUR, SELF, normalize_signing_mode

_PREFIX = re.compile(r"^(?:ИП|Индивидуальный\s+предприниматель)\s+", re.IGNORECASE)
_WORD = r"[^\W\d_]+(?:[-’'][^\W\d_]+)*"
_FULL = re.compile(rf"({_WORD})\s+({_WORD})\s+({_WORD})")
_INITIALS = re.compile(rf"({_WORD})\s+([^\W\d_])\.\s*([^\W\d_])\.?")


def personal_name(entity_type, legal_name, display_name, signer_name, signing_mode) -> str | None:
    if entity_type != INDIVIDUAL_ENTREPRENEUR:
        return None
    candidates = [legal_name]
    if normalize_signing_mode(entity_type, signing_mode) == SELF:
        candidates.append(signer_name)
    # A display label may be an arbitrary brand, not the proprietor's name.
    if _PREFIX.match(str(display_name or "").strip()):
        candidates.append(display_name)
    for candidate in candidates:
        name = _PREFIX.sub("", str(candidate or "").strip())
        match = _INITIALS.fullmatch(name) or _FULL.fullmatch(name)
        if match and len(match[1]) > 1:
            return f"{match[1]} {match[2][0].upper()}. {match[3][0].upper()}."
    # Never infer a missing patronymic or turn an incomplete name into initials.
    return ""
