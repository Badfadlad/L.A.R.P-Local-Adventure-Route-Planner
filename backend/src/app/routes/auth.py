# ======================================================================
# OWNER:  Person 4 (Nutsa)
# PART:   Part 5 - Auth endpoints
# STATUS: DONE
# ======================================================================

"""Auth endpoints.

    POST /auth/register   create an account (JSON body: UserCreate) -> UserRead
    POST /auth/login      form fields username + password            -> Token (+ refresh cookie)
    POST /auth/refresh    uses the HttpOnly refresh cookie           -> new Token (+ new cookie)
    POST /auth/logout     deletes the session and clears the cookie  -> 204
    GET  /auth/me         the logged-in user (needs Bearer token)    -> UserRead

Login uses OAuth2PasswordRequestForm (form data, not JSON) so the
"Authorize" button in /docs works. You can log in with either your
username or your email in the `username` field.
"""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import create_access_token, hash_password, verify_password
from app.core.dependencies import get_current_user, get_db
from app.core.settings import settings
from app.models import RefreshToken, User
from app.schemas.token import Token
from app.schemas.user import UserCreate, UserRead

router = APIRouter(prefix="/auth", tags=["auth"])

COOKIE = "larp_refresh"
COOKIE_PATH = f"{settings.API_V1_PREFIX}/auth"  # the browser only sends it to /auth/*
COOKIE_FLAGS = dict(
    path=COOKIE_PATH, httponly=True, secure=settings.REFRESH_COOKIE_SECURE, samesite=settings.REFRESH_COOKIE_SAMESITE
)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _start_session(response: Response, db: Session, user_id: int) -> None:
    """Save a new refresh token (hashed) and put the real one in an HttpOnly cookie."""
    token = secrets.token_urlsafe(48)
    now = datetime.now(timezone.utc)
    db.query(RefreshToken).filter(RefreshToken.expires_at < now).delete()  # tidy up old rows
    days = settings.REFRESH_TOKEN_EXPIRE_DAYS
    db.add(RefreshToken(user_id=user_id, token_hash=_hash(token), expires_at=now + timedelta(days=days)))
    db.commit()
    response.set_cookie(COOKIE, token, max_age=days * 86400, **COOKIE_FLAGS)


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def register(data: UserCreate, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.username == data.username)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already taken")
    if db.scalar(select(User).where(User.email == data.email)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user = User(
        **data.model_dump(exclude={"password"}),
        hashed_password=hash_password(data.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@router.post("/login", response_model=Token)
def login(response: Response, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.scalar(
        select(User).where((User.username == form.username) | (User.email == form.username))
    )
    # Same message for "no such user" and "wrong password", so attackers
    # can't use this endpoint to find out which usernames exist.
    if user is None or not verify_password(form.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    _start_session(response, db, user.id)
    access_token = create_access_token({"sub": str(user.id), "username": user.username})
    return Token(access_token=access_token)


@router.post("/refresh", response_model=Token)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    """Swap the refresh cookie for a new access token. Each cookie works only once."""
    raw = request.cookies.get(COOKIE)
    row = raw and db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == _hash(raw), RefreshToken.expires_at > datetime.now(timezone.utc)
        )
    )
    user = row and db.get(User, row.user_id)
    if not user or not db.query(RefreshToken).filter_by(id=row.id).delete():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired. Please log in again.")
    _start_session(response, db, user.id)  # also commits the delete above
    return Token(access_token=create_access_token({"sub": str(user.id), "username": user.username}))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get(COOKIE)
    if raw:
        db.query(RefreshToken).filter_by(token_hash=_hash(raw)).delete()
        db.commit()
    response.delete_cookie(COOKIE, **COOKIE_FLAGS)


@router.get("/me", response_model=UserRead)
def read_me(current_user: User = Depends(get_current_user)):
    return current_user
