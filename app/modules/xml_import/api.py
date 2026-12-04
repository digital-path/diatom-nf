import asyncio
import json
import re
from decimal import Decimal

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.xml_import_status import TipoAcao, XMLStatus
from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.modules.application_settings.service import ApplicationSettingsService

from app.modules.outbox.schemas.db_schema import OutboxEventCreate, OutBoxPayload
from app.modules.outbox.service import OutBoxService
from app.modules.outbox.repository import OutBoxEventRepository
from app.modules.reception.service import ReceptionService
from app.modules.tracking.schemas.domain import ValidacaoResponseSchema
from app.modules.tracking.schemas.respost import RecebidosRespostListSchema
from app.modules.tracking.service import (
    TrackingService,
    build_tracking_timeline,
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
from app.modules.xml_import.schemas.nfe_55_schema import ActionRequest, NFeSchema
from app.modules.xml_import.schemas.response_schema import (
    ItemAssociationResultSchema,
    ItemAssociationsUpdateSchema,
    PurchaseOrderItemsResponseSchema,
    PurchaseOrderItemSchema,
    PurchaseOrderOptionSchema,
    PurchaseOrdersPageSchema,
    ResponseSchema,
)
from app.modules.xml_import.service import (
    MatchResultService,
    XMLImportService,
    XMLMatcher,
)
from app.shared.deps.db import get_session
from app.shared.deps.http_client import get_x3_client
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
        except XmlAlreadyExistsException as e:
            logger.error(e)
            raise XMLInvalidException(str(e))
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
    except Exception as e:
        logger.error(e)
        return {
            "success": False,
            "message": str(e),
            "filename": file.filename,
            "metadata": json.loads(metadata) if metadata else metadata,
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
    return result.model_copy(
        update={"timeline": build_tracking_timeline(tracking, events)}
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
            matched_items = len(score.get("atribuicoes") or [])
            total_items = max(len(xml_items), len(score.get("itens") or []))
            compatibility_score = score["score"]
            match_status = (
                "compatible"
                if matcher and compatibility_score >= matcher.score_minimo
                and not score.get("linhas_incompativeis")
                else "divergent"
                if matched_items
                else "without_match"
            )
        else:
            matched_items = 0
            total_items = max(len(xml_items), 1)
            compatibility_score = None
            match_status = "not_calculated"
        ranked.append(
            PurchaseOrderOptionSchema(
                numero=order.pedido,
                data_pedido=order.data_recebimento,
                codigo_fornecedor=order.codigo_fornecedor,
                valor_total=order.valor,
                operacao_fiscal=order.operacao_fiscal,
                compatibility_score=compatibility_score,
                matched_items=matched_items,
                divergent_items=max(0, total_items - matched_items),
                match_status=match_status,
            )
        )
    ranked.sort(
        key=lambda item: (
            item.compatibility_score is not None,
            item.compatibility_score or Decimal(0),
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

    return PurchaseOrderItemsResponseSchema(
        numero_pedido=numero_pedido,
        codigo_fornecedor=order_summary.codigo_fornecedor,
        items=[_map_purchase_order_item(item) for item in order_items],
        suggestions=suggestions,
        saved_associations=saved_associations,
        ambiguous=ambiguous,
        issues=issues,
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
