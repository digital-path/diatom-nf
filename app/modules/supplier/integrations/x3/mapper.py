from xml.etree.ElementTree import Element, SubElement, tostring

from app.modules.supplier.integrations.x3.parser import parser_receita_para_xml


def _add_fields(parent: Element, mapping: dict):
    """
    Adiciona múltiplos nós <FLD> dentro de um elemento XML pai.

    Cada chave do dicionário vira um atributo NAME do <FLD>
    e o valor vira o texto do elemento.

    Exemplo:
        {"BPRNAM": "Empresa"} ->
        <FLD NAME="BPRNAM">Empresa</FLD>

    Regras:
    - Valores None ou falso são convertidos para string vazia
    - Todos os valores são convertidos para string
    """
    for key, value in mapping.items():
        SubElement(parent, "FLD", NAME=key).text = str(value or "")


def _normalize_tax_regime(data: dict) -> dict:
    """
    Garante que apenas UM regime tributário esteja ativo.

    O X3 não aceita múltiplos regimes simultaneamente, então
    essa função resolve conflitos aplicando uma prioridade.

    Prioridade (do mais forte para o mais fraco):
        1. Simples Nacional
        2. Contribuinte ICMS
        3. Consumidor Final
        4. Produtor Rural
        5. Órgão Público

    Regras:
    - Considera ativo valores "1" ou "2"
    - Se mais de um estiver ativo:
        - Mantém apenas o de maior prioridade
        - Zera os demais ("0")
    - Valor final:
        - "2" para contribuinte
        - "1" apenas para consumidor final

    Retorna:
        O próprio dicionário modificado (mutável)
    """

    flags = {
        "is_simple_national": data.get("is_simple_national"),
        "is_icms_taxpayer": data.get("is_icms_taxpayer"),
        "is_final_consumer": data.get("is_final_consumer"),
        "is_rural_producer": data.get("is_rural_producer"),
        "is_public_agency": data.get("is_public_agency"),
    }

    # identifica quais regimes estão ativos
    active = [k for k, v in flags.items() if str(v) in ("1", "2")]

    # se houver conflito (mais de um ativo)
    if len(active) > 1:
        # escolhe o de maior prioridade
        for key in [
            "is_simple_national",
            "is_icms_taxpayer",
            "is_final_consumer",
            "is_rural_producer",
            "is_public_agency",
        ]:
            if key in active:
                chosen = key
                break

        # zera todos os regimes
        for k in flags:
            data[k] = "0"

        # ativa apenas o escolhido
        data[chosen] = "2" if chosen != "is_final_consumer" else "1"

    return data


def parse_xml_supplier(data: dict) -> str:
    """
    Constrói o XML de fornecedor no formato esperado pelo X3.

    Fluxo:
    1. Converte o payload bruto usando parser_receita_para_xml
    2. Achata os dados (merge entre dados principais + endereço)
    3. Normaliza o regime tributário
    4. Monta a estrutura XML usando ElementTree

    Estrutura gerada:
        <PARAM>
            <FLD ... />               # dados principais
            <TAB ID="BPAS_1">         # endereço
                <LIN NUM="1">
                    <FLD ... />
                </LIN>
            </TAB>
            <GRP ID="BPS2_1">         # configurações adicionais
                <FLD NAME="BPAINV">1</FLD>
                <FLD NAME="BPAPAY">1</FLD>
            </GRP>
        </PARAM>

    Retorno:
        XML como string (unicode)
    """

    # 🔹 Converte e serializa os dados vindos da Receita/X3 parser
    xml_schema = parser_receita_para_xml(data)
    dump = xml_schema.model_dump()

    # 🔹 "Achata" estrutura (dados + endereço no mesmo nível)
    flat_data = {**dump, **dump["address"]}

    # 🔹 Garante consistência tributária
    flat_data = _normalize_tax_regime(flat_data)

    # 🔹 Elemento raiz
    param = Element("PARAM")

    # 🔹 Campos principais do fornecedor
    main_fields = {
        "BSGCOD": flat_data.get("group_code"),
        "BPRSHO": flat_data.get("short_name"),
        "BPRNAM": flat_data.get("legal_name"),
        "XQBPRPR": flat_data.get("is_rural_producer"),
        "XQBPROP": flat_data.get("is_public_agency"),
        "XQBPRCI": flat_data.get("is_icms_taxpayer"),
        "XQBPRSN": flat_data.get("is_simple_national"),
        "XQCONSUFINAL": flat_data.get("is_final_consumer"),
        "XQRAZAO": flat_data.get("full_legal_name"),
    }

    _add_fields(param, main_fields)

    # 🔹 Bloco de endereço (BPAS_1)
    tab = SubElement(param, "TAB", ID="BPAS_1")
    lin = SubElement(tab, "LIN", NUM="1")

    address_fields = {
        "CODADR": flat_data.get("address_code"),
        "ADDLIG1": flat_data.get("street"),
        "ADDLIG2": flat_data.get("complement"),
        "ADDLIG3": flat_data.get("district"),
        "XQBPANRLOG": flat_data.get("number"),
        "POSCOD": flat_data.get("zipcode"),
        "XQBPACRN": flat_data.get("document"),
        "XQBPAIE": flat_data.get("state_registration"),
        "BPAADDFLG": flat_data.get("address_type_flag"),
    }

    _add_fields(lin, address_fields)

    # 🔹 Grupo adicional de configuração (BPS2_1)
    # Indica que o endereço pode ser usado para:
    # - Faturamento (BPAINV)
    # - Pagamento (BPAPAY)
    grp = SubElement(param, "GRP", ID="BPS2_1")

    extra_fields = {
        "BPAINV": "1",
        "BPAPAY": "1",
    }

    _add_fields(grp, extra_fields)

    # 🔹 Serializa XML final
    return tostring(param, encoding="unicode")