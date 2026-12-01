import hashlib
import os
import random
import secrets
from collections import Counter
from datetime import date
from fractions import Fraction

import db

TASKS_PER_DAY = 5
HINTS_PER_WEEK = 3          # с «Премиумом» 5
PREMIUM_HINTS_PER_WEEK = 5
XP_PER_TASK = 10
RARITY_LUCK = {'common': 0.02, 'rare': 0.05, 'epic': 0.10, 'legendary': 0.15}


def same_answer(given, right):
    """3/4, 0,75 и 0.75 считаются одним ответом, для текста регистр не важен."""
    def num(s):
        return Fraction(s.strip().replace(',', '.').replace(' ', ''))
    if right is None:
        return False
    try:
        return num(given) == num(right)
    except (ValueError, ZeroDivisionError):
        return given.strip().lower() == right.strip().lower()


def check_grid(cells, options):
    """grid: ученик присылает закрашенные клетки "r,c;r,c;...". Проверяем, что в каждой строке и столбце ровно per_line."""
    size, per_line = options["size"], options["per_line"]
    try:
        marked = {(int(r), int(c)) for r, c in (cell.split(",") for cell in cells.split(";") if cell)}
    except ValueError:      # не число или не пара "строка,столбец"
        return False
    rows = Counter(r for r, _ in marked)
    cols = Counter(c for _, c in marked)
    return all(rows[i] == per_line and cols[i] == per_line for i in range(size))


def is_correct(task, answer):
    if task["type"] == "grid":
        return check_grid(answer, task["options"])
    return same_answer(answer, task["answer"])


def level_from_test(correct):
    # мини-тест из 10 задач
    if correct >= 8:
        return 3
    return 2 if correct >= 5 else 1


def premium(user):
    return user["premium_until"] is not None and user["premium_until"] >= date.today()


async def tasks_for_day(user):
    """Сначала задачи, где последний ответ был неверным, потом новые его уровня."""
    repeats = await db.wrong_tasks(user["id"], 2)
    fresh = await db.new_tasks(user["id"], user["level"] or 1, TASKS_PER_DAY - len(repeats), [t["id"] for t in repeats])
    return [{**t, "repeat": True} for t in repeats] + fresh


async def hints_left(user):
    base = PREMIUM_HINTS_PER_WEEK if premium(user) else HINTS_PER_WEEK
    return max(0, base - await db.hints_used_this_week(user["id"])) + user["hints_extra"]


async def check_answers(user, sent, mode):
    """sent: то, что пришло из приложения через sendData. Ответы сверяем с базой, а не с приложением."""
    by_id = {t["id"]: t for t in await db.tasks_by_ids([a["id"] for a in sent["answers"]])}
    answers = []
    for a in sent["answers"]:
        task = by_id.get(a["id"])
        if task and not task["is_card"]:
            answers.append({**a, "answer": str(a.get("answer", "")), "is_correct": is_correct(task, str(a.get("answer", ""))),
                            "topic": task["topic"]})
    return answers


async def finish_day(user, sent):
    answers = await check_answers(user, sent, "day")
    right = sum(a["is_correct"] for a in answers)
    xp = right * XP_PER_TASK * (2 if premium(user) else 1)
    # сколько подсказок ушло сверх недельного лимита: их списываем из купленных
    base = PREMIUM_HINTS_PER_WEEK if premium(user) else HINTS_PER_WEEK
    base_left = max(0, base - await db.hints_used_this_week(user["id"]))
    extra_used = max(0, sum(bool(a.get("hint")) for a in answers) - base_left)
    await db.save_answers(user, answers, xp, "day", extra_used)
    for card_id in sent.get("caught_cards", [])[:TASKS_PER_DAY]:
        await db.catch_card(user["id"], card_id)
    fresh = await db.user_by_id(user["id"])
    text = (f"Верно {right} из {len(answers)}, оценка {db.grade(right, len(answers))}, +{xp} XP\n"
            f"Дней подряд: {fresh['streak_days']}")
    if sent.get("caught_cards"):
        text += f"\nПоймано карточек: {len(sent['caught_cards'])}"
    return text


async def finish_test(user, sent):
    answers = await check_answers(user, sent, "test")
    right = sum(a["is_correct"] for a in answers)
    level = level_from_test(right)
    await db.save_answers(user, answers, 0, "test")
    await db.set_level(user["id"], level)
    weak = sorted({a["topic"] for a in answers if not a["is_correct"]})
    text = f"Верно {right} из {len(answers)}. Твой уровень: {level}"
    if weak:
        text += "\nСтоит подтянуть: " + ", ".join(weak)
    return text


def card_chance(card, pet_rarity=None):
    return float(card["catch_chance"]) + RARITY_LUCK.get(pet_rarity, 0)


def card_values(card):
    """Случайный набор чисел для карточки: текст с подставленными числами, числа и ответ."""
    values = dict(random.choice(card["card_values"]))
    answer = values.pop("answer")
    text = card["text"]
    for k, v in values.items():
        text = text.replace("{" + k + "}", str(v))
    return text, values, answer


def round_points(mode, answers, thrown_by):
    """Очки за раунд. answers: {user_id: (is_correct, time_ms)}.
    1 на 1 и 2 на 2: верно решивший получает очко, если никто не решил, очко тому, кто бросил.
    Гонка и с ведущим: среди верных первый получает 3, второй 2, остальные 1."""
    right = sorted((t, uid) for uid, (ok, t) in answers.items() if ok)
    points = {}
    if mode in ("duel", "team"):
        for _, uid in right:
            points[uid] = 1
        if not right and thrown_by:
            points[thrown_by] = 1
    else:
        for i, (_, uid) in enumerate(right):
            points[uid] = max(1, 3 - i)
    return points


def places(scores):
    """Места с учётом равенства: 5, 5, 3 очка дают места 1, 1, 3."""
    order = sorted(scores.values(), reverse=True)
    return {uid: order.index(s) + 1 for uid, s in scores.items()}


def friend_code():
    return secrets.token_hex(4).upper()


def room_code():
    return secrets.token_hex(3).upper()


def hash_password(password):
    salt = os.urandom(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1)
    return f"scrypt${salt.hex()}${h.hex()}"


def check_password(password, stored):
    if not stored:
        return False
    _, salt, h = stored.split("$")
    return secrets.compare_digest(hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex(), h)
