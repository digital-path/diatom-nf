def parser_billing(data: dict) -> str | None:
    resources = data.get("$resources", None)
    if not resources:
        return []
    return resources[0].get("PIHNUM", None)
