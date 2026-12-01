import asyncio
import hashlib
import hmac
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import timedelta
from urllib.parse import parse_qsl

from aiohttp import WSMsgType, web

import db
import logic

BOT_TOKEN = os.environ["BOT_TOKEN"]
ROUND_SEC = 60
MAX_ROUNDS = {"duel": 6, "team": 8, "race": 5, "host": 10}
PRIZE = [30, 20, 10]          # XP за первое, второе и третье место
rooms = {}                    # code -> комната; комнаты живут в памяти, итоги пишутся в базу
room_of_ws = {}               # id(ws) -> code комнаты, в которой сидит это подключение


def check_init_data(init_data):
    """Проверка подписи initData по правилам Telegram. Возвращает пользователя Telegram или None."""
    fields = dict(parse_qsl(init_data))
    got = fields.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    if not got or not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got):
        return None
    return json.loads(fields["user"])


def dumps(x):
    # даты и NUMERIC из базы json сам не умеет
    return json.dumps(x, default=str, ensure_ascii=False)


async def send(ws, type_, **kw):
    if ws is None or ws.closed:
        return
    try:
        await ws.send_json({"type": type_, **kw}, dumps=dumps)
    except ConnectionResetError:
        pass        # игрок закрыл приложение посреди рассылки, остальным отправляем дальше


# ---------- мини-олимпиады ----------

def room_state(room):
    return {
        "code": room["code"], "mode": room["mode"], "status": room["status"], "owner": room["owner"],
        "round": room["round_no"], "max_rounds": MAX_ROUNDS[room["mode"]],
        "turn": room["order"][room["turn"] % len(room["order"])] if room["order"] and room["mode"] in ("duel", "team") else None,
        "players": [{"id": uid, "name": p["name"], "team": p["team"], "host": p["host"], "online": p["ws"] is not None,
                     "score": room["scores"].get(uid, 0)} for uid, p in room["players"].items()],
    }


async def broadcast(to_room, type_, **kw):
    # параметр не room: иначе он столкнётся с полем room=... в сообщении
    for p in to_room["players"].values():
        await send(p["ws"], type_, **kw)


async def push_state(room):
    await broadcast(room, "room", room=room_state(room))


async def create_room(ws, user, mode):
    if mode not in MAX_ROUNDS:
        return await send(ws, "error", text="Нет такого режима")
    code = logic.room_code()
    while code in rooms:
        code = logic.room_code()
    room_id = await db.create_room(code, user["id"], mode)
    rooms[code] = {"id": room_id, "code": code, "mode": mode, "owner": user["id"], "status": "waiting",
                   "players": {}, "order": [], "turn": 0, "round_no": 0, "cur": None, "scores": {}, "timer": None}
    await join_room(ws, user, code)


async def join_room(ws, user, code):
    room = rooms.get(code.upper())
    if not room or room["status"] == "finished":
        return await send(ws, "error", text="Мини-олимпиада не найдена или уже закончилась")
    uid = user["id"]
    if uid not in room["players"]:
        if room["status"] != "waiting":
            return await send(ws, "error", text="Мини-олимпиада уже идёт")
        if room["mode"] == "duel" and len(room["players"]) >= 2 or len(room["players"]) >= 21:
            return await send(ws, "error", text="Мест нет")
        team = None
        if room["mode"] == "team":
            sizes = [sum(p["team"] == t for p in room["players"].values()) for t in (1, 2)]
            team = 1 if sizes[0] <= sizes[1] else 2
            if min(sizes) >= 2:
                return await send(ws, "error", text="В режиме 2 на 2 уже 4 игрока")
        host = room["mode"] == "host" and uid == room["owner"]
        room["players"][uid] = {"ws": ws, "name": user["name"], "team": team, "host": host}
        room["scores"][uid] = 0
        await db.join_room(room["id"], uid, team)
    else:
        room["players"][uid]["ws"] = ws          # переподключился
    room_of_ws[id(ws)] = room["code"]
    await push_state(room)
    if room["cur"] and uid in room["cur"]["targets"] and uid not in room["cur"]["answers"]:
        await send(ws, "task", **public_task(room))


async def leave_room(user, ws):
    code = room_of_ws.get(id(ws))
    room = rooms.get(code)
    if not room or user["id"] not in room["players"]:
        return
    if room["status"] == "waiting":
        del room["players"][user["id"]]
        room["scores"].pop(user["id"], None)
        if not room["players"]:
            rooms.pop(code, None)
            await db.set_room_status(room["id"], "finished")
            return
    else:
        room["players"][user["id"]]["ws"] = None
    await push_state(room)


async def start_room(ws, user):
    room = rooms.get(room_of_ws.get(id(ws)))
    if not room or room["owner"] != user["id"] or room["status"] != "waiting":
        return
    solvers = [uid for uid, p in room["players"].items() if not p["host"]]
    need = {"duel": 2, "team": 4, "race": 2, "host": 1}[room["mode"]]
    if len(solvers) < need:
        return await send(ws, "error", text=f"Нужно игроков: {need}")
    room["status"] = "playing"
    room["order"] = solvers if room["mode"] == "duel" else sorted(solvers, key=lambda u: (room["players"][u]["team"] or 0, u))
    await db.set_room_status(room["id"], "playing")
    await push_state(room)
    if room["mode"] == "race":
        await next_round(room, await db.any_card(), thrown_by=None)


def targets_for(room, thrown_by):
    players = room["players"]
    if room["mode"] == "duel":
        return {u for u in players if u != thrown_by}
    if room["mode"] == "team":
        return {u for u, p in players.items() if p["team"] != players[thrown_by]["team"]}
    return {u for u, p in players.items() if not p["host"]}      # гонка и с ведущим: все, кроме ведущего


def public_task(room):
    cur = room["cur"]
    return {"round": room["round_no"], "text": cur["text"], "topic": cur["topic"],
            "thrown_by": cur["thrown_by"], "limit_sec": ROUND_SEC,
            "left_sec": max(0, ROUND_SEC - int(time.monotonic() - cur["started"]))}


async def next_round(room, card, thrown_by):
    text, params, answer = logic.card_values(card)
    room["round_no"] += 1
    room["cur"] = {"task_id": card["id"], "topic": card["topic"], "text": text, "params": params, "answer": answer,
                   "thrown_by": thrown_by, "targets": targets_for(room, thrown_by), "answers": {},
                   "started": time.monotonic()}
    for uid, p in room["players"].items():
        if uid in room["cur"]["targets"]:
            await send(p["ws"], "task", **public_task(room))
        else:
            await send(p["ws"], "watch", **public_task(room))
    room["timer"] = asyncio.create_task(round_timeout(room, room["round_no"]))


async def round_timeout(room, round_no):
    await asyncio.sleep(ROUND_SEC)
    if room["cur"] and room["round_no"] == round_no:
        await close_round(room)


async def throw(ws, user, card_id):
    room = rooms.get(room_of_ws.get(id(ws)))
    if not room or room["status"] != "playing" or room["cur"]:
        return
    uid = user["id"]
    if room["mode"] in ("duel", "team"):
        if room["order"][room["turn"] % len(room["order"])] != uid:
            return await send(ws, "error", text="Сейчас не твой ход")
    elif room["mode"] == "host" and uid != room["owner"]:
        return await send(ws, "error", text="Задачи бросает ведущий")
    elif room["mode"] == "race":
        return
    mine = {c["id"] for c in await db.my_cards(uid)}
    card = await db.card(card_id) if card_id in mine else None
    if not card:
        # карточек нет или чужая: бросаем случайную, чтобы игра не вставала
        card = await db.any_card()
    await next_round(room, card, uid)


async def answer(ws, user, given):
    room = rooms.get(room_of_ws.get(id(ws)))
    cur = room and room["cur"]
    if not cur or user["id"] not in cur["targets"] or user["id"] in cur["answers"]:
        return
    ok = logic.same_answer(str(given), cur["answer"])
    ms = int((time.monotonic() - cur["started"]) * 1000)
    cur["answers"][user["id"]] = (ok, ms)
    await db.save_room_answer(room["id"], room["round_no"], cur["task_id"], cur["params"], cur["thrown_by"],
                              user["id"], str(given), ok, ms)
    await send(ws, "answered", ok=ok)
    online_targets = {u for u in cur["targets"] if room["players"][u]["ws"] is not None}
    # пока шла запись в базу, раунд мог закрыть ответ другого игрока
    if room["cur"] is cur and online_targets <= set(cur["answers"]):
        await close_round(room)


async def close_round(room):
    cur, room["cur"] = room["cur"], None
    if cur is None:
        return
    if room["timer"] and room["timer"] is not asyncio.current_task():
        room["timer"].cancel()
    points = logic.round_points(room["mode"], cur["answers"], cur["thrown_by"])
    for uid, pt in points.items():
        room["scores"][uid] = room["scores"].get(uid, 0) + pt
    await broadcast(room, "result", round=room["round_no"], answer=cur["answer"], points=points,
                    answers={uid: {"ok": ok, "ms": ms} for uid, (ok, ms) in cur["answers"].items()})
    room["turn"] += 1
    if room["round_no"] >= MAX_ROUNDS[room["mode"]]:
        return await finish(room)
    await push_state(room)
    if room["mode"] == "race":
        await asyncio.sleep(3)
        if room["status"] == "playing":
            await next_round(room, await db.any_card(), thrown_by=None)


async def finish(room):
    room["status"] = "finished"
    scores = {u: s for u, s in room["scores"].items() if not room["players"][u]["host"]}
    if room["mode"] == "team":
        # в командном режиме места по сумме очков команды
        team_sum = {t: sum(s for u, s in scores.items() if room["players"][u]["team"] == t) for t in (1, 2)}
        places = {u: 1 if team_sum[room["players"][u]["team"]] >= max(team_sum.values()) else 2 for u in scores}
    else:
        places = logic.places(scores)
    prize = {u: PRIZE[p - 1] for u, p in places.items() if p <= len(PRIZE) and scores[u] > 0}
    await db.finish_room(room["id"], scores, places, prize)
    await push_state(room)
    await broadcast(room, "finished", places=places, scores=scores, prize=prize)
    rooms.pop(room["code"], None)


# ---------- остальные запросы ----------

async def profile(user_id):
    user = await db.user_by_id(user_id)
    pet = await db.active_pet(user_id)
    items = await db.owned_items(user_id)
    return {
        "id": user["id"], "name": user["name"], "level": user["level"], "xp": user["xp"], "streak": user["streak_days"],
        "friend_code": user["friend_code"], "premium_until": user["premium_until"], "email": user["email"],
        "hints": await logic.hints_left(user),
        "pet": pet and {**pet, "luck": int(logic.RARITY_LUCK[pet["rarity"]] * 100), "spoken": await db.pet_hints_spoken(user_id),
                        "days": (time.time() - pet["bought_at"].timestamp()) // 86400},
        "items": items, "cards": await db.my_cards(user_id),
    }


async def handle(ws, user, msg):
    t = msg["type"]
    uid = user["id"]
    if t == "profile":
        await send(ws, "profile", profile=await profile(uid))
    elif t == "stats":
        await send(ws, "stats", stats=await db.stats(uid))
    elif t == "check":
        # мгновенная проверка задачи дня; итог всё равно считает бот по sendData
        task = (await db.tasks_by_ids([int(msg["task_id"])]) or [None])[0]
        if task and not task["is_card"]:
            await send(ws, "checked", task_id=task["id"], ok=logic.is_correct(task, str(msg["answer"])),
                       right=task["answer"], explanation=task["explanation"])
    elif t == "shop":
        owned = {i["item_id"] for i in await db.owned_items(uid)}
        items = await db.shop(msg.get("kind"))
        await send(ws, "shop", kind=msg.get("kind"), xp=(await db.user_by_id(uid))["xp"],
                   items=[{**i, "owned": i["id"] in owned} for i in items])
    elif t == "buy_xp":
        ok = await db.buy_for_xp(uid, int(msg["item_id"]))
        await send(ws, "bought", ok=ok, xp=(await db.user_by_id(uid))["xp"])
    elif t == "equip":
        await db.equip(uid, int(msg["id"]))
        await send(ws, "profile", profile=await profile(uid))
    elif t == "rename_pet":
        await db.rename_pet(uid, int(msg["id"]), str(msg["name"]).strip() or "Питомец")
        await send(ws, "profile", profile=await profile(uid))
    elif t == "friends":
        await send(ws, "friends", list=await db.friends(uid), requests=await db.friend_requests(uid), code=user["friend_code"])
    elif t == "add_friend":
        await send(ws, "friend_added", ok=await db.add_friend(uid, str(msg["code"]).strip().upper()) is not None)
    elif t == "accept_friend":
        await db.accept_friend(uid, int(msg["id"]))
        await send(ws, "friends", list=await db.friends(uid), requests=await db.friend_requests(uid), code=user["friend_code"])
    elif t == "remove_friend":
        await db.remove_friend(uid, int(msg["id"]))
        await send(ws, "friends", list=await db.friends(uid), requests=await db.friend_requests(uid), code=user["friend_code"])
    elif t == "friend_profile":
        if await db.are_friends(uid, int(msg["id"])):
            p = await profile(int(msg["id"]))
            del p["email"]
            await send(ws, "friend_profile", profile=p)
    elif t == "calendar":
        tab = msg.get("tab", "all")
        events = await db.my_notes(uid) if tab == "mine" else await db.olympiads(tab)
        await send(ws, "calendar", tab=tab, events=events, mine=await db.my_notes(uid))
    elif t == "add_note":
        await db.add_note(uid, str(msg["title"]) or "Заметка", msg.get("date"), msg.get("note"), msg.get("remind_at"))
        await send(ws, "note_saved")
    elif t == "delete_note":
        await db.delete_note(uid, int(msg["id"]))
        await send(ws, "note_saved")
    elif t == "join_olympiad":
        ev = await db.olympiad(int(msg["id"]))
        if ev:
            # напоминание за день до начала, в 18:00
            remind = f"{ev['starts_on'] - timedelta(days=1)} 18:00" if ev["starts_on"] else None
            await db.add_note(uid, f"Участвую: {ev['title']}", ev["starts_on"], ev["note"], remind, ev["id"])
            await send(ws, "note_saved")
    elif t == "bind_email":
        email = str(msg["email"]).strip().lower()
        if "@" not in email or len(str(msg["password"])) < 6:
            return await send(ws, "error", text="Нужна почта и пароль от 6 символов")
        other = await db.user_by_email(email)
        if other and other["id"] != uid:
            return await send(ws, "error", text="Эта почта уже привязана к другому аккаунту")
        await db.bind_email(uid, email, logic.hash_password(str(msg["password"])))
        await send(ws, "email_bound")
    elif t == "create_room":
        await create_room(ws, user, msg.get("mode"))
    elif t == "join":
        await join_room(ws, user, str(msg.get("code", "")))
    elif t == "leave":
        await leave_room(user, ws)
        room_of_ws.pop(id(ws), None)
    elif t == "start":
        await start_room(ws, user)
    elif t == "my_cards":
        await send(ws, "my_cards", cards=await db.my_cards(uid))
    elif t == "throw":
        await throw(ws, user, int(msg.get("card_id") or 0))
    elif t == "answer":
        await answer(ws, user, msg.get("answer", ""))
    elif t == "end":
        room = rooms.get(room_of_ws.get(id(ws)))
        if room and room["owner"] == uid and room["status"] == "playing":
            if room["cur"]:
                await close_round(room)
            if room["status"] == "playing":
                await finish(room)
    else:
        await send(ws, "error", text=f"неизвестный запрос {t}")


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=30)
    await ws.prepare(request)
    tg_user = check_init_data(request.query.get("init", ""))
    if not tg_user:
        # чаще всего в «запуск сервера.bat» и «запуск бота.bat» разные токены
        print("отказ: подпись initData не сошлась, проверьте BOT_TOKEN")
        await ws.close(message=b"bad initData")
        return ws
    user = await db.get_user(tg_user["id"])
    print("подключился", tg_user.get("first_name"), "" if user else "(ещё не нажал /start)")
    await send(ws, "hello", registered=user is not None)
    async for m in ws:
        if m.type != WSMsgType.TEXT:
            continue
        msg = json.loads(m.data)
        if msg.get("type") == "login":
            # вход с нового Telegram по почте и паролю
            old = await db.user_by_email(str(msg.get("email", "")).strip().lower())
            ok = bool(old and logic.check_password(str(msg.get("password", "")), old["password_hash"]))
            if ok:
                await db.move_account(old["id"], tg_user["id"])
                user = await db.get_user(tg_user["id"])
            await send(ws, "login", ok=ok)
        elif user:
            try:
                await handle(ws, user, msg)
            except (KeyError, ValueError, TypeError) as e:
                await send(ws, "error", text=f"неверный запрос: {e}")
            user = await db.get_user(tg_user["id"]) or user
        else:
            await send(ws, "error", text="Сначала нажми /start в боте или войди по почте")
    if user:
        await leave_room(user, ws)
    room_of_ws.pop(id(ws), None)
    return ws


def find_cloudflared():
    return shutil.which("cloudflared") or next(
        (p for p in (r"C:\Program Files (x86)\cloudflared\cloudflared.exe", r"C:\Program Files\cloudflared\cloudflared.exe")
         if os.path.exists(p)), None)


def tunnel(port):
    """Быстрый туннель Cloudflare: без регистрации и без страницы-предупреждения, как у бесплатного ngrok.
    Адрес новый при каждом запуске, поэтому он пишется в файл, а bot.py читает его оттуда."""
    exe = find_cloudflared()
    if not exe:
        print("cloudflared не найден. Установите: winget install Cloudflare.cloudflared, потом откройте новое окно")
        return
    proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://localhost:{port}"],
                            stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
    for line in proc.stderr:
        found = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
        if found:
            url = found.group().replace("https://", "wss://") + "/ws"
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "адрес сервера.txt"), "w", encoding="utf-8") as f:
                f.write(url)
            print("адрес для приложения:", url)
            print("проверка в браузере:", found.group(), " (должно открыться «api.py работает»)")
            print("в Telegram нажмите /start, чтобы кнопка «Решать» получила новый адрес")
            break
    for _ in proc.stderr:       # cloudflared пишет лог всё время, его надо читать, иначе он встанет
        pass


async def index(request):
    return web.Response(text="api.py работает")


async def main():
    app = web.Application()
    app.router.add_get("/ws", ws_handler)
    app.router.add_get("/", index)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("API_PORT", 8080))
    await web.TCPSite(runner, port=port).start()
    print("api.py слушает порт", port)
    if os.environ.get("TUNNEL", "1") == "1":
        threading.Thread(target=tunnel, args=(port,), daemon=True).start()
    await asyncio.Event().wait()


if __name__ == "__main__":
    # web.run_app сам выбирает цикл событий, а на Windows нужен SelectorEventLoop для psycopg
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop if sys.platform == 'win32' else None)
