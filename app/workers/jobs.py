from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.pedido import TipoPedido
from app.core.enums.xml_import_status import ERPStatus, XMLStatus
from app.core.logging import logger
from app.modules.outbox.decorators import OutboxContext, outbox_job
from app.modules.xml_import.integrations.x3.http.query import (
    get_order_by_cnpj_fornecedor,
)
from app.modules.xml_import.model import ItemMatchResult, XMLImportItems
from app.modules.xml_import.service import XMLImportService, XMLMatcher
from app.workers.util import backoff_seconds


@outbox_job(backoff_seconds=backoff_seconds)
async def find_purchase_order(event: OutboxContext) -> None:

    evento = event.event
    logger.info(f"A função find_purchase_order foi chamada para o evento {evento.id}")

    session = event.session
    client = event.x3_client

    xml_import_service = XMLImportService(session=session, client=client)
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
        results = await matcher.match_itens(resultado)
        xml_import_model.status = XMLStatus.VALIDADO
        xml_import_model.codigo_pedido = resultado["pedido"].pedido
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
