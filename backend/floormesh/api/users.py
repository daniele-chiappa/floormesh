"""User and team administration (instance administrators only)."""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, status

from floormesh.api.deps import AdminDep, AuthDep, csrf_protect, require_admin
from floormesh.auth.directory import ConflictError, DirectoryError, NotFoundError
from floormesh.auth.models import (
    IdentitySourceInfo,
    PasswordReset,
    ResourceRef,
    TeamCreate,
    TeamInfo,
    TeamUpdate,
    UserCreate,
    UserInfo,
    UserUpdate,
)
from floormesh.auth.passwords import WeakPasswordError
from floormesh.auth.service import update_user_and_sessions

router = APIRouter(
    prefix="/api",
    tags=["users"],
    dependencies=[Depends(csrf_protect), Depends(require_admin)],
)


def _http(error: Exception) -> HTTPException:
    if isinstance(error, NotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(error))
    if isinstance(error, ConflictError):
        return HTTPException(status.HTTP_409_CONFLICT, str(error))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error))


_ERRORS = (DirectoryError, NotFoundError, WeakPasswordError)


# --- users ---------------------------------------------------------------------------


@router.get("/users")
async def list_users(auth: AuthDep) -> list[UserInfo]:
    return await auth.directory.list_users()


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: Annotated[UserCreate, Body()], auth: AuthDep, admin: AdminDep
) -> UserInfo:
    try:
        return await auth.directory.create_user(
            username=body.username,
            password=body.password,
            display_name=body.display_name,
            email=body.email,
            is_admin=body.is_admin,
            actor=admin.user_id,
        )
    except _ERRORS as error:
        raise _http(error) from None


@router.patch("/users/{user_id}")
async def update_user(
    user_id: uuid.UUID, body: Annotated[UserUpdate, Body()], auth: AuthDep, admin: AdminDep
) -> UserInfo:
    try:
        return await update_user_and_sessions(
            auth, user_id, body.model_dump(exclude_unset=True), actor=admin
        )
    except _ERRORS as error:
        raise _http(error) from None


@router.put("/users/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
async def reset_password(
    user_id: uuid.UUID, body: Annotated[PasswordReset, Body()], auth: AuthDep, admin: AdminDep
) -> None:
    """Set a user's password; that user's sessions are signed out."""
    try:
        await auth.reset_password(user_id, body.password, actor=admin)
    except _ERRORS as error:
        raise _http(error) from None


# --- identity providers and issuers -----------------------------------------------------


@router.get("/identity-sources")
async def identity_sources(auth: AuthDep) -> list[IdentitySourceInfo]:
    """The identity providers and token issuers, with the teams their groups make: what
    the configuration says, read-only."""
    return await auth.identity_sources()


# --- teams -----------------------------------------------------------------------------


@router.get("/teams")
async def list_teams(auth: AuthDep) -> list[TeamInfo]:
    return await auth.directory.list_teams()


@router.post("/teams", status_code=status.HTTP_201_CREATED)
async def create_team(
    body: Annotated[TeamCreate, Body()], auth: AuthDep, admin: AdminDep
) -> TeamInfo:
    try:
        return await auth.directory.create_team(**body.model_dump(), actor=admin.user_id)
    except _ERRORS as error:
        raise _http(error) from None


@router.patch("/teams/{team_id}")
async def update_team(
    team_id: uuid.UUID, body: Annotated[TeamUpdate, Body()], auth: AuthDep, admin: AdminDep
) -> TeamInfo:
    try:
        return await auth.directory.update_team(
            team_id, actor=admin.user_id, **body.model_dump(exclude_unset=True)
        )
    except _ERRORS as error:
        raise _http(error) from None


@router.delete("/teams/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_team(team_id: uuid.UUID, auth: AuthDep, admin: AdminDep) -> None:
    try:
        await auth.directory.delete_team(team_id, actor=admin.user_id)
    except _ERRORS as error:
        raise _http(error) from None


@router.put("/teams/{team_id}/members/{user_id}")
async def add_member(
    team_id: uuid.UUID, user_id: uuid.UUID, auth: AuthDep, admin: AdminDep
) -> TeamInfo:
    try:
        return await auth.directory.set_member(team_id, user_id, True, actor=admin.user_id)
    except _ERRORS as error:
        raise _http(error) from None


@router.delete("/teams/{team_id}/members/{user_id}")
async def remove_member(
    team_id: uuid.UUID, user_id: uuid.UUID, auth: AuthDep, admin: AdminDep
) -> TeamInfo:
    try:
        return await auth.directory.set_member(team_id, user_id, False, actor=admin.user_id)
    except _ERRORS as error:
        raise _http(error) from None


@router.put("/teams/{team_id}/resources/{resource_type}/{resource_id}")
async def add_resource(
    team_id: uuid.UUID,
    resource_type: Literal["map", "view"],
    resource_id: uuid.UUID,
    auth: AuthDep,
    admin: AdminDep,
) -> TeamInfo:
    resource = ResourceRef(type=resource_type, id=resource_id)
    try:
        return await auth.directory.set_resource(team_id, resource, True, actor=admin.user_id)
    except _ERRORS as error:
        raise _http(error) from None


@router.delete("/teams/{team_id}/resources/{resource_type}/{resource_id}")
async def remove_resource(
    team_id: uuid.UUID,
    resource_type: Literal["map", "view"],
    resource_id: uuid.UUID,
    auth: AuthDep,
    admin: AdminDep,
) -> TeamInfo:
    resource = ResourceRef(type=resource_type, id=resource_id)
    try:
        return await auth.directory.set_resource(team_id, resource, False, actor=admin.user_id)
    except _ERRORS as error:
        raise _http(error) from None
