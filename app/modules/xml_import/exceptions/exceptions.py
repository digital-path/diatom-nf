class AppException(Exception):
    """Base exception da aplicação"""

    pass


class XMLInvalidException(AppException):
    """Exceção de XML inválido"""

    def __init__(self, message):
        self.message = message
