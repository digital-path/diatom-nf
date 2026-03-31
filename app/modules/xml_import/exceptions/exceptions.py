class AppException(Exception):
    """Base exception da aplicação"""

    pass


class XMLInvalidException(AppException):
    """Exceção de XML inválido"""

    def __init__(self, message):
        self.message = message


class SupplierNotFoundException(AppException):
    """Exceção de fornecedor nao encontrado"""

    def __init__(self, message):
        self.message = message


class XmlAlreadyExistsException(AppException):
    """Exceção de XML ja cadastrado"""

    def __init__(self, message: str):
        self.message = message
