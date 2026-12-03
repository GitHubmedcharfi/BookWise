from typing import Annotated

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.core.deps import CurrentUser
from app.db.models import User
from app.db.session import get_db
from app.modules.users.schemas import (
    ForgotPasswordRequest,
    LoginRequest,
    RefreshTokenRequest,
    RegisterRequest,
    TokenPair,
    UserRead,
)
from app.modules.users.service import AuthService

DbSession = Annotated[Session, Depends(get_db)]

auth_router = APIRouter()
users_router = APIRouter()


@auth_router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    summary="Register a user account",
    description="Create a new BookWise user with a unique email address.",
    responses={
        409: {"description": "email_already_exists"},
        422: {"description": "validation_error"},
    },
)
def register(payload: RegisterRequest, db: DbSession) -> User:
    return AuthService(db).register(payload)


@auth_router.post(
    "/login",
    response_model=TokenPair,
    summary="Log in",
    description="Authenticate with email and password and receive an access/refresh pair.",
    responses={
        401: {"description": "invalid_credentials"},
        403: {"description": "account_disabled"},
    },
)
def login(payload: LoginRequest, db: DbSession) -> TokenPair:
    return AuthService(db).login(payload)


@auth_router.post(
    "/forgot-password",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Reset a forgotten password",
    description="Reset the password after verifying the account email and display name.",
    responses={
        400: {"description": "invalid_reset_details"},
        422: {"description": "validation_error"},
    },
)
def forgot_password(payload: ForgotPasswordRequest, db: DbSession) -> Response:
    AuthService(db).forgot_password(payload)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@auth_router.post(
    "/refresh",
    response_model=TokenPair,
    summary="Refresh tokens",
    description="Exchange a valid refresh token for a new access/refresh pair.",
    responses={
        401: {
            "description": ("invalid_refresh_token | refresh_token_reused | refresh_token_expired")
        },
        403: {"description": "account_disabled"},
    },
)
def refresh(payload: RefreshTokenRequest, db: DbSession) -> TokenPair:
    return AuthService(db).refresh(payload.refresh_token)


@auth_router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Log out",
    description="Revoke the refresh-token family associated with the supplied token.",
)
def logout(payload: RefreshTokenRequest, db: DbSession) -> Response:
    AuthService(db).logout(payload.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@users_router.get(
    "/me",
    response_model=UserRead,
    summary="Get my profile",
    description="Return the authenticated user's profile.",
    responses={401: {"description": "not_authenticated | invalid_token"}},
)
def read_current_user(current_user: CurrentUser) -> User:
    return current_user
