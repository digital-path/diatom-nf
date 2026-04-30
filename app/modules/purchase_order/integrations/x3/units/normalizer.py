from .heuristics import guess_unit, resolve_ambiguous_unit
from .mappings import UNIT_ALIAS_MAP, VALID_UNITS


def normalize_unit(unit: str, context: dict | None = None) -> str:
    context = context or {}

    if not unit:
        return "UN"

    unit = unit.strip().upper()

    # 1. alias direto
    if unit in UNIT_ALIAS_MAP:
        mapped = UNIT_ALIAS_MAP[unit]

        # ambiguidade
        if unit == "MT":
            resolved = resolve_ambiguous_unit(unit, context)
            if resolved:
                mapped = resolved

        return mapped if mapped in VALID_UNITS else "UN"

    # 2. heurística
    guessed = guess_unit(unit, context)

    return guessed if guessed in VALID_UNITS else "UN"
