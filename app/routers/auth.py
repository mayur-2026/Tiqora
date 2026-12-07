import uuid
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.database import get_db
from app.models.user import User
from app.schemas import AuthTokenOut, LoginIn, RegisterIn, UserProfileOut
from app.services.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
    get_refresh_token_from_request,
    hash_password,
    require_admin,
    verify_password,
)
from app.services.serializers import to_user_out

router = APIRouter(prefix="/auth", tags=["auth"])
admin_auth_router = APIRouter(prefix="/admin/auth", tags=["admin-auth"])
settings = get_settings()

ADMIN_REFRESH_COOKIE = "tiqora_admin_refresh_token"
CUSTOMER_REFRESH_COOKIE = "tiqora_refresh_token"


def _cookie_security_kwargs() -> dict:
    cross_site_https = (
        settings.APP_ENV == "production" or settings.FRONTEND_URL.startswith("https://")
    )
    return {
        "httponly": True,
        "samesite": "none" if cross_site_https else "lax",
        "secure": cross_site_https,
    }


def _set_refresh_cookie(
    response: Response, user: User, cookie_name: str = CUSTOMER_REFRESH_COOKIE
) -> None:
    refresh_token = create_refresh_token(user)
    response.set_cookie(
        key=cookie_name,
        value=refresh_token,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400,
        **_cookie_security_kwargs(),
    )


def _validate_email(raw_email: str) -> str:
    email = raw_email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter a valid email address",
        )
    return email


@router.get("/me", response_model=UserProfileOut)
def get_me(user: User = Depends(get_current_user)) -> UserProfileOut:
    if user.role != "CUSTOMER":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please sign in through the Admin portal (/admin).",
        )
    return to_user_out(user)


@router.post("/register", response_model=AuthTokenOut, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterIn, response: Response, db: Session = Depends(get_db)
) -> AuthTokenOut:
    email = _validate_email(payload.email)
    phone = payload.phone.strip() if payload.phone else None
    if phone == "":
        phone = None

    if db.scalar(select(User).where(User.email == email, User.role == "CUSTOMER")):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    if phone and db.scalar(select(User).where(User.phone == phone)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Phone already registered")

    display_name = (payload.displayName or "").strip() or email.split("@")[0]

    user = User(
        display_name=display_name,
        email=email,
        phone=phone,
        password_hash=hash_password(payload.password),
        role="CUSTOMER",
        is_verified=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    _set_refresh_cookie(response, user, CUSTOMER_REFRESH_COOKIE)
    return AuthTokenOut(accessToken=create_access_token(user), user=to_user_out(user))


@router.post("/login", response_model=AuthTokenOut)
def login(payload: LoginIn, response: Response, db: Session = Depends(get_db)) -> AuthTokenOut:
    email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == email, User.role == "CUSTOMER"))
    if not user or not user.password_hash or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    _set_refresh_cookie(response, user, CUSTOMER_REFRESH_COOKIE)
    return AuthTokenOut(accessToken=create_access_token(user), user=to_user_out(user))


@router.post("/refresh")
def refresh_token(request: Request, db: Session = Depends(get_db)) -> dict:
    token = get_refresh_token_from_request(request)
    payload = decode_token(token, "refresh")
    user = db.get(User, uuid.UUID(str(payload["sub"])))
    if not user or user.role != "CUSTOMER":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return {"accessToken": create_access_token(user)}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(response: Response) -> None:
    response.delete_cookie(CUSTOMER_REFRESH_COOKIE, **_cookie_security_kwargs())


# --- Isolated Admin Portal Auth (/admin) ---


@admin_auth_router.get("/me", response_model=UserProfileOut)
def admin_get_me(admin_user: User = Depends(require_admin)) -> UserProfileOut:
    return to_user_out(admin_user)


@admin_auth_router.post("/register", response_model=AuthTokenOut, status_code=status.HTTP_201_CREATED)
def admin_register(
    payload: RegisterIn, response: Response, db: Session = Depends(get_db)
) -> AuthTokenOut:
    if settings.APP_ENV == "production" and not settings.ADMIN_SIGNUP_CODE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin registration is disabled in production without an invite code.",
        )

    email = _validate_email(payload.email)
    existing = db.scalar(
        select(User).where(User.email == email, User.role.in_(["ADMIN", "SUPER_ADMIN"]))
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admin account already registered. Sign in instead.",
        )

    display_name = (payload.displayName or "").strip() or f"{email.split('@')[0]} (Admin)"
    user = User(
        display_name=display_name,
        email=email,
        phone=None,
        password_hash=hash_password(payload.password),
        role="ADMIN",
        is_verified=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    _set_refresh_cookie(response, user, ADMIN_REFRESH_COOKIE)
    return AuthTokenOut(accessToken=create_access_token(user), user=to_user_out(user))


@admin_auth_router.post("/login", response_model=AuthTokenOut)
def admin_login(payload: LoginIn, response: Response, db: Session = Depends(get_db)) -> AuthTokenOut:
    email = payload.email.strip().lower()
    user = db.scalar(
        select(User).where(User.email == email, User.role.in_(["ADMIN", "SUPER_ADMIN"]))
    )
    if not user or not user.password_hash or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin email or password",
        )
    _set_refresh_cookie(response, user, ADMIN_REFRESH_COOKIE)
    return AuthTokenOut(accessToken=create_access_token(user), user=to_user_out(user))


@admin_auth_router.post("/refresh")
def admin_refresh_token(request: Request, db: Session = Depends(get_db)) -> dict:
    token = request.cookies.get(ADMIN_REFRESH_COOKIE)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing admin refresh token"
        )
    payload = decode_token(token, "refresh")
    user = db.get(User, uuid.UUID(str(payload["sub"])))
    if not user or user.role not in {"ADMIN", "SUPER_ADMIN"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return {"accessToken": create_access_token(user)}


@admin_auth_router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def admin_logout(response: Response) -> None:
    response.delete_cookie(ADMIN_REFRESH_COOKIE, **_cookie_security_kwargs())
