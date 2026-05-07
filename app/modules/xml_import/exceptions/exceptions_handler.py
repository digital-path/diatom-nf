from fastapi import Request, status
from fastapi.responses import JSONResponse

from app.modules.xml_import.exceptions.exceptions import (
    EstabelecimentoNotFoundException,
    SupplierNotFoundException,
    XMLInvalidException,
)


async def xml_invalid_exception_handler(request: Request, exc: XMLInvalidException):
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": str(exc)},
    )


async def suppplier_not_found_exception_handler(
    request: Request, exc: SupplierNotFoundException
):
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": str(exc)},
    )


async def estabelecimento_not_found_exception_handler(
    request: Request, exc: EstabelecimentoNotFoundException
):
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": str(exc)},
    )