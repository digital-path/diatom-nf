import xml.etree.ElementTree as ET
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

# Tipos reutilizáveis
NonEmptyStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1),
]

ShortNameStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=20),
]

LegalNameStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=35),
]

FullLegalNameStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=250),
]

ZipCodeStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=8, max_length=8),
]

DocumentStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=11, max_length=14),
]


class AddressInfoXMLSchema(BaseModel):
    address_code: Literal["1"] = Field("1", alias="CODADR")

    street: NonEmptyStr = Field(alias="ADDLIG1")
    complement: str = Field("", alias="ADDLIG2")
    district: NonEmptyStr = Field(alias="ADDLIG3")

    number: NonEmptyStr = Field(alias="XQBPANRLOG")
    zipcode: ZipCodeStr = Field(alias="POSCOD")

    document: DocumentStr = Field(alias="XQBPACRN")
    state_registration: str = Field("", alias="XQBPAIE")

    address_type_flag: Literal["2"] = Field("2", alias="BPAADDFLG")

    model_config = ConfigDict(populate_by_name=True)


class SupplyXMLSchema(BaseModel):
    group_code: Literal["BRFOR"] = Field("BRFOR", alias="BSGCOD")

    short_name: ShortNameStr = Field(alias="BPRSHO")
    legal_name: LegalNameStr = Field(alias="BPRNAM")
    full_legal_name: FullLegalNameStr = Field(alias="XQRAZAO")

    # 1 = False | 2 = True
    is_rural_producer: Literal[1, 2] = Field(alias="XQBPRPR")
    is_public_agency: Literal[1, 2] = Field(alias="XQBPROP")
    is_icms_taxpayer: Literal[1, 2] = Field(alias="XQBPRCI")
    is_simple_national: Literal[1, 2] = Field(alias="XQBPRSN")
    is_final_consumer: Literal[1, 2] = Field(alias="XQCONSUFINAL")

    address: AddressInfoXMLSchema = Field(alias="ENDERECO")
    model_config = ConfigDict(populate_by_name=True)


class SupplierBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    cnpj: str
    email: str


class SupplierInWeb(SupplierBase):
    pass


class SupplierCreate(SupplierBase):
    name: str


class SupplierUpdate(SupplierBase):
    name: str


class SupplierInDB(SupplierBase):
    id: int
    name: str


class SupplierResponse(SupplierBase):
    suppliers: list[SupplierInDB]


class SupplyIntegrationX3(BaseModel):
    name: str = Field(..., alias="XQRAZAO")
    code: str = Field(..., alias="BPSNUM")
    cnpj: str = Field(..., alias="XQBPACRN")
    email: str = None


def parser_suppliers_name_response(data: dict) -> list[dict]:
    resources = data.get("$resources", [])
    return [
        {
            "name": r.get("BPSNAM", None),
            "code": r.get("BPSNUM", None),
        }
        for r in resources
    ]


def parser_suppliers_cnpj_response(data: dict) -> SupplyIntegrationX3 | None:
    resources = data.get("$resources", None)
    if not resources:
        return None
    return SupplyIntegrationX3(**resources[0])


def parser_receita_para_xml(data: dict) -> SupplyXMLSchema:
    """Faz o parser do minha receita para integrar ao X3 no cadastro do fornecedor

    Arguments:
        data -- Dados do CNPJ do fornecedor

    Returns:
        _description_
    """

    def somente_numeros(valor: str | None) -> str:
        if not valor:
            return ""
        return "".join(filter(str.isdigit, valor))

    # --- Dados básicos ---
    razao_social = (data.get("razao_social") or "").strip()
    nome_fantasia = (data.get("nome_fantasia") or "").strip()

    bprnam = razao_social[:35]
    xqrazao = razao_social[:250]
    bprsho = (nome_fantasia or razao_social)[:20]

    # --- Endereço ---
    tipo_logradouro = (data.get("descricao_tipo_de_logradouro") or "").strip()
    logradouro = (data.get("logradouro") or "").strip()
    endereco = f"{tipo_logradouro} {logradouro}".strip()

    numero = (data.get("numero") or "").strip()
    bairro = (data.get("bairro") or "").strip()
    complemento = (data.get("complemento") or "").strip()
    cep = somente_numeros(data.get("cep"))
    cnpj = somente_numeros(data.get("cnpj"))

    # --- Flags ---
    natureza = (data.get("natureza_juridica") or "").upper()
    cnae = str(data.get("cnae_fiscal") or "")

    # 1 = False | 2 = True

    produtor_rural = 1  # False por padrão

    orgao_publico = 2 if "PUBLICA" in natureza else 1

    contribuinte_icms = 2 if cnae.startswith(("1", "2", "3", "4")) else 1

    simples_nacional = 2 if data.get("opcao_pelo_simples") else 1

    consumidor_final = 1  # Empresa industrial → não é consumidor final

    return SupplyXMLSchema(
        group_code="BRFOR",
        short_name=bprsho,
        legal_name=bprnam,
        full_legal_name=xqrazao,
        is_rural_producer=produtor_rural,
        is_public_agency=orgao_publico,
        is_icms_taxpayer=contribuinte_icms,
        is_simple_national=simples_nacional,
        is_final_consumer=consumidor_final,
        address=AddressInfoXMLSchema(
            address_code="1",
            street=endereco,
            complement=complemento,
            district=bairro,
            number=numero,
            zipcode=cep,
            document=cnpj,
            state_registration="",
            address_type_flag="2",
        ),
    )


def extrair_campos_resposta(xml_response: str) -> dict:
    # 1️⃣ Parse do SOAP
    root = ET.fromstring(xml_response)

    # # namespace do SOAP
    # ns = {
    #     "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
    # }

    # 2️⃣ Pega o conteúdo do resultXml
    result_xml_element = root.find(".//resultXml")
    if result_xml_element is None or not result_xml_element.text:
        raise ValueError("resultXml não encontrado na resposta")

    inner_xml = result_xml_element.text.strip()

    # 3️⃣ Parse do XML interno (RESULT)
    inner_root = ET.fromstring(inner_xml)

    def get_field_value(field_name: str) -> str | None:
        field = inner_root.find(f".//FLD[@NAME='{field_name}']")
        return field.text if field is not None else None

    return {
        "XQRAZAO": get_field_value("XQRAZAO"),
        "BPSNUM": get_field_value("BPSNUM"),
        "XQBPACRN": get_field_value("XQBPACRN"),
    }
