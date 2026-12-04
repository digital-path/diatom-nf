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

class EstabelecimentoNotFoundException(AppException):
    """Exceção de estabelecimento nao encontrado"""

    def __init__(self, message):
        self.message = message

class ModificationAnotherCursorException(AppException):
    """Exceção de modificação de outro cursor"""

    def __init__(self, message):
        self.message = message


class DefinitiveIntegrationException(AppException):
    """Falha de negócio do ERP que não deve ser repetida automaticamente."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class OrderItemConfirmationException(AppException):
    """Composição do pedido não confirmada integralmente pelo Sage X3."""

    def __init__(self, message: str, *, diagnostic: dict):
        self.message = message
        self.diagnostic = diagnostic
        super().__init__(message)
