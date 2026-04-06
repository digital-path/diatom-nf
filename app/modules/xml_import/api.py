import json

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums.xml_import_status import TipoAcao
from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.modules.outbox.schemas.db_schema import OutboxEventCreate, OutBoxPayload
from app.modules.outbox.service import OutBoxService
from app.modules.tracking.schemas.respost import RecebidosRespostListSchema
from app.modules.tracking.service import TrackingService
from app.modules.xml_import.deps import file_extract
from app.modules.xml_import.exceptions.exceptions import (
    SupplierNotFoundException,
    XmlAlreadyExistsException,
    XMLInvalidException,
)
from app.modules.xml_import.schemas.nfe_55_schema import ActionRequest, NFeSchema
from app.modules.xml_import.schemas.response_schema import ResponseSchema
from app.modules.xml_import.service import XMLImportService
from app.shared.deps.db import get_session
from app.shared.deps.http_client import get_x3_client
from app.workers.event_types import OutboxEventType

router = APIRouter(prefix="/api/v1/xml", tags=["XML API"])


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
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
    schema: NFeSchema = Depends(file_extract),
):
    if not file.filename.lower().endswith(".xml"):
        raise XMLInvalidException("Arquivo não é XML")
    async with session.begin():
        xml_import_service = XMLImportService(session, x3_client)
        tracking_service = TrackingService(session, x3_client)
        outbox_service = OutBoxService(session, x3_client)
        tracking_model = await tracking_service.create()
        if not schema:
            raise XMLInvalidException("XML precisa ser do tipo NFe 55")

        supplier_response = await xml_import_service.fetch_suppliers(
            schema.cnpj_emissor
        )
        if not supplier_response:
            raise SupplierNotFoundException(
                "CNPJ do fornecedor não cadastrado no SAGE(X3)"
            )

        schema.codigo_fornecedor = supplier_response.get("code")

        success = False
        try:
            schema.tracking_id = tracking_model.id
            xml_model = await xml_import_service.create_xml_import(schema)
            await xml_import_service.create_xml_import_items(schema.itens, xml_model.id)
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
        return {
            "success": success,
            "message": f"XML {file.filename}",
            "filename": file.filename,
            "metadata": json.loads(metadata) if metadata else metadata,
            "warning": False,
        }


@router.get("/validacao/{xml_id}")
async def validacao(
    xml_id: int,
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    tracking_service = TrackingService(session, x3_client)
    tracking_model = await tracking_service.get_by_id(xml_id)

    if not tracking_model or not tracking_model.xml_import:
        return {"type": "not_found"}

    xml_import = tracking_model.xml_import
    purchase_order = tracking_model.purchase_order

    # 🔹 Itens do XML (sempre existem)
    items = [
        {
            "codigo": item.product_code,
            "descricao": item.product_description,
            "quantidade": item.quantity,
            "valorUnitario": item.unit_price,
        }
        for item in xml_import.items
    ]


    # 🔹 Itens do ERP (só quando existir match)
    items_match = []
    for item in xml_import.items:
        match = item.match_result

        if not match:
            continue  # 👈 ignora item sem match

        items_match.append(
            {
                "codigo": item.product_code,
                "descricao": getattr(match, "nome", None),
                "quantidade": getattr(match, "quantidade", None),
                "valorUnitario": getattr(match, "valor_unitario", None),
                "status": match.status.value if match.status else None,
            }
        )
    has_order = hasattr(purchase_order, "order")
    has_pedido = bool(has_order)
    breakpoint()

    return {
        "xml": {
            "numero": tracking_model.tracking_code,
            "serie": xml_import.serie_nfe,
            "dataEmissao": xml_import.created_at.strftime("%d/%m/%Y"),
            "fornecedor": xml_import.razao_social_emissor,
            "cnpj": xml_import.cnpj_emissor,
            "pedidoRef": has_pedido or None,
            "itens": items,
        },
        "erp": {
            "numero": purchase_order.order if has_pedido else None,
            "dataCriacao": xml_import.created_at.strftime("%d/%m/%Y"),
            "recepcao": xml_import.created_at.strftime("%d/%m/%Y"),
            "status": tracking_model.status,
            "cliente": xml_import.razao_social_emissor,
            "vendedor": "Joao Silva",
            "itens": items_match if has_pedido else [],  # 👈 evita confusão
        },
        "found": has_pedido,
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
    tracking_model = await tracking_service.get_by_tracking_code(
        code=request.numero_nota_fiscal
    )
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
        # Lógica para marcar a nota fiscal como pendente
        pass

    await session.commit()


