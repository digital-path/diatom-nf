from xml.sax.saxutils import escape

from app.modules.supplier.integrations.x3.parser import parser_receita_para_xml


supplier_xml = """<PARAM>
    <FLD NAME="BSGCOD">{group_code}</FLD> 
    <FLD NAME="BPRSHO">{short_name}</FLD> 
    <FLD NAME="BPRNAM">{legal_name}</FLD> 
    <FLD NAME="XQBPRPR">{is_rural_producer}</FLD> 
    <FLD NAME="XQBPROP">{is_public_agency}</FLD> 
    <FLD NAME="XQBPRCI">{is_icms_taxpayer}</FLD> 
    <FLD NAME="XQBPRSN">{is_simple_national}</FLD> 
    <FLD NAME="XQCONSUFINAL">{is_final_consumer}</FLD> 
    <FLD NAME="XQRAZAO">{full_legal_name}</FLD>
    <TAB ID="BPAS_1">
        <LIN NUM="1">
            <FLD NAME="CODADR">{address_code}</FLD> 
            <FLD NAME="ADDLIG1">{street}</FLD> 
            <FLD NAME="ADDLIG2">{complement}</FLD> 
            <FLD NAME="ADDLIG3">{district}</FLD> 
            <FLD NAME="XQBPANRLOG">{number}</FLD> 
            <FLD NAME="POSCOD">{zipcode}</FLD> 
            <FLD NAME="XQBPACRN">{document}</FLD> 
            <FLD NAME="XQBPAIE">{state_registration}</FLD>
            <FLD NAME="BPAADDFLG">{address_type_flag}</FLD> 
        </LIN>
    </TAB>
</PARAM>
"""


def _normalize_tax_regime(data: dict) -> dict:
    """
    Garante que apenas UM regime tributário esteja ativo.
    Prioridade:
    1. Simples Nacional
    2. Contribuinte ICMS
    3. Consumidor Final
    4. Produtor Rural
    5. Órgão Público
    """

    flags = {
        "is_simple_national": data.get("is_simple_national"),
        "is_icms_taxpayer": data.get("is_icms_taxpayer"),
        "is_final_consumer": data.get("is_final_consumer"),
        "is_rural_producer": data.get("is_rural_producer"),
        "is_public_agency": data.get("is_public_agency"),
    }

    # filtra apenas os ativos (considerando "1" ou "2" como ativo)
    active = [k for k, v in flags.items() if str(v) in ("1", "2")]

    if len(active) > 1:
        # aplica prioridade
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

        # zera todos
        for k in flags:
            data[k] = "0"

        # ativa apenas um
        data[chosen] = "2" if chosen != "is_final_consumer" else "1"

    return data


def parse_xml_supplier(data: dict) -> str:
    xml_schema = parser_receita_para_xml(data)
    dump = xml_schema.model_dump()

    flat_data = {**dump, **dump["address"]}

    # 🔥 normaliza regime tributário
    flat_data = _normalize_tax_regime(flat_data)

    # escapa caracteres especiais
    safe_data = {k: escape(str(v or "")) for k, v in flat_data.items()}

    return supplier_xml.format(**safe_data)