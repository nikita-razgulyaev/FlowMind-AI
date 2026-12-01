"""Интеграция с Робокассой (собственный клиент, без сторонних SDK).

Документация: https://docs.robokassa.ru/

- Создание платежа: ссылка на auth.robokassa.ru/Merchant/Index.aspx с подписью.
- Подтверждение: ResultURL (POST) — подпись проверяем, статус дополнительно уточняем через XML OpState.
- Recurring: первый платёж с Recurring=true, последующие — PreviousInvoiceID.
- Возвраты: Refund API (JWT) при наличии Password3.
"""
from __future__ import annotations

import hashlib
import json
import logging
from decimal import Decimal
from typing import Optional
from urllib.parse import quote, urlencode
from xml.etree import ElementTree as ET

import httpx

from ..config import settings
from ..models import Payment, User
from .base import PaymentProvider, PaymentResult

log = logging.getLogger("flowmind.robokassa")

PAY_URL = "https://auth.robokassa.ru/Merchant/Index.aspx"
PAY_URL_TEST = "https://auth.robokassa.ru/Merchant/Index.aspx"  # тот же URL, флаг IsTest=1
OPSTATE_URL = "https://auth.robokassa.ru/Merchant/WebService/Service.asmx/OpStateExt"
REFUND_URL = "https://services.robokassa.ru/RefundService/Refund/Create"


def _hash(algo: str, data: str) -> str:
    algo = (algo or "md5").lower()
    if algo == "sha256":
        return hashlib.sha256(data.encode("utf-8")).hexdigest()
    if algo == "sha512":
        return hashlib.sha512(data.encode("utf-8")).hexdigest()
    return hashlib.md5(data.encode("utf-8")).hexdigest()


def _rub(kopecks: int) -> str:
    """Сумма в рублях с двумя знаками после точки (требование Робокассы)."""
    return f"{Decimal(kopecks) / 100:.2f}"


class RobokassaProvider(PaymentProvider):
    name = "robokassa"

    def _cfg(self) -> tuple[str, str, str, str, str, bool]:
        login = (settings.robokassa_merchant_login or "").strip()
        p1 = (settings.robokassa_password1 or "").strip()
        p2 = (settings.robokassa_password2 or "").strip()
        p3 = (settings.robokassa_password3 or "").strip()
        algo = (settings.robokassa_hash_algo or "md5").lower()
        is_test = bool(settings.robokassa_is_test)
        if not login or not p1 or not p2:
            raise RuntimeError(
                "Робокасса не настроена: задайте ROBOKASSA_MERCHANT_LOGIN, "
                "ROBOKASSA_PASSWORD1 и ROBOKASSA_PASSWORD2"
            )
        return login, p1, p2, p3, algo, is_test

    def _receipt_json(self, user: User, description: str, amount_kopecks: int) -> Optional[str]:
        """Чек 54-ФЗ. Передаётся как JSON-строка и участвует в подписи."""
        if not settings.robokassa_receipts:
            return None
        sno = settings.robokassa_sno or "usn_income"
        tax = settings.robokassa_tax or "none"
        receipt = {
            "sno": sno,
            "items": [{
                "name": (description or "Подписка FlowMind AI")[:128],
                "quantity": 1,
                "sum": float(_rub(amount_kopecks)),
                "payment_method": "full_payment",
                "payment_object": "service",
                "tax": tax,
            }],
        }
        return json.dumps(receipt, ensure_ascii=False, separators=(",", ":"))

    def _sign_payment(
        self,
        login: str,
        out_sum: str,
        inv_id: int,
        password1: str,
        algo: str,
        receipt: Optional[str] = None,
    ) -> str:
        # MerchantLogin:OutSum:InvId[:Receipt]:Password1
        parts = [login, out_sum, str(inv_id)]
        if receipt:
            parts.append(receipt)
        parts.append(password1)
        return _hash(algo, ":".join(parts))

    def verify_result_signature(
        self,
        out_sum: str,
        inv_id: str,
        signature: str,
        shp: Optional[dict] = None,
    ) -> bool:
        """Проверка подписи ResultURL: OutSum:InvId:Password2[:Shp_*]."""
        _, _, p2, _, algo, _ = self._cfg()
        parts = [out_sum, str(inv_id), p2]
        if shp:
            for k in sorted(shp.keys()):
                parts.append(f"{k}={shp[k]}")
        expected = _hash(algo, ":".join(parts))
        return expected.lower() == (signature or "").lower()

    async def create_payment(
        self, *, payment: Payment, user: User, description: str, return_url: str
    ) -> PaymentResult:
        login, p1, _, _, algo, is_test = self._cfg()
        out_sum = _rub(payment.amount)
        inv_id = payment.id  # InvId = наш internal id
        receipt = self._receipt_json(user, description, payment.amount)
        signature = self._sign_payment(login, out_sum, inv_id, p1, algo, receipt)

        params: dict[str, str] = {
            "MerchantLogin": login,
            "OutSum": out_sum,
            "InvId": str(inv_id),
            "Description": (description or "FlowMind AI")[:100],
            "SignatureValue": signature,
            "Culture": "ru",
            "Encoding": "utf-8",
            "Email": user.email or "",
        }
        if receipt:
            # Receipt должен быть URL-encoded в query, но в POST — как есть
            params["Receipt"] = receipt
        if is_test:
            params["IsTest"] = "1"
        # Success/Fail — куда вернуть пользователя после оплаты
        if return_url:
            params["SuccessURL"] = return_url
            params["FailURL"] = return_url

        # Recurring: сохраняем возможность автопродления (первый платёж)
        if payment.kind in ("initial", "upgrade", "renewal"):
            params["Recurring"] = "true"

        # Shp_ — пользовательские параметры (не обязательны, но удобны для отладки)
        params["Shp_payment_id"] = str(payment.id)
        params["Shp_user_id"] = str(user.id)
        # Shp_* участвуют в подписи → пересчитываем
        shp_part = f":Shp_payment_id={payment.id}:Shp_user_id={user.id}"
        base = f"{login}:{out_sum}:{inv_id}"
        if receipt:
            base += f":{receipt}"
        base += f":{p1}{shp_part}"
        params["SignatureValue"] = _hash(algo, base)

        qs = urlencode({k: v for k, v in params.items() if k != "Receipt"}, quote_via=quote)
        if receipt:
            qs += f"&Receipt={quote(receipt, safe='')}"
        confirmation_url = f"{PAY_URL}?{qs}"

        return PaymentResult(
            status="pending",
            provider_payment_id=str(inv_id),  # у Робокассы «id» = InvId
            confirmation_url=confirmation_url,
        )

    async def fetch_payment(self, provider_payment_id: str) -> PaymentResult:
        """XML OpStateExt: StateCode 100 = оплачен, 50 = отменён, 60 = возврат и т.д."""
        login, _, p2, _, algo, _ = self._cfg()
        inv_id = str(provider_payment_id)
        signature = _hash(algo, f"{login}:{inv_id}:{p2}")
        params = {"MerchantLogin": login, "InvoiceID": inv_id, "Signature": signature}
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.get(OPSTATE_URL, params=params)
        if r.status_code >= 400:
            raise RuntimeError(f"Робокасса OpState {r.status_code}: {r.text[:200]}")

        try:
            root = ET.fromstring(r.text)
        except ET.ParseError as e:
            raise RuntimeError(f"Робокасса вернула не-XML: {e}") from e

        # Namespace-agnostic
        def text(tag: str) -> Optional[str]:
            for el in root.iter():
                if el.tag.endswith(tag) and el.text is not None:
                    return el.text.strip()
            return None

        code = text("StateCode") or text("ResultCode") or ""
        # 100 — оплата проведена, 50 — отменена, 60 — возврат, 10 — не найдена и т.д.
        mapped = {
            "100": "succeeded",
            "50": "failed",
            "60": "failed",  # возвращён — с точки зрения оплаты «не succeeded»
            "80": "pending",
            "10": "pending",
        }.get(code, "pending")
        reason = None
        if mapped == "failed":
            reason = text("StateDescription") or text("ResultDescription") or f"StateCode={code}"
        return PaymentResult(
            status=mapped,
            provider_payment_id=inv_id,
            failure_reason=reason,
        )

    async def charge_saved(
        self, *, payment: Payment, user: User, payment_method_id: str, description: str
    ) -> PaymentResult:
        """Рекуррентное списание: PreviousInvoiceID = InvId родительского платежа."""
        login, p1, _, _, algo, is_test = self._cfg()
        out_sum = _rub(payment.amount)
        inv_id = payment.id
        receipt = self._receipt_json(user, description, payment.amount)

        # Для recurring подпись: MerchantLogin:OutSum:InvId:PreviousInvoiceID:Password1
        # (Receipt если есть — между InvId и Password1 по правилам Робокассы)
        parts = [login, out_sum, str(inv_id)]
        if receipt:
            parts.append(receipt)
        # PreviousInvoiceID не всегда в подписи для всех режимов — передаём в параметрах
        parts.append(p1)
        signature = _hash(algo, ":".join(parts))

        # Рекуррент через ту же Index.aspx с PreviousInvoiceID
        params: dict[str, str] = {
            "MerchantLogin": login,
            "OutSum": out_sum,
            "InvId": str(inv_id),
            "PreviousInvoiceID": str(payment_method_id),
            "Description": (description or "Продление FlowMind AI")[:100],
            "SignatureValue": signature,
            "Culture": "ru",
        }
        if receipt:
            params["Receipt"] = receipt
        if is_test:
            params["IsTest"] = "1"

        # Server-to-server: POST без редиректа пользователя
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(PAY_URL, data=params)
        # Робокасса при recurring может сразу вернуть результат или редирект
        # Надёжнее после вызова уточнить через OpState
        try:
            return await self.fetch_payment(str(inv_id))
        except Exception:
            if r.status_code < 400:
                return PaymentResult(status="pending", provider_payment_id=str(inv_id))
            raise RuntimeError(f"Робокасса recurring {r.status_code}: {r.text[:200]}")

    async def create_refund(
        self,
        *,
        op_key: str,
        amount_kopecks: Optional[int] = None,
        description: str = "Возврат",
    ) -> dict:
        """Инициация возврата через JWT Refund API.

        op_key — уникальный ключ операции из OpStateExt (OpKey).
        amount_kopecks=None → полный возврат.
        Требует ROBOKASSA_PASSWORD3.
        """
        _, _, _, p3, algo, _ = self._cfg()
        if not p3:
            raise RuntimeError(
                "Для возвратов задайте ROBOKASSA_PASSWORD3 (технический пароль №3 в кабинете Робокассы)"
            )

        # Упрощённый JWT HS256 без внешних зависимостей
        import base64
        import time

        def b64url(data: bytes) -> str:
            return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

        header = b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
        payload_obj: dict = {"OpKey": op_key}
        if amount_kopecks is not None:
            payload_obj["RefundSum"] = float(_rub(amount_kopecks))
        payload = b64url(json.dumps(payload_obj, separators=(",", ":")).encode())
        signing_input = f"{header}.{payload}".encode()
        sig = hashlib.sha256  # HS256
        import hmac
        signature = b64url(hmac.new(p3.encode(), signing_input, hashlib.sha256).digest())
        token = f"{header}.{payload}.{signature}"

        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.post(
                REFUND_URL,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                json={"token": token},  # некоторые версии ждут тело с JWT
            )
        # API может принимать JWT в заголовке или теле — пробуем оба варианта при ошибке
        if r.status_code >= 400:
            async with httpx.AsyncClient(timeout=30.0) as client:
                r = await client.post(
                    REFUND_URL,
                    headers={"Content-Type": "application/json"},
                    content=token,
                )
        if r.status_code >= 400:
            raise RuntimeError(f"Робокасса Refund {r.status_code}: {r.text[:300]}")
        try:
            return r.json()
        except Exception:
            return {"raw": r.text[:500], "status_code": r.status_code}

    async def get_op_key(self, inv_id: str) -> Optional[str]:
        """Достаёт OpKey из OpStateExt (нужен для возврата)."""
        login, _, p2, _, algo, _ = self._cfg()
        signature = _hash(algo, f"{login}:{inv_id}:{p2}")
        params = {"MerchantLogin": login, "InvoiceID": inv_id, "Signature": signature}
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.get(OPSTATE_URL, params=params)
        if r.status_code >= 400:
            return None
        try:
            root = ET.fromstring(r.text)
        except ET.ParseError:
            return None
        for el in root.iter():
            if el.tag.endswith("OpKey") and el.text:
                return el.text.strip()
        return None
