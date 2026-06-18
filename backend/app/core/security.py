import secrets
import string
from datetime import datetime, timedelta, timezone
from jose import jwt, JWTError
from passlib.context import CryptContext
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from app.core.config import settings
from app.models.db import get_db
from app.models.entities import User

PLATFORM_ADMIN = "platform_admin"
CLIENT_ADMIN = "client_admin"
CLIENT_USER = "client_user"

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2 = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

def hash_password(password: str) -> str:
    return pwd_context.hash(password)

def verify_password(password: str, password_hash: str) -> bool:
    if not password_hash:
        return False
    return pwd_context.verify(password, password_hash)

def generate_password(length: int = 12) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))

def generate_token(nbytes: int = 24) -> str:
    return secrets.token_urlsafe(nbytes)

def create_token(user: User) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)
    payload = {"sub": str(user.id), "role": user.role, "tenant_id": user.tenant_id, "exp": exp}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)

def current_user(token: str = Depends(oauth2), db: Session = Depends(get_db)) -> User:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
        user_id = int(payload["sub"])
    except (JWTError, KeyError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User account is disabled")
    return user

def is_platform_admin(user: User) -> bool:
    return user.role == PLATFORM_ADMIN

def require_platform_admin(user: User = Depends(current_user)) -> User:
    if not is_platform_admin(user):
        raise HTTPException(status_code=403, detail="Platform admin role required")
    return user

def require_client_admin(user: User = Depends(current_user)) -> User:
    if user.role not in {PLATFORM_ADMIN, CLIENT_ADMIN}:
        raise HTTPException(status_code=403, detail="Client admin role required")
    return user
