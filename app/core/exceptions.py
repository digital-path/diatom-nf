from fastapi import FastAPI

from app.modules.xml_import.exceptions.exceptions import (
    EstabelecimentoNotFoundException,
)
from app.modules.xml_import.exceptions.exceptions_handler import (
    SupplierNotFoundException,
    XMLInvalidException,
    estabelecimento_not_found_exception_handler,
    suppplier_not_found_exception_handler,
    xml_invalid_exception_handler,
)


def register_exception_handlers(app: FastAPI) -> FastAPI:
    app.add_exception_handler(XMLInvalidException, xml_invalid_exception_handler)
    app.add_exception_handler(
        SupplierNotFoundException, suppplier_not_found_exception_handler
    )
    app.add_exception_handler(
        EstabelecimentoNotFoundException, estabelecimento_not_found_exception_handler
    )

    return app