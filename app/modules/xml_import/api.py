import json

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums.xml_import_status import FornecedorStatus, TipoAcao
from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger

from app.modules.outbox.schemas.db_schema import OutboxEventCreate, OutBoxPayload
from app.modules.outbox.service import OutBoxService
from app.modules.tracking.schemas.domain import ValidacaoResponseSchema
from app.modules.tracking.schemas.respost import RecebidosRespostListSchema
from app.modules.tracking.service import TrackingService
from app.modules.xml_import.deps import file_extract
from app.modules.xml_import.exceptions.exceptions import (
    XmlAlreadyExistsException,
    XMLInvalidException,
)
from app.modules.xml_import.integrations.x3.http.query import get_order_by_order_number
from app.modules.xml_import.rules import map_validacao_response
from app.modules.xml_import.schemas.nfe_55_schema import ActionRequest, NFeSchema
from app.modules.xml_import.schemas.response_schema import ResponseSchema
from app.modules.xml_import.service import XMLImportService
from app.shared.deps.db import get_session
from app.shared.deps.http_client import get_x3_client
from app.workers.event_types import OutboxEventType

router = APIRouter(prefix="/api/v1/xml", tags=["XML API"])


def method_payment_to_bool(value: str) -> bool:
    return value.lower() == "true"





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
        tracking_model = await tracking_service.create(method_payment)
        if not schema:
            raise XMLInvalidException("XML precisa ser do tipo NFe 55")

        supplier_response = await xml_import_service.fetch_suppliers(schema.cnpj_emissor)

        try:
            schema.codigo_fornecedor = supplier_response.get("code")
            schema.fornecedor_status = FornecedorStatus.EXISTENTE
        except Exception as e:
            logger.error(f"Erro ao buscar fornecedor: {e}")
            supplier_response = None
        if not supplier_response:
            supplier_response = await xml_import_service.create_supplier(
                schema.cnpj_emissor
            )
            schema.codigo_fornecedor = supplier_response.code
            schema.fornecedor_status = FornecedorStatus.CRIADO

        success = False
        try:
            schema.tracking_id = tracking_model.id
            xml_model = await xml_import_service.create_xml_import(schema)
            try:
                await xml_import_service.create_xml_import_items(schema.itens, xml_model.id)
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

    return map_validacao_response(tracking)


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
        tracking_model = await tracking_service.get_by_tracking_code(
            code=request.numero_nota_fiscal
        )
        order = await get_order_by_order_number(request.numero_pedido, x3_client)
        if order:
            tracking_model.xml_import.codigo_fornecedor == order[0]["codigo_fornecedor"]

    await session.commit()
