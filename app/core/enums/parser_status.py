from app.core.enums.xml_import_status import DocumentStatus, ERPStatus, ProcessingStatus, RequiredAction, XMLStatus


def resolve_document_status(
    processing_status: ProcessingStatus | None = None,
    xml_status: XMLStatus | None = None,
    erp_status: ERPStatus | None = None,
    required_action: RequiredAction | None = None,
) -> DocumentStatus:

    # erro sempre tem prioridade
    if processing_status == ProcessingStatus.ERROR:
        return DocumentStatus.ERROR

    # rejeição
    if xml_status == XMLStatus.REJECTED:
        return DocumentStatus.REJECTED

    # ação humana necessária
    if required_action and required_action != RequiredAction.NONE:
        return DocumentStatus.WAITING_HUMAN_ACTION

    # divergências ERP
    divergence_statuses = {
        ERPStatus.VALUE_DIVERGENCE,
        ERPStatus.QUANTITY_DIVERGENCE,
        ERPStatus.MULTIPLE_DIVERGENCE,
        ERPStatus.PARTIAL_DELIVERY_VALUE,
        ERPStatus.PARTIAL_DELIVERY_QUANTITY,
        ERPStatus.GREATER_VALUE,
        ERPStatus.GREATER_QUANTITY,
    }

    if erp_status in divergence_statuses:
        return DocumentStatus.DIVERGENT

    # XML divergente
    if xml_status == XMLStatus.DIVERGENT:
        return DocumentStatus.DIVERGENT

    # concluído
    if processing_status == ProcessingStatus.COMPLETED:
        return DocumentStatus.COMPLETED

    # finalizado
    if xml_status == XMLStatus.FINISHED:
        return DocumentStatus.FINISHED

    # validado
    if xml_status == XMLStatus.VALID:
        return DocumentStatus.VALIDATED

    # processando
    processing_states = {
        ProcessingStatus.PARSED,
        ProcessingStatus.ORDER_FOUND,
        ProcessingStatus.ORDER_CREATED,
        ProcessingStatus.RECEPTION_PROCESSING,
        ProcessingStatus.BILLING_PROCESSING,
        ProcessingStatus.PRODUCT_CREATING,
    }

    if processing_status in processing_states:
        return DocumentStatus.PROCESSING

    return DocumentStatus.PENDING