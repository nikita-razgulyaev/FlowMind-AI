import asyncio
import re
from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..database import get_db
from ..deps import get_current_user
from ..models import Payment, Plan, User, utcnow
from ..payments import get_provider
from ..payments import mock as mock_pay
from ..services import billing
from ..services.limits import get_subscription
from .dto import plan_dto, subscription_dto

router = APIRouter(tags=["billing"])


@router.get("/plans")
async def list_plans(db: AsyncSession = Depends(get_db)):
    plans = (await db.execute(select(Plan).where(Plan.is_public.is_(True)).order_by(Plan.sort_order))).scalars().all()
    return [plan_dto(p) for p in plans]


@router.get("/billing/subscription")
async def my_subscription(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return subscription_dto(await get_subscription(db, user))


class PlanChoiceIn(BaseModel):
    plan_code: str
    period: str = Field(pattern="^(month|year)$")


@router.post("/billing/quote")
async def quote(data: PlanChoiceIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    q, plan, sub = await billing.make_quote(db, user, data.plan_code, data.period)
    return {"action": q.action, "kind": q.kind, "price": q.price, "credit": q.credit, "amount": q.amount,
            "plan": plan_dto(plan), "period": data.period, "effective_at": sub.current_period_end}


@router.post("/billing/checkout")
async def checkout(data: PlanChoiceIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if user.is_local:
        raise HTTPException(400, detail={"code": "local_user", "message": "В локальной версии тарифы не используются"})
    return await billing.start_checkout(db, user, data.plan_code, data.period)


@router.post("/billing/cancel")
async def cancel(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await billing.start_checkout(db, user, "free", "month")


@router.get("/billing/payments")
async def my_payments(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(Payment).where(Payment.user_id == user.id).order_by(Payment.id.desc()).limit(100))).scalars().all()
    return [billing.payment_dto(p) for p in rows]


async def _own_payment(db: AsyncSession, user: User, payment_id: int) -> Payment:
    p = await db.get(Payment, payment_id)
    if not p or p.user_id != user.id:
        raise HTTPException(404, "Payment not found")
    await _complete_mock_if_due(db, p)
    return p


async def _complete_mock_if_due(db: AsyncSession, p: Payment) -> None:
    """Имитация оплаты не зависит от фоновой задачи: срок хранится в платеже, поэтому после перезапуска сервера платёж не зависнет."""
    due = (p.meta or {}).get("mock_complete_at")
    if p.provider != "mock" or p.status != "pending" or not due:
        return
    if utcnow().isoformat() < due:
        return
    method_id, label = (p.meta or {}).get("pm", [None, None])
    await billing.finalize_success(db, p, method_id, label)
    await db.refresh(p)


@router.get("/billing/payments/{payment_id}")
async def payment_status(payment_id: int, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    p = await _own_payment(db, user, payment_id)
    # если вебхук/ResultURL не дошёл — уточняем статус у провайдера
    if p.status in ("pending", "requires_action") and p.provider_payment_id and p.provider in ("yookassa", "robokassa"):
        try:
            result = await get_provider(p.provider).fetch_payment(p.provider_payment_id)
            if p.provider == "robokassa" and result.status == "succeeded" and not result.payment_method_id:
                result.payment_method_id = p.provider_payment_id
                result.payment_method_label = "Робокасса (рекуррент)"
            await billing.apply_result(db, p, result)
        except Exception:
            pass
    return billing.payment_dto(p)


# ───────── ЮKassa: вебхук ─────────

@router.post("/billing/yookassa/webhook")
async def yookassa_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    """Уведомление ЮKassa. Статус не берём из тела — перепроверяем запросом к API."""
    try:
        body = await request.json()
        provider_id = body["object"]["id"]
    except Exception:
        raise HTTPException(400, "Bad notification")
    p = (await db.execute(select(Payment).where(Payment.provider == "yookassa", Payment.provider_payment_id == provider_id))).scalars().first()
    if p is None:
        return {"ok": True}                 # неизвестный платёж — отвечаем 200, чтобы ЮKassa не повторяла
    try:
        result = await get_provider("yookassa").fetch_payment(provider_id)
    except Exception:
        raise HTTPException(502, "Payment provider unavailable")      # ЮKassa повторит уведомление
    await billing.apply_result(db, p, result)
    return {"ok": True}


# ───────── Робокасса: ResultURL ─────────

@router.post("/billing/robokassa/result")
@router.get("/billing/robokassa/result")
async def robokassa_result(request: Request, db: AsyncSession = Depends(get_db)):
    """ResultURL Робокассы. Ответ должен быть ровно OK{InvId}, иначе Робокасса повторит уведомление.

    В кабинете Робокассы укажите:
      Result URL = https://<ваш-домен>/api/billing/robokassa/result
      метод = POST (или GET — поддерживаем оба).
    """
    from fastapi.responses import PlainTextResponse
    from ..payments.robokassa import RobokassaProvider

    # Параметры могут прийти и как form, и как query
    if request.method == "POST":
        form = await request.form()
        data = {k: str(v) for k, v in form.items()}
    else:
        data = dict(request.query_params)

    out_sum = data.get("OutSum") or data.get("out_sum") or ""
    inv_id = data.get("InvId") or data.get("inv_id") or data.get("InvoiceID") or ""
    signature = data.get("SignatureValue") or data.get("signaturevalue") or ""
    if not inv_id:
        return PlainTextResponse("bad request", status_code=400)

    shp = {k: v for k, v in data.items() if k.lower().startswith("shp_")}
    provider = RobokassaProvider()
    try:
        if not provider.verify_result_signature(out_sum, inv_id, signature, shp or None):
            return PlainTextResponse("bad sign", status_code=400)
    except RuntimeError:
        return PlainTextResponse("not configured", status_code=503)

    p = (await db.execute(
        select(Payment).where(Payment.provider == "robokassa", Payment.id == int(inv_id))
    )).scalars().first()
    if p is None:
        # неизвестный счёт — всё равно OK, чтобы Робокасса не долбила
        return PlainTextResponse(f"OK{inv_id}")

    try:
        result = await provider.fetch_payment(str(inv_id))
        # Для recurring: payment_method_id = InvId этого (родительского) платежа
        if result.status == "succeeded" and not result.payment_method_id:
            result.payment_method_id = str(inv_id)
            result.payment_method_label = "Робокасса (рекуррент)"
        await billing.apply_result(db, p, result)
    except Exception:
        # 5xx → Робокасса повторит; не подтверждаем
        return PlainTextResponse("error", status_code=502)

    return PlainTextResponse(f"OK{inv_id}")


# ───────── Демо-оплата (PAYMENT_PROVIDER=mock) ─────────

def _require_mock() -> None:
    if settings.payment_provider != "mock":
        raise HTTPException(404, "Not found")


@router.get("/billing/test-cards")
async def test_cards():
    _require_mock()
    return mock_pay.TEST_CARDS


class CardIn(BaseModel):
    number: str = Field(max_length=32)
    exp_month: int
    exp_year: int
    cvc: str = Field(max_length=4)
    holder: str = Field("", max_length=80)


def _validate_card(card: CardIn) -> str:
    number = re.sub(r"[\s-]", "", card.number)
    if not number.isdigit() or not 13 <= len(number) <= 19 or not mock_pay.luhn_ok(number):
        raise HTTPException(422, detail={"code": "invalid_card", "message": "Некорректный номер карты"})
    year = card.exp_year + 2000 if card.exp_year < 100 else card.exp_year
    now = utcnow()
    if not 1 <= card.exp_month <= 12 or (year, card.exp_month) < (now.year, now.month):
        raise HTTPException(422, detail={"code": "invalid_card", "message": "Срок действия карты истёк или указан неверно"})
    if not re.fullmatch(r"\d{3,4}", card.cvc):
        raise HTTPException(422, detail={"code": "invalid_card", "message": "Некорректный CVC"})
    return number


async def _complete_mock_payment_later(payment_id: int, method_id: str | None, label: str | None, delay_sec: float = 10.0) -> None:
    """Фоновая имитация: через delay_sec pending → succeeded + активация подписки."""
    await asyncio.sleep(delay_sec)
    from ..database import async_session
    try:
        async with async_session() as db:
            p = await db.get(Payment, payment_id)
            if p is None or p.status != "pending":
                return
            await billing.finalize_success(db, p, method_id, label)
    except Exception:
        pass


async def _schedule_mock_success(db: AsyncSession, p: Payment, method_id: str | None, label: str | None) -> None:
    delay = max(0.0, float(settings.mock_payment_delay_seconds))
    due = utcnow() + timedelta(seconds=delay)
    p.meta = {**(p.meta or {}), "pm": [method_id, label], "mock_scheduled": True, "mock_complete_at": due.isoformat()}
    await db.commit()
    if delay <= 0:
        await billing.finalize_success(db, p, method_id, label)
    else:
        asyncio.create_task(_complete_mock_payment_later(p.id, method_id, label, delay))
    await db.refresh(p)


@router.post("/billing/mock/{payment_id}/pay")
async def mock_pay_endpoint(payment_id: int, card: CardIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    _require_mock()
    p = await _own_payment(db, user, payment_id)
    if p.provider != "mock" or p.status != "pending":
        raise HTTPException(400, detail={"code": "bad_state", "message": "Платёж нельзя оплатить в текущем состоянии"})
    number = _validate_card(card)
    status, reason = mock_pay.evaluate_card(number)
    method_id, label = mock_pay.method_for_card(number)
    p.meta = {**(p.meta or {}), "card": {"brand": mock_pay.card_brand(number), "last4": number[-4:]}}      # номер целиком не храним
    if status == "succeeded":
        # Не дублируем оплату: оставляем pending и через 10 с переводим в paid + выдаём подписку
        await _schedule_mock_success(db, p, method_id, label)
    elif status == "requires_action":
        p.status = "requires_action"
        p.meta = {**p.meta, "pm": [method_id, label]}
        await db.commit()
    else:
        p.status, p.failure_reason = "failed", reason
        await db.commit()
    return billing.payment_dto(p)


class ThreeDsIn(BaseModel):
    approve: bool


@router.post("/billing/mock/{payment_id}/confirm-3ds")
async def mock_confirm_3ds(payment_id: int, data: ThreeDsIn, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    _require_mock()
    p = await _own_payment(db, user, payment_id)
    if p.provider != "mock" or p.status != "requires_action":
        raise HTTPException(400, detail={"code": "bad_state", "message": "Подтверждение не требуется"})
    if data.approve:
        method_id, label = (p.meta or {}).get("pm", [None, None])
        p.status = "pending"
        await _schedule_mock_success(db, p, method_id, label)
    else:
        p.status, p.failure_reason = "failed", "3-D Secure не пройден"
        await db.commit()
    return billing.payment_dto(p)


@router.post("/billing/demo/renew-now")
async def demo_renew_now(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Демо: «перематывает» конец периода на сейчас и запускает автопродление."""
    _require_mock()
    sub = await get_subscription(db, user)
    if sub.plan_code in ("free", "local"):
        raise HTTPException(400, detail={"code": "no_paid_plan", "message": "Нет платной подписки для продления"})
    sub.current_period_end = utcnow()
    sub.next_retry_at = None
    await db.commit()
    stats = await billing.process_renewals(db, user_id=user.id)
    await db.refresh(sub)
    return {"outcome": stats, "subscription": subscription_dto(sub)}


@router.post("/billing/demo/fail-next")
async def demo_fail_next(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Демо: следующее автосписание завершится отказом (имитация карты с нулевым балансом)."""
    _require_mock()
    sub = await get_subscription(db, user)
    if sub.plan_code in ("free", "local"):
        raise HTTPException(400, detail={"code": "no_paid_plan", "message": "Нет платной подписки"})
    sub.payment_method_id = f"mock_pm_fail_{utcnow().timestamp():.0f}"
    sub.payment_method_label = "Карта (демо: отказ списания)"
    await db.commit()
    return subscription_dto(sub)
