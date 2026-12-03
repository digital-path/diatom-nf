from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums.pedido import OrderSearchStatus
from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.fiscal_status import STATUS_LABELS_PT
from app.core.enums.xml_import_status import resolve_front_status
from app.core.integrations.x3 import X3HttpClient
from app.modules.tracking.repository import TrackingRepository
from app.modules.outbox.model import OutBoxEventModel, OutboxStatus
from app.shared.models.tracking import DocumentTrackingModel
from app.shared.services.base import BaseService
from app.shared.services.document_counter_service import DocumentCounterService
from app.modules.tracking.schemas.domain import TimelineItemSchema

ORDER_SEARCH_STATUS_LABELS = {
    OrderSearchStatus.AGUARDANDO_PESQUISA: "Aguardando pesquisa",
    OrderSearchStatus.PESQUISANDO: "Pesquisando pedidos",
    OrderSearchStatus.NAO_ENCONTRADO: "Não encontrado",
    OrderSearchStatus.SELECAO_MANUAL: "Seleção manual necessária",
    OrderSearchStatus.ENCONTRADO: "Pedido encontrado",
}


def resolve_order_search_status(tracking: DocumentTrackingModel) -> OrderSearchStatus:
    if tracking.purchase_order and tracking.purchase_order.order:
        return OrderSearchStatus.ENCONTRADO
    if tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING:
        return OrderSearchStatus.SELECAO_MANUAL
    if tracking.status == FiscalDocumentStatus.ORDER_SEARCHING:
        return OrderSearchStatus.PESQUISANDO
    if tracking.status in {
        FiscalDocumentStatus.ORDER_NOT_FOUND,
        FiscalDocumentStatus.ORDER_CREATED,
        FiscalDocumentStatus.PRODUCT_CREATE,
    }:
        return OrderSearchStatus.NAO_ENCONTRADO
    return OrderSearchStatus.AGUARDANDO_PESQUISA


def can_unlink_purchase_order(tracking: DocumentTrackingModel) -> bool:
    return bool(
        tracking.purchase_order
        and tracking.status == FiscalDocumentStatus.ORDER_FOUND
        and not tracking.reception
        and not tracking.billing
    )


EVENT_DESCRIPTIONS = {
    "find_purchase_order": "Consultando pedidos do fornecedor no Sage X3.",
    "validate_selected_purchase_order": "Validando o pedido e associando os itens.",
    "create_product": "Cadastrando ou localizando produtos no Sage X3.",
    "order_created": "Criando o pedido de compra no Sage X3.",
    "update_order": "Atualizando a composição dos itens do pedido.",
    "receipt_created": "Enviando ou localizando a recepção no Sage X3.",
    "billing_created": "Processando o faturamento no Sage X3.",
}


def _processing_state(
    tracking: DocumentTrackingModel,
    event: OutBoxEventModel | None,
) -> tuple[str, str, bool]:
    status_label = STATUS_LABELS_PT.get(tracking.status, str(tracking.status))
    if event and event.status in {
        OutboxStatus.PENDING,
        OutboxStatus.ENQUEUED,
        OutboxStatus.PROCESSING,
    }:
        if event.status == OutboxStatus.PENDING:
            description = "Aguardando processamento na fila."
        elif event.status == OutboxStatus.ENQUEUED:
            description = "Enviado para a fila de execução."
        else:
            description = EVENT_DESCRIPTIONS.get(
                event.event_type,
                "Processando etapa no Sage X3.",
            )
        return status_label, description, True
    if event and event.status == OutboxStatus.FAILED:
        return (
            "Aguardando nova tentativa",
            "Não conseguimos concluir esta etapa. O sistema tentará novamente automaticamente.",
            True,
        )
    if event and event.status == OutboxStatus.ABANDONED:
        return (
            "Processamento interrompido",
            event.error_message or "A etapa excedeu o limite de tentativas.",
            False,
        )
    return (
        status_label,
        EVENT_DESCRIPTIONS.get(
            event.event_type if event else "",
            status_label,
        ),
        tracking.status
        in {
            FiscalDocumentStatus.ORDER_SEARCHING,
            FiscalDocumentStatus.PRODUCT_CREATE,
            FiscalDocumentStatus.RECEPTION_PROCESSING,
            FiscalDocumentStatus.BILLING_PROCESSING,
        },
    )


def tracking_to_dict(
    tracking: DocumentTrackingModel,
    latest_event: OutBoxEventModel | None = None,
):
    order = tracking.purchase_order.order if tracking.purchase_order else None
    found = bool(order)
    order_status = resolve_order_search_status(tracking)
    status = resolve_front_status(tracking.status, tracking.xml_import.status)
    processing_stage, processing_description, is_active = _processing_state(
        tracking,
        latest_event,
    )
    return {
        "id": tracking.id,
        "numero": tracking.xml_import.numero_nfe,
        "status": status,
        "status_interno": tracking.status.value,
        "processing_stage": processing_stage,
        "processing_description": processing_description,
        "processing_error": latest_event.error_message if latest_event else None,
        "outbox_status": latest_event.status.value if latest_event else None,
        "outbox_event_type": latest_event.event_type if latest_event else None,
        "retry_at": latest_event.next_retry_at if latest_event else None,
        "is_active": is_active,
        "serie": tracking.xml_import.serie_nfe,
        "chave": tracking.xml_import.chave_nfe,
        "pedido_erp": order,
        "pedido_encontrado": found,
        "pedido_status": order_status.value,
        "pedido_status_label": ORDER_SEARCH_STATUS_LABELS[order_status],
        "fornecedor": tracking.xml_import.razao_social_emissor,
        "cnpj": tracking.xml_import.cnpj_emissor,
        "valor_total": tracking.xml_import.valor_total_nfe,
        "data_recebimento": tracking.xml_import.created_at,
        "updated_at": getattr(
            tracking,
            "updated_at",
            tracking.xml_import.created_at,
        ),
    }


def build_tracking_timeline(
    tracking: DocumentTrackingModel,
    events: list[OutBoxEventModel],
) -> list[TimelineItemSchema]:
    """Monta a linha do tempo operacional com base em status e eventos reais."""
    event_groups = {
        "order_search": ["find_purchase_order"],
        "order": [
            "validate_selected_purchase_order",
            "create_product",
            "order_created",
            "update_order",
        ],
        "reception": ["receipt_created"],
        "billing": ["billing_created"],
    }
    current_stage = {
        FiscalDocumentStatus.ORDER_SEARCHING: "order_search",
        FiscalDocumentStatus.ORDER_FOUND: "order",
        FiscalDocumentStatus.ORDER_NOT_FOUND: "order",
        FiscalDocumentStatus.ORDER_SELECTION_PENDING: "order",
        FiscalDocumentStatus.PRODUCT_CREATE: "order",
        FiscalDocumentStatus.ORDER_CREATED: "reception",
        FiscalDocumentStatus.ORDER_READY: "order",
        FiscalDocumentStatus.RECEPTION_PENDING: "reception",
        FiscalDocumentStatus.RECEPTION_PROCESSING: "reception",
        FiscalDocumentStatus.RECEPTION_DONE: "billing",
        FiscalDocumentStatus.BILLING_PENDING: "billing",
        FiscalDocumentStatus.BILLING_PROCESSING: "billing",
    }.get(tracking.status)
    stages = [
        ("received", "XML recebido", "Documento recebido pela aplicação."),
        ("document", "Leitura do documento", "XML interpretado e itens validados."),
        ("order_search", "Pesquisa no X3", "Consulta de pedidos do fornecedor."),
        ("order", "Pedido", "Associação, criação ou atualização do pedido."),
        ("reception", "Recepção", "Envio e confirmação da recepção no Sage X3."),
        ("billing", "Faturamento", "Criação e validação do faturamento."),
        ("completed", "Conclusão", "Processo fiscal concluído."),
    ]
    timeline = []
    for stage, title, default_description in stages:
        related = [
            event
            for event in events
            if event.event_type in event_groups.get(stage, [])
        ]
        if stage == "received":
            timeline.append(
                TimelineItemSchema(
                    stage=stage,
                    title=title,
                    status="completed",
                    description=default_description,
                    started_at=tracking.created_at,
                    finished_at=tracking.created_at,
                )
            )
            continue
        if stage == "document":
            done = tracking.status != FiscalDocumentStatus.RECEIVED
            timeline.append(
                TimelineItemSchema(
                    stage=stage,
                    title=title,
                    status="completed" if done else "waiting",
                    description=default_description,
                    started_at=tracking.created_at,
                    finished_at=tracking.created_at if done else None,
                )
            )
            continue
        if stage == "completed":
            done = tracking.status == FiscalDocumentStatus.PROCESS_COMPLETED
            timeline.append(
                TimelineItemSchema(
                    stage=stage,
                    title=title,
                    status=(
                        "completed"
                        if done
                        else "error"
                        if tracking.status == FiscalDocumentStatus.ERROR
                        else "waiting"
                    ),
                    description=default_description,
                    started_at=events[0].created_at if events else None,
                    finished_at=(
                        events[0].processed_at
                        if done and events and events[0].processed_at
                        else None
                    ),
                )
            )
            continue
        if stage == "billing" and tracking.credit_card_payment:
            timeline.append(
                TimelineItemSchema(
                    stage=stage,
                    title=title,
                    status="not_applicable",
                    description="Faturamento não aplicável para pagamento no cartão.",
                )
            )
            continue
        if not related:
            timeline.append(
                TimelineItemSchema(
                    stage=stage,
                    title=title,
                    status="current" if current_stage == stage else "waiting",
                    description=default_description,
                )
            )
            continue
        finished = [event for event in related if event.status == OutboxStatus.PROCESSED]
        active = [
            event
            for event in related
            if event.status
            in {OutboxStatus.PENDING, OutboxStatus.ENQUEUED, OutboxStatus.PROCESSING}
        ]
        abandoned = [
            event for event in related if event.status == OutboxStatus.ABANDONED
        ]
        failed = [event for event in related if event.status == OutboxStatus.FAILED]
        status_value = (
            "error"
            if abandoned
            else "retry"
            if failed
            else "current"
            if active
            else "completed"
            if finished
            else "waiting"
        )
        first_started = min(event.created_at for event in related)
        last_finished = max(
            (event.processed_at for event in finished if event.processed_at),
            default=None,
        )
        duration_ms = (
            int((last_finished - first_started).total_seconds() * 1000)
            if last_finished
            else None
        )
        error = next(
            (
                event.error_message
                for event in [*abandoned, *failed]
                if event.error_message
            ),
            None,
        )
        timeline.append(
            TimelineItemSchema(
                stage=stage,
                title=title,
                status=status_value,
                description=EVENT_DESCRIPTIONS.get(
                    related[-1].event_type,
                    default_description,
                ),
                started_at=first_started,
                finished_at=last_finished,
                error=error,
                duration_ms=duration_ms,
            )
        )
    return timeline


class TrackingService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session, client)
        self.repo = TrackingRepository(session)

    async def create(self, method_payment: bool) -> DocumentTrackingModel:
        code = await DocumentCounterService(self.session).generate_quotation_code()
        return await self.repo.create_tracking(code, method_payment)

    async def xmls_list(self) -> list[DocumentTrackingModel | None]:
        models = await self.repo.get_all()
        if models:
            from app.modules.outbox.repository import OutBoxEventRepository

            events = await OutBoxEventRepository(self.session).list_by_tracking_ids(
                [tracking.id for tracking in models]
            )
            latest_by_tracking = {}
            for event in events:
                latest_by_tracking.setdefault(event.tracking_id, event)
            return [
                tracking_to_dict(tracking, latest_by_tracking.get(tracking.id))
                for tracking in models
            ]
        return []

    async def get_by_id(
        self, id: int, *, for_update: bool = False
    ) -> DocumentTrackingModel | None:
        if for_update:
            return await self.repo.get_by_id_for_update(id)
        return await self.repo.get_by_id(id)

    async def get_by_tracking_code(
        self, code: str, *, for_update: bool = False
    ) -> DocumentTrackingModel | None:
        if for_update:
            return await self.repo.get_by_tracking_code_for_update(code)
        return await self.repo.get_by_tracking_code(code)
