"""Freedom Pay: создание платежа и проверка статуса.

Подпись по документации: все поля pg_ сортируются по имени, впереди имя скрипта, в конце секретный ключ,
значения через ";", от строки берётся md5. Пример: init_payment.php;25;test;<merchant>;23;molbulak;<secret>
"""
import hashlib
import os
import secrets
import xml.etree.ElementTree as ET

import aiohttp

MERCHANT_ID = os.environ.get("FREEDOM_MERCHANT_ID", "")
SECRET = os.environ.get("FREEDOM_SECRET", "")
API = os.environ.get("FREEDOM_API", "https://api.freedompay.kz")


def sign(script, fields):
    values = [str(fields[k]) for k in sorted(fields) if k != "pg_sig"]
    return hashlib.md5(";".join([script, *values, SECRET]).encode()).hexdigest()


async def call(script, fields):
    fields = {"pg_merchant_id": MERCHANT_ID, "pg_salt": secrets.token_hex(8), **fields}
    fields["pg_sig"] = sign(script, fields)
    async with aiohttp.ClientSession() as s:
        async with s.post(f"{API}/{script}", data=fields, timeout=aiohttp.ClientTimeout(total=20)) as r:
            text = await r.text()
    root = ET.fromstring(text)
    answer = {el.tag: (el.text or "") for el in root}
    if answer.get("pg_status") != "ok":
        raise RuntimeError(f"Freedom Pay: {answer.get('pg_error_description') or text[:200]}")
    # Ответ подписан так же, с именем того же скрипта. Если в ответе есть вложенные списки
    # (возвраты в get_status3), их подпись считается иначе, такие ответы не проверяем
    nested = any(len(el) for el in root)
    if not nested and os.environ.get("FREEDOM_CHECK_SIG", "1") == "1":
        if answer.get("pg_sig") != sign(script, {k: v for k, v in answer.items() if k.startswith("pg_")}):
            raise RuntimeError("Freedom Pay: подпись ответа не совпала")
    return answer


async def create_payment(order_id, amount, description):
    """Возвращает (pg_payment_id, ссылка на оплату). Платёж создаётся в тестовом режиме."""
    answer = await call("init_payment.php", {
        "pg_order_id": order_id,
        "pg_amount": f"{amount:.2f}",
        "pg_currency": "KZT",
        "pg_description": description,
        "pg_testing_mode": 1,
        "pg_language": "ru",
        "pg_lifetime": 86400,
    })
    return answer["pg_payment_id"], answer["pg_redirect_url"]


async def payment_status(order_id, payment_id):
    """'success', 'pending', 'failed' и т.п. из pg_payment_status."""
    answer = await call("get_status3.php", {"pg_order_id": order_id, "pg_payment_id": payment_id})
    return answer.get("pg_payment_status", "")


def enabled():
    return bool(MERCHANT_ID and SECRET)
