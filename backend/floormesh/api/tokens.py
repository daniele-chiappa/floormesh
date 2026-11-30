"""API tokens for machines (ADR 0031): instance administrators create and revoke them."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, HTTPException, status

from floormesh.api.deps import AdminDep, AuthDep, csrf_protect, require_admin
from floormesh.auth.directory import DirectoryError, NotFoundError
from floormesh.auth.models import ApiTokenCreate, ApiTokenCreated, ApiTokenInfo
from floormesh.auth.tokens import TokenStore

router = APIRouter(
    prefix="/api/tokens",
    tags=["tokens"],
    dependencies=[Depends(csrf_protect), Depends(require_admin)],
)


def _tokens(auth: AuthDep) -> TokenStore:
    if auth.tokens is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "API tokens need a database")
    return auth.tokens


TokensDep = Annotated[TokenStore, Depends(_tokens)]


@router.get("")
async def list_tokens(tokens: TokensDep) -> list[ApiTokenInfo]:
    return await tokens.list_tokens()


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_token(
    body: Annotated[ApiTokenCreate, Body()], tokens: TokensDep, admin: AdminDep
) -> ApiTokenCreated:
    """A new token; its secret is in this response only."""
    try:
        return await tokens.create(body, actor=admin.user_id)
    except DirectoryError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from None


@router.delete("/{token_id}")
async def revoke_token(token_id: uuid.UUID, tokens: TokensDep, admin: AdminDep) -> ApiTokenInfo:
    """The token stops working for good (the record stays, for the audit log)."""
    try:
        return await tokens.revoke(token_id, actor=admin.user_id)
    except NotFoundError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from None
