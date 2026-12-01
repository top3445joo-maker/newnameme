import os

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

# у ученика и у составителя разные роли PostgreSQL, см. olymp.sql блок 12
USER_DSN = os.environ["OLYMP_USER_DSN"]        # postgresql://olymp_user:...@localhost/olymp
MANAGER_DSN = os.environ["OLYMP_MANAGER_DSN"]  # postgresql://olymp_manager:...@localhost/olymp


async def connect(manager=False):
    return await psycopg.AsyncConnection.connect(MANAGER_DSN if manager else USER_DSN, row_factory=dict_row, autocommit=True)


async def fetch(sql, *params, manager=False):
    async with await connect(manager) as conn:
        cur = await conn.execute(sql, params)
        return await cur.fetchall()


async def fetch_one(sql, *params, manager=False):
    rows = await fetch(sql, *params, manager=manager)
    return rows[0] if rows else None


async def execute(sql, *params, manager=False):
    async with await connect(manager) as conn:
        await conn.execute(sql, params)


# --- ученики ---

async def get_user(tg_id):
    return await fetch_one("SELECT * FROM users WHERE tg_id = %s", tg_id)


async def user_by_id(user_id):
    return await fetch_one("SELECT * FROM users WHERE id = %s", user_id)


async def create_user(tg_id, name, friend_code):
    return await fetch_one(
        "INSERT INTO users (tg_id, name, friend_code) VALUES (%s, %s, %s) RETURNING *", tg_id, name, friend_code)


async def set_level(user_id, level):
    await execute("UPDATE users SET level = %s WHERE id = %s", level, user_id)


async def set_role(tg_id, role):
    # olymp_user менять роль не может, право на столбец role есть только у olymp_manager.
    # Кто вызвал /role, проверяет бот: команда работает только у администратора
    await execute("UPDATE users SET role = %s WHERE tg_id = %s", role, tg_id, manager=True)


async def bind_email(user_id, email, password_hash):
    await execute("UPDATE users SET email = %s, password_hash = %s WHERE id = %s", email, password_hash, user_id)


async def user_by_email(email):
    return await fetch_one("SELECT * FROM users WHERE email = %s", email)


async def move_account(user_id, new_tg_id):
    # вход с нового Telegram: если под новым tg_id уже создан пустой ученик, его tg_id освобождаем
    async with await connect() as conn:
        async with conn.transaction():
            await conn.execute("UPDATE users SET tg_id = -tg_id WHERE tg_id = %s AND id <> %s", (new_tg_id, user_id))
            await conn.execute("UPDATE users SET tg_id = %s WHERE id = %s", (new_tg_id, user_id))


# --- задачи и ответы ---

async def wrong_tasks(user_id, limit):
    """Задачи, где последний ответ ученика был неверным."""
    return await fetch("""
        SELECT t.* FROM tasks t
        JOIN LATERAL (SELECT is_correct FROM answers a WHERE a.task_id = t.id AND a.user_id = %s
                      ORDER BY answered_at DESC LIMIT 1) last ON true
        WHERE NOT t.is_card AND NOT last.is_correct
        LIMIT %s""", user_id, limit)


async def new_tasks(user_id, level, limit, exclude=()):
    rows = await fetch("""
        SELECT * FROM tasks t
        WHERE NOT is_card AND level = %s AND NOT (id = ANY(%s))
          AND NOT EXISTS (SELECT 1 FROM answers a WHERE a.task_id = t.id AND a.user_id = %s)
        ORDER BY random() LIMIT %s""", level, list(exclude), user_id, limit)
    if len(rows) < limit:
        # задачи своего уровня кончились: добираем решённые раньше, чтобы решать можно было без ограничений
        rows += await fetch("""
            SELECT * FROM tasks WHERE NOT is_card AND level = %s AND NOT (id = ANY(%s))
            ORDER BY random() LIMIT %s""", level, list(exclude) + [r["id"] for r in rows], limit - len(rows))
    return rows


async def test_tasks():
    # мини-тест: по 3-4 задачи каждого уровня, от лёгких к трудным
    return await fetch("""
        SELECT * FROM (
            SELECT t.*, row_number() OVER (PARTITION BY level ORDER BY random()) AS n FROM tasks t WHERE NOT is_card
        ) x WHERE n <= 4 ORDER BY level, n LIMIT 10""")


async def tasks_by_ids(ids):
    return await fetch("SELECT * FROM tasks WHERE id = ANY(%s)", list(ids))


async def save_answers(user, answers, xp, mode, extra_hints_used=0):
    """answers: [{"id", "answer", "is_correct", "time_sec", "hint", "pet_spoke"}]. Всё одной транзакцией."""
    async with await connect() as conn:
        async with conn.transaction():
            for a in answers:
                await conn.execute(
                    "INSERT INTO answers (user_id, task_id, mode, answer, is_correct, time_sec, used_hint, pet_spoke)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (user["id"], a["id"], mode, a["answer"][:100], a["is_correct"], max(1, int(a["time_sec"])),
                     bool(a.get("hint")), bool(a.get("pet_spoke"))))
            # серия: вчера занимался, значит +1, сегодня уже был, значит без изменений, иначе начинаем заново
            await conn.execute("""
                UPDATE users SET xp = xp + %s, hints_extra = greatest(0, hints_extra - %s),
                    streak_days = CASE WHEN last_active = current_date THEN streak_days
                                       WHEN last_active = current_date - 1 THEN streak_days + 1 ELSE 1 END,
                    last_active = current_date
                WHERE id = %s""", (xp, extra_hints_used, user["id"]))
            pet_xp = 10 * sum(a["is_correct"] for a in answers)
            await conn.execute(
                "UPDATE user_items SET pet_xp = pet_xp + %s, pet_level = 1 + (pet_xp + %s) / 100"
                " WHERE user_id = %s AND is_equipped AND pet_name IS NOT NULL", (pet_xp, pet_xp, user["id"]))


async def hints_used_this_week(user_id):
    row = await fetch_one(
        "SELECT count(*) AS n FROM answers WHERE user_id = %s AND used_hint AND answered_at >= date_trunc('week', now())",
        user_id)
    return row["n"]


async def stats(user_id):
    """Серия, XP, средняя оценка по дням, проценты по темам и место среди друзей."""
    user = await user_by_id(user_id)
    days = await fetch("""
        SELECT answered_at::date AS day, count(*) AS total, sum(is_correct::int) AS correct
        FROM answers WHERE user_id = %s AND mode = 'day' GROUP BY 1 ORDER BY 1 DESC LIMIT 30""", user_id)
    topics = await fetch("""
        SELECT t.topic, count(*) AS total, round(avg(a.is_correct::int) * 100) AS percent
        FROM answers a JOIN tasks t ON t.id = a.task_id WHERE a.user_id = %s
        GROUP BY t.topic ORDER BY percent""", user_id)
    place = await fetch_one("""
        SELECT place FROM (
            SELECT u.id, RANK() OVER (ORDER BY u.xp DESC) AS place FROM users u
            WHERE u.id = %s OR u.id IN (SELECT friend_id FROM friendships WHERE user_id = %s AND status = 'accepted')
        ) r WHERE id = %s""", user_id, user_id, user_id)
    total = await fetch_one(
        "SELECT count(*) AS n, coalesce(sum(is_correct::int), 0) AS ok FROM answers WHERE user_id = %s", user_id)
    return {
        "streak": user["streak_days"], "xp": user["xp"], "level": user["level"],
        "days": [{"day": d["day"], "grade": grade(d["correct"], d["total"])} for d in days],
        "avg_grade": round(sum(grade(d["correct"], d["total"]) for d in days) / len(days), 1) if days else None,
        "topics": topics, "place": place["place"] if place else 1,
        "answers": total["n"], "percent": round(100 * total["ok"] / total["n"]) if total["n"] else 0,
    }


def grade(correct, total):
    # пятибалльная оценка за день: 5 задач из 5 дают 5, ни одной дают 1
    return max(1, round(5 * correct / total)) if total else 1


async def add_task(added_by, task):
    async with await connect(manager=True) as conn:
        cur = await conn.execute("""
            INSERT INTO tasks (added_by, topic, source, level, type, text, options, answer, intro_hint, hint, explanation,
                               is_card, card_values, catch_chance)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (added_by, task["topic"], task.get("source", "не указан"), task["level"], task.get("type", "number"), task["text"],
             Jsonb(task["options"]) if task.get("options") is not None else None,
             task.get("answer"), task.get("intro_hint"), task.get("hint"), task.get("explanation"),
             bool(task.get("is_card")), Jsonb(task["card_values"]) if task.get("card_values") else None,
             task.get("catch_chance", 0.2) if task.get("is_card") else None))
        return (await cur.fetchone())["id"]


# --- карточки ---

async def random_cards(n):
    return await fetch("SELECT id, text, topic, catch_chance FROM tasks WHERE is_card ORDER BY random() LIMIT %s", n)


async def catch_card(user_id, task_id):
    await execute(
        "INSERT INTO user_cards (user_id, task_id) SELECT %s, id FROM tasks WHERE id = %s AND is_card ON CONFLICT DO NOTHING",
        user_id, task_id)


async def my_cards(user_id):
    return await fetch("""
        SELECT t.id, t.text, t.topic, t.level FROM user_cards c JOIN tasks t ON t.id = c.task_id
        WHERE c.user_id = %s ORDER BY c.caught_at""", user_id)


async def card(task_id):
    return await fetch_one("SELECT * FROM tasks WHERE id = %s AND is_card", task_id)


async def any_card():
    return await fetch_one("SELECT * FROM tasks WHERE is_card ORDER BY random() LIMIT 1")


# --- магазин и питомцы ---

SLOTS = {"cap": "head", "bow": "head", "scarf": "neck", "glasses": "eyes"}


def slot(image):
    # img/wear/cap.svg -> head; новая одежда без записи в SLOTS занимает своё отдельное место
    name = image.rsplit("/", 1)[-1].split(".")[0]
    return SLOTS.get(name, name)


async def shop(kind=None):
    if kind:
        return await fetch("SELECT * FROM shop_items WHERE kind = %s ORDER BY id", kind)
    return await fetch("SELECT * FROM shop_items ORDER BY id")


async def shop_item(item_id):
    return await fetch_one("SELECT * FROM shop_items WHERE id = %s", item_id)


async def owned_items(user_id):
    return await fetch("""
        SELECT ui.id, ui.item_id, ui.pet_name, ui.pet_level, ui.pet_xp, ui.is_equipped, ui.bought_at,
               s.kind, s.name, s.rarity, s.image
        FROM user_items ui JOIN shop_items s ON s.id = ui.item_id WHERE ui.user_id = %s ORDER BY ui.id""", user_id)


async def buy_for_xp(user_id, item_id):
    """False, если XP не хватило, вещь уже куплена или продаётся только за деньги."""
    async with await connect() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "UPDATE users SET xp = users.xp - s.price_xp FROM shop_items s"
                " WHERE users.id = %s AND s.id = %s AND s.price_xp IS NOT NULL AND users.xp >= s.price_xp"
                " AND NOT EXISTS (SELECT 1 FROM user_items ui WHERE ui.user_id = users.id AND ui.item_id = s.id)"
                " RETURNING s.kind, s.name",
                (user_id, item_id))
            row = await cur.fetchone()
            if not row:
                return False
            has_pet = await (await conn.execute(
                "SELECT 1 FROM user_items WHERE user_id = %s AND is_equipped AND pet_name IS NOT NULL", (user_id,))).fetchone()
            is_pet = row["kind"] == "pet"
            await conn.execute(
                "INSERT INTO user_items (user_id, item_id, pet_name, pet_level, is_equipped) VALUES (%s, %s, %s, %s, %s)",
                (user_id, item_id, row["name"] if is_pet else None, 1 if is_pet else None, is_pet and not has_pet))
    return True


async def equip(user_id, user_item_id):
    """Питомца делает активным, вещь надевает или снимает. Из каждого вида вещей надета только одна."""
    async with await connect() as conn:
        async with conn.transaction():
            cur = await conn.execute("""
                SELECT ui.id, ui.is_equipped, ui.pet_name, s.kind, s.image FROM user_items ui JOIN shop_items s ON s.id = ui.item_id
                WHERE ui.id = %s AND ui.user_id = %s""", (user_item_id, user_id))
            it = await cur.fetchone()
            if not it:
                return False
            if it["kind"] == "pet":
                await conn.execute("UPDATE user_items SET is_equipped = false WHERE user_id = %s AND pet_name IS NOT NULL", (user_id,))
                await conn.execute("UPDATE user_items SET is_equipped = true WHERE id = %s", (user_item_id,))
            else:
                if not it["is_equipped"]:
                    # шапку на бантик не надеть: снимаем вещи того же места (голова, шея, глаза), краску или рамку
                    cur = await conn.execute("""
                        SELECT ui.id, s.image FROM user_items ui JOIN shop_items s ON s.id = ui.item_id
                        WHERE ui.user_id = %s AND ui.is_equipped AND s.kind = %s""", (user_id, it["kind"]))
                    for other in await cur.fetchall():
                        if it["kind"] != "pet_wear" or slot(other["image"]) == slot(it["image"]):
                            await conn.execute("UPDATE user_items SET is_equipped = false WHERE id = %s", (other["id"],))
                await conn.execute("UPDATE user_items SET is_equipped = NOT %s WHERE id = %s", (it["is_equipped"], user_item_id))
    return True


async def rename_pet(user_id, user_item_id, name):
    await execute("UPDATE user_items SET pet_name = %s WHERE id = %s AND user_id = %s AND pet_name IS NOT NULL",
                  name[:30], user_item_id, user_id)


async def active_pet(user_id):
    return await fetch_one("""
        SELECT ui.id, ui.pet_name, ui.pet_level, ui.pet_xp, ui.bought_at, s.name AS kind, s.rarity, s.image
        FROM user_items ui JOIN shop_items s ON s.id = ui.item_id
        WHERE ui.user_id = %s AND ui.is_equipped AND ui.pet_name IS NOT NULL""", user_id)


async def pet_hints_spoken(user_id):
    return (await fetch_one("SELECT count(*) AS n FROM answers WHERE user_id = %s AND pet_spoke", user_id))["n"]


# --- друзья ---

async def add_friend(user_id, friend_code):
    friend = await fetch_one("SELECT id FROM users WHERE friend_code = %s", friend_code)
    if not friend or friend["id"] == user_id:
        return None
    back = await fetch_one("SELECT status FROM friendships WHERE user_id = %s AND friend_id = %s", friend["id"], user_id)
    if back:
        # друг уже звал меня: сразу дружим
        await accept_friend(user_id, friend["id"])
    else:
        await execute("INSERT INTO friendships (user_id, friend_id) VALUES (%s, %s) ON CONFLICT DO NOTHING", user_id, friend["id"])
    return friend["id"]


async def accept_friend(user_id, requester_id):
    async with await connect() as conn:
        async with conn.transaction():
            await conn.execute("UPDATE friendships SET status = 'accepted' WHERE user_id = %s AND friend_id = %s",
                               (requester_id, user_id))
            await conn.execute("""
                INSERT INTO friendships (user_id, friend_id, status) VALUES (%s, %s, 'accepted')
                ON CONFLICT (user_id, friend_id) DO UPDATE SET status = 'accepted'""", (user_id, requester_id))


async def remove_friend(user_id, friend_id):
    await execute("DELETE FROM friendships WHERE (user_id = %s AND friend_id = %s) OR (user_id = %s AND friend_id = %s)",
                  user_id, friend_id, friend_id, user_id)


async def friends(user_id):
    return await fetch("""
        SELECT u.id, u.name, u.level, u.xp, u.streak_days, u.last_active, s.image AS pet_image
        FROM friendships f JOIN users u ON u.id = f.friend_id
        LEFT JOIN user_items ui ON ui.user_id = u.id AND ui.is_equipped AND ui.pet_name IS NOT NULL
        LEFT JOIN shop_items s ON s.id = ui.item_id
        WHERE f.user_id = %s AND f.status = 'accepted' ORDER BY u.xp DESC""", user_id)


async def friend_requests(user_id):
    return await fetch("""
        SELECT u.id, u.name, u.level FROM friendships f JOIN users u ON u.id = f.user_id
        WHERE f.friend_id = %s AND f.status = 'pending'""", user_id)


async def are_friends(user_id, other_id):
    return bool(await fetch_one(
        "SELECT 1 FROM friendships WHERE user_id = %s AND friend_id = %s AND status = 'accepted'", user_id, other_id))


# --- мини-олимпиады ---

async def create_room(code, owner_id, mode):
    async with await connect() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "INSERT INTO rooms (code, owner_id, mode) VALUES (%s, %s, %s) RETURNING id", (code, owner_id, mode))
            room_id = (await cur.fetchone())["id"]
            await conn.execute("INSERT INTO room_players (room_id, user_id, is_host) VALUES (%s, %s, %s)",
                               (room_id, owner_id, mode == "host"))
    return room_id


async def join_room(room_id, user_id, team):
    await execute("INSERT INTO room_players (room_id, user_id, team) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                  room_id, user_id, team)


async def set_room_status(room_id, status):
    await execute("UPDATE rooms SET status = %s WHERE id = %s", status, room_id)


async def save_room_answer(room_id, round_no, task_id, params, thrown_by, user_id, answer, is_correct, time_ms):
    await execute("""
        INSERT INTO room_answers (room_id, round_no, task_id, params, thrown_by, user_id, answer, is_correct, time_ms)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
        room_id, round_no, task_id, Jsonb(params), thrown_by, user_id, answer[:50], is_correct, max(1, time_ms))


async def finish_room(room_id, scores, places, prize):
    """scores, places: {user_id: число}; prize: {user_id: XP за места}."""
    async with await connect() as conn:
        async with conn.transaction():
            for uid, score in scores.items():
                await conn.execute("UPDATE room_players SET score = %s, place = %s WHERE room_id = %s AND user_id = %s",
                                   (score, places[uid], room_id, uid))
            for uid, xp in prize.items():
                await conn.execute("UPDATE users SET xp = xp + %s WHERE id = %s", (xp, uid))
            await conn.execute("UPDATE rooms SET status = 'finished' WHERE id = %s", (room_id,))


# --- календарь ---

async def olympiads(tab='all'):
    sql = "SELECT * FROM calendar_events WHERE user_id IS NULL AND (coalesce(ends_on, starts_on) IS NULL OR coalesce(ends_on, starts_on) >= current_date)"
    if tab == 'kz':
        sql += " AND country = 'Казахстан'"
    elif tab == 'world':
        sql += " AND country <> 'Казахстан'"
    return await fetch(sql + " ORDER BY starts_on NULLS LAST, id")


async def my_notes(user_id):
    return await fetch("""
        SELECT n.*, o.title AS olympiad_title FROM calendar_events n LEFT JOIN calendar_events o ON o.id = n.olympiad_id
        WHERE n.user_id = %s ORDER BY n.starts_on NULLS LAST, n.id""", user_id)


async def add_note(user_id, title, starts_on, note, remind_at, olympiad_id=None):
    await execute(
        "INSERT INTO calendar_events (user_id, olympiad_id, title, starts_on, note, remind_at) VALUES (%s, %s, %s, %s, %s, %s)",
        user_id, olympiad_id, title[:150], starts_on or None, note, remind_at or None)


async def delete_note(user_id, note_id):
    await execute("DELETE FROM calendar_events WHERE id = %s AND user_id = %s", note_id, user_id)


async def olympiad(event_id):
    return await fetch_one("SELECT * FROM calendar_events WHERE id = %s AND user_id IS NULL", event_id)


async def due_reminders():
    return await fetch("""
        UPDATE calendar_events ce SET reminded = true FROM users u
        WHERE u.id = ce.user_id AND ce.remind_at <= now() AND NOT ce.reminded
        RETURNING u.tg_id, ce.title, ce.note, ce.starts_on""")


async def add_olympiad(ev):
    await execute(
        "INSERT INTO calendar_events (title, level, country, city, starts_on, ends_on, url, note)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        ev["title"], ev["level"], ev.get("country"), ev.get("city"), ev.get("starts_on"), ev.get("ends_on"),
        ev.get("url"), ev.get("note"), manager=True)


async def update_olympiad(event_id, ev):
    # меняем только переданные поля, например дату, когда организатор её объявил
    allowed = ("title", "level", "country", "city", "starts_on", "ends_on", "url", "note")
    fields = [k for k in allowed if k in ev]
    if not fields:
        return
    sets = ", ".join(f"{k} = %s" for k in fields)
    await execute(f"UPDATE calendar_events SET {sets} WHERE id = %s AND user_id IS NULL",
                  *[ev[k] for k in fields], event_id, manager=True)
    # заметки «Участвую» подтягивают новую дату и напоминание за день
    if "starts_on" in ev:
        await execute("""
            UPDATE calendar_events SET starts_on = %s, remind_at = (%s::date - 1) + time '18:00', reminded = false
            WHERE olympiad_id = %s""", ev["starts_on"], ev["starts_on"], event_id, manager=True)


# --- оплата ---

async def create_order(user_id, item_id, amount, method):
    async with await connect() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "INSERT INTO orders (user_id, item_id, amount) VALUES (%s, %s, %s) RETURNING id", (user_id, item_id, amount))
            order_id = (await cur.fetchone())["id"]
            await conn.execute("INSERT INTO payments (order_id, amount, method) VALUES (%s, %s, %s)", (order_id, amount, method))
    return order_id


async def order(order_id):
    return await fetch_one("""
        SELECT o.*, p.status AS payment_status, p.provider_txn_id, s.name, s.kind, s.xp, s.hints, s.days
        FROM orders o JOIN payments p ON p.order_id = o.id JOIN shop_items s ON s.id = o.item_id
        WHERE o.id = %s""", order_id)


async def set_payment_id(order_id, provider_txn_id):
    await execute("UPDATE payments SET provider_txn_id = %s WHERE order_id = %s", provider_txn_id, order_id)


async def mark_paid(order_id, provider_txn_id):
    """Платёж, заказ и выдача товара одной транзакцией. False, если заказ уже был оплачен."""
    async with await connect() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "UPDATE payments SET status = 'paid', paid_at = now(), provider_txn_id = %s"
                " WHERE order_id = %s AND status = 'pending' RETURNING id", (provider_txn_id, order_id))
            if not await cur.fetchone():
                return False
            cur = await conn.execute("""
                UPDATE orders o SET status = 'paid' FROM shop_items s WHERE o.id = %s AND s.id = o.item_id
                RETURNING o.user_id, s.id AS item_id, s.kind, s.name, s.xp, s.hints, s.days""", (order_id,))
            o = await cur.fetchone()
            await conn.execute("""
                UPDATE users SET xp = xp + %s, hints_extra = hints_extra + %s,
                    premium_until = CASE WHEN %s > 0 THEN greatest(coalesce(premium_until, current_date), current_date) + %s
                                         ELSE premium_until END
                WHERE id = %s""", (o["xp"], o["hints"], o["days"], o["days"], o["user_id"]))
            if o["kind"] == "pet":
                await conn.execute("""
                    INSERT INTO user_items (user_id, item_id, pet_name, pet_level) VALUES (%s, %s, %s, 1)
                    ON CONFLICT (user_id, item_id) DO NOTHING""", (o["user_id"], o["item_id"], o["name"]))
    return True


async def mark_failed(order_id):
    async with await connect() as conn:
        async with conn.transaction():
            await conn.execute("UPDATE payments SET status = 'failed' WHERE order_id = %s AND status = 'pending'", (order_id,))
            await conn.execute("UPDATE orders SET status = 'cancelled' WHERE id = %s AND status = 'new'", (order_id,))
