from typing import List

from app.modules.tracking.schemas.domain import ERPItemSchema, ERPSchema, ValidacaoResponseSchema, XMLItemSchema, XMLSchema

# --- ITEMS ---

def map_xml_items(xml_import) -> List[XMLItemSchema]:
    return [
        XMLItemSchema(
            codigo=item.product_code,
            descricao=item.product_description,
            quantidade=item.quantity,
            valorUnitario=item.unit_price,
        )
        for item in xml_import.items
    ]


def map_erp_items(xml_import) -> List[ERPItemSchema]:
    items = []

    for item in xml_import.items:
        match = item.match_result
        if not match:
            continue

        items.append(
            ERPItemSchema(
                codigo=item.product_code,
                descricao=getattr(match, "nome", None),
                quantidade=getattr(match, "quantidade", None),
                valorUnitario=getattr(match, "valor_unitario", None),
                status=match.status.value if match.status else None,
            )
        )

    return items


# --- ROOTS ---

def map_xml(tracking) -> XMLSchema:
    xml_import = tracking.xml_import
    purchase_order = tracking.purchase_order

    has_order = bool(getattr(purchase_order, "order", None))

    return XMLSchema(
        numero=tracking.tracking_code,
        serie=xml_import.serie_nfe,
        dataEmissao=_format_date(xml_import.created_at),
        fornecedor=xml_import.razao_social_emissor,
        cnpj=xml_import.cnpj_emissor,
        pedidoRef=has_order or None,
        itens=map_xml_items(xml_import),
    )


def map_erp(tracking) -> ERPSchema:
    xml_import = tracking.xml_import
    purchase_order = tracking.purchase_order

    has_order = bool(getattr(purchase_order, "order", None))

    return ERPSchema(
        numero=purchase_order.order if has_order else None,
        dataCriacao=_format_date(xml_import.created_at),
        recepcao=_format_date(xml_import.created_at),
        status=tracking.status,
        cliente=xml_import.razao_social_emissor,
        vendedor="Joao Silva",
        itens=map_erp_items(xml_import) if has_order else [],
    )


def map_validacao_response(tracking) -> ValidacaoResponseSchema:
    purchase_order = tracking.purchase_order
    has_order = bool(getattr(purchase_order, "order", None))

    return ValidacaoResponseSchema(
        xml=map_xml(tracking),
        erp=map_erp(tracking),
        found=has_order,
    )


# --- UTILS ---

def _format_date(dt):
    return dt.strftime("%d/%m/%Y") if dt else None