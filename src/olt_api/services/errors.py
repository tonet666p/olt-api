"""Errores de negocio. La API los traduce a su código HTTP."""


class ServiceError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class NotFoundError(ServiceError): ...


class ConflictError(ServiceError): ...


class UnavailableError(ServiceError): ...


class JobError(ServiceError):
    """Un trabajo no pudo dar el resultado pedido. Queda en ``error_code`` del trabajo."""
