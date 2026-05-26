def parser_suppliers_name_response(data: dict) -> dict:
    """Faz o parser da resposta da API buscando o cnpj do fornecedor

    Arguments:
        data -- Resposta da API

    Returns:
        list[dict]: Lista de fornecedores
    """
    resources = data.get("$resources", None)
    if not resources:
        return None
    return [
        {
            "code": r.get("BPSNUM", None),
        }
        for r in resources
    ][0]
