import asyncio
import json
import re
from decimal import Decimal
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.pedido import TipoAssociacao, YitfStatus
from app.core.enums.xml_import_status import TipoAcao, XMLStatus
from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.modules.application_settings.service import ApplicationSettingsService
from app.modules.integration_monitoring.api import require_x3_monitor_access

from app.modules.outbox.schemas.db_schema import OutboxEventCreate, OutBoxPayload
from app.modules.outbox.service import OutBoxService
from app.modules.outbox.repository import OutBoxEventRepository
from app.modules.outbox.model import OutboxStatus
from app.modules.reception.service import ReceptionService
from app.modules.tracking.schemas.domain import ValidacaoResponseSchema
from app.modules.tracking.schemas.respost import RecebidosRespostListSchema
from app.modules.tracking.service import (
    TrackingService,
    build_available_actions,
    build_processing_flow,
    build_tracking_timeline,
    build_yitf_items,
    can_unlink_purchase_order,
)
from app.modules.xml_import.deps import file_extract
from app.modules.xml_import.exceptions.exceptions import (
    XmlAlreadyExistsException,
    XMLInvalidException,
)
from app.modules.xml_import.integrations.x3.http.query import (
    InvalidOrderCursorError,
    get_order_by_cnpj_fornecedor,
    get_order_by_order_number,
    get_order_summary_for_supplier,
)
from app.modules.xml_import.rules import map_validacao_response
from app.modules.xml_import.repository import XMLImportRepository
from app.modules.xml_import.schemas.nfe_55_schema import ActionRequest, NFeSchema
from app.modules.xml_import.schemas.edit import (
    YitfCorrectionRequest,
    YitfCorrectionResponse,
    XMLImportDataEditRequest,
    XMLImportDataEditResponse,
)
from app.modules.xml_import.schemas.response_schema import (
    ItemAssociationResultSchema,
    ItemAssociationsUpdateSchema,
    PurchaseOrderItemsResponseSchema,
    PurchaseOrderItemSchema,
    PurchaseOrderOptionSchema,
    PurchaseOrdersPageSchema,
    AdminFlowOperationResponse,
    AdvanceFlowRequest,
    ReprocessFlowRequest,
    ResponseSchema,
)
from app.modules.xml_import.service import (
    MatchResultService,
    XMLImportService,
    XMLMatcher,
)
from app.shared.deps.db import get_session
from app.shared.deps.http_client import get_x3_client
from app.shared.util import default_utc_now
from app.workers.event_types import OutboxEventType

router = APIRouter(prefix="/api/v1/xml", tags=["XML API"])
PURCHASE_ORDER_PATTERN = re.compile(r"^[A-Za-z0-9._/-]{1,50}$")
SAFE_PURCHASE_ORDER_PATTERN = re.compile(
    r"^(?!(?:.*\.\.|.*//))[A-Za-z0-9][A-Za-z0-9._/-]{0,49}$"
)


def _map_purchase_order_item(item) -> PurchaseOrderItemSchema:
    valor_total = item.valor_total_visualizacao
    valor_total_calculado = False
    if (
        valor_total is None
        and item.quantidade is not None
        and item.valor_unitario is not None
    ):
        valor_total = Decimal(str(item.quantidade)) * Decimal(str(item.valor_unitario))
        valor_total_calculado = True

    return PurchaseOrderItemSchema(
        codigo=item.item_referencia,
        descricao=item.nome,
        linha=item.linha,
        quantidade=item.quantidade,
        unidade=item.unidade,
        valor_unitario=item.valor_unitario,
        valor_total=valor_total,
        valor_total_calculado=valor_total_calculado,
        cfop=item.codigo_fiscal,
    )


def _expanded_order_line(line: int | None) -> int | None:
    """
    Expande a linha local compactada para o formato POPLIN do X3.

    Args:
        line: Linha persistida no banco local.

    Returns:
        int | None: Linha multiplicada por mil quando necessário.
    """
    if line is None:
        return None
    return int(line) * 1000 if int(line) < 1000 else int(line)


def _association_results(
    assignments: list[dict],
    *,
    source: str,
) -> list[ItemAssociationResultSchema]:
    """
    Converte atribuições do matcher em contrato da API.

    Args:
        assignments: Pares retornados por ``XMLMatcher.assign_items``.
        source: Origem do resultado, como ``suggestion`` ou ``saved``.

    Returns:
        list[ItemAssociationResultSchema]: Associações serializáveis.
    """
    return [
        ItemAssociationResultSchema(
            xml_item_id=item["item_nf"]["item_id"],
            order_line=int(item["item_pedido"]["linha"]),
            item_reference=item["item_pedido"].get("item_referencia"),
            quantity=item["item_pedido"].get("quantidade"),
            unit_price=item["item_pedido"].get("preco_unitario"),
            score=item.get("score"),
            source=source,
        )
        for item in assignments
    ]


def method_payment_to_bool(value: str) -> bool:
    return value.lower() == "true"


def _status_for_reprocessed_event(tracking, event_type: str) -> None:
    """Restaura o estado mínimo exigido pelo job reprocessado."""
    if event_type == OutboxEventType.FIND_PURCHASE_ORDER.value:
        tracking.status = FiscalDocumentStatus.ORDER_SEARCHING
    elif event_type in {
        OutboxEventType.CREATED_PRODUCT.value,
        OutboxEventType.ORDER_CREATED.value,
    }:
        tracking.status = FiscalDocumentStatus.PRODUCT_CREATE
    elif event_type == OutboxEventType.UPDATE_ORDER.value:
        tracking.status = FiscalDocumentStatus.ORDER_READY
    elif event_type == OutboxEventType.RECEIPT_CREATED.value:
        created = bool(
            tracking.purchase_order
            and getattr(tracking.purchase_order, "was_created", False)
        )
        tracking.status = (
            FiscalDocumentStatus.ORDER_CREATED
            if created
            else FiscalDocumentStatus.ORDER_FOUND
        )
    elif event_type == OutboxEventType.ENSURE_PRODUCT_ESTABLISHMENT.value:
        created = bool(
            tracking.purchase_order
            and getattr(tracking.purchase_order, "was_created", False)
        )
        tracking.status = (
            FiscalDocumentStatus.ORDER_CREATED
            if created
            else FiscalDocumentStatus.ORDER_FOUND
        )
    elif event_type == OutboxEventType.BILLING_CREATED.value:
        tracking.status = FiscalDocumentStatus.RECEPTION_DONE


async def _get_tracking(
    *,
    tracking_service: TrackingService,
    xml_id: int | None,
    tracking_code: str | None = None,
    for_update: bool = False,
):
    tracking = (
        await tracking_service.get_by_id(xml_id, for_update=for_update)
        if xml_id is not None
        else await tracking_service.get_by_tracking_code(
            code=tracking_code or "", for_update=for_update
        )
    )
    if not tracking or not tracking.xml_import:
        raise HTTPException(status_code=404, detail="Nota fiscal não encontrada")
    return tracking


@router.get("/list", response_model=RecebidosRespostListSchema)
async def list_xmls(
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    tracking_service = TrackingService(session, x3_client)
    return {"data": await tracking_service.xmls_list()}


@router.post("/import", response_model=ResponseSchema)
async def import_xml(
    file: UploadFile = File(...),
    metadata: str | None = Form(None),
    pago_cartao_credito: str = Form("false"),
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
    schema: NFeSchema = Depends(file_extract),
):
    try:
        method_payment = method_payment_to_bool(pago_cartao_credito)
        if not file.filename.lower().endswith(".xml"):
            raise XMLInvalidException("Arquivo não é XML")
        xml_import_service = XMLImportService(session, x3_client)
        tracking_service = TrackingService(session, x3_client)
        outbox_service = OutBoxService(session, x3_client)
        if not schema:
            raise XMLInvalidException("XML precisa ser do tipo NFe 55")

        success = False
        try:
            tracking_model = await tracking_service.create(method_payment)
            schema.tracking_id = tracking_model.id
            xml_model = await xml_import_service.create_xml_import(schema)
            try:
                await xml_import_service.create_xml_import_items(
                    schema.itens, xml_model.id
                )
            except Exception as e:
                logger.error(e)
                raise XMLInvalidException(str(e))
            send_reception_event = OutboxEventCreate(
                aggregate_type="xml_model",
                aggregate_id=xml_model.id,
                tracking_id=tracking_model.id,
                enqued_by="import_xml",
                event_type=OutboxEventType.FIND_PURCHASE_ORDER,
                payload=OutBoxPayload(
                    quotation_id=tracking_model.id,
                    quotation_number=tracking_model.tracking_code,
                ),
            )

            await outbox_service.create(send_reception_event)

            success = True
        except XmlAlreadyExistsException:
            raise
        except Exception as e:
            logger.error(e)
            raise XMLInvalidException(str(e))
        await session.commit()
        return {
            "success": success,
            "message": f"XML {file.filename}",
            "filename": file.filename,
            "metadata": json.loads(metadata) if metadata else metadata,
            "warning": False,
        }
    except XmlAlreadyExistsException:
        logger.info(f"XML duplicado: {file.filename}")
        return {
            "success": False,
            "message": "Esta nota fiscal já está cadastrada no sistema.",
            "filename": file.filename,
            "metadata": {},
            "warning": True,
        }
    except Exception as e:
        logger.error(e)
        return {
            "success": False,
            "message": str(e),
            "filename": file.filename,
            "metadata": {},
            "warning": True,
        }


@router.get("/validacao/{xml_id}", response_model=ValidacaoResponseSchema)
async def validacao(
    xml_id: int,
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    service = TrackingService(session, x3_client)
    tracking = await service.get_by_id(xml_id)

    if not tracking or not tracking.xml_import:
        return {"type": "not_found"}

    result = map_validacao_response(tracking)
    events = await OutBoxEventRepository(session).list_by_tracking_ids([xml_id])
    edit_history = await XMLImportRepository(session).list_change_audits(
        tracking.xml_import.id
    )
    return result.model_copy(
        update={
            "timeline": build_tracking_timeline(tracking, events),
            "flow": build_processing_flow(tracking, events),
            "available_actions": build_available_actions(tracking, events),
            "tipo_associacao": (
                tracking.purchase_order.tipo_associacao.value
                if tracking.purchase_order
                else None
            ),
            "estabelecimento": tracking.xml_import.estabelecimento,
            "yitf_items": build_yitf_items(tracking),
            "edit_history": [
                {
                    "id": change.id,
                    "requested_by": change.requested_by,
                    "reason": change.reason,
                    "changed_fields": change.changed_fields,
                    "created_at": change.created_at,
                }
                for change in edit_history
            ],
        }
    )


@router.put(
    "/validacao/{xml_id}/data",
    response_model=XMLImportDataEditResponse,
)
async def update_xml_data(
    xml_id: int,
    payload: XMLImportDataEditRequest,
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
    _admin: None = Depends(require_x3_monitor_access),
):
    """Aplica correções administrativas e agenda nova validação."""
    tracking = await _get_tracking(
        tracking_service=TrackingService(session, x3_client),
        xml_id=xml_id,
        for_update=True,
    )
    if tracking.reception or tracking.billing or tracking.status in {
        FiscalDocumentStatus.RECEPTION_PROCESSING,
        FiscalDocumentStatus.RECEPTION_DONE,
        FiscalDocumentStatus.BILLING_PROCESSING,
        FiscalDocumentStatus.BILLING_DONE,
        FiscalDocumentStatus.PROCESS_COMPLETED,
    }:
        raise HTTPException(
            status_code=409,
            detail=(
                "A nota já avançou para recepção ou faturamento e não pode "
                "ter os dados operacionais alterados"
            ),
        )

    events = await OutBoxEventRepository(session).list_by_tracking_ids([xml_id])
    if any(
        event.status
        in {OutboxStatus.PENDING, OutboxStatus.ENQUEUED, OutboxStatus.PROCESSING}
        for event in events
    ):
        raise HTTPException(
            status_code=409,
            detail="Aguarde o processamento ativo terminar antes de editar os dados",
        )

    xml_import = tracking.xml_import
    old_cnpj = xml_import.cnpj_emissor
    try:
        audit, changed_fields = await XMLImportService(
            session, x3_client
        ).update_administrative_data(
            xml_import=xml_import,
            tracking_id=tracking.id,
            payload=payload,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    purchase_order = tracking.purchase_order
    if payload.cnpj_emissor != old_cnpj and purchase_order:
        from app.modules.purchase_order.service import PurchaseOrderService

        await PurchaseOrderService(session, x3_client).delete_by_tracking_id(
            tracking.id
        )
        purchase_order = None

    if purchase_order and (
        purchase_order.tipo_associacao == TipoAssociacao.USO_CONSUMO
        or purchase_order.was_created
    ):
        event_type = OutboxEventType.UPDATE_ORDER
        tracking.status = FiscalDocumentStatus.ORDER_READY
    elif purchase_order:
        event_type = OutboxEventType.VALIDATE_SELECTED_PURCHASE_ORDER
        tracking.status = FiscalDocumentStatus.ORDER_READY
    else:
        event_type = OutboxEventType.FIND_PURCHASE_ORDER
        tracking.status = FiscalDocumentStatus.ORDER_SEARCHING

    tracking.message = (
        "Dados corrigidos por "
        f"{payload.requested_by}. Nova validação foi agendada."
    )
    session.add(tracking)
    event_payload = OutBoxPayload(
        quotation_id=tracking.id,
        quotation_number=tracking.tracking_code,
        requested_by=payload.requested_by,
        request_reason=payload.reason,
    )
    if purchase_order:
        event_payload.purchase_order = purchase_order.order
        event_payload.operacao_fiscal = purchase_order.operacao_fiscal
    event = await OutBoxService(session, x3_client).create(
        OutboxEventCreate(
            aggregate_type=(
                "xml_model"
                if event_type
                in {
                    OutboxEventType.FIND_PURCHASE_ORDER,
                    OutboxEventType.VALIDATE_SELECTED_PURCHASE_ORDER,
                }
                else "tracking_model"
            ),
            aggregate_id=(
                xml_import.id
                if event_type
                in {
                    OutboxEventType.FIND_PURCHASE_ORDER,
                    OutboxEventType.VALIDATE_SELECTED_PURCHASE_ORDER,
                }
                else tracking.id
            ),
            tracking_id=tracking.id,
            event_type=event_type,
            enqued_by=f"xml_data_edit:{payload.requested_by}"[:100],
            payload=event_payload,
        )
    )
    await session.commit()
    return XMLImportDataEditResponse(
        success=True,
        message="Dados da nota atualizados e nova validação agendada",
        audit_id=audit.id,
        changed_fields=changed_fields,
        revalidation_event_id=event.id,
    )


@router.put(
    "/validacao/{xml_id}/yitf/{item_id}",
    response_model=YitfCorrectionResponse,
)
async def correct_yitf_data(
    xml_id: int,
    item_id: int,
    payload: YitfCorrectionRequest,
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
    _admin: None = Depends(require_x3_monitor_access),
):
    """Corrige os dados usados pelo YITF sem executar nova chamada ao ERP."""
    tracking = await _get_tracking(
        tracking_service=TrackingService(session, x3_client),
        xml_id=xml_id,
        for_update=True,
    )
    item = next(
        (item for item in tracking.xml_import.items if item.id == item_id),
        None,
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Item da nota não encontrado")
    match_result = await MatchResultService(session).get_by_item(item_id)
    if match_result is None:
        raise HTTPException(
            status_code=409,
            detail="O item ainda não possui dados de integração para corrigir",
        )
    if match_result.yitf_status != YitfStatus.ERROR:
        raise HTTPException(
            status_code=409,
            detail="A correção de YITF está disponível apenas para itens com erro",
        )

    old_values = {
        "itmref": match_result.item_referencia,
        "stofcy": tracking.xml_import.estabelecimento,
        "description": match_result.nome or item.product_description,
    }
    itmref = payload.itmref.strip()
    stofcy = payload.stofcy.strip()
    description = (payload.description or old_values["description"] or "").strip()
    match_result.item_referencia = itmref
    match_result.nome = description or match_result.nome
    match_result.yitf_status = YitfStatus.PENDING
    match_result.yitf_error = None
    match_result.yitf_updated_at = default_utc_now()
    tracking.xml_import.estabelecimento = stofcy
    if tracking.status == FiscalDocumentStatus.ERROR:
        tracking.status = (
            FiscalDocumentStatus.ORDER_CREATED
            if getattr(tracking.purchase_order, "was_created", False)
            else FiscalDocumentStatus.ORDER_FOUND
        )
    tracking.message = (
        f"Dados do YITF corrigidos por {payload.requested_by}. "
        "A execução deve ser solicitada separadamente."
    )
    session.add(match_result)
    session.add(tracking)
    session.add(tracking.xml_import)
    audit = await XMLImportRepository(session).create_change_audit(
        xml_import_id=tracking.xml_import.id,
        tracking_id=tracking.id,
        requested_by=payload.requested_by,
        reason=payload.reason,
        changed_fields=["yitf.itmref", "yitf.stofcy", "yitf.description"],
        old_values={"yitf": old_values},
        new_values={
            "yitf": {
                "itmref": itmref,
                "stofcy": stofcy,
                "description": description,
            }
        },
    )
    await session.commit()
    return YitfCorrectionResponse(
        success=True,
        message="Dados do YITF corrigidos. Reprocesse a etapa para enviar ao ERP.",
        audit_id=audit.id,
        item_id=item_id,
        itmref=itmref,
        stofcy=stofcy,
    )


@router.post(
    "/validacao/{xml_id}/reprocess",
    response_model=AdminFlowOperationResponse,
)
async def reprocess_flow(
    xml_id: int,
    payload: ReprocessFlowRequest,
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
    _admin: None = Depends(require_x3_monitor_access),
):
    """
    Reexecuta uma etapa que falhou, mantendo o histórico anterior.

    A nova execução recebe uma `group_key` própria para não herdar o limite de
    tentativas do grupo anterior e é enfileirada normalmente pelo Outbox.
    """
    tracking = await _get_tracking(
        tracking_service=TrackingService(session, x3_client),
        xml_id=xml_id,
        for_update=True,
    )
    events = await OutBoxEventRepository(session).list_by_tracking_ids([xml_id])
    if any(
        event.status
        in {OutboxStatus.PENDING, OutboxStatus.ENQUEUED, OutboxStatus.PROCESSING}
        for event in events
    ):
        raise HTTPException(
            status_code=409,
            detail="Já existe uma etapa em processamento para esta nota",
        )

    failed_event = next(
        (
            event
            for event in events
            if (
                event.id == payload.event_id
                if payload.event_id is not None
                else event.status in {OutboxStatus.FAILED, OutboxStatus.ABANDONED}
            )
            and event.status in {OutboxStatus.FAILED, OutboxStatus.ABANDONED}
        ),
        None,
    )
    if failed_event is None:
        raise HTTPException(
            status_code=409,
            detail="Não há etapa com erro disponível para reprocessamento",
        )

    try:
        event_type = OutboxEventType(failed_event.event_type)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail="O evento com erro possui um tipo desconhecido",
        ) from exc

    if event_type in {
        OutboxEventType.RECEIPT_CREATED,
        OutboxEventType.ENSURE_PRODUCT_ESTABLISHMENT,
        OutboxEventType.BILLING_CREATED,
    } and not tracking.purchase_order:
        raise HTTPException(
            status_code=409,
            detail="A etapa exige um pedido previamente associado",
        )
    if event_type == OutboxEventType.BILLING_CREATED and not tracking.reception:
        raise HTTPException(
            status_code=409,
            detail="O faturamento exige uma recepção concluída",
        )
    if (
        event_type == OutboxEventType.ENSURE_PRODUCT_ESTABLISHMENT
        and not tracking.xml_import.estabelecimento
    ):
        raise HTTPException(
            status_code=409,
            detail="O YITF exige um estabelecimento definido",
        )

    _status_for_reprocessed_event(tracking, event_type.value)
    retry_payload = OutBoxPayload.model_validate(failed_event.payload)
    retry_payload.requested_by = payload.requested_by
    retry_payload.request_reason = payload.reason
    retry_payload.previous_event_id = failed_event.id
    tracking.message = (
        f"Etapa {event_type.value} solicitada para reprocessamento "
        f"por {payload.requested_by}."
    )
    session.add(tracking)

    new_event = await OutBoxService(session, x3_client).create(
        OutboxEventCreate(
            aggregate_type=failed_event.aggregate_type,
            aggregate_id=failed_event.aggregate_id,
            tracking_id=tracking.id,
            event_type=event_type,
            group_key=(
                f"{failed_event.aggregate_type}:{failed_event.aggregate_id}:"
                f"{event_type.value}:manual:{uuid4().hex}"
            ),
            enqued_by=f"manual_reprocess:{payload.requested_by}"[:100],
            payload=retry_payload,
        )
    )
    await session.commit()
    return AdminFlowOperationResponse(
        success=True,
        message=f"Reprocessamento de {event_type.value} agendado",
        event_id=new_event.id,
        event_type=event_type.value,
    )


@router.post(
    "/validacao/{xml_id}/advance",
    response_model=AdminFlowOperationResponse,
)
async def advance_flow(
    xml_id: int,
    payload: AdvanceFlowRequest,
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
    _admin: None = Depends(require_x3_monitor_access),
):
    """Executa o próximo job permitido, validando os pré-requisitos reais."""
    tracking = await _get_tracking(
        tracking_service=TrackingService(session, x3_client),
        xml_id=xml_id,
        for_update=True,
    )
    events = await OutBoxEventRepository(session).list_by_tracking_ids([xml_id])
    available = build_available_actions(tracking, events)
    selected = next(
        (
            action
            for action in available
            if action.action == "advance"
            and action.event_type == payload.event_type
        ),
        None,
    )
    if selected is None:
        blocked = next(
            (
                action.blocked_reason
                for action in available
                if action.event_type == payload.event_type
            ),
            None,
        )
        raise HTTPException(
            status_code=409,
            detail=(
                blocked
                or "A etapa escolhida não está disponível para o estado atual da nota"
            ),
        )

    if selected.event_type == OutboxEventType.RECEIPT_CREATED.value:
        if not tracking.purchase_order:
            raise HTTPException(
                status_code=409,
                detail="A recepção exige um pedido previamente associado",
            )
        tracking.status = FiscalDocumentStatus.RECEPTION_PENDING
        aggregate_type = "tracking_model"
        aggregate_id = tracking.id
    elif selected.event_type == OutboxEventType.BILLING_CREATED.value:
        if not tracking.reception:
            raise HTTPException(
                status_code=409,
                detail="O faturamento exige uma recepção concluída",
            )
        tracking.status = FiscalDocumentStatus.RECEPTION_DONE
        aggregate_type = "tracking_model"
        aggregate_id = tracking.id
    elif (
        selected.event_type == OutboxEventType.ENSURE_PRODUCT_ESTABLISHMENT.value
    ):
        if not tracking.purchase_order or not tracking.xml_import.estabelecimento:
            raise HTTPException(
                status_code=409,
                detail="O YITF exige pedido e estabelecimento definidos",
            )
        _status_for_reprocessed_event(tracking, selected.event_type)
        aggregate_type = "xml_model"
        aggregate_id = tracking.xml_import.id
    else:
        raise HTTPException(
            status_code=422,
            detail="Tipo de próxima etapa não suportado",
        )

    flow_payload = OutBoxPayload(
        quotation_id=tracking.id,
        quotation_number=tracking.tracking_code,
        requested_by=payload.requested_by,
        request_reason=payload.reason,
    )
    tracking.message = (
        f"Etapa {selected.event_type} iniciada manualmente por "
        f"{payload.requested_by}."
    )
    session.add(tracking)
    new_event = await OutBoxService(session, x3_client).create(
        OutboxEventCreate(
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            tracking_id=tracking.id,
            event_type=selected.event_type,
            enqued_by=f"manual_advance:{payload.requested_by}"[:100],
            payload=flow_payload,
        )
    )
    await session.commit()
    return AdminFlowOperationResponse(
        success=True,
        message=selected.label,
        event_id=new_event.id,
        event_type=selected.event_type,
    )


@router.get(
    "/validacao/{xml_id}/purchase-orders",
    response_model=PurchaseOrdersPageSchema,
)
async def list_purchase_orders(
    xml_id: int,
    page: int = Query(1, ge=1),
    page_size: int = Query(
        settings.purchase_order_page_size,
        ge=1,
        le=settings.purchase_order_max_page_size,
    ),
    cursor: str | None = Query(None, max_length=128),
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    tracking = await _get_tracking(
        tracking_service=TrackingService(session, x3_client),
        xml_id=xml_id,
    )
    xml_import = tracking.xml_import

    if tracking.status not in {
        FiscalDocumentStatus.ORDER_SELECTION_PENDING,
        FiscalDocumentStatus.ORDER_NOT_FOUND,
    }:
        raise HTTPException(
            status_code=409,
            detail="A nota não está aguardando seleção manual de pedido",
        )

    try:
        all_orders = await get_order_by_cnpj_fornecedor(
            cnpj_fornecedor=xml_import.cnpj_emissor,
            client=x3_client,
        )
    except InvalidOrderCursorError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        logger.error(f"Erro ao listar pedidos para a nota {xml_id}: {exc}")
        raise HTTPException(
            status_code=503,
            detail="O ERP está indisponível; tente novamente em instantes",
        ) from exc
    except (ValueError, TypeError, KeyError) as exc:
        logger.error(f"Resposta inválida ao listar pedidos para a nota {xml_id}: {exc}")
        raise HTTPException(
            status_code=502,
            detail="O ERP retornou uma resposta inválida para os pedidos",
        ) from exc

    xml_items = getattr(xml_import, "items", [])
    if xml_items:
        consumption_cfops = await ApplicationSettingsService(
            session
        ).get_consumption_cfops()
        matcher = XMLMatcher(client=x3_client, consumption_cfops=consumption_cfops)
        nf = matcher._normalizar_nf(xml_import)
        candidates = await asyncio.gather(
            *[matcher._normalizar_pedido(order) for order in all_orders]
        )
        normalized = [candidate for candidate in candidates if candidate]
        scored = matcher._score_candidates(nf, normalized)
        by_order = {item["raw"].pedido: item for item in scored}
    else:
        by_order = {}
        matcher = None
    ranked = []
    for order in all_orders:
        score = by_order.get(order.pedido)
        if score:
            uso_consumo = score.get("modo_associacao") == TipoAssociacao.USO_CONSUMO
            matched_items = (
                len(xml_items)
                if uso_consumo and score.get("score_valor") == Decimal(1)
                else len(score.get("atribuicoes") or [])
            )
            total_items = max(len(xml_items), len(score.get("itens") or []))
            compatibility_score = score["score"]
            match_status = (
                "compatible"
                if matcher and compatibility_score >= matcher.score_minimo
                and (uso_consumo or not score.get("linhas_incompativeis"))
                else "divergent"
                if matched_items
                else "without_match"
            )
        else:
            matched_items = 0
            total_items = max(len(xml_items), 1)
            compatibility_score = None
            match_status = "not_calculated"
            uso_consumo = False
            modo_associacao = None
            compatibilidade_financeira = None
        if score:
            modo_associacao = score.get("modo_associacao")
            compatibilidade_financeira = score.get("compatibilidade_financeira")
        ranked.append(
            PurchaseOrderOptionSchema(
                numero=order.pedido,
                data_pedido=order.data_recebimento,
                codigo_fornecedor=order.codigo_fornecedor,
                valor_total=order.valor,
                operacao_fiscal=order.operacao_fiscal,
                compatibility_score=compatibility_score,
                matched_items=matched_items,
                divergent_items=(
                    0 if uso_consumo else max(0, total_items - matched_items)
                ),
                match_status=match_status,
                modo_associacao=modo_associacao,
                compatibilidade_financeira=compatibilidade_financeira,
            )
        )
    ranked.sort(
        key=lambda item: (
            item.compatibility_score is not None,
            item.compatibility_score or Decimal(0),
            item.numero or "",
        ),
        reverse=True,
    )
    start = (page - 1) * page_size
    end = start + page_size
    for index, item in enumerate(ranked):
        item.is_best_match = index == 0 and item.compatibility_score is not None
    return PurchaseOrdersPageSchema(
        orders=ranked[start:end],
        page=page,
        page_size=page_size,
        has_more=end < len(ranked),
        next_cursor=None,
        total_results=len(ranked),
    )


@router.get(
    "/validacao/{xml_id}/purchase-orders/{numero_pedido}/items",
    response_model=PurchaseOrderItemsResponseSchema,
)
async def get_purchase_order_items(
    xml_id: int,
    numero_pedido: str,
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    tracking = await _get_tracking(
        tracking_service=TrackingService(session, x3_client),
        xml_id=xml_id,
    )
    xml_import = tracking.xml_import

    if tracking.status not in {
        FiscalDocumentStatus.ORDER_SELECTION_PENDING,
        FiscalDocumentStatus.ORDER_NOT_FOUND,
    }:
        raise HTTPException(
            status_code=409,
            detail="A nota não está aguardando seleção manual de pedido",
        )

    if not SAFE_PURCHASE_ORDER_PATTERN.fullmatch(numero_pedido):
        raise HTTPException(status_code=422, detail="Número do pedido inválido")

    try:
        order_summary = await get_order_summary_for_supplier(
            xml_import.cnpj_emissor,
            numero_pedido,
            x3_client,
        )
    except httpx.HTTPError as exc:
        logger.error(
            f"Erro ao consultar o pedido {numero_pedido} para a nota {xml_id}: {exc}"
        )
        raise HTTPException(
            status_code=503,
            detail="O ERP está indisponível; tente novamente em instantes",
        ) from exc
    except (ValueError, TypeError, KeyError) as exc:
        logger.error(f"Resposta inválida ao consultar o pedido {numero_pedido}: {exc}")
        raise HTTPException(
            status_code=502,
            detail="O ERP retornou uma resposta inválida para o pedido",
        ) from exc

    if (
        not order_summary
        or order_summary.codigo_fornecedor != xml_import.codigo_fornecedor
    ):
        logger.warning(
            f"Pedido {numero_pedido} não pertence ao fornecedor "
            f"{xml_import.codigo_fornecedor} da nota {xml_id}"
        )
        raise HTTPException(
            status_code=404,
            detail="Pedido não encontrado para o fornecedor desta nota",
        )

    try:
        order_items = await get_order_by_order_number(numero_pedido, x3_client)
    except httpx.HTTPError as exc:
        logger.error(
            f"Erro ao consultar itens do pedido {numero_pedido} para a nota "
            f"{xml_id}: {exc}"
        )
        raise HTTPException(
            status_code=503,
            detail="O ERP está indisponível; tente novamente em instantes",
        ) from exc
    except (ValueError, TypeError, KeyError) as exc:
        logger.error(
            f"Resposta inválida ao consultar itens do pedido {numero_pedido}: {exc}"
        )
        raise HTTPException(
            status_code=502,
            detail="O ERP retornou uma resposta inválida para os itens do pedido",
        ) from exc

    if not order_items:
        raise HTTPException(
            status_code=404,
            detail="O pedido não possui itens disponíveis para visualização",
        )

    supplier_codes = {
        item.codigo_fornecedor for item in order_items if item.codigo_fornecedor
    }
    if supplier_codes != {xml_import.codigo_fornecedor}:
        logger.warning(
            f"Itens do pedido {numero_pedido} não pertencem ao fornecedor "
            f"{xml_import.codigo_fornecedor} da nota {xml_id}"
        )
        raise HTTPException(
            status_code=422,
            detail="O pedido selecionado não pertence ao fornecedor da nota",
        )

    suggestions = []
    saved_associations = []
    ambiguous = False
    issues = []
    xml_items_for_association = getattr(xml_import, "items", [])
    has_identifiable_items = bool(xml_items_for_association) and all(
        getattr(item, "id", None) is not None
        for item in xml_items_for_association
    )
    if has_identifiable_items:
        consumption_cfops = await ApplicationSettingsService(
            session
        ).get_consumption_cfops()
        matcher = XMLMatcher(
            client=x3_client,
            consumption_cfops=consumption_cfops,
        )
        tipo_associacao = matcher.classificar_uso_consumo(order_items)
        assignment = matcher.assign_items(xml_items_for_association, order_items)
        suggestions = _association_results(
            assignment["assignments"],
            source="suggestion",
        )
        order_lines = {
            int(item.linha) for item in order_items if item.linha is not None
        }
        persisted = await MatchResultService(session).list_by_xml_import(
            xml_import.id
        )
        saved_associations = [
            ItemAssociationResultSchema(
                xml_item_id=item.item_id,
                order_line=_expanded_order_line(item.linha),
                item_reference=item.item_referencia,
                quantity=item.quantidade,
                unit_price=item.valor_unitario,
                source="saved",
            )
            for item in persisted
            if item.linha is not None
            and _expanded_order_line(item.linha) in order_lines
        ]
        ambiguous = assignment["ambiguous"]
        issues = assignment["issues"]
    else:
        tipo_associacao = None

    return PurchaseOrderItemsResponseSchema(
        numero_pedido=numero_pedido,
        codigo_fornecedor=order_summary.codigo_fornecedor,
        items=[_map_purchase_order_item(item) for item in order_items],
        suggestions=suggestions,
        saved_associations=saved_associations,
        ambiguous=ambiguous,
        issues=issues,
        modo_associacao=(
            tipo_associacao.value if tipo_associacao is not None else None
        ),
    )


@router.put(
    "/validacao/{xml_id}/purchase-orders/{numero_pedido}/item-associations"
)
async def save_item_associations(
    xml_id: int,
    numero_pedido: str,
    payload: ItemAssociationsUpdateSchema,
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    """
    Valida e persiste a associação manual entre itens XML e linhas X3.

    Args:
        xml_id: ID da nota fiscal.
        numero_pedido: Pedido escolhido para validação.
        payload: Lista completa de pares item XML × linha X3.
        session: Sessão assíncrona.
        x3_client: Cliente usado para confirmar pedido e linhas.

    Returns:
        dict: Confirmação e associações persistidas.

    Efeitos colaterais:
        Consulta o X3 e grava vínculos em ``ItemMatchResult``.

    Observações:
        O backend valida fornecedor, pertencimento das linhas e exclusividade.
        Quantidade, preço e referência são copiados da resposta do X3.
    """
    tracking = await _get_tracking(
        tracking_service=TrackingService(session, x3_client),
        xml_id=xml_id,
        for_update=True,
    )
    if tracking.status not in {
        FiscalDocumentStatus.ORDER_SELECTION_PENDING,
        FiscalDocumentStatus.ORDER_NOT_FOUND,
    }:
        raise HTTPException(
            status_code=409,
            detail="A nota não está disponível para associação manual",
        )
    if not SAFE_PURCHASE_ORDER_PATTERN.fullmatch(numero_pedido):
        raise HTTPException(status_code=422, detail="Número do pedido inválido")

    xml_import = tracking.xml_import
    try:
        order_summary = await get_order_summary_for_supplier(
            xml_import.cnpj_emissor,
            numero_pedido,
            x3_client,
        )
        order_items = await get_order_by_order_number(numero_pedido, x3_client)
    except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
        raise HTTPException(
            status_code=503 if isinstance(exc, httpx.HTTPError) else 502,
            detail="Não foi possível consultar o pedido no ERP",
        ) from exc

    supplier_codes = {
        item.codigo_fornecedor for item in order_items or [] if item.codigo_fornecedor
    }
    if (
        not order_summary
        or order_summary.codigo_fornecedor != xml_import.codigo_fornecedor
        or supplier_codes != {xml_import.codigo_fornecedor}
    ):
        raise HTTPException(
            status_code=422,
            detail="O pedido selecionado não pertence ao fornecedor da nota",
        )

    xml_items = {item.id: item for item in xml_import.items}
    associations = payload.associations
    xml_ids = [association.xml_item_id for association in associations]
    order_lines = [association.order_line for association in associations]
    if len(xml_ids) != len(set(xml_ids)) or len(order_lines) != len(set(order_lines)):
        raise HTTPException(
            status_code=422,
            detail="Um item ou uma linha foi associado mais de uma vez",
        )
    if set(xml_ids) != set(xml_items):
        raise HTTPException(
            status_code=422,
            detail="Todas as linhas da nota devem possuir uma associação",
        )

    lines_by_number = {
        int(item.linha): item for item in order_items or [] if item.linha is not None
    }
    if not set(order_lines).issubset(lines_by_number):
        raise HTTPException(
            status_code=422,
            detail="Uma ou mais linhas não pertencem ao pedido selecionado",
        )

    match_result_service = MatchResultService(session)
    saved = []
    for association in associations:
        line = lines_by_number[association.order_line]
        result = await match_result_service.save_manual_assignment(
            item_id=association.xml_item_id,
            data=line,
            linha=association.order_line,
        )
        saved.append(result)

    tracking.message = (
        f"Associações manuais salvas para o pedido {numero_pedido}. "
        "Confirme o pedido para continuar."
    )
    session.add(tracking)
    await session.commit()
    return {
        "success": True,
        "message": tracking.message,
        "associations": [
            ItemAssociationResultSchema(
                xml_item_id=item.item_id,
                order_line=_expanded_order_line(item.linha),
                item_reference=item.item_referencia,
                quantity=item.quantidade,
                unit_price=item.valor_unitario,
                source="saved",
            )
            for item in saved
        ],
    }


# ---------------
# Actions API
# ---------------


@router.post("/action")
async def execute_action(
    request: ActionRequest,
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    tracking_service = TrackingService(session, x3_client)
    outbox_service = OutBoxService(session, x3_client)
    tracking_model = await _get_tracking(
        tracking_service=tracking_service,
        xml_id=request.xml_id,
        tracking_code=request.numero_nota_fiscal,
        for_update=request.action
        in {
            TipoAcao.SEARCH_MANUAL,
            TipoAcao.UNLINK_ORDER,
            TipoAcao.CREATE_ORDER,
            TipoAcao.UPDATE_ALL_ITEMS,
        },
    )
    if request.action == TipoAcao.CREATE_ORDER:
        if tracking_model.purchase_order:
            raise HTTPException(
                status_code=409,
                detail="A nota já possui um pedido associado ou em criação",
            )
        if tracking_model.status not in {
            FiscalDocumentStatus.ORDER_SELECTION_PENDING,
            FiscalDocumentStatus.ORDER_NOT_FOUND,
        }:
            raise HTTPException(
                status_code=409,
                detail="A nota não está disponível para criação de pedido",
            )

        creation_events = await outbox_service.list_active_by_tracking(
            tracking_id=tracking_model.id,
            event_types={
                OutboxEventType.CREATED_PRODUCT.value,
                OutboxEventType.ORDER_CREATED.value,
                OutboxEventType.RECEIPT_CREATED.value,
            },
        )
        if creation_events:
            raise HTTPException(
                status_code=409,
                detail="A criação do pedido já está em andamento para esta nota",
            )

        tracking_model.automatic_order_match_blocked = True
        tracking_model.status = FiscalDocumentStatus.PRODUCT_CREATE
        tracking_model.message = (
            "Criando produtos e novo pedido com os itens da nota fiscal"
        )
        tracking_model.xml_import.status = XMLStatus.PROCESSANDO
        session.add(tracking_model)
        session.add(tracking_model.xml_import)
        await outbox_service.create(
            OutboxEventCreate(
                aggregate_type="tracking_model",
                aggregate_id=tracking_model.id,
                tracking_id=tracking_model.id,
                enqued_by="create_order_action",
                event_type=OutboxEventType.CREATED_PRODUCT,
                payload=OutBoxPayload(
                    quotation_id=tracking_model.id,
                    quotation_number=tracking_model.tracking_code,
                ),
            )
        )
        await session.commit()
        return {
            "success": True,
            "message": "Criação do pedido iniciada",
        }

    if request.action == TipoAcao.ACCEPT:
        send_reception_event = OutboxEventCreate(
            aggregate_type="tracking_model",
            aggregate_id=tracking_model.id,
            tracking_id=tracking_model.id,
            enqued_by="import_xml",
            event_type=OutboxEventType.RECEIPT_CREATED,
            payload=OutBoxPayload(
                quotation_id=tracking_model.id,
                quotation_number=tracking_model.tracking_code,
            ),
        )
        await outbox_service.create(send_reception_event)

        pass
    elif request.action == TipoAcao.REJECT:
        # Lógica para rejeitar a nota fiscal
        pass
    elif request.action == TipoAcao.SEARCH_MANUAL:
        from app.modules.purchase_order.service import PurchaseOrderService

        if not request.numero_pedido:
            raise HTTPException(
                status_code=422, detail="Número do pedido é obrigatório"
            )
        if not PURCHASE_ORDER_PATTERN.fullmatch(request.numero_pedido):
            raise HTTPException(status_code=422, detail="Número do pedido inválido")
        if (
            request.numero_nota_fiscal
            and request.numero_nota_fiscal != tracking_model.tracking_code
        ):
            raise HTTPException(
                status_code=409,
                detail="A nota fiscal informada não corresponde ao identificador",
            )

        if (
            tracking_model.purchase_order
            and tracking_model.purchase_order.order == request.numero_pedido
            and tracking_model.status == FiscalDocumentStatus.ORDER_READY
        ):
            await session.commit()
            return {
                "success": True,
                "message": "O pedido já foi confirmado e está em validação",
            }

        if tracking_model.status not in {
            FiscalDocumentStatus.ORDER_SELECTION_PENDING,
            FiscalDocumentStatus.ORDER_NOT_FOUND,
        }:
            raise HTTPException(
                status_code=409,
                detail="A nota não está disponível para vinculação manual",
            )

        xml_import = tracking_model.xml_import
        try:
            order_summary = await get_order_summary_for_supplier(
                xml_import.cnpj_emissor,
                request.numero_pedido,
                x3_client,
            )
            order_items = await get_order_by_order_number(
                request.numero_pedido, x3_client
            )
        except (httpx.HTTPError, ValueError) as exc:
            logger.error(
                f"Erro ao validar o pedido {request.numero_pedido} "
                f"para a nota {tracking_model.id}: {exc}"
            )
            raise HTTPException(
                status_code=502 if isinstance(exc, ValueError) else 503,
                detail=(
                    "O ERP retornou uma resposta inválida para o pedido"
                    if isinstance(exc, ValueError)
                    else "O ERP está indisponível; não foi possível validar o pedido"
                ),
            ) from exc

        supplier_codes = {
            item.codigo_fornecedor
            for item in order_items or []
            if item.codigo_fornecedor
        }
        if (
            not order_summary
            or order_summary.codigo_fornecedor != xml_import.codigo_fornecedor
            or not supplier_codes
            or supplier_codes != {xml_import.codigo_fornecedor}
        ):
            logger.warning(
                f"Pedido {request.numero_pedido} não pertence ao fornecedor "
                f"{xml_import.codigo_fornecedor} da nota {tracking_model.id}"
            )
            raise HTTPException(
                status_code=422,
                detail="O pedido selecionado não pertence ao fornecedor da nota",
            )

        consumption_cfops = await ApplicationSettingsService(
            session
        ).get_consumption_cfops()
        tipo_associacao = XMLMatcher(
            client=x3_client,
            consumption_cfops=consumption_cfops,
        ).classificar_uso_consumo(order_items)
        if tipo_associacao == TipoAssociacao.CONVENCIONAL:
            saved_associations = await MatchResultService(session).list_by_xml_import(
                xml_import.id
            )
            saved_lines = {
                _expanded_order_line(association.linha)
                for association in saved_associations
                if association.linha is not None
            }
            order_line_numbers = {
                int(item.linha) for item in order_items or [] if item.linha is not None
            }
            if (
                len(saved_associations) != len(xml_import.items)
                or not saved_lines.issubset(order_line_numbers)
            ):
                raise HTTPException(
                    status_code=422,
                    detail=(
                        "Associe e salve todos os itens do XML às linhas do pedido "
                        "antes de confirmar a seleção"
                    ),
                )

        purchase_order_service = PurchaseOrderService(session, x3_client)
        await purchase_order_service.save_purchase_order(
            purchase_order_data=request.numero_pedido,
            tracking_id=tracking_model.id,
            was_created=False,
            operacao_fiscal=order_summary.operacao_fiscal,
            tipo_associacao=tipo_associacao,
        )
        tracking_model.automatic_order_match_blocked = True
        tracking_model.status = FiscalDocumentStatus.ORDER_READY
        tracking_model.message = (
            f"Pedido {request.numero_pedido} selecionado manualmente pelo usuário"
        )

        await outbox_service.create(
            OutboxEventCreate(
                aggregate_type="xml_model",
                aggregate_id=xml_import.id,
                tracking_id=tracking_model.id,
                enqued_by="search_manual",
                event_type=OutboxEventType.VALIDATE_SELECTED_PURCHASE_ORDER,
                payload=OutBoxPayload(
                    quotation_id=tracking_model.id,
                    quotation_number=tracking_model.tracking_code,
                    purchase_order=request.numero_pedido,
                    operacao_fiscal=order_summary.operacao_fiscal,
                ),
            )
        )
        session.add(tracking_model)
        await session.commit()
        return {
            "success": True,
            "message": f"Pedido {request.numero_pedido} enviado para validação",
        }
    elif request.action == TipoAcao.UPDATE_ALL_ITEMS:
        from app.modules.purchase_order.service import PurchaseOrderService

        if not request.numero_pedido:
            raise HTTPException(
                status_code=422,
                detail="Número do pedido é obrigatório para atualização completa",
            )
        if tracking_model.status not in {
            FiscalDocumentStatus.ORDER_SELECTION_PENDING,
            FiscalDocumentStatus.ORDER_NOT_FOUND,
            FiscalDocumentStatus.ORDER_READY,
        }:
            raise HTTPException(
                status_code=409,
                detail="A nota não está disponível para atualização completa",
            )
        if tracking_model.reception or tracking_model.billing:
            raise HTTPException(
                status_code=409,
                detail="O pedido já avançou para recepção ou faturamento",
            )

        active_events = await outbox_service.list_active_by_tracking(
            tracking_id=tracking_model.id,
            event_types={
                OutboxEventType.VALIDATE_SELECTED_PURCHASE_ORDER.value,
                OutboxEventType.UPDATE_ORDER.value,
                OutboxEventType.CREATED_PRODUCT.value,
                OutboxEventType.ORDER_CREATED.value,
                OutboxEventType.RECEIPT_CREATED.value,
                OutboxEventType.BILLING_CREATED.value,
            },
        )
        if active_events:
            raise HTTPException(
                status_code=409,
                detail="Já existe um processamento de pedido em andamento",
            )

        xml_import = tracking_model.xml_import
        try:
            order_summary = await get_order_summary_for_supplier(
                xml_import.cnpj_emissor,
                request.numero_pedido,
                x3_client,
            )
            order_items = await get_order_by_order_number(
                request.numero_pedido,
                x3_client,
            )
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            raise HTTPException(
                status_code=503 if isinstance(exc, httpx.HTTPError) else 502,
                detail="Não foi possível validar o pedido no ERP",
            ) from exc

        supplier_codes = {
            item.codigo_fornecedor
            for item in order_items or []
            if item.codigo_fornecedor
        }
        if (
            not order_summary
            or order_summary.codigo_fornecedor != xml_import.codigo_fornecedor
            or supplier_codes != {xml_import.codigo_fornecedor}
        ):
            raise HTTPException(
                status_code=422,
                detail="O pedido selecionado não pertence ao fornecedor da nota",
            )

        purchase_order_service = PurchaseOrderService(session, x3_client)
        await purchase_order_service.save_purchase_order(
            purchase_order_data=request.numero_pedido,
            tracking_id=tracking_model.id,
            was_created=False,
            operacao_fiscal=order_summary.operacao_fiscal,
        )
        tracking_model.automatic_order_match_blocked = True
        tracking_model.status = FiscalDocumentStatus.ORDER_READY
        tracking_model.message = (
            f"Substituindo todos os itens do pedido {request.numero_pedido} "
            "pelos itens da nota fiscal"
        )
        xml_import.status = XMLStatus.PROCESSANDO
        session.add(tracking_model)
        session.add(xml_import)
        await outbox_service.create(
            OutboxEventCreate(
                aggregate_type="tracking_model",
                aggregate_id=tracking_model.id,
                tracking_id=tracking_model.id,
                enqued_by="update_all_items_action",
                event_type=OutboxEventType.UPDATE_ORDER,
                payload=OutBoxPayload(
                    quotation_id=tracking_model.id,
                    quotation_number=tracking_model.tracking_code,
                    purchase_order=request.numero_pedido,
                    operacao_fiscal=order_summary.operacao_fiscal,
                ),
            )
        )
        await session.commit()
        return {
            "success": True,
            "message": "Atualização completa do pedido iniciada",
        }
    elif request.action == TipoAcao.UNLINK_ORDER:
        from app.modules.purchase_order.service import PurchaseOrderService

        if not tracking_model.purchase_order:
            raise HTTPException(
                status_code=409,
                detail="A nota não possui um pedido associado para desassociar",
            )
        if not can_unlink_purchase_order(tracking_model):
            raise HTTPException(
                status_code=409,
                detail=(
                    "A associação não pode ser desfeita porque o processo já "
                    "avançou para recepção ou faturamento no ERP"
                ),
            )

        try:
            reception_in_x3 = await ReceptionService(
                session=session,
                client=x3_client,
            ).get_by_pohnum(tracking_model.purchase_order.order)
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            logger.error(
                f"Erro ao verificar recepção do pedido "
                f"{tracking_model.purchase_order.order} antes da "
                f"desassociação: {exc}"
            )
            raise HTTPException(
                status_code=503,
                detail=(
                    "Não foi possível confirmar no ERP que a nota ainda não "
                    "possui recepção; a desassociação foi bloqueada"
                ),
            ) from exc
        if reception_in_x3:
            raise HTTPException(
                status_code=409,
                detail=(
                    "O pedido já possui recepção no ERP e não pode ser "
                    "desassociado com segurança"
                ),
            )

        active_events = await outbox_service.list_active_by_tracking(
            tracking_id=tracking_model.id,
            event_types={
                OutboxEventType.UPDATE_ORDER.value,
                OutboxEventType.ORDER_CREATED.value,
                OutboxEventType.CREATED_PRODUCT.value,
                OutboxEventType.RECEIPT_CREATED.value,
                OutboxEventType.BILLING_CREATED.value,
            },
        )
        blocking_events = [
            event
            for event in active_events
            if event.event_type
            in {
                OutboxEventType.UPDATE_ORDER.value,
                OutboxEventType.ORDER_CREATED.value,
                OutboxEventType.CREATED_PRODUCT.value,
            }
        ]
        if blocking_events:
            raise HTTPException(
                status_code=409,
                detail=(
                    "O pedido já possui processamento ativo no ERP e não pode "
                    "ser desassociado com segurança"
                ),
            )

        associated_order = tracking_model.purchase_order.order
        purchase_order_service = PurchaseOrderService(session, x3_client)
        for event in active_events:
            await outbox_service.abandon_event(
                event,
                error=(
                    f"Evento cancelado pela desassociação do pedido "
                    f"{associated_order} da nota {tracking_model.id}"
                ),
            )
        deleted = await purchase_order_service.delete_by_tracking_id(
            tracking_model.id
        )
        if not deleted:
            raise HTTPException(
                status_code=409,
                detail="O vínculo do pedido já foi removido",
            )

        tracking_model.automatic_order_match_blocked = True
        tracking_model.status = FiscalDocumentStatus.ORDER_SELECTION_PENDING
        tracking_model.message = (
            f"Pedido {associated_order} desassociado pelo usuário. "
            "Selecione manualmente o pedido correto."
        )
        tracking_model.xml_import.status = XMLStatus.PENDENTE
        session.add(tracking_model)
        session.add(tracking_model.xml_import)
        await session.commit()
        logger.info(
            f"Pedido {associated_order} desassociado da nota "
            f"{tracking_model.id}; vínculo removido somente no banco local"
        )
        return {
            "success": True,
            "message": f"Pedido {associated_order} desassociado da nota",
        }

    await session.commit()
