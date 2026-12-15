import hashlib
import hmac
import uuid
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import bcrypt
import httpx
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.config import get_settings
from app.database import get_db
from app.models.user import User

settings = get_settings()
bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def hash_otp(otp: str) -> str:
    return hashlib.sha256(f"{settings.JWT_SECRET_KEY}:{otp}".encode("utf-8")).hexdigest()


def create_token(user_id: uuid.UUID, role: str, token_type: str, expires_delta: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
    }
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_access_token(user: User) -> str:
    return create_token(
        user.id,
        user.role,
        "access",
        timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )


def create_refresh_token(user: User) -> str:
    return create_token(
        user.id,
        user.role,
        "refresh",
        timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )


def decode_token(token: str, expected_type: str) -> dict:
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        ) from exc
    if payload.get("type") != expected_type:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type",
        )
    return payload


@lru_cache(maxsize=4)
def _get_jwks_client(jwks_url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(jwks_url, cache_keys=True)


def _verify_supabase_token(token: str) -> dict | None:
    if settings.SUPABASE_JWT_SECRET:
        try:
            return jwt.decode(
                token,
                settings.SUPABASE_JWT_SECRET,
                algorithms=["HS256"],
                audience="authenticated",
            )
        except jwt.PyJWTError:
            pass

    if settings.SUPABASE_URL:
        supabase_base = settings.SUPABASE_URL.rstrip("/")
        # Try JWKS verification for asymmetric Supabase keys (RS256/ES256)
        try:
            jwk_client = _get_jwks_client(f"{supabase_base}/auth/v1/.well-known/jwks.json")
            signing_key = jwk_client.get_signing_key_from_jwt(token)
            return jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256", "ES256"],
                audience="authenticated",
            )
        except Exception:
            pass

        # Fallback: verify token via Supabase Auth /user endpoint
        if settings.SUPABASE_ANON_KEY:
            try:
                res = httpx.get(
                    f"{supabase_base}/auth/v1/user",
                    headers={
                        "Authorization": f"Bearer {token}",
                        "apikey": settings.SUPABASE_ANON_KEY,
                    },
                    timeout=8.0,
                )
                if res.status_code == 200:
                    data = res.json()
                    return {
                        "sub": data.get("id"),
                        "email": data.get("email"),
                        "phone": data.get("phone"),
                        "user_metadata": data.get("user_metadata") or {},
                    }
            except Exception:
                pass

    return None


def _sync_supabase_user(db: Session, claims: dict) -> User | None:
    sub = claims.get("sub")
    if not sub:
        return None
    try:
        user_uuid = uuid.UUID(str(sub))
    except ValueError:
        return None

    email = (claims.get("email") or "").strip().lower() or None
    phone = (claims.get("phone") or "").strip() or None
    meta = claims.get("user_metadata") or {}
    meta_name = (
        meta.get("display_name") or meta.get("full_name") or meta.get("name") or ""
    ).strip()
    meta_phone = (meta.get("phone") or "").strip() or None
    effective_phone = phone or meta_phone

    user = db.get(User, user_uuid)
    if not user and email:
        user = db.scalar(select(User).where(User.email == email, User.role == "CUSTOMER"))
    if not user and effective_phone:
        user = db.scalar(
            select(User).where(User.phone == effective_phone, User.role == "CUSTOMER")
        )

    if not user:
        fallback_name = (
            meta_name
            or (email.split("@")[0] if email else "")
            or (f"Guest {effective_phone[-4:]}" if effective_phone else "Tiqora User")
        )
        safe_phone = effective_phone
        if safe_phone and db.scalar(select(User).where(User.phone == safe_phone)):
            safe_phone = None
        user = User(
            id=user_uuid,
            display_name=fallback_name,
            email=email,
            phone=safe_phone,
            role="CUSTOMER",
            is_verified=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    changed = False
    if email and not user.email:
        if not db.scalar(
            select(User).where(User.email == email, User.role == user.role, User.id != user.id)
        ):
            user.email = email
            changed = True
    if effective_phone and not user.phone:
        if not db.scalar(select(User).where(User.phone == effective_phone, User.id != user.id)):
            user.phone = effective_phone
            changed = True
    if meta_name and (not user.display_name or user.display_name.startswith("Guest ")):
        user.display_name = meta_name
        changed = True
    if not user.is_verified:
        user.is_verified = True
        changed = True
    if changed:
        db.commit()
        db.refresh(user)
    return user


def _resolve_user_from_bearer(token: str, db: Session) -> User | None:
    # 1. Try local FastAPI JWT
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        if payload.get("type") == "access" and payload.get("sub"):
            return db.get(User, uuid.UUID(str(payload["sub"])))
    except (jwt.PyJWTError, ValueError):
        pass

    # 2. Try Supabase Auth JWT
    sb_claims = _verify_supabase_token(token)
    if sb_claims:
        return _sync_supabase_user(db, sb_claims)

    return None


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    if not credentials:
        return None
    return _resolve_user_from_bearer(credentials.credentials, db)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    user = _resolve_user_from_bearer(credentials.credentials, db)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
        )
    return user


def get_refresh_token_from_request(request: Request) -> str:
    token = request.cookies.get("tiqora_refresh_token")
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing refresh token"
        )
    return token


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role not in {"ADMIN", "SUPER_ADMIN"}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return user


def _extract_partner_key(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = None,
) -> str | None:
    x_api_key = request.headers.get("X-API-Key")
    if x_api_key and x_api_key.strip():
        return x_api_key.strip()
    if credentials and credentials.credentials and credentials.credentials.strip():
        return credentials.credentials.strip()
    auth = request.headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        if token:
            return token
    return None


def is_valid_partner_request(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = None,
) -> bool:
    configured = settings.partner_api_keys
    raw_key = _extract_partner_key(request, credentials)
    if not configured or not raw_key:
        return False
    return any(hmac.compare_digest(raw_key, expected) for expected in configured)


def require_partner_api_key(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    if not settings.partner_api_keys:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Partner API key is not configured on the backend.",
        )
    raw_key = _extract_partner_key(request, credentials)
    if not raw_key or not any(
        hmac.compare_digest(raw_key, expected) for expected in settings.partner_api_keys
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing partner API key.",
        )
    return raw_key
