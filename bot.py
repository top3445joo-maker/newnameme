import asyncio
import base64
import io
import json
import os
import sys
from urllib.parse import quote

import qrcode
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.types import (BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
                           KeyboardButton, Message, ReplyKeyboardMarkup, WebAppInfo)

import db
import logic
import payments

bot = Bot(os.environ["BOT_TOKEN"])
dp = Dispatcher()
WEBAPP_URL = os.environ["WEBAPP_URL"]              # https://<логин>.github.io/<репозиторий>/web/
# api.py с туннелем cloudflared сам пишет свой адрес в этот файл, поэтому вписывать его руками не нужно
API_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "адрес сервера.txt")


def api_public_url():
    """wss://.../ws из переменной API_PUBLIC_URL или из файла. Без адреса магазин, друзья и календарь не работают."""
    urls = [os.environ.get("API_PUBLIC_URL", "")]
    if os.path.exists(API_FILE):
        with open(API_FILE, encoding="utf-8") as f:
            urls.append(f.read().strip())
    # в .bat мог остаться образец wss://АДРЕС-ИЗ-NGROK/ws, его пропускаем
    return next((u for u in urls if u.startswith(("wss://", "ws://")) and u.isascii()), "")


def pack(payload):
    # данные едут в приложение параметром ?d=, base64url без "=". После # класть нельзя: туда Telegram пишет свои tgWebAppData
    return base64.urlsafe_b64encode(json.dumps(payload, ensure_ascii=False, default=str).encode()).decode().rstrip("=")


async def me(user):
    pet = await db.active_pet(user["id"])
    items = [i for i in await db.owned_items(user["id"]) if i["is_equipped"] and i["kind"] != "pet"]
    return {
        "name": user["name"], "level": user["level"], "xp": user["xp"], "streak": user["streak_days"],
        "premium": logic.premium(user), "hints": await logic.hints_left(user), "friend_code": user["friend_code"],
        "pet": {"name": pet["pet_name"], "image": pet["image"], "rarity": pet["rarity"]} if pet else None,
        "wear": [i["image"] for i in items if i["kind"] == "pet_wear"],
        "color": next((i["image"] for i in items if i["kind"] == "profile_color"), None),
    }


def short(t, with_answer):
    # с ответом приложение показывает «верно/неверно» сразу; XP всё равно считает бот по базе
    keys = ["id", "topic", "level", "type", "text", "options", "intro_hint", "hint", "repeat"]
    if with_answer:
        keys += ["answer", "explanation"]
    return {k: t.get(k) for k in keys}


async def app_url(user, mode):
    tasks = await (db.test_tasks() if mode == "test" else logic.tasks_for_day(user))
    pet = await db.active_pet(user["id"])
    payload = {"mode": mode, "me": await me(user), "tasks": [short(t, mode == "day") for t in tasks]}
    if mode == "day":
        payload["cards"] = [{"id": c["id"], "text": c["text"], "topic": c["topic"],
                             "chance": logic.card_chance(c, pet and pet["rarity"])} for c in await db.random_cards(3)]
    url = f"{WEBAPP_URL}?d={pack(payload)}"
    api = api_public_url()
    if api:
        url += "&api=" + quote(api, safe="")
    return url


async def keyboard(user):
    # sendData работает только с кнопки обычной клавиатуры, с inline-кнопки не работает
    row = [KeyboardButton(text="Решать", web_app=WebAppInfo(url=await app_url(user, "day")))]
    if not user["level"]:
        row.append(KeyboardButton(text="Мини-тест", web_app=WebAppInfo(url=await app_url(user, "test"))))
    return ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[row])


async def get_or_create(tg_user):
    user = await db.get_user(tg_user.id)
    if not user:
        user = await db.create_user(tg_user.id, tg_user.first_name or "Ученик", logic.friend_code())
    return user


@dp.message(CommandStart())
async def start(msg: Message):
    user = await get_or_create(msg.from_user)
    if not user["level"]:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=f"Уровень {n}", callback_data=f"level:{n}") for n in (1, 2, 3)]])
        await msg.answer("Привет! Чтобы подобрать задачи, пройди мини-тест кнопкой «Мини-тест» внизу "
                         "или выбери уровень сам: 1 — школьный этап, 2 — областной, 3 — республиканский.",
                         reply_markup=await keyboard(user))
        await msg.answer("Выбрать уровень:", reply_markup=kb)
        return
    await msg.answer(f"Задачи на сегодня готовы. Дней подряд: {user['streak_days']}", reply_markup=await keyboard(user))


@dp.callback_query(F.data.startswith("level:"))
async def choose_level(call: CallbackQuery):
    user = await get_or_create(call.from_user)
    await db.set_level(user["id"], int(call.data.split(":")[1]))
    user = await db.user_by_id(user["id"])
    await call.message.answer(f"Уровень {user['level']}. Жми «Решать»", reply_markup=await keyboard(user))
    await call.answer()


@dp.message(Command("test"))
async def test(msg: Message):
    user = await get_or_create(msg.from_user)
    kb = ReplyKeyboardMarkup(resize_keyboard=True, keyboard=[[
        KeyboardButton(text="Мини-тест", web_app=WebAppInfo(url=await app_url(user, "test")))]])
    await msg.answer("10 задач от лёгких к трудным. По ответам бот выставит уровень.", reply_markup=kb)


@dp.message(Command("help"))
async def help_(msg: Message):
    await msg.answer(HELP)


@dp.message(Command("myid"))
async def my_id(msg: Message):
    await msg.answer(f"Твой номер: {msg.from_user.id}")


@dp.message(Command("stats"))
async def stats(msg: Message):
    user = await get_or_create(msg.from_user)
    s = await db.stats(user["id"])
    weak = [f"{t['topic']} ({t['percent']}%)" for t in s["topics"] if t["percent"] < 60]
    await msg.answer(
        f"Уровень: {s['level'] or 'не выбран'}\nДней подряд: {s['streak']}\nXP: {s['xp']}\n"
        f"Средняя оценка: {s['avg_grade'] or 'пока нет'}\nВерно всего: {s['percent']}% из {s['answers']}\n"
        f"Место среди друзей: {s['place']}\n" + (f"Слабые темы: {', '.join(weak)}" if weak else "Слабых тем нет"))


@dp.message(F.web_app_data)
async def from_app(msg: Message):
    user = await get_or_create(msg.from_user)
    try:
        sent = json.loads(msg.web_app_data.data)
        answers = sent["answers"]
    except (json.JSONDecodeError, KeyError, TypeError):
        await msg.answer("Не получилось прочитать ответы. Открой задачи ещё раз.")
        return
    if not answers:
        await msg.answer("Ответов нет. Открой задачи ещё раз.", reply_markup=await keyboard(user))
        return
    text = await (logic.finish_test(user, sent) if sent.get("mode") == "test" else logic.finish_day(user, sent))
    user = await db.user_by_id(user["id"])
    await msg.answer(text, reply_markup=await keyboard(user))


async def staff(msg, roles=("manager", "admin")):
    user = await db.get_user(msg.from_user.id)
    if not user or user["role"] not in roles:
        await msg.answer("Команда недоступна")
        return None
    return user


def json_arg(msg, command):
    try:
        return json.loads(msg.text.removeprefix(command).strip())
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON не читается: {e.msg}, позиция {e.pos}") from e


@dp.message(Command("add"))
async def add_task(msg: Message):
    """/add {"topic": "Теория чисел", "level": 2, "type": "choice", "options": ["1","3","7","9"], "text": "...", "answer": "9"}
    Карточка: {"topic": ..., "level": 2, "text": "Остаток {a}^{n} на {m}", "is_card": true,
               "card_values": [{"a": 3, "n": 25, "m": 7, "answer": "3"}], "catch_chance": 0.2}"""
    user = await staff(msg)
    if not user:
        return
    try:
        task = json_arg(msg, "/add")
        if not task.get("is_card") and not task.get("answer"):
            raise ValueError("без ответа задача не сохраняется")
        task_id = await db.add_task(user["id"], task)
    except (ValueError, KeyError) as e:
        await msg.answer(f"Не добавлено: {e}")
        return
    await msg.answer(f"Добавлено, номер {task_id}")


@dp.message(Command("olymp"))
async def olympiad(msg: Message):
    """/olymp {"title": "IMO 2027", "level": "international", "country": "Венгрия", "starts_on": "2027-07-16"}
    /olymp {"id": 3, "starts_on": "2027-01-12"} — поменять дату, когда её объявили"""
    if not await staff(msg):
        return
    try:
        ev = json_arg(msg, "/olymp")
        if "id" in ev:
            await db.update_olympiad(ev.pop("id"), ev)
            await msg.answer("Олимпиада изменена, напоминания участников передвинуты")
        else:
            await db.add_olympiad(ev)
            await msg.answer("Олимпиада добавлена в календарь")
    except (ValueError, KeyError) as e:
        await msg.answer(f"Не сохранено: {e}")


@dp.message(Command("role"))
async def role(msg: Message):
    if not await staff(msg, roles=("admin",)):
        return
    parts = msg.text.split()
    if len(parts) != 3 or parts[2] not in ("student", "manager", "admin") or not parts[1].isdigit():
        await msg.answer("Пример: /role 123456789 manager")
        return
    await db.set_role(int(parts[1]), parts[2])
    await msg.answer(f"Роль {parts[2]} выдана")


@dp.message(Command("buy"))
async def buy(msg: Message):
    items = [i for i in await db.shop() if i["price"] is not None]
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f'{i["name"]} · {i["price"]:.0f} тг', callback_data=f'buy:{i["id"]}')] for i in items])
    await msg.answer("Покупки за деньги. Задачи доступны всем одинаково, покупки дают только XP, подсказки и внешний вид.",
                     reply_markup=kb)


@dp.callback_query(F.data.startswith("buy:"))
async def buy_item(call: CallbackQuery):
    await call.answer()
    if not payments.enabled():
        await call.message.answer("Оплата не настроена: нужны FREEDOM_MERCHANT_ID и FREEDOM_SECRET")
        return
    user = await get_or_create(call.from_user)
    item = await db.shop_item(int(call.data.split(":")[1]))
    order_id = await db.create_order(user["id"], item["id"], item["price"], "qr")
    try:
        payment_id, url = await payments.create_payment(order_id, float(item["price"]), item["name"])
    except RuntimeError as e:
        await db.mark_failed(order_id)
        await call.message.answer(f"Платёж не создан. {e}")
        return
    await db.set_payment_id(order_id, payment_id)
    png = io.BytesIO()
    qrcode.make(url).save(png)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Оплатить", url=url)],
        [InlineKeyboardButton(text="Проверить оплату", callback_data=f"paid:{order_id}")]])
    await call.message.answer_photo(BufferedInputFile(png.getvalue(), "pay.png"),
                                    caption=f"{item['name']}, {item['price']:.0f} тг. Тестовый режим.", reply_markup=kb)


@dp.callback_query(F.data.startswith("paid:"))
async def check_paid(call: CallbackQuery):
    order_id = int(call.data.split(":")[1])
    o = await db.order(order_id)
    user = await db.get_user(call.from_user.id)
    if not o or not user or o["user_id"] != user["id"]:
        await call.answer("Заказ не найден", show_alert=True)
        return
    if o["payment_status"] == "paid":
        await call.answer("Уже оплачено", show_alert=True)
        return
    try:
        status = await payments.payment_status(order_id, o["provider_txn_id"])
    except RuntimeError as e:
        await call.answer(str(e)[:190], show_alert=True)
        return
    if status == "success":
        await db.mark_paid(order_id, o["provider_txn_id"])
        await call.message.answer(f"Оплачено: {o['name']}. Спасибо!", reply_markup=await keyboard(await db.user_by_id(user["id"])))
        await call.answer()
    elif status in ("failed", "revoked", "refunded"):
        await db.mark_failed(order_id)
        await call.answer("Платёж не прошёл", show_alert=True)
    else:
        await call.answer("Оплата ещё не пришла, попробуй через минуту", show_alert=True)


async def reminders():
    while True:
        for r in await db.due_reminders():
            when = f" ({r['starts_on']:%d.%m.%Y})" if r["starts_on"] else ""
            text = f"🔔 Напоминание\n\n{r['title']}{when}" + (f"\n{r['note']}" if r["note"] else "")
            try:
                await bot.send_message(r["tg_id"], text)
            except (TelegramForbiddenError, TelegramBadRequest) as e:  # бот заблокирован или чат удалён, заметка остаётся в календаре
                print("напоминание не ушло:", r["tg_id"], e)
        await asyncio.sleep(60)


async def main():
    print("Сервер для приложения:", api_public_url() or "не задан, запустите «запуск сервера.bat»")
    await asyncio.gather(dp.start_polling(bot), reminders())


if __name__ == "__main__":
    # на Windows асинхронный psycopg не работает с ProactorEventLoop, который там стоит по умолчанию
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop if sys.platform == 'win32' else None)
