def resolve_ambiguous_unit(unit, context):
    unit = unit.upper()
    descricao = context.get("descricao", "").lower()

    if unit == "MT":
        if any(p in descricao for p in ["ácido", "soda", "químico", "granel"]):
            return "T"

        if any(p in descricao for p in ["tecido", "fio", "cabo"]):
            return "M"

    return None


def guess_unit(unit: str, context: dict) -> str:
    descricao = context.get("descricao", "").lower()

    if any(p in descricao for p in ["kg", "quilo"]):
        return "KG"

    if any(p in descricao for p in ["litro", "l "]):
        return "L"

    if any(p in descricao for p in ["metro"]):
        return "M"

    if any(p in descricao for p in ["caixa"]):
        return "CX"

    # fallback seguro SEMPRE válido
    return "UN"
