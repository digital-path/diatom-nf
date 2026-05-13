import asyncio
from asyncio import sleep

import sqlalchemy

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.pedido import TipoPedido
from app.core.enums.xml_import_status import ERPStatus, XMLStatus
from app.core.logging import logger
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
from app.modules.purchase_order.service import PurchaseOrderService
from app.modules.reception.integrations.x3.parser import extrair_messages_x3
from app.modules.reception.service import ReceptionService
from app.modules.xml_import.integrations.x3.http.query import (
    get_order_by_cnpj_fornecedor,
)
from app.modules.xml_import.integrations.x3.mapper import (
    build_ypth_from_purchase_orders,
    map_purchase_order_to_x3_xml,
)
from app.modules.xml_import.integrations.x3.parser import (
    extrair_pthnum_e_impostos_por_poplin,
)
from app.modules.xml_import.model import ItemMatchResult, XMLImportItems
from app.modules.xml_import.service import (
    EmbeddingService,
    MatchResultService,
    XMLImportService,
    XMLMatcher,
)
from app.shared.types import ItemsDict
from app.workers.event_types import OutboxEventType
from app.workers.schemas.app import ProductCreate, ProductRow
from app.workers.util import backoff_seconds


def write_log(xml_request: str, xml_response: str):
    with open("reception_request.xml", "w") as f:
        f.write(xml_request)
    with open("reception_response.xml", "w") as f:
        f.write(xml_response)


semaphore = asyncio.Semaphore(5)  # limite de concorrência


@outbox_job(backoff_seconds=backoff_seconds)
async def find_purchase_order(event: OutboxContext) -> None:

    evento = event.event
    logger.info(f"A função find_purchase_order foi chamada para o evento {evento.id}")

    session = event.session
    client = event.x3_client

    xml_import_service = XMLImportService(session=session, client=client)
    purchase_order_service = PurchaseOrderService(session=session, client=client)
    embedding_service = EmbeddingService()
    engine = DivergenceEngine()
    matcher = XMLMatcher(client=client, embedding_service=embedding_service)

    xml_import_model = await xml_import_service.find_outbox_by_id(
        id=evento.aggregate_id
    )

    orders = await get_order_by_cnpj_fornecedor(
        xml_import_model.cnpj_emissor, client=client
    )

    tracking_model = event.tracking_model
    if not orders:
        resultado = None
    else:
        resultado = await matcher.match(xml_import_model, orders)
    if resultado and resultado["tipo"] == TipoPedido.UNICO:
        tracking_model.status = FiscalDocumentStatus.ORDER_FOUND
        order = resultado["pedido"].pedido
        operacao_fiscal = resultado["pedido"].operacao_fiscal
        results = await matcher.match_itens(resultado)
        xml_import_model.status = XMLStatus.VALIDADO
        try:
            await purchase_order_service.save_purchase_order(
                purchase_order_data=order,
                tracking_id=tracking_model.id,
                was_created=False,
                operacao_fiscal=operacao_fiscal,
            )
        except sqlalchemy.exc.IntegrityError as e:
            await session.rollback()
            logger.error(e)
        for result in results:
            match_found = False
            status = []

            for item in xml_import_model.items:
                item: XMLImportItems

                value_result = engine.evaluate_valor(result, item)
                qty_result = engine.evaluate_quantidade(result, item)

                results_eval = [value_result, qty_result]
                status = []

                for r in results_eval:
                    if not r.equal:
                        log_msg = (
                            f"{r.tipo.value.upper()} | Item {item.id} do XML {xml_import_model.id} | "
                            f"{r.message} | ERP: {result.get(r.tipo.value)} vs XML: {getattr(item, r.tipo.value, None)}"
                        )

                        if r.severity.name == "CRITICAL":
                            logger.error(log_msg)
                        elif r.severity.name == "WARNING":
                            logger.warning(log_msg)
                        else:
                            logger.info(log_msg)

                        # 🔥 aqui você usa o status vindo da regra
                        status.append(ERPStatus[r.status])

                # sem divergência
                if all(r.equal for r in results_eval):
                    logger.info(
                        f"Item {item.id} do XML {xml_import_model.id} sem divergência"
                    )
                    status = [ERPStatus.SEM_DIVERGENCIA]
                    match_found = True

                # múltiplas divergências
                elif len(status) > 1:
                    status = [ERPStatus.DIVERGENCIA_MULTIPLA]
                    match_found = True

                match_result_model = ItemMatchResult(
                    item_id=item.id,
                    nome=result["nome"],
                    quantidade=result["quantidade"],
                    valor_unitario=result["valor_unitario"],
                    codigo_fiscal=result["codigo_fiscal"],
                    variacao_codigo_fiscal=result["variacao_codigo_fiscal"],
                    item_referencia=result["item_referencia"],
                    codigo_tributario_icms=result["codigo_tributario_icms"],
                    codigo_tributario_pis=result["codigo_tributario_pis"],
                    codigo_tributario_cofins=result["codigo_tributario_cofins"],
                    origem_icms=result["origem_icms"],
                    codigo_tributario_ipi=result["codigo_tributario_ipi"],
                    linha=int(result["linha"] / 1000),
                )
                match_result_model.status = status[0]

                session.add(match_result_model)

                has_critical = any(r.severity.name == "CRITICAL" for r in results_eval)
                if not has_critical:
                    send_reception_event = OutboxEventCreate(
                        aggregate_type="tracking_model",
                        aggregate_id=event.tracking_model.id,
                        enqued_by="find_purchase_order",
                        tracking_id=event.tracking_model.id,
                        event_type=OutboxEventType.RECEIPT_CREATED,
                        payload=OutBoxPayload(
                            quotation_id=event.tracking_model.id,
                            quotation_number=event.tracking_model.tracking_code,
                        ),
                    )
                    await event.outbox_service.create(send_reception_event)
                else:
                    xml_import_model.status = XMLStatus.DIVERGENTE
                    session.add(xml_import_model)

        # opcional: tratar quando não encontrou nenhum item
        if not match_found:
            logger.warning(
                f"Nenhum item do XML {xml_import_model.id} bateu com o pedido encontrado"
            )
            pass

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

    else:
        tracking_model.status = FiscalDocumentStatus.ORDER_NOT_FOUND
        xml_import_model.status = XMLStatus.DIVERGENTE
        send_reception_event = OutboxEventCreate(
            aggregate_type="tracking_model",
            aggregate_id=event.tracking_model.id,
            enqued_by="find_purchase_order",
            tracking_id=event.tracking_model.id,
            event_type=OutboxEventType.CREATED_PRODUCT,
            payload=OutBoxPayload(
                quotation_id=event.tracking_model.id,
                quotation_number=event.tracking_model.tracking_code,
            ),
        )
        await event.outbox_service.create(send_reception_event)
    session.add(tracking_model)
    session.add(xml_import_model)


@outbox_job(backoff_seconds=backoff_seconds)
async def receipt_created(event: OutboxContext) -> None:
    logger.info(f"A função receipt_created foi chamada para o evento {event.event.id}")
    session = event.session
    client = event.x3_client

    tracking_model = event.tracking_model
    
    await sleep(2)

    order = tracking_model.purchase_order.order

    xml_import_service = XMLImportService(session=session, client=client)
    reception_service = ReceptionService(session=session, client=client)

    logger.info("Buscando a Recepção")
    pthnum = None
    reception = None

    for _ in range(50):
        reception = await reception_service.get_by_pohnum(pohnum=order)
        if reception:
            logger.success("Recepção encontrada")
            await reception_service.create_reception(
                tracking_id=event.tracking_model.id, reception_code=reception.pthnum
            )
            break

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
            continua = False
            for erro in erros:
                if "Modificação" in erro["message"]:
                    continua = True
            if not continua:
                raise Exception(f"Erro ao criar a Recepção: {erros}")
            sleep(5)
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


async def process_item(
    item,
    purchase_order_service: PurchaseOrderService,
    match_result_service: MatchResultService,
    extra: ItemsDict = None,
    linha: int = None,
) -> ItemMatchResult:
    async with semaphore:
        try:
            try:
                product = await purchase_order_service.fetch_products(
                    item.product_description
                )
            except Exception as e:
                logger.error(f"Erro ao buscar produto: {e}")
                product = None
            if product:
                product = product[0]
                product = ProductCreate(
                    id=item.id,
                    quantity=item.quantity,
                    name=product["name"],
                    code=product["code"],
                )
            else:
                product_row = ProductRow(
                    name=item.product_description,
                    quantity=item.quantity,
                    unidade=item.unit,
                )
                product = await purchase_order_service.create_product(product_row)

            extra["nome"] = product.name
            extra["item_referencia"] = product.code
            extra["quantidade"] = product.quantity
            extra["valor_unitario"] = item.unit_price
            extra["linha"] = linha if linha else None

            return await match_result_service.save_match_result(
                item_id=item.id, data=extra
            )

        except Exception as e:
            logger.error(f"Erro ao processar item {item.id}: {e}")
            return None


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
    produtos = []

    operacao_fiscal = "133" if xml_import_model.same_uf else "192"

    extra = {
        "codigo_fiscal": operacao_fiscal,
        "variacao_codigo_fiscal": None,
        "codigo_tributario_icms": None,
        "codigo_tributario_pis": None,
        "codigo_tributario_cofins": None,
        "origem_icms": None,
        "codigo_tributario_ipi": None,
    }

    tasks = [
        process_item(item, purchase_order_service, match_result_service, extra=extra)
        for item in items
    ]

    results = await asyncio.gather(*tasks, return_exceptions=True)
    produtos = [r for r in results if isinstance(r, ItemMatchResult)]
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


@outbox_job(backoff_seconds=backoff_seconds)
async def order_created(event: OutboxContext) -> None:
    evento = event.event
    logger.info(f"A função order_created foi chamada para o evento {evento.id}")

    session = event.session
    client = event.x3_client
    tracking_model = event.tracking_model
    xml_import_service = XMLImportService(session=session, client=client)
    purchase_order_service = PurchaseOrderService(session=session, client=client)

    xml_import_model = await xml_import_service.find_by_tracking_id(evento.tracking_id)

    items = xml_import_model.items
    operacao_fiscal = "133" if xml_import_model.same_uf else "192"
    order, itens = await purchase_order_service.create_order(
        items,
        xml_import_model.codigo_fornecedor,
        operacao_fiscal=operacao_fiscal,
        estabelecimento=xml_import_model.estabelecimento,
    )

    await purchase_order_service.save_purchase_order(
        purchase_order_data=order,
        tracking_id=tracking_model.id,
        was_created=True,
        operacao_fiscal=operacao_fiscal,
    )
    await purchase_order_service.update_lines(
        tracking_id=tracking_model.id, lines=itens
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


@outbox_job(backoff_seconds=backoff_seconds)
async def billing_created(event: OutboxContext) -> None:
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

    # ---------------------------------------------------------
    # Atualiza status
    # ---------------------------------------------------------
    tracking_model.status = FiscalDocumentStatus.PROCESS_COMPLETED
    session.add(tracking_model)

    # ---------------------------------------------------------
    # Sempre envia Sage IVA
    # ---------------------------------------------------------
    sage_iva.set_field("FATCOMPRA", faturamento)

    await sage_iva.send_request()


@outbox_job(backoff_seconds=backoff_seconds)
async def update_order(event: OutboxContext) -> None:
    session = event.session
    client = event.x3_client
    evento = event.event
    xml_import_service = XMLImportService(session=session, client=client)
    purchase_order_service = PurchaseOrderService(session=session, client=client)
    match_result_service = MatchResultService(session=session, client=client)

    order = event.tracking_model.purchase_order.order

    matcher = XMLMatcher(client=client, embedding_service=None)

    result = await matcher.match_itens({"pedido": order})

    xml_import_model = await xml_import_service.find_by_tracking_id(evento.tracking_id)
    items = xml_import_model.items
    produtos = []
    tasks = [
        process_item(
            item, purchase_order_service, match_result_service, extra=result[0], linha=i
        )
        for i, item in enumerate(items, start=1)
    ]

    results = await asyncio.gather(*tasks, return_exceptions=True)
    produtos = [r for r in results if isinstance(r, ItemMatchResult)]
    session.add_all(produtos)
    xml_x3_handler = SageX3SOAPHandler(client=client)
    xml_x3_run = SageX3RunHandler(client=client)

    xml_x3_handler.set_object_key("POHNUM", order)

    for item in produtos:
        xml_x3_handler.add_item(
            itmref=item.item_referencia,
            qty=item.quantidade,
            price=item.valor_unitario,
        )

    await xml_x3_handler.send_request()

    xml_x3_run.set_field("NUMENC", order)
    xml_x3_run.set_field("NUMLIN", "1")

    await xml_x3_run.send_request()

    items = await matcher.match_itens({"pedido": order})

    for item in items:
        await match_result_service.update_lines(
            pohnum=order, itmref=item["item_referencia"], linha=item["linha"]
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
