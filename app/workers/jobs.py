import asyncio
from asyncio import sleep

import httpx
from sqlalchemy import select

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.pedido import TipoAssociacao, TipoPedido, YitfStatus
from app.core.enums.xml_import_status import ERPStatus, XMLStatus
from app.core.logging import logger
from app.modules.application_settings.service import ApplicationSettingsService
from app.modules.billing.integrations.x3.mapper import build_ypih_from_invoice
from app.modules.billing.service import BillingService
from app.modules.change.integrations.x3.mapper import (
    SageX3RunHandler,
    SageX3SOAPHandler,
    SageX3ValidateInvoiceHandler,
)
from app.modules.outbox.decorators import OutboxContext, outbox_job
from app.modules.outbox.schemas.db_schema import OutboxEventCreate, OutBoxPayload
from app.modules.purchase_order.divergence_engine import DivergenceEngine
from app.modules.purchase_order.model import PurchaseOrderModel
from app.modules.purchase_order.service import PurchaseOrderService
from app.modules.reception.integrations.x3.parser import extrair_messages_x3
from app.modules.reception.service import ReceptionService
from app.modules.xml_import.exceptions.exceptions import (
    DefinitiveIntegrationException,
    ModificationAnotherCursorException,
    OrderItemConfirmationException,
)
from app.modules.xml_import.integrations.x3.http.query import (
    get_order_by_cnpj_fornecedor,
    get_order_by_order_number,
)
from app.modules.xml_import.integrations.x3.mapper import (
    build_ypth_from_purchase_orders,
    map_purchase_order_to_x3_xml,
)
from app.modules.xml_import.integrations.x3.parser import (
    extrair_pthnum_e_impostos_por_poplin,
)
from app.modules.xml_import.model import ItemMatchResult
from app.modules.xml_import.service import (
    MatchResultService,
    XMLImportService,
    XMLMatcher,
)
from app.workers.event_types import OutboxEventType

from app.workers.helper import (
    match_xml_items_to_order,
    order_lines_total,
    process_item,
    reconcile_order_lines,
    reconcile_order_lines_detailed,
)
from app.workers.constants import ORDER_CONFIRMATION_DELAYS_SECONDS
from app.workers.schemas.match import MatchExtra
from app.workers.util import backoff_seconds
from app.shared.models.tracking import DocumentTrackingModel


def write_log(xml_request: str, xml_response: str):
    """
    Grava payloads de requisição e resposta X3 para diagnóstico local.

    Args:
        xml_request: XML enviado ao X3.
        xml_response: XML devolvido pelo X3.

    Efeitos colaterais:
        Sobrescreve os arquivos ``reception_request.xml`` e
        ``reception_response.xml`` no diretório atual.
    """
    with open("reception_request.xml", "w") as f:
        f.write(xml_request)
    with open("reception_response.xml", "w") as f:
        f.write(xml_response)


async def _build_matcher(session, client) -> XMLMatcher:
    """
    Cria um matcher com os CFOPs de uso e consumo lidos do banco.

    Args:
        session: Sessão usada para consultar a configuração.
        client: Cliente X3 usado pelo matcher.

    Returns:
        XMLMatcher: Matcher configurado para a execução atual.

    Observações:
        A configuração é consultada a cada job para que alterações feitas na
        tela não exijam reiniciar workers.
    """
    settings_service = ApplicationSettingsService(session=session)
    consumption_cfops = await settings_service.get_consumption_cfops()
    return XMLMatcher(
        client=client,
        embedding_service=None,
        consumption_cfops=consumption_cfops,
    )


def _expanded_order_line(line: int | None) -> int | None:
    """
    Converte a linha compactada do banco para o número POPLIN do X3.

    Args:
        line: Linha armazenada em ``ItemMatchResult``.

    Returns:
        int | None: Linha no formato usado pela resposta do X3.
    """
    if line is None:
        return None
    return int(line) * 1000 if int(line) < 1000 else int(line)


def _preparation_failures(results: list, items: list) -> list[dict]:
    """Associa cada falha de preparação ao item que a originou."""
    failures = []
    for item, result in zip(items, results, strict=True):
        if isinstance(result, ItemMatchResult):
            continue
        failures.append(
            {
                "item_id": getattr(item, "id", None),
                "description": getattr(item, "product_description", None),
                "ncm": getattr(item, "product_code", None),
                "error_type": (
                    result.__class__.__name__
                    if isinstance(result, Exception)
                    else "RetornoInesperado"
                ),
                "error": str(result) if isinstance(result, Exception) else repr(result),
            }
        )
    return failures


def _is_duplicate_invoice_key_error(errors: list[dict[str, str]]) -> bool:
    """Identifica a falha funcional de chave de NF-e já cadastrada."""
    return any(
        "chave de acesso" in error.get("message", "").lower()
        and (
            "já cadastrada" in error.get("message", "").lower()
            or "ja cadastrada" in error.get("message", "").lower()
        )
        for error in errors
    )


async def _reconcile_duplicate_reception(
    *,
    tracking_model,
    order: str,
    reception_service,
):
    """Confirma se uma recepção existente pertence à NF-e e ao pedido."""
    by_key = await reception_service.get_by_invoice_key(
        tracking_model.xml_import.chave_nfe
    )
    by_order = await reception_service.get_by_pohnum(pohnum=order)
    if (
        by_key
        and by_order
        and by_key.pthnum == by_order.pthnum
        and by_key.chave_nfe == tracking_model.xml_import.chave_nfe
        and by_key.numero_nfe == tracking_model.xml_import.numero_nfe
    ):
        return by_order
    return None


async def _schedule_receipt(event: OutboxContext, *, enqued_by: str) -> None:
    """Cria uma única recepção pendente para o tracking atual."""
    list_active = getattr(event.outbox_service, "list_active_by_tracking", None)
    active = (
        await list_active(
            tracking_id=event.tracking_model.id,
            event_types={OutboxEventType.RECEIPT_CREATED.value},
        )
        if callable(list_active)
        else []
    )
    if active:
        return
    await event.outbox_service.create(
        OutboxEventCreate(
            aggregate_type="tracking_model",
            aggregate_id=event.tracking_model.id,
            enqued_by=enqued_by,
            tracking_id=event.tracking_model.id,
            event_type=OutboxEventType.RECEIPT_CREATED,
            payload=OutBoxPayload(
                quotation_id=event.tracking_model.id,
                quotation_number=event.tracking_model.tracking_code,
            ),
        )
    )


async def _schedule_product_establishment(
    event: OutboxContext,
    *,
    xml_import_model,
    enqued_by: str,
) -> None:
    """Enfileira a garantia de YITF antes da recepção."""
    list_active = getattr(event.outbox_service, "list_active_by_tracking", None)
    active = (
        await list_active(
            tracking_id=event.tracking_model.id,
            event_types={OutboxEventType.ENSURE_PRODUCT_ESTABLISHMENT.value},
        )
        if callable(list_active)
        else []
    )
    if active:
        return
    await event.outbox_service.create(
        OutboxEventCreate(
            aggregate_type="xml_model",
            aggregate_id=xml_import_model.id,
            enqued_by=enqued_by,
            tracking_id=event.tracking_model.id,
            event_type=OutboxEventType.ENSURE_PRODUCT_ESTABLISHMENT,
            payload=OutBoxPayload(
                quotation_id=event.tracking_model.id,
                quotation_number=event.tracking_model.tracking_code,
            ),
        )
    )


async def _validate_purchase_order(
    *,
    event: OutboxContext,
    xml_import_model,
    order: str,
    operacao_fiscal: str | None,
    matcher: XMLMatcher,
    order_items: list[MatchExtra] | None = None,
    manual_assignments: dict[int, object] | None = None,
) -> None:
    """
    Associa globalmente os itens e valida o pedido selecionado.

    Args:
        event: Contexto do job com sessão, X3, tracking e Outbox.
        xml_import_model: Nota fiscal com itens.
        order: Número do pedido selecionado.
        operacao_fiscal: Operação fiscal do pedido.
        matcher: Matcher responsável pela atribuição exclusiva dos itens.
        order_items: Linhas já consultadas; evita nova chamada ao X3.
        manual_assignments: Mapa de linhas já salvas manualmente, quando
            completo. Nesse caso, substitui as sugestões automáticas.

    Returns:
        None.

    Efeitos colaterais:
        Consulta o X3 quando ``order_items`` não é fornecido, persiste o vínculo
        do pedido e dos itens, atualiza status e pode criar evento de recepção.

    Observações:
        A associação usa a matriz global XML × X3. Diferenças de descrição,
        código ou CFOP não são critérios obrigatórios. Se as linhas não forem
        associadas com segurança, o fluxo para em seleção manual.
    """
    session = event.session
    tracking_model = event.tracking_model
    purchase_order_service = PurchaseOrderService(
        session=session, client=event.x3_client
    )
    match_result_service = MatchResultService(session=session)
    engine = DivergenceEngine()

    logger.info(f"Validando pedido {order} | Operação fiscal: {operacao_fiscal}")
    results = (
        order_items
        if order_items is not None
        else await matcher.match_itens({"pedido": order})
    )
    ordered_results = sorted(results or [], key=lambda row: row.linha or 0)
    classify_association = getattr(matcher, "classificar_uso_consumo", None)
    tipo_associacao = (
        classify_association(ordered_results)
        if callable(classify_association)
        else TipoAssociacao.CONVENCIONAL
    )

    if tipo_associacao == TipoAssociacao.USO_CONSUMO:
        tracking_model.status = FiscalDocumentStatus.ORDER_FOUND
        xml_import_model.status = XMLStatus.PENDENTE
        await purchase_order_service.save_purchase_order(
            purchase_order_data=order,
            tracking_id=tracking_model.id,
            was_created=False,
            operacao_fiscal=operacao_fiscal,
            tipo_associacao=TipoAssociacao.USO_CONSUMO,
        )
        tracking_model.message = (
            "Pedido de uso e consumo identificado. A composição será "
            "atualizada com os itens reais da nota antes do YITF."
        )
        session.add(tracking_model)
        session.add(xml_import_model)
        await event.outbox_service.create(
            OutboxEventCreate(
                aggregate_type="tracking_model",
                aggregate_id=tracking_model.id,
                enqued_by="validate_purchase_order_uso_consumo",
                tracking_id=tracking_model.id,
                event_type=OutboxEventType.UPDATE_ORDER,
                payload=OutBoxPayload(
                    quotation_id=tracking_model.id,
                    quotation_number=tracking_model.tracking_code,
                    purchase_order=order,
                    operacao_fiscal=operacao_fiscal,
                ),
            )
        )
        logger.info(
            f"Pedido {order} de uso e consumo encaminhado para update_order "
            "sem exigir associação individual XML x X3"
        )
        return

    if manual_assignments is not None:
        item_assignments = manual_assignments
        assignment_issues = []
    else:
        item_assignments, assignment_issues = match_xml_items_to_order(
            ordered_results,
            xml_import_model.items,
            matcher,
        )

    if assignment_issues or len(item_assignments) != len(xml_import_model.items):
        tracking_model.status = FiscalDocumentStatus.ORDER_SELECTION_PENDING
        xml_import_model.status = XMLStatus.PENDENTE
        tracking_model.message = (
            "As linhas do pedido não puderam ser associadas sem ambiguidade. "
            "Revise manualmente a correspondência."
        )
        logger.warning(
            f"Pedido {order}: associação de linhas requer revisão manual. "
            f"Problemas={assignment_issues} "
            f"associadas={len(item_assignments)}/"
            f"{len(xml_import_model.items)}"
        )
        session.add(tracking_model)
        session.add(xml_import_model)
        return

    tracking_model.status = FiscalDocumentStatus.ORDER_FOUND
    xml_import_model.status = XMLStatus.VALIDADO
    await purchase_order_service.save_purchase_order(
        purchase_order_data=order,
        tracking_id=tracking_model.id,
        was_created=False,
        operacao_fiscal=operacao_fiscal,
        tipo_associacao=tipo_associacao,
    )
    logger.info(
        f"Pedido {order} classificado como {tipo_associacao.value} "
        f"pelos CFOPs das linhas do X3"
    )

    match_found = False
    all_rule_results = []

    for index, result in enumerate(ordered_results):
        item = item_assignments.get(index)

        if item is None:
            logger.warning(
                f"Nenhum item do XML {xml_import_model.id} encontrado "
                f"para o item ERP {result.item_referencia}"
            )
            continue

        match_found = True

        value_result = engine.evaluate_valor(result, item)
        qty_result = engine.evaluate_quantidade(result, item)
        results_eval = [value_result, qty_result]
        all_rule_results.extend(results_eval)

        for rule_result in results_eval:
            if rule_result.equal:
                continue

            log_msg = (
                f"{rule_result.tipo.value.upper()} | Item {item.id} "
                f"do XML {xml_import_model.id} | {rule_result.message} | "
                f"ERP: {getattr(result, rule_result.tipo.value, None)} vs "
                f"XML: {getattr(item, rule_result.tipo.value, None)}"
            )

            if rule_result.severity.name == "CRITICAL":
                logger.error(log_msg)
            elif rule_result.severity.name == "WARNING":
                logger.warning(log_msg)
            else:
                logger.info(log_msg)

            result.status = ERPStatus[rule_result.status]

        existing_match = getattr(item, "match_result", None)
        same_item = (
            existing_match is not None
            and existing_match.item_referencia == result.item_referencia
        )
        result.yitf_status = (
            YitfStatus.DONE
            if same_item
            and getattr(existing_match, "yitf_status", None) == YitfStatus.DONE
            else YitfStatus.PENDING
            if tipo_associacao == TipoAssociacao.USO_CONSUMO
            else YitfStatus.NOT_REQUIRED
        )
        await match_result_service.save_match_result(item_id=item.id, data=result)

    has_critical = any(
        rule_result.severity.name == "CRITICAL" for rule_result in all_rule_results
    )
    if not has_critical:
        if tipo_associacao == TipoAssociacao.USO_CONSUMO:
            await _schedule_product_establishment(
                event,
                xml_import_model=xml_import_model,
                enqued_by="validate_purchase_order",
            )
        else:
            await _schedule_receipt(event, enqued_by="validate_purchase_order")
    elif any("necessita aprovação" in result.message for result in all_rule_results):
        xml_import_model.status = XMLStatus.PENDENTE_AVALIACAO
    else:
        xml_import_model.status = XMLStatus.DIVERGENTE

    if not match_found:
        logger.warning(
            f"Nenhum item do XML {xml_import_model.id} bateu com o pedido {order}"
        )

    session.add(tracking_model)
    session.add(xml_import_model)


@outbox_job(backoff_seconds=backoff_seconds)
async def find_purchase_order(event: OutboxContext) -> None:
    """
    Pesquisa e classifica pedidos candidatos para uma nota importada.

    Args:
        event: Contexto do evento de pesquisa.

    Returns:
        None.

    Efeitos colaterais:
        Atualiza status, marca a pesquisa como em andamento, consulta o X3,
        valida pedido/itens e enfileira os próximos eventos.

    Observações:
        Pedidos com CFOP de uso e consumo nas linhas são enviados para seleção
        manual. Um bloqueio persistente impede que uma desassociação manual seja
        desfeita por uma nova execução automática.
    """

    evento = event.event
    logger.info(f"A função find_purchase_order foi chamada para o evento {evento.id}")

    session = event.session
    client = event.x3_client

    xml_import_service = XMLImportService(session=session, client=client)
    purchase_order_service = PurchaseOrderService(session=session, client=client)

    xml_import_model = await xml_import_service.find_outbox_by_id(
        id=evento.aggregate_id
    )
    tracking_model = event.tracking_model

    if getattr(tracking_model, "automatic_order_match_blocked", False):
        if (
            tracking_model.purchase_order
            or tracking_model.status == FiscalDocumentStatus.ORDER_READY
        ):
            logger.info(
                f"Nota {xml_import_model.id}: associação automática bloqueada, "
                "mas já existe seleção manual em andamento"
            )
            return
        tracking_model.status = FiscalDocumentStatus.ORDER_SELECTION_PENDING
        tracking_model.message = (
            "A associação automática está bloqueada. Selecione manualmente "
            "o pedido correto."
        )
        xml_import_model.status = XMLStatus.PENDENTE
        session.add(tracking_model)
        session.add(xml_import_model)
        logger.info(
            f"Nota {xml_import_model.id}: associação automática bloqueada "
            "persistentemente"
        )
        return

    matcher = await _build_matcher(session=session, client=client)
    await xml_import_service.ensure_estabelecimento(xml_import_model)
    await xml_import_service.ensure_supplier(xml_import_model)
    tracking_model.status = FiscalDocumentStatus.ORDER_SEARCHING
    xml_import_model.status = XMLStatus.PROCESSANDO
    session.add(tracking_model)
    session.add(xml_import_model)
    await session.commit()

    orders = await get_order_by_cnpj_fornecedor(
        xml_import_model.cnpj_emissor, client=client
    )

    resultado = await matcher.match(xml_import_model, orders or [])
    if resultado and resultado["tipo"] == TipoPedido.UNICO:
        logger.info("Pedido encontrado")
        await _validate_purchase_order(
            event=event,
            xml_import_model=xml_import_model,
            order=resultado["pedido"].pedido,
            operacao_fiscal=resultado["pedido"].operacao_fiscal,
            matcher=matcher,
        )

    elif resultado and resultado["tipo"] == TipoPedido.GENERICO:
        tracking_model.status = FiscalDocumentStatus.ORDER_FOUND
        order = resultado["pedido"].pedido
        operacao_fiscal = resultado["pedido"].operacao_fiscal
        xml_import_model.status = XMLStatus.VALIDADO
        await purchase_order_service.save_purchase_order(
            purchase_order_data=order,
            tracking_id=tracking_model.id,
            was_created=False,
            operacao_fiscal=operacao_fiscal,
            tipo_associacao=resultado.get(
                "modo_associacao", TipoAssociacao.CONVENCIONAL
            ),
        )

        send_reception_event = OutboxEventCreate(
            aggregate_type="tracking_model",
            aggregate_id=event.tracking_model.id,
            enqued_by="find_purchase_order",
            tracking_id=event.tracking_model.id,
            event_type=OutboxEventType.UPDATE_ORDER,
            payload=OutBoxPayload(
                quotation_id=event.tracking_model.id,
                quotation_number=event.tracking_model.tracking_code,
            ),
        )
        await event.outbox_service.create(send_reception_event)

    elif resultado and (
        resultado.get("modo_associacao") == TipoAssociacao.USO_CONSUMO
        or orders
    ) and resultado["tipo"] in {
        TipoPedido.DUVIDA,
        TipoPedido.NAO_ENCONTRADO,
    }:
        tracking_model.status = FiscalDocumentStatus.ORDER_SELECTION_PENDING
        xml_import_model.status = XMLStatus.PENDENTE
        motivo = resultado.get("motivo")
        if motivo == "PEDIDO_USO_CONSUMO_SELECAO_MANUAL":
            tracking_model.message = (
                "Um ou mais pedidos possuem CFOP de uso e consumo nas linhas "
                "do ERP. Selecione manualmente o pedido correto."
            )
        else:
            tracking_model.message = (
                "Não foi possível identificar um único pedido com segurança. "
                "Selecione manualmente um pedido do fornecedor."
            )
        logger.warning(
            f"Nota {xml_import_model.id} aguardando seleção manual: "
            f"{motivo} "
            f"(confiança={resultado.get('confianca')}, "
            f"margem={resultado.get('margem')})"
        )

    else:
        tracking_model.status = FiscalDocumentStatus.ORDER_NOT_FOUND
        xml_import_model.status = XMLStatus.DIVERGENTE
        tracking_model.message = (
            "Nenhum pedido compatível foi encontrado. Selecione um pedido "
            "existente ou crie um novo pedido com os itens do XML."
        )
    session.add(tracking_model)
    session.add(xml_import_model)


@outbox_job(backoff_seconds=backoff_seconds)
async def validate_selected_purchase_order(event: OutboxContext) -> None:
    """
    Valida o pedido escolhido manualmente pelo usuário.

    Args:
        event: Contexto com payload contendo ``purchase_order`` e operação
            fiscal.

    Returns:
        None.

    Efeitos colaterais:
        Consulta itens no X3 e delega a validação, que pode persistir vínculos e
        enfileirar recepção.

    Observações:
        Antes da validação, confirma que todas as linhas pertencem ao fornecedor
        da nota. Reutiliza as linhas consultadas para evitar duplicidade de I/O.
    """
    evento = event.event
    session = event.session
    client = event.x3_client
    tracking_model = event.tracking_model

    logger.info(f"Validando pedido selecionado para o evento {evento.id}")

    xml_import_service = XMLImportService(session=session, client=client)
    xml_import_model = await xml_import_service.find_outbox_by_id(
        id=evento.aggregate_id
    )
    payload = evento.payload or {}
    order = payload.get("purchase_order")
    operacao_fiscal = payload.get("operacao_fiscal")

    if not xml_import_model or not order:
        raise ValueError("Evento de seleção manual sem XML ou pedido")

    order_items = await get_order_by_order_number(order, client=client)
    supplier_codes = {
        item.codigo_fornecedor for item in order_items or [] if item.codigo_fornecedor
    }
    if not supplier_codes or supplier_codes != {xml_import_model.codigo_fornecedor}:
        tracking_model.status = FiscalDocumentStatus.ORDER_SELECTION_PENDING
        tracking_model.message = (
            f"O pedido {order} não pôde ser confirmado como pertencente "
            "ao fornecedor da nota. Selecione outro pedido."
        )
        session.add(tracking_model)
        logger.warning(tracking_model.message)
        return

    matcher = await _build_matcher(session=session, client=client)
    match_result_service = MatchResultService(session=session, client=client)
    saved = await match_result_service.list_by_xml_import(xml_import_model.id)
    saved_by_line = {
        _expanded_order_line(item.linha): item.item
        for item in saved
        if item.linha is not None and item.item is not None
    }
    ordered_order_items = sorted(order_items or [], key=lambda item: item.linha or 0)
    manual_assignments = {}
    for order_index, order_item in enumerate(ordered_order_items):
        matched_item = saved_by_line.get(int(order_item.linha))
        if matched_item is not None:
            manual_assignments[order_index] = matched_item
    if len(manual_assignments) != len(xml_import_model.items):
        manual_assignments = None

    await _validate_purchase_order(
        event=event,
        xml_import_model=xml_import_model,
        order=order,
        operacao_fiscal=operacao_fiscal,
        matcher=matcher,
        order_items=order_items,
        manual_assignments=manual_assignments,
    )


@outbox_job(backoff_seconds=backoff_seconds)
async def ensure_product_establishment(event: OutboxContext) -> None:
    """
    Garante que todos os artigos de uso e consumo estejam no estabelecimento.

    A classificação é recalculada pelas linhas atuais do pedido no X3. Somente
    depois que todos os artigos estiverem confirmados o job enfileira a
    recepção. ITMREFs repetidos são agrupados para evitar chamadas duplicadas.
    """
    session = event.session
    client = event.x3_client
    tracking_model = event.tracking_model
    xml_import_service = XMLImportService(session=session, client=client)
    purchase_order_service = PurchaseOrderService(session=session, client=client)
    match_result_service = MatchResultService(session=session, client=client)

    xml_import_model = await xml_import_service.find_outbox_by_id(
        id=event.event.aggregate_id
    )
    if not xml_import_model:
        xml_import_model = await xml_import_service.find_by_tracking_id(
            tracking_model.id
        )
    if not xml_import_model or not tracking_model.purchase_order:
        raise ValueError(
            "A preparação do YITF exige nota e pedido de compra vinculados"
        )

    matcher = await _build_matcher(session=session, client=client)
    order_lines = await matcher.match_itens(
        {"pedido": tracking_model.purchase_order.order}
    )
    tipo_associacao = matcher.classificar_uso_consumo(order_lines or [])
    tracking_model.purchase_order.tipo_associacao = tipo_associacao

    match_results = await match_result_service.list_by_xml_import(xml_import_model.id)
    if len(match_results) != len(xml_import_model.items):
        raise ValueError(
            "Não há associação local de todos os itens para validar o YITF"
        )

    if tipo_associacao == TipoAssociacao.CONVENCIONAL:
        await match_result_service.update_yitf_status(
            item_ids=[item.item_id for item in match_results],
            status=YitfStatus.NOT_REQUIRED,
        )
        await _schedule_receipt(
            event,
            enqued_by="ensure_product_establishment_conventional",
        )
        session.add(tracking_model)
        return

    estabelecimento = await xml_import_service.ensure_estabelecimento(
        xml_import_model
    )
    grouped_items: dict[str, list] = {}
    for item in match_results:
        itmref = str(item.item_referencia or "").strip()
        if not itmref:
            raise ValueError(
                f"O item XML {item.item_id} não possui ITMREF para executar o YITF"
            )
        grouped_items.setdefault(itmref, []).append(item)

    for itmref, item_group in grouped_items.items():
        if all(item.yitf_status == YitfStatus.DONE for item in item_group):
            continue

        item_ids = [item.item_id for item in item_group]
        await match_result_service.update_yitf_status(
            item_ids=item_ids,
            status=YitfStatus.PROCESSING,
        )
        await session.commit()
        try:
            await purchase_order_service.ensure_product_in_establishment(
                itmref=itmref,
                estabelecimento=estabelecimento,
                product_description=item_group[0].nome,
            )
        except Exception as exc:
            await match_result_service.update_yitf_status(
                item_ids=item_ids,
                status=YitfStatus.ERROR,
                error=str(exc),
            )
            await session.commit()
            raise

        await match_result_service.update_yitf_status(
            item_ids=item_ids,
            status=YitfStatus.DONE,
        )

    await _schedule_receipt(event, enqued_by="ensure_product_establishment")
    session.add(tracking_model)


@outbox_job(backoff_seconds=backoff_seconds)
async def receipt_created(event: OutboxContext) -> None:
    """
    Cria ou localiza a recepção de um pedido no X3.

    Args:
        event: Contexto do evento de recepção.

    Returns:
        None.

    Efeitos colaterais:
        Consulta e cria recepção no X3, atualiza linhas fiscais locais, status e
        próximo evento do Outbox.

    Observações:
        Antes de qualquer alteração, relê o estado com bloqueio de linha. Se a
        associação foi removida ou o fluxo avançou, a recepção não continua.
    """
    logger.info(f"A função receipt_created foi chamada para o evento {event.event.id}")
    session = event.session
    client = event.x3_client

    tracking_model = event.tracking_model

    await sleep(2)

    current_state = (
        await session.execute(
            select(
                DocumentTrackingModel.status,
                DocumentTrackingModel.automatic_order_match_blocked,
            )
            .where(DocumentTrackingModel.id == tracking_model.id)
            .with_for_update()
        )
    ).one_or_none()
    purchase_order_id = await session.scalar(
        select(PurchaseOrderModel.id).where(
            PurchaseOrderModel.tracking_id == tracking_model.id
        )
    )
    allowed_receipt_statuses = {
        FiscalDocumentStatus.ORDER_FOUND,
        FiscalDocumentStatus.ORDER_CREATED,
        FiscalDocumentStatus.RECEPTION_PENDING,
    }
    if (
        not current_state
        or current_state.status not in allowed_receipt_statuses
        or not purchase_order_id
    ):
        logger.warning(
            f"Recepção da nota {tracking_model.id} cancelada: associação "
            f"alterada ou processamento já avançou "
            f"(status={getattr(current_state, 'status', None)})"
        )
        return

    purchase_order = tracking_model.purchase_order
    if purchase_order.tipo_associacao == TipoAssociacao.USO_CONSUMO:
        match_results = await MatchResultService(session=session).list_by_xml_import(
            tracking_model.xml_import.id
        )
        pending_yitf = [
            item
            for item in match_results
            if item.yitf_status != YitfStatus.DONE
        ]
        if (
            not match_results
            or len(match_results) != len(tracking_model.xml_import.items)
            or pending_yitf
        ):
            await _schedule_product_establishment(
                event,
                xml_import_model=tracking_model.xml_import,
                enqued_by="receipt_yitf_guard",
            )
            tracking_model.message = (
                "A recepção aguarda a confirmação do YITF para "
                f"{len(pending_yitf)} item(ns)."
            )
            session.add(tracking_model)
            logger.warning(
                f"Recepção da nota {tracking_model.id} bloqueada: "
                f"YITF pendente para {len(pending_yitf)} item(ns)"
            )
            return

    tracking_model.status = FiscalDocumentStatus.RECEPTION_PROCESSING
    session.add(tracking_model)
    await session.commit()

    order = tracking_model.purchase_order.order

    xml_import_service = XMLImportService(session=session, client=client)
    reception_service = ReceptionService(session=session, client=client)

    logger.info("Buscando a Recepção")
    pthnum = None
    reception = None

    for _ in range(50):
        reception = await reception_service.get_by_pohnum(pohnum=order)
        if reception:
            reception_for_invoice = await reception_service.get_by_invoice_key(
                tracking_model.xml_import.chave_nfe
            )
            if (
                reception_for_invoice
                and reception_for_invoice.pthnum == reception.pthnum
                and reception_for_invoice.chave_nfe
                == tracking_model.xml_import.chave_nfe
            ):
                logger.success("Recepção correspondente encontrada")
                await reception_service.create_reception(
                    tracking_id=event.tracking_model.id,
                    reception_code=reception.pthnum,
                )
                break
            reception = None

        logger.info("Criando o objeto xml")
        xml_object = build_ypth_from_purchase_orders(
            items=event.tracking_model.xml_import.items,
            xml_import=event.tracking_model.xml_import,
            purchase_order=event.tracking_model.purchase_order,
            codpf=event.tracking_model.purchase_order.operacao_fiscal,
            estabelecimento=event.tracking_model.xml_import.estabelecimento,
        )

        xml = map_purchase_order_to_x3_xml(xml_object, public_name="YPTH")
        logger.info("Enviando o xml para a X3")
        x3_response = await xml_import_service.create_receipt_in_x3(xml)
        write_log(xml, x3_response.text)
        logger.debug("Salvando o xml da resposta da X3")
        pthnum = extrair_pthnum_e_impostos_por_poplin(x3_response.text)
        if not pthnum:
            erros = extrair_messages_x3(x3_response.text)
            logger.error(f"Erro ao criar a Recepção: {erros}")
            duplicate_key_error = _is_duplicate_invoice_key_error(erros)
            if duplicate_key_error:
                by_order = await _reconcile_duplicate_reception(
                    tracking_model=tracking_model,
                    order=order,
                    reception_service=reception_service,
                )
                if by_order:
                    logger.warning(
                        f"Recepção {by_order.pthnum} já existente reconciliada "
                        f"para a nota {tracking_model.id}"
                    )
                    await reception_service.create_reception(
                        tracking_id=tracking_model.id,
                        reception_code=by_order.pthnum,
                    )
                    reception = by_order
                    break

                raise DefinitiveIntegrationException(
                    "Não foi possível concluir a recepção no Sage X3. "
                    "O Sage X3 informou que a chave de acesso desta NF-e já "
                    "está cadastrada. A operação não pôde ser concluída "
                    "automaticamente. Entre em contato com o suporte da OTTech, "
                    f"informando a nota {tracking_model.xml_import.numero_nfe} "
                    f"e a chave {tracking_model.xml_import.chave_nfe}."
                )
            continua = False
            for erro in erros:
                if "Modificação" in erro["message"]:
                    continua = True
            if not continua:
                raise DefinitiveIntegrationException(
                    f"Não foi possível concluir a recepção no Sage X3. "
                    f"Mensagem do ERP: {erros}"
                )
            await sleep(5)
            continue
        row_update = await xml_import_service.update_lines(
            invoice_id=event.tracking_model.xml_import.id,
            lines=pthnum["linhas"],
        )
        logger.info(f"Linhas atualizadas: {row_update}")

        logger.info(f"PTHNUM atualizado: {pthnum['pthnum']}")

        if pthnum:
            logger.info("Recepção criada")

    if not pthnum and not reception:
        raise Exception("Nao foi possivel criar a Recepcao")

    if tracking_model.credit_card_payment:
        tracking_model.status = FiscalDocumentStatus.PROCESS_COMPLETED
        tracking_model.xml_import.status = XMLStatus.VALIDADO
        session.add(tracking_model)
        return

    event.tracking_model.status = FiscalDocumentStatus.RECEPTION_DONE

    session.add(event.tracking_model)

    send_reception_event = OutboxEventCreate(
        aggregate_type="tracking_model",
        aggregate_id=event.tracking_model.id,
        enqued_by="receipt_created",
        tracking_id=event.tracking_model.id,
        event_type=OutboxEventType.BILLING_CREATED,
        payload=OutBoxPayload(
            quotation_id=event.tracking_model.id,
            quotation_number=event.tracking_model.tracking_code,
        ),
    )
    await event.outbox_service.create(send_reception_event)


@outbox_job(backoff_seconds=backoff_seconds)
async def create_product(event: OutboxContext) -> None:
    """Cria os produtos para o X3

    Arguments:
        event -- _description_
    """

    evento = event.event
    logger.info(f"A função create_product foi chamada para o evento {evento.id}")

    session = event.session
    client = event.x3_client
    xml_import_service = XMLImportService(session=session, client=client)
    purchase_order_service = PurchaseOrderService(session=session, client=client)
    match_result_service = MatchResultService(session=session, client=client)

    xml_import_model = await xml_import_service.find_by_tracking_id(evento.tracking_id)
    items = xml_import_model.items
    tracking_model = event.tracking_model
    produtos = []

    operacao_fiscal = "133" if xml_import_model.same_uf else "192"

    extra = MatchExtra(
        codigo_fiscal=operacao_fiscal,
        variacao_codigo_fiscal=None,
        codigo_tributario_icms=None,
        codigo_tributario_pis=None,
        codigo_tributario_cofins=None,
        origem_icms=None,
        codigo_tributario_ipi=None,
    )
    tipo_associacao = getattr(
        getattr(tracking_model, "purchase_order", None),
        "tipo_associacao",
        TipoAssociacao.CONVENCIONAL,
    )

    tasks = [
        process_item(
            item,
            purchase_order_service,
            match_result_service,
            extra=extra,
            tipo_associacao=tipo_associacao,
            estabelecimento=getattr(xml_import_model, "estabelecimento", None),
        )
        for item in items
    ]

    results = await asyncio.gather(*tasks, return_exceptions=True)
    produtos = [r for r in results if isinstance(r, ItemMatchResult)]
    failures = _preparation_failures(results, items)
    if failures or len(produtos) != len(items):
        logger.error(
            f"Falha ao preparar produtos da nota {xml_import_model.id}: "
            f"resultados={len(produtos)}/{len(items)} falhas={failures}"
        )
        raise RuntimeError(
            "Não foi possível criar ou localizar todos os produtos da nota. "
            f"Itens com falha: {[failure['item_id'] for failure in failures]}"
        )
    session.add_all(produtos)

    send_reception_event = OutboxEventCreate(
        aggregate_type="tracking_model",
        aggregate_id=event.tracking_model.id,
        enqued_by="create_product",
        tracking_id=event.tracking_model.id,
        event_type=OutboxEventType.ORDER_CREATED,
        payload=OutBoxPayload(
            quotation_id=event.tracking_model.id,
            quotation_number=event.tracking_model.tracking_code,
        ),
    )
    event.tracking_model.status = FiscalDocumentStatus.PRODUCT_CREATE

    session.add(event.tracking_model)
    await event.outbox_service.create(send_reception_event)
    await session.commit()


@outbox_job(backoff_seconds=backoff_seconds)
async def order_created(event: OutboxContext) -> None:
    """
    Cria um pedido de compra quando nenhum pedido existente foi associado.

    Args:
        event: Contexto do evento de criação.

    Returns:
        None.

    Efeitos colaterais:
        Cria pedido no X3, persiste vínculo e linhas locais e enfileira recepção.
    """
    evento = event.event
    logger.info(f"A função order_created foi chamada para o evento {evento.id}")

    session = event.session
    client = event.x3_client
    tracking_model = event.tracking_model
    xml_import_service = XMLImportService(session=session, client=client)
    purchase_order_service = PurchaseOrderService(session=session, client=client)

    xml_import_model = await xml_import_service.find_by_tracking_id(evento.tracking_id)
    if tracking_model.purchase_order and tracking_model.purchase_order.was_created:
        active = await event.outbox_service.list_active_by_tracking(
            tracking_id=tracking_model.id,
            event_types={
                OutboxEventType.RECEIPT_CREATED.value,
                OutboxEventType.BILLING_CREATED.value,
            },
        )
        if not active:
            await event.outbox_service.create(
                OutboxEventCreate(
                    aggregate_type="tracking_model",
                    aggregate_id=tracking_model.id,
                    enqued_by="order_created_recovery",
                    tracking_id=tracking_model.id,
                    event_type=OutboxEventType.RECEIPT_CREATED,
                    payload=OutBoxPayload(
                        quotation_id=tracking_model.id,
                        quotation_number=tracking_model.tracking_code,
                    ),
                )
            )
            tracking_model.status = FiscalDocumentStatus.ORDER_CREATED
            session.add(tracking_model)
            await session.commit()
        logger.info(
            f"Pedido {tracking_model.purchase_order.order} já existe; "
            "recepção garantida e pedido não será duplicado"
        )
        return

    items = xml_import_model.items
    operacao_fiscal = "133" if xml_import_model.same_uf else "192"
    order, itens = await purchase_order_service.create_order(
        items,
        xml_import_model.codigo_fornecedor,
        operacao_fiscal=operacao_fiscal,
        estabelecimento=xml_import_model.estabelecimento,
    )
    if not order:
        raise RuntimeError("O X3 não retornou o número do pedido criado")

    await purchase_order_service.save_purchase_order(
        purchase_order_data=order,
        tracking_id=tracking_model.id,
        was_created=True,
        operacao_fiscal=operacao_fiscal,
    )
    await purchase_order_service.update_lines(
        xml_import_id=xml_import_model.id,
        lines=itens,
    )
    send_reception_event = OutboxEventCreate(
        aggregate_type="tracking_model",
        aggregate_id=event.tracking_model.id,
        enqued_by="order_created",
        tracking_id=event.tracking_model.id,
        event_type=OutboxEventType.RECEIPT_CREATED,
        payload=OutBoxPayload(
            quotation_id=event.tracking_model.id,
            quotation_number=event.tracking_model.tracking_code,
        ),
    )
    event.tracking_model.status = FiscalDocumentStatus.ORDER_CREATED

    xml_import_model.status = XMLStatus.VALIDADO

    session.add(event.tracking_model)
    await event.outbox_service.create(send_reception_event)
    await session.commit()


@outbox_job(backoff_seconds=backoff_seconds)
async def billing_created(event: OutboxContext) -> None:
    """
    Cria ou localiza o faturamento e aciona a validação fiscal no Sage IVA.

    Args:
        event: Contexto do evento de faturamento.

    Returns:
        None.

    Efeitos colaterais:
        Consulta/cria faturamento no X3, persiste dados locais, atualiza status e
        envia comando ao Sage IVA.
    """
    evento = event.event

    logger.info(f"A função billing_created foi chamada para o evento {evento.id}")

    session = event.session
    client = event.x3_client
    tracking_model = event.tracking_model

    billing_service = BillingService(
        session=session,
        client=client,
    )

    sage_iva = SageX3ValidateInvoiceHandler(client=client)
    tracking_model.status = FiscalDocumentStatus.BILLING_PROCESSING
    session.add(tracking_model)
    await session.commit()

    faturamento = await billing_service.verify_billing(
        reception_code=tracking_model.reception.reception_code
    )

    billing_exists = hasattr(
        tracking_model.billing,
        "numero_faturamento",
    )

    # ---------------------------------------------------------
    # Já existe no banco local
    # ---------------------------------------------------------
    if billing_exists:
        logger.info("Faturamento já associado ao tracking")

        faturamento = tracking_model.billing.numero_faturamento

    # ---------------------------------------------------------
    # Existe no X3 mas não localmente
    # ---------------------------------------------------------
    elif faturamento:
        logger.info("Faturamento encontrado no X3, salvando localmente")

        await billing_service.save_billing(
            tracking_id=tracking_model.id,
            numero_faturamento=faturamento,
        )

    # ---------------------------------------------------------
    # Precisa criar
    # ---------------------------------------------------------
    else:
        logger.info("Criando faturamento")

        xml_object = build_ypih_from_invoice(
            invoice=tracking_model.xml_import,
            items=tracking_model.xml_import.items,
            codigo_recepcao=tracking_model.reception.reception_code,
            estabelecimento=tracking_model.xml_import.estabelecimento,
            codigo_operacao=tracking_model.purchase_order.operacao_fiscal,
        )

        xml = map_purchase_order_to_x3_xml(
            xml_object,
            public_name="YPIH",
        )

        faturamento = await billing_service.create_billing(xml)

        if not faturamento:
            logger.error("Failed to create billing")
            raise Exception("Failed to create billing")

        await billing_service.save_billing(
            tracking_id=tracking_model.id,
            numero_faturamento=faturamento,
        )
        await session.commit()

    # ---------------------------------------------------------
    # Sempre envia Sage IVA
    # ---------------------------------------------------------
    sage_iva.set_field("FATCOMPRA", faturamento)

    await sage_iva.send_request()
    tracking_model.status = FiscalDocumentStatus.PROCESS_COMPLETED
    session.add(tracking_model)
    await session.commit()


def _expected_line_diagnostic(item) -> dict:
    """Serializa uma linha esperada para diagnóstico de confirmação."""
    return {
        "xml_item_id": getattr(item, "item_id", None),
        "description": getattr(item, "nome", None),
        "itmref": getattr(item, "item_referencia", None),
        "quantity": str(getattr(item, "quantidade", None)),
        "unit_price": str(getattr(item, "valor_unitario", None)),
        "line_total": str(
            order_lines_total([item])
            if getattr(item, "quantidade", None) is not None
            and getattr(item, "valor_unitario", None) is not None
            else None
        ),
    }


def _returned_line_diagnostic(item) -> dict:
    """Serializa uma linha retornada pelo X3 para diagnóstico."""
    return {
        "poplin": getattr(item, "linha", None),
        "itmref": getattr(item, "item_referencia", None),
        "quantity": str(getattr(item, "quantidade", None)),
        "unit_price": str(getattr(item, "valor_unitario", None)),
        "line_total": str(
            order_lines_total([item])
            if getattr(item, "quantidade", None) is not None
            and getattr(item, "valor_unitario", None) is not None
            else None
        ),
    }


def _confirmation_message(
    *,
    xml_import_model,
    order: str,
    expected_items: list,
    confirmed_count: int,
    diagnostics: list[dict],
) -> str:
    """Cria uma mensagem curta para a exceção de confirmação."""
    first = diagnostics[0] if diagnostics else {}
    first_expected = (
        expected_items[first["expected_index"]]
        if first and first.get("expected_index") is not None
        else None
    )
    detail = (
        f" Item ITMREF={first.get('itmref')} motivo={first.get('reason')}."
        if first
        else ""
    )
    description = (
        f" Descrição={getattr(first_expected, 'nome', None)!r}."
        if first_expected
        else ""
    )
    return (
        "Falha ao confirmar a composição do pedido no Sage X3. "
        f"NF={getattr(xml_import_model, 'numero_nfe', None)} Pedido={order}. "
        f"Itens esperados={len(expected_items)} "
        f"confirmados={confirmed_count}.{detail}{description}"
    )


async def _confirm_order_composition(
    *,
    matcher,
    order: str,
    expected_items: list,
    xml_import_model,
    soap_status=None,
    soap_messages: list[str] | None = None,
):
    """
    Aguarda a composição ficar visível no X3 com tentativas limitadas.

    A inclusão não é repetida aqui. Cada tentativa apenas consulta e reconcilia
    o estado atual. Em falha de consulta, preserva a exceção original.
    """
    query_errors = []
    query_exception = None
    diagnostics = []
    current_items = []
    assignments = {}

    for attempt, delay in enumerate((0, *ORDER_CONFIRMATION_DELAYS_SECONDS), start=1):
        if delay:
            await sleep(delay)
        try:
            current_items = await matcher.match_itens({"pedido": order}) or []
            query_exception = None
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as exc:
            query_exception = exc
            query_errors.append(
                {
                    "attempt": attempt,
                    "category": (
                        "communication"
                        if isinstance(exc, httpx.HTTPError)
                        else "invalid_response"
                    ),
                    "error_type": exc.__class__.__name__,
                    "error": str(exc),
                }
            )
            logger.warning(
                "Falha de comunicação ao confirmar itens | nota={} nf={} "
                "pedido={} tentativa={} erro={}: {}".format(
                    xml_import_model.id,
                    getattr(xml_import_model, "numero_nfe", None),
                    order,
                    attempt,
                    exc.__class__.__name__,
                    exc,
                )
            )
            continue

        assignments, unmatched, diagnostics = reconcile_order_lines_detailed(
            expected_items,
            current_items,
        )
        diagnostic = {
            "xml_import_id": xml_import_model.id,
            "numero_nfe": getattr(xml_import_model, "numero_nfe", None),
            "order": order,
            "stage": "confirmacao_itens",
            "attempt": attempt,
            "expected_count": len(expected_items),
            "confirmed_count": len(assignments),
            "expected_items": [
                _expected_line_diagnostic(item) for item in expected_items
            ],
            "returned_items": [
                _returned_line_diagnostic(item) for item in current_items
            ],
            "unmatched_returned_lines": [
                _returned_line_diagnostic(item) for _, item in unmatched
            ],
            "item_diagnostics": diagnostics,
            "query_errors": query_errors,
            "soap_status": soap_status,
            "soap_messages": soap_messages or [],
        }
        if len(assignments) == len(expected_items):
            logger.info(
                "Composição confirmada | nota={} nf={} pedido={} tentativa={} "
                "itens={}".format(
                    xml_import_model.id,
                    getattr(xml_import_model, "numero_nfe", None),
                    order,
                    attempt,
                    len(assignments),
                )
            )
            return current_items, assignments

        logger.warning(
            "Composição ainda incompleta no X3 | nota={} nf={} pedido={} "
            "tentativa={} esperados={} confirmados={} diagnostico={}".format(
                xml_import_model.id,
                getattr(xml_import_model, "numero_nfe", None),
                order,
                attempt,
                len(expected_items),
                len(assignments),
                diagnostic,
            )
        )

    final_diagnostic = {
        "xml_import_id": xml_import_model.id,
        "numero_nfe": getattr(xml_import_model, "numero_nfe", None),
        "order": order,
        "stage": "confirmacao_itens",
        "expected_count": len(expected_items),
        "confirmed_count": len(assignments),
        "expected_items": [
            _expected_line_diagnostic(item) for item in expected_items
        ],
        "returned_items": [
            _returned_line_diagnostic(item) for item in current_items
        ],
        "item_diagnostics": diagnostics,
        "query_errors": query_errors,
        "soap_status": soap_status,
        "soap_messages": soap_messages or [],
    }
    logger.error(
        "Falha ao confirmar composição no X3 | diagnostico={}".format(
            final_diagnostic
        )
    )
    raise OrderItemConfirmationException(
        _confirmation_message(
            xml_import_model=xml_import_model,
            order=order,
            expected_items=expected_items,
            confirmed_count=len(assignments),
            diagnostics=diagnostics,
        ),
        diagnostic=final_diagnostic,
    ) from query_exception


async def _remove_order_lines(
    *,
    client,
    order: str,
    lines: list[MatchExtra],
) -> None:
    """
    Remove linhas antigas de um pedido depois de confirmar as linhas novas.

    Args:
        client: Cliente X3.
        order: Número do pedido.
        lines: Linhas que devem ser removidas.

    Returns:
        None.

    Raises:
        Exception: Repropaga falhas não relacionadas à concorrência de cursor.

    Efeitos colaterais:
        Executa operações de remoção no X3.

    Observações:
        As linhas são removidas em ordem decrescente para evitar deslocamento de
        números entre exclusões. Conflitos de cursor são repetidos com espera.
    """
    line_numbers = sorted(
        {int(line.linha) for line in lines if line.linha is not None},
        reverse=True,
    )
    for line_number in line_numbers:
        logger.info(
            f"Removendo linha {line_number} do pedido {order} após confirmar "
            "a inserção dos itens da nota"
        )
        run_handler = SageX3RunHandler(client=client)
        run_handler.set_field("NUMENC", order)
        run_handler.set_field("NUMLIN", str(line_number))

        last_exception = None
        for _ in range(20):
            try:
                await run_handler.send_request()
                break
            except ModificationAnotherCursorException as exc:
                last_exception = exc
                logger.warning(
                    f"Concorrência ao remover a linha {line_number} do pedido "
                    f"{order}: {exc}"
                )
                await asyncio.sleep(5)
            except Exception:
                logger.exception(
                    f"Erro ao remover a linha {line_number} do pedido {order}"
                )
                raise
        else:
            raise last_exception


@outbox_job(backoff_seconds=backoff_seconds)
async def update_order(event: OutboxContext) -> None:
    """
    Atualiza uma composição existente de pedido no X3 de forma repetível.

    Args:
        event: Contexto do evento de atualização.

    Returns:
        None.

    Efeitos colaterais:
        Consulta o pedido, prepara produtos, insere itens, remove linhas antigas,
        confirma a composição e enfileira recepção.

    Observações:
        A operação compara assinaturas de código, quantidade e preço para evitar
        duplicação. Linhas originais só são removidas após confirmação dos novos
        itens. O fluxo atual de associação manual não chama este job
        automaticamente, preservando entregas parciais existentes.
    """
    session = event.session
    client = event.x3_client
    evento = event.event
    xml_import_service = XMLImportService(session=session, client=client)
    purchase_order_service = PurchaseOrderService(session=session, client=client)
    match_result_service = MatchResultService(session=session, client=client)

    xml_import_model = await xml_import_service.find_by_tracking_id(evento.tracking_id)
    tracking_model = event.tracking_model
    purchase_order = tracking_model.purchase_order

    if (
        not xml_import_model
        or not purchase_order
        or xml_import_model.tracking_id != tracking_model.id
    ):
        raise ValueError(
            "Evento de atualização sem vínculo consistente entre nota e pedido"
        )

    order = purchase_order.order
    later_statuses = {
        FiscalDocumentStatus.RECEPTION_PENDING,
        FiscalDocumentStatus.RECEPTION_PROCESSING,
        FiscalDocumentStatus.RECEPTION_DONE,
        FiscalDocumentStatus.BILLING_PENDING,
        FiscalDocumentStatus.BILLING_PROCESSING,
        FiscalDocumentStatus.BILLING_DONE,
        FiscalDocumentStatus.PROCESS_COMPLETED,
    }
    if tracking_model.status in later_statuses:
        logger.info(
            f"Pedido {order} já avançou no fluxo da nota "
            f"{xml_import_model.id}; atualização não será repetida"
        )
        return
    was_order_created = tracking_model.status == FiscalDocumentStatus.ORDER_CREATED

    matcher = await _build_matcher(session=session, client=client)
    current_items = await matcher.match_itens({"pedido": order}) or []
    supplier_codes = {
        item.codigo_fornecedor
        for item in current_items
        if item.codigo_fornecedor
    }
    if not current_items or supplier_codes != {xml_import_model.codigo_fornecedor}:
        raise ValueError(
            f"Pedido {order} não pertence ao fornecedor "
            f"{xml_import_model.codigo_fornecedor} da nota {xml_import_model.id}"
        )

    items = xml_import_model.items
    classify_association = getattr(matcher, "classificar_uso_consumo", None)
    tipo_associacao = (
        classify_association(current_items)
        if callable(classify_association)
        else getattr(
            purchase_order,
            "tipo_associacao",
            TipoAssociacao.CONVENCIONAL,
        )
    )
    purchase_order.tipo_associacao = tipo_associacao
    logger.info(
        f"Pedido {order} classificado como {tipo_associacao.value} "
        f"antes da preparação dos artigos"
    )
    tasks = [
        process_item(
            item,
            purchase_order_service,
            match_result_service,
            extra=MatchExtra(codigo_fiscal=item.codigo_cfop),
            linha=i,
            tipo_associacao=tipo_associacao,
            estabelecimento=getattr(xml_import_model, "estabelecimento", None),
        )
        for i, item in enumerate(items, start=1)
    ]

    results = await asyncio.gather(*tasks, return_exceptions=True)
    produtos = [r for r in results if isinstance(r, ItemMatchResult)]
    failures = _preparation_failures(results, items)
    if failures or len(produtos) != len(items):
        logger.error(
            f"Falha ao preparar os itens da nota {xml_import_model.id} para o "
            f"pedido {order}: falhas={failures}"
        )
        raise RuntimeError(
            "Não foi possível preparar todos os itens da nota. "
            f"Itens com falha: {[failure['item_id'] for failure in failures]}"
        )

    valor_nota = matcher._valor_monetario(xml_import_model.valor_total_nfe)
    if order_lines_total(produtos) != valor_nota:
        raise ValueError(
            f"Os itens da nota {xml_import_model.id} totalizam "
            f"{order_lines_total(produtos)}, diferente do total {valor_nota}"
        )

    assignments, lines_to_remove = reconcile_order_lines(produtos, current_items)
    missing_indices = [
        index for index in range(len(produtos)) if index not in assignments
    ]

    if missing_indices:
        logger.info(
            f"Inserindo {len(missing_indices)} item(ns) do XML no pedido {order}"
        )
        xml_x3_handler = SageX3SOAPHandler(client=client)
        xml_x3_handler.set_object_key("POHNUM", order)

        for index in missing_indices:
            item = produtos[index]
            xml_x3_handler.add_item(
                itmref=item.item_referencia,
                qty=item.quantidade,
                price=item.valor_unitario,
            )

        await xml_x3_handler.send_request()
        current_items, assignments = await _confirm_order_composition(
            matcher=matcher,
            order=order,
            expected_items=produtos,
            xml_import_model=xml_import_model,
            soap_status=xml_x3_handler.last_response_status,
            soap_messages=xml_x3_handler.last_response_messages,
        )

    matched_lines = [current_items[index] for index in assignments.values()]
    if order_lines_total(matched_lines) != valor_nota:
        raise ValueError(
            f"Os itens confirmados no pedido {order} não totalizam {valor_nota}"
        )

    if lines_to_remove:
        await _remove_order_lines(
            client=client,
            order=order,
            lines=lines_to_remove,
        )
    await asyncio.sleep(5)
    final_items = await matcher.match_itens({"pedido": order}) or []
    final_assignments, final_leftovers = reconcile_order_lines(produtos, final_items)

    if len(final_assignments) != len(produtos) or final_leftovers:
        raise RuntimeError(
            f"Composição final do pedido {order} não corresponde à nota "
            f"{xml_import_model.id}: associados={len(final_assignments)}/"
            f"{len(produtos)} remanescentes={len(final_leftovers)}"
        )

    final_matched_lines = [
        final_items[index] for index in final_assignments.values()
    ]
    if order_lines_total(final_matched_lines) != valor_nota:
        raise ValueError(
            f"Valor final do pedido {order} não confere com a nota "
            f"{xml_import_model.id}: esperado={valor_nota}"
        )

    for expected_index, current_index in final_assignments.items():
        await match_result_service.update_line_for_item(
            item_id=produtos[expected_index].item_id,
            linha=final_items[current_index].linha,
        )

    logger.info(
        f"Pedido {order} atualizado e confirmado com {len(final_items)} "
        f"item(ns) da nota {xml_import_model.id}"
    )
    xml_import_model.status = XMLStatus.VALIDADO
    session.add(xml_import_model)

    tracking_model.status = FiscalDocumentStatus.ORDER_CREATED
    session.add(tracking_model)
    if not was_order_created:
        if tipo_associacao == TipoAssociacao.USO_CONSUMO:
            await _schedule_product_establishment(
                event,
                xml_import_model=xml_import_model,
                enqued_by="update_order",
            )
        else:
            await _schedule_receipt(event, enqued_by="update_order")
    elif tipo_associacao == TipoAssociacao.USO_CONSUMO:
        list_matches = getattr(match_result_service, "list_by_xml_import", None)
        if callable(list_matches):
            current_matches = await list_matches(xml_import_model.id)
            if any(item.yitf_status != YitfStatus.DONE for item in current_matches):
                await _schedule_product_establishment(
                    event,
                    xml_import_model=xml_import_model,
                    enqued_by="update_order_recovery",
                )

    await session.commit()
