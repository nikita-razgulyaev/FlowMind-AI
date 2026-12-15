from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..database import get_db
from ..deps import get_current_user
from ..models import EmailToken, RefreshToken, Subscription, User, utcnow
from ..schemas import LoginIn, RegisterIn
from ..security import (create_access_token, hash_password, hash_token, new_token, verify_password)
from ..services.mailer import send_email
from ..services.ratelimit import client_ip, email_limiter, login_limiter, register_limiter

router = APIRouter(prefix="/auth", tags=["auth"])
COOKIE = "fm_refresh"
COOKIE_PATH = "/api/auth"


def user_dto(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "email_verified": u.email_verified,
            "is_local": u.is_local, "created_at": u.created_at,
            "totp_enabled": bool(getattr(u, "totp_enabled", False))}


def _set_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=settings.refresh_token_days * 86400, httponly=True,
                        samesite="lax", secure=settings.secure_cookies, path=COOKIE_PATH)


async def issue_session(db: AsyncSession, user: User, request: Request, response: Response) -> dict:
    raw = new_token()
    db.add(RefreshToken(user_id=user.id, token_hash=hash_token(raw),
                        expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
                        user_agent=request.headers.get("user-agent", "")[:250]))
    user.last_login_at = utcnow()
    # Тихая иерархия для уже существующих пользователей (миграция при логине)
    try:
        from ..services.hierarchy import ensure_user_hierarchy_and_migrate
        await ensure_user_hierarchy_and_migrate(db, user)
    except Exception:
        pass
    await db.commit()
    _set_cookie(response, raw)
    return {"access_token": create_access_token(user.id), "user": user_dto(user)}


async def _send_token_email(db: AsyncSession, user: User, kind: str) -> Optional[str]:
    raw = new_token()
    hours = 24 if kind == "verify" else 1
    db.add(EmailToken(user_id=user.id, kind=kind, token_hash=hash_token(raw), expires_at=utcnow() + timedelta(hours=hours)))
    await db.commit()
    if kind == "verify":
        link = f"{settings.app_url}/verify-email?token={raw}"
        await send_email(
            user.email,
            "Подтвердите email — FlowMind AI",
            f"Здравствуйте!\n\n"
            f"Вы зарегистрировались в FlowMind AI. Подтвердите адрес, перейдя по ссылке "
            f"(действует 24 часа):\n\n{link}\n\n"
            f"Если это были не вы — просто проигнорируйте письмо.\n\n"
            f"С уважением,\nКоманда FlowMind AI\n",
        )
    else:
        link = f"{settings.app_url}/reset-password?token={raw}"
        await send_email(
            user.email,
            "Сброс пароля — FlowMind AI",
            f"Здравствуйте!\n\n"
            f"Вы (или кто-то другой) запросили сброс пароля для аккаунта {user.email}.\n\n"
            f"Перейдите по ссылке, чтобы задать новый пароль (действует 1 час):\n\n{link}\n\n"
            f"Если вы не запрашивали сброс — просто проигнорируйте это письмо. "
            f"Пароль останется прежним.\n\n"
            f"С уважением,\nКоманда FlowMind AI\n",
        )
    return link if settings.demo_mode else None


@router.post("/register")
async def register(data: RegisterIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    register_limiter.check(client_ip(request), "Слишком много регистраций с вашего адреса, попробуйте позже")
    email = data.email.lower()
    if (await db.execute(select(User).where(User.email == email))).scalar_one_or_none():
        raise HTTPException(409, detail={"code": "email_taken", "message": "Пользователь с таким email уже существует"})

    is_admin = bool(settings.admin_email) and email == settings.admin_email.strip().lower()
    user = User(email=email, name=data.name.strip(), password_hash=hash_password(data.password),
                role="admin" if is_admin else "user",
                email_verified=is_admin or not settings.require_email_verification)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    db.add(Subscription(user_id=user.id, plan_code="free"))
    await db.commit()

    # Тихая иерархия Organization → Workspace → Project
    from ..services.hierarchy import ensure_user_hierarchy_and_migrate
    await ensure_user_hierarchy_and_migrate(db, user)
    await db.commit()

    if not user.email_verified:
        link = await _send_token_email(db, user, "verify")
        return {"verification_required": True, "dev_link": link}
    return {"verification_required": False, **(await issue_session(db, user, request, response))}


class LoginMfaIn(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=16)   # TOTP — 6 цифр, код восстановления — XXXX-XXXX


@router.post("/login")
async def login(data: LoginIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    email = data.email.lower()
    login_limiter.check(f"{client_ip(request)}:{email}", "Слишком много попыток входа, подождите несколько минут")
    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(401, detail={"code": "bad_credentials", "message": "Неверный email или пароль"})
    if not user.is_active:
        raise HTTPException(403, detail={"code": "user_blocked", "message": "Аккаунт заблокирован"})
    if settings.require_email_verification and not user.email_verified:
        raise HTTPException(403, detail={"code": "email_not_verified", "message": "Подтвердите email — письмо отправлено при регистрации"})
    # 2FA
    if getattr(user, "totp_enabled", False) and user.totp_secret:
        from ..security import create_mfa_token
        mfa_token = create_mfa_token(user.id, expires_minutes=5)
        return {"mfa_required": True, "mfa_token": mfa_token, "user": {"email": user.email, "totp_enabled": True}}
    # optional one-shot code in password flow via extra field if schema allows
    code = getattr(data, "totp_code", None)
    if code and user.totp_secret:
        from ..services.totp import verify_totp
        from ..security import decrypt_value
        secret = decrypt_value(user.totp_secret) or user.totp_secret
        if not verify_totp(secret, str(code)):
            raise HTTPException(401, detail={"code": "bad_totp", "message": "Неверный код 2FA"})
    return await issue_session(db, user, request, response)


@router.post("/login/mfa")
async def login_mfa(data: LoginMfaIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    """Второй шаг входа: mfa_token + TOTP code."""
    from ..services.totp import match_step
    from ..security import decrypt_value, decode_mfa_token
    uid = decode_mfa_token(data.mfa_token)
    if not uid:
        raise HTTPException(401, detail={"code": "bad_mfa_token", "message": "Сессия 2FA истекла, войдите снова"})
    user = await db.get(User, uid)
    if not user or not user.is_active or not user.totp_enabled or not user.totp_secret:
        raise HTTPException(401, detail={"code": "bad_mfa_token", "message": "2FA недоступна"})
    # Лимит считаем до проверки кода и по пользователю тоже (не только по IP): иначе 6 цифр перебираются с разных адресов
    login_limiter.check(f"mfa:{user.id}", "Слишком много попыток 2FA, подождите несколько минут")
    login_limiter.check(f"{client_ip(request)}:mfa:{user.id}", "Слишком много попыток 2FA")
    secret = decrypt_value(user.totp_secret) or user.totp_secret
    step = match_step(secret, data.code)
    ok = False
    if step is not None:
        if step <= (user.totp_last_step or 0):
            raise HTTPException(401, detail={"code": "totp_reused", "message": "Этот код уже использован — дождитесь следующего"})
        user.totp_last_step = step
        ok = True
    used_recovery = False
    if not ok:
        # recovery code (XXXX-XXXX or continuous)
        from ..security import verify_password
        code_norm = data.code.strip().upper().replace(" ", "")
        if "-" not in code_norm and len(code_norm) == 8:
            code_norm = f"{code_norm[:4]}-{code_norm[4:]}"
        hashes = list(user.totp_recovery_codes or [])
        for i, h in enumerate(hashes):
            if verify_password(code_norm, h):
                ok = True
                used_recovery = True
                hashes.pop(i)
                user.totp_recovery_codes = hashes
                break
    if not ok:
        raise HTTPException(401, detail={"code": "bad_totp", "message": "Неверный код 2FA"})
    await db.commit()
    return await issue_session(db, user, request, response)


@router.post("/refresh")
async def refresh(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    raw = request.cookies.get(COOKIE)
    if not raw:
        raise HTTPException(401, detail={"code": "no_session", "message": "Нет активной сессии"})
    rec = (await db.execute(select(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)))).scalar_one_or_none()
    if not rec or rec.revoked or rec.expires_at < utcnow():
        response.delete_cookie(COOKIE, path=COOKIE_PATH)
        raise HTTPException(401, detail={"code": "session_expired", "message": "Сессия истекла"})
    user = await db.get(User, rec.user_id)
    if not user or not user.is_active:
        raise HTTPException(401, detail={"code": "session_expired", "message": "Сессия истекла"})
    rec.revoked = True                                      # ротация refresh-токена
    await db.commit()
    return await issue_session(db, user, request, response)


@router.post("/logout")
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    raw = request.cookies.get(COOKIE)
    if raw:
        await db.execute(update(RefreshToken).where(RefreshToken.token_hash == hash_token(raw)).values(revoked=True))
        await db.commit()
    response.delete_cookie(COOKIE, path=COOKIE_PATH)
    return {"ok": True}


class TokenIn(BaseModel):
    token: str


class EmailIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str
    password: str = Field(min_length=8, max_length=128)


async def _consume(db: AsyncSession, raw: str, kind: str) -> User:
    rec = (await db.execute(select(EmailToken).where(EmailToken.token_hash == hash_token(raw), EmailToken.kind == kind))).scalar_one_or_none()
    if not rec or rec.used_at or rec.expires_at < utcnow():
        raise HTTPException(400, detail={"code": "bad_token", "message": "Ссылка недействительна или устарела"})
    user = await db.get(User, rec.user_id)
    if not user:
        raise HTTPException(400, detail={"code": "bad_token", "message": "Ссылка недействительна или устарела"})
    rec.used_at = utcnow()
    return user


@router.post("/verify-email")
async def verify_email(data: TokenIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    user = await _consume(db, data.token, "verify")
    user.email_verified = True
    await db.commit()
    return await issue_session(db, user, request, response)


@router.post("/resend-verification")
async def resend_verification(data: EmailIn, request: Request, db: AsyncSession = Depends(get_db)):
    email_limiter.check(f"{client_ip(request)}:verify", "Слишком много запросов писем")
    user = (await db.execute(select(User).where(User.email == data.email.lower()))).scalar_one_or_none()
    link = None
    if user and not user.email_verified and user.is_active:
        link = await _send_token_email(db, user, "verify")
    return {"ok": True, "dev_link": link}


@router.post("/forgot-password")
async def forgot_password(data: EmailIn, request: Request, db: AsyncSession = Depends(get_db)):
    email_limiter.check(f"{client_ip(request)}:reset", "Слишком много запросов писем")
    user = (await db.execute(select(User).where(User.email == data.email.lower()))).scalar_one_or_none()
    link = None
    if user and user.is_active and user.password_hash:
        link = await _send_token_email(db, user, "reset")
    return {"ok": True, "dev_link": link}            # ответ одинаков, существует ли email — не раскрываем


@router.post("/reset-password")
async def reset_password(data: ResetIn, db: AsyncSession = Depends(get_db)):
    user = await _consume(db, data.token, "reset")
    user.password_hash = hash_password(data.password)
    await db.execute(update(RefreshToken).where(RefreshToken.user_id == user.id).values(revoked=True))
    await db.commit()
    return {"ok": True}



class TotpConfirmIn(BaseModel):
    code: str = Field(min_length=6, max_length=16)   # TOTP — 6 цифр, код восстановления — XXXX-XXXX


class TotpDisableIn(BaseModel):
    password: str
    code: str = Field(min_length=6, max_length=16)   # TOTP — 6 цифр, код восстановления — XXXX-XXXX


@router.post("/2fa/setup")
async def totp_setup(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Генерирует секрет (ещё не включён, пока не confirm)."""
    from ..services.totp import generate_secret, provisioning_uri
    from ..security import encrypt_value
    if user.totp_enabled:
        raise HTTPException(400, detail={"code": "already_enabled", "message": "2FA уже включена"})
    secret = generate_secret()
    user.totp_secret = encrypt_value(secret)
    user.totp_enabled = False
    await db.commit()
    return {
        "secret": secret,
        "otpauth_url": provisioning_uri(secret, user.email),
        "enabled": False,
    }


@router.post("/2fa/confirm")
async def totp_confirm(data: TotpConfirmIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    from ..services.totp import match_step, generate_recovery_codes
    from ..security import decrypt_value, hash_password
    if not user.totp_secret:
        raise HTTPException(400, detail={"code": "no_setup", "message": "Сначала вызовите /2fa/setup"})
    secret = decrypt_value(user.totp_secret) or user.totp_secret
    login_limiter.check(f"mfa-confirm:{user.id}", "Слишком много попыток, подождите несколько минут")
    step = match_step(secret, data.code)
    if step is None:
        raise HTTPException(400, detail={"code": "bad_totp", "message": "Неверный код — проверьте время на устройстве"})
    user.totp_last_step = step  # код, которым включили 2FA, повторно для входа не годится
    plain_codes = generate_recovery_codes(8)
    user.totp_recovery_codes = [hash_password(c) for c in plain_codes]
    user.totp_enabled = True
    await db.commit()
    return {"ok": True, "totp_enabled": True, "recovery_codes": plain_codes}


@router.post("/2fa/disable")
async def totp_disable(data: TotpDisableIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    from ..services.totp import verify_totp
    from ..security import decrypt_value
    if not verify_password(data.password, user.password_hash):
        raise HTTPException(401, detail={"code": "bad_credentials", "message": "Неверный пароль"})
    if user.totp_enabled and user.totp_secret:
        secret = decrypt_value(user.totp_secret) or user.totp_secret
        if not verify_totp(secret, data.code):
            raise HTTPException(401, detail={"code": "bad_totp", "message": "Неверный код 2FA"})
    user.totp_enabled = False
    user.totp_secret = None
    await db.commit()
    return {"ok": True, "totp_enabled": False}
