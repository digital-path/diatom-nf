from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.pedido import TipoPedido
from app.core.enums.xml_import_status import ERPStatus, XMLStatus
from app.core.logging import logger
from app.modules.outbox.decorators import OutboxContext, outbox_job
from app.modules.outbox.schemas.db_schema import OutboxEventCreate, OutBoxPayload
from app.modules.purchase_order.service import PurchaseOrderService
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
from app.modules.xml_import.service import XMLImportService, XMLMatcher
from app.workers.event_types import OutboxEventType
from app.workers.util import backoff_seconds


def write_log(xml_request: str, xml_response: str):
    with open("xml_request.xml", "w") as f:
        f.write(xml_request)
    with open("xml_response.xml", "w") as f:
        f.write(xml_response)


@outbox_job(backoff_seconds=backoff_seconds)
async def find_purchase_order(event: OutboxContext) -> None:

    evento = event.event
    logger.info(f"A função find_purchase_order foi chamada para o evento {evento.id}")

    session = event.session
    client = event.x3_client

    xml_import_service = XMLImportService(session=session, client=client)
    purchase_order_service = PurchaseOrderService(session=session, client=client)
    matcher = XMLMatcher(client=client)

    xml_import_model = await xml_import_service.find_outbox_by_id(
        id=evento.aggregate_id
    )

    orders = await get_order_by_cnpj_fornecedor(
        xml_import_model.cnpj_emissor, client=client
    )
    tracking_model = event.tracking_model
    resultado = await matcher.match(xml_import_model, orders)
    if resultado and resultado["tipo"] == TipoPedido.UNICO:
        tracking_model.status = FiscalDocumentStatus.ORDER_FOUND
        order = resultado["pedido"].pedido
        results = await matcher.match_itens(resultado)
        xml_import_model.status = XMLStatus.VALIDADO

        await purchase_order_service.create_purchase_order(
            purchase_order_data=order, tracking_id=tracking_model.id
        )
        for result in results:
            match_found = False
            status = []

            for item in xml_import_model.items:
                item: XMLImportItems

                if not matcher.same_item(result=result, item=item):
                    continue

                match_found = True

                # Define status corretamente
                if not matcher.same_value(result=result, item=item):
                    logger.warning(
                        f"Divergência de valor no item {item.id} do XML {xml_import_model.id}"
                    )
                    status.append(ERPStatus.DIVERGENCIA_VALOR)

                elif not matcher.same_quantity(result=result, item=item):
                    logger.warning(
                        f"Divergência de quantidade no item {item.id} do XML {xml_import_model.id}"
                    )
                    status.append(ERPStatus.DIVERGENCIA_QUANTIDADE)
                else:
                    logger.info(
                        f"Item {item.id} do XML {xml_import_model.id} sem divergência"
                    )
                    status = [ERPStatus.SEM_DIVERGENCIA]

                if len(status) > 1:
                    status = [ERPStatus.DIVERGENCIA_MULTIPLA]

                match_result_model = ItemMatchResult(
                    item_id=item.id,
                    nome=result["nome"],
                    quantidade=result["quantidade"],
                    valor_unitario=result["valor_unitario"],
                    codigo_fiscal=result["codigo_fiscal"],
                    codigo_tributario_icms=result["codigo_tributario"],
                    linha=result["linha"],
                    item_referencia=result["item_referencia"],
                    status=status[0],
                )

                session.add(match_result_model)
                break  # agora sim faz sentido

        # opcional: tratar quando não encontrou nenhum item
        if not match_found:
            logger.warning(
                f"Nenhum item do XML {xml_import_model.id} bateu com o pedido encontrado"
            )
            pass
    else:
        tracking_model.status = FiscalDocumentStatus.ORDER_NOT_FOUND
        xml_import_model.status = XMLStatus.DIVERGENTE
    session.add(tracking_model)
    session.add(xml_import_model)


@outbox_job(backoff_seconds=backoff_seconds)
async def receipt_created(event: OutboxContext) -> None:
    logger.info(f"A função receipt_created foi chamada para o evento {event.event.id}")
    session = event.session
    client = event.x3_client

    xml_import_service = XMLImportService(session=session, client=client)
    reception_service = ReceptionService(session=session, client=client)

    logger.info("Criando o objeto xml")
    xml_object = build_ypth_from_purchase_orders(
        items=event.tracking_model.xml_import.items,
        xml_import=event.tracking_model.xml_import,
        purchase_order=event.tracking_model.purchase_order,
    )
    xml = map_purchase_order_to_x3_xml(xml_object, public_name="YPTH")
    logger.info("Enviando o xml para a X3")
    x3_response = await xml_import_service.create_receipt_in_x3(xml)
    write_log(xml, x3_response.text)
    logger.debug("Salvando o xml da resposta da X3")
    pthnum = extrair_pthnum_e_impostos_por_poplin(x3_response.text)
    if not pthnum:
        logger.error("Nao foi possivel extrair o PTHNUM da resposta da X3")
        raise Exception(
            "Nao foi possivel extrair o PTHNUM"
        )  # TODO criar exception customizada
    row_update = await xml_import_service.update_lines(
        invoice_id=event.tracking_model.xml_import.id,
        lines=pthnum["linhas"],
    )
    logger.info(f"Linhas atualizadas: {row_update}")

    await reception_service.create_reception(
        tracking_id=event.tracking_model.id, reception_code=pthnum["pthnum"]
    )

    # await xml_import_service.update_invoice_nfe_codigo_recepcao(
    #     invoice_id=event.fiscal_tracking_model.invoice.id,
    #     codigo_recepcao=pthnum["pthnum"],
    # )
    logger.info(f"PTHNUM atualizado: {pthnum['pthnum']}")

    if not pthnum:
        logger.error("Nao foi possivel extrair o PTHNUM da resposta da X3")
        raise Exception("Nao foi possivel extrair o PTHNUM")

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
