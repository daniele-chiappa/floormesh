"""Domain errors → HTTP responses."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from floormesh.views.errors import DomainError, PasswordRequiredError


async def _domain_error(request: Request, error: Exception) -> JSONResponse:
    status = error.status if isinstance(error, DomainError) else 500
    body: dict[str, object] = {"detail": str(error)}
    if isinstance(error, PasswordRequiredError):
        body["password_required"] = True
    return JSONResponse(body, status_code=status)


def register(app: FastAPI) -> None:
    app.add_exception_handler(DomainError, _domain_error)
