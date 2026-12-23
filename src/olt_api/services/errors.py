"""Errores de negocio. La API los traduce a su código HTTP."""

from datetime import timedelta


class ServiceError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class NotFoundError(ServiceError): ...


class ConflictError(ServiceError): ...


class UnavailableError(ServiceError): ...


class AuthenticationError(ServiceError): ...


class PermissionDeniedError(ServiceError): ...


class TooManyAttemptsError(ServiceError):
    def __init__(self, code: str, detail: str, retry_after: timedelta) -> None:
        super().__init__(code, detail)
        self.retry_after = retry_after


class InvalidRequestError(ServiceError): ...


class JobError(ServiceError):
    """Un trabajo no pudo dar el resultado pedido. Queda en ``error_code`` del trabajo."""


class UnknownOutcomeError(JobError):
    """No se sabe si la OLT aplicó el cambio. El trabajo queda ``unknown``."""
