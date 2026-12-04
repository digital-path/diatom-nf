from collections import Counter
from typing import List

from app.core.enums.fiscal_status import FiscalDocumentStatus, STATUS_LABELS_PT
from app.core.enums.xml_import_status import ERPStatus
from app.modules.tracking.schemas.domain import (
    ERPItemSchema,
    ERPSchema,
    ValidacaoResponseSchema,
    ValidationResultSchema,
    XMLItemSchema,
    XMLSchema,
)
from app.modules.tracking.service import can_unlink_purchase_order


def _format_date(dt):
    return dt.strftime("%d/%m/%Y") if dt else None


SEVERITY_MAP = {
    ERPStatus.SEM_DIVERGENCIA: "info",
    ERPStatus.PROCESSADO: "info",
    ERPStatus.DIVERGENCIA_VALOR: "warning",
    ERPStatus.DIVERGENCIA_QUANTIDADE: "warning",
    ERPStatus.ENTREGA_PARCIAL_VALOR: "warning",
    ERPStatus.ENTREGA_PARCIAL_QUANTIDADE: "warning",
    ERPStatus.VALOR_MAIOR: "error",
    ERPStatus.QUANTIDADE_MAIOR: "error",
    ERPStatus.DIVERGENCIA_MULTIPLA: "error",
}
TYPE_MAP = {
    ERPStatus.DIVERGENCIA_VALOR: "value_diff",
    ERPStatus.DIVERGENCIA_QUANTIDADE: "quantity_diff",
    ERPStatus.ENTREGA_PARCIAL_VALOR: "partial_value",
    ERPStatus.ENTREGA_PARCIAL_QUANTIDADE: "partial_quantity",
    ERPStatus.VALOR_MAIOR: "value_above",
    ERPStatus.QUANTIDADE_MAIOR: "quantity_above",
    ERPStatus.DIVERGENCIA_MULTIPLA: "multiple_diff",
}

FRONT_TYPE_MAP = {
    # sucesso
    ERPStatus.SEM_DIVERGENCIA: "success",
    ERPStatus.PROCESSADO: "success",
    # quantidade
    ERPStatus.DIVERGENCIA_QUANTIDADE: "quantity_diff",
    ERPStatus.ENTREGA_PARCIAL_QUANTIDADE: "quantity_diff",
    ERPStatus.QUANTIDADE_MAIOR: "quantity_diff",
    # valor
    ERPStatus.DIVERGENCIA_VALOR: "value_diff",
    ERPStatus.ENTREGA_PARCIAL_VALOR: "value_diff",
    ERPStatus.VALOR_MAIOR: "value_diff",
    # múltiplos → escolha uma estratégia (explico abaixo)
    ERPStatus.DIVERGENCIA_MULTIPLA: "value_diff",  # ou quantity_diff
}


# --- ITEMS ---


def map_xml_items(xml_import) -> List[XMLItemSchema]:
    return [
        XMLItemSchema(
            id=getattr(item, "id", None),
            codigo=item.product_code,
            descricao=item.product_description,
            quantidade=item.quantity,
            unidade=item.unit,
            valorUnitario=item.unit_price,
            valorTotal=item.total_price,
            cfop=item.codigo_cfop,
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


PRIORITY = {
    "not_found": 4,
    "missing_products": 3,
    "value_diff": 2,
    "quantity_diff": 1,
    "success": 0,
}

# --- ROOTS ---


def map_xml(tracking) -> XMLSchema:
    xml_import = tracking.xml_import
    purchase_order = tracking.purchase_order

    was_created = getattr(purchase_order, "was_created", False)

    return XMLSchema(
        xml_import_id=getattr(xml_import, "id", None),
        numero_nfe=getattr(xml_import, "numero_nfe", None),
        chave_nfe=getattr(xml_import, "chave_nfe", None),
        numero=tracking.tracking_code,
        serie=xml_import.serie_nfe,
        dataEmissao=_format_date(
            getattr(xml_import, "data_emissao", None) or xml_import.created_at
        ),
        data_emissao=(
            getattr(xml_import, "data_emissao", None) or xml_import.created_at
        ),
        fornecedor=xml_import.razao_social_emissor,
        cnpj=xml_import.cnpj_emissor,
        valor_total=getattr(xml_import, "valor_total_nfe", None),
        pedidoRef=was_created,
        itens=map_xml_items(xml_import),
    )


def map_erp(tracking) -> ERPSchema:
    xml_import = tracking.xml_import
    purchase_order = tracking.purchase_order
    billing = tracking.billing

    has_order = bool(getattr(purchase_order, "order", None))

    has_reception = bool(getattr(tracking, "reception", None))

    has_billing = bool(getattr(tracking, "billing", None))

    return ERPSchema(
        numero=purchase_order.order if has_order else None,
        numero_fatura=billing.numero_faturamento
        if has_billing and tracking.billing
        else None,
        recepcao=_format_date(xml_import.created_at),
        status=STATUS_LABELS_PT.get(tracking.status, str(tracking.status)),
        cliente=xml_import.razao_social_emissor,
        vendedor="Joao Silva",
        itens=map_erp_items(xml_import) if has_order else [],
        numero_recepcao=tracking.reception.reception_code
        if has_reception and tracking.reception
        else None,
    )


def map_validacao_response(tracking) -> ValidacaoResponseSchema:
    purchase_order = tracking.purchase_order
    has_order = bool(getattr(purchase_order, "order", None))

    xml = map_xml(tracking)
    erp = map_erp(tracking)
    can_unlink_order = can_unlink_purchase_order(tracking)
    operation_in_progress = tracking.status in {
        FiscalDocumentStatus.PRODUCT_CREATE,
        FiscalDocumentStatus.ORDER_READY,
        FiscalDocumentStatus.ORDER_CREATED,
        FiscalDocumentStatus.RECEPTION_PENDING,
        FiscalDocumentStatus.RECEPTION_PROCESSING,
        FiscalDocumentStatus.BILLING_PENDING,
        FiscalDocumentStatus.BILLING_PROCESSING,
    }

    if tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING:
        return ValidacaoResponseSchema(
            xml=xml,
            erp=erp,
            found=False,
            validationResult=ValidationResultSchema(
                type="order_selection_required",
                count=0,
                severity="warning",
            ),
            can_unlink_order=can_unlink_order,
            operation_in_progress=operation_in_progress,
        )

    # 🚨 1. pedido não encontrado
    if not has_order:
        return ValidacaoResponseSchema(
            xml=xml,
            erp=erp,
            found=False,
            validationResult=ValidationResultSchema(
                type="not_found",
                count=0,
                severity="info",
            ),
            can_unlink_order=can_unlink_order,
            operation_in_progress=operation_in_progress,
        )

    status_counter = Counter()

    for item in erp.itens:
        if item.status:
            status_counter[item.status] += 1

    # 🚨 2. nenhum problema
    if not status_counter:
        return ValidacaoResponseSchema(
            xml=xml,
            erp=erp,
            found=True,
            validationResult=ValidationResultSchema(
                type="success",
                count=0,
                severity="info",
            ),
            can_unlink_order=can_unlink_order,
            operation_in_progress=operation_in_progress,
        )

    # 🚨 3. traduz para tipos do front
    front_counter = Counter()

    for status, count in status_counter.items():
        front_type = FRONT_TYPE_MAP.get(status)
        if front_type:
            front_counter[front_type] += count

    # 🚨 4. escolhe o mais prioritário
    def priority_key(item):
        type_, _ = item
        return PRIORITY.get(type_, 0)

    main_type, count = max(front_counter.items(), key=priority_key)

    severity_map = {
        "success": "info",
        "quantity_diff": "warning",
        "value_diff": "error",
        "missing_products": "error",
        "not_found": "info",
    }

    return ValidacaoResponseSchema(
        xml=xml,
        erp=erp,
        found=True,
        validationResult=ValidationResultSchema(
            type=main_type,
            count=count,
            severity=severity_map[main_type],
        ),
        can_unlink_order=can_unlink_order,
        operation_in_progress=operation_in_progress,
    )
