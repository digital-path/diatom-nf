from fastapi import FastAPI

from app.modules.xml_import.exceptions.exceptions_handler import (
    XMLInvalidException,
    xml_invalid_exception_handler,
)


def register_exception_handlers(app: FastAPI):
    app.add_exception_handler(XMLInvalidException, xml_invalid_exception_handler)
