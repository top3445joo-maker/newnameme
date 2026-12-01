-- База проекта «Подготовительный курс к олимпиаде по математике», 13 таблиц
-- Запускать в pgAdmin или psql по блокам. Блок 1 под postgres, остальное под olymp_admin в базе olymp

-- 1. База и роли: olymp_admin для администратора, olymp_manager для составителя задач, olymp_user для учеников
CREATE ROLE olymp_admin LOGIN PASSWORD 'admin_pass' CREATEROLE;
CREATE ROLE olymp_manager LOGIN PASSWORD 'manager_pass';
CREATE ROLE olymp_user LOGIN PASSWORD 'user_pass';
CREATE DATABASE olymp OWNER olymp_admin;
-- \c olymp olymp_admin

-- 2. Таблицы
CREATE TABLE users (
    id            SERIAL PRIMARY KEY,
    tg_id         BIGINT NOT NULL UNIQUE,            -- меняется, если ученик вошёл с нового Telegram
    name          VARCHAR(100) NOT NULL,
    role          VARCHAR(10) NOT NULL DEFAULT 'student' CHECK (role IN ('student', 'manager', 'admin')),   -- ученик, составитель задач, администратор
    email         VARCHAR(100) UNIQUE,
    password_hash VARCHAR(200),                      -- scrypt, сам пароль не хранится
    friend_code   VARCHAR(8) NOT NULL UNIQUE,
    level         SMALLINT CHECK (level BETWEEN 1 AND 3),
    streak_days   INTEGER NOT NULL DEFAULT 0 CHECK (streak_days >= 0),
    last_active   DATE,
    xp            INTEGER NOT NULL DEFAULT 0 CHECK (xp >= 0),
    hints_extra   SMALLINT NOT NULL DEFAULT 0 CHECK (hints_extra >= 0),
    premium_until DATE,
    CHECK ((email IS NULL) = (password_hash IS NULL))
);

-- обычные задачи и карточки для мини-олимпиад
CREATE TABLE tasks (
    id           SERIAL PRIMARY KEY,
    added_by     INTEGER REFERENCES users (id) ON DELETE SET NULL,
    topic        VARCHAR(20) NOT NULL CHECK (topic IN ('Алгебра', 'Геометрия', 'Комбинаторика', 'Теория чисел', 'Логика')),
    source       VARCHAR(150) NOT NULL,
    level        SMALLINT NOT NULL CHECK (level BETWEEN 1 AND 3),
    type         VARCHAR(10) NOT NULL CHECK (type IN ('number', 'choice', 'grid', 'steps', 'slider')),
    text         TEXT NOT NULL,                     -- у карточки шаблон: «Остаток от деления {a}^{n} на {m}»
    options      JSONB,                             -- варианты для choice, поле для grid, шаги для steps
    answer       VARCHAR(100),                      -- у карточки ответ лежит в card_values
    intro_hint   TEXT,                              -- её проговаривает питомец, если ученик думает дольше 2 минут
    hint         TEXT,
    explanation  TEXT,
    is_card      BOOLEAN NOT NULL DEFAULT false,
    card_values  JSONB,                             -- [{"a": 3, "n": 25, "m": 7, "answer": "3"}, ...]
    catch_chance NUMERIC(10, 2) CHECK (catch_chance > 0 AND catch_chance <= 1),
    CHECK (is_card OR answer IS NOT NULL),
    CHECK (NOT is_card OR (card_values IS NOT NULL AND catch_chance IS NOT NULL))
);

CREATE TABLE answers (
    id          SERIAL PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    task_id     INTEGER NOT NULL REFERENCES tasks (id) ON DELETE RESTRICT,
    mode        VARCHAR(10) NOT NULL DEFAULT 'day' CHECK (mode IN ('test', 'day')),
    answered_at TIMESTAMP NOT NULL DEFAULT now(),
    answer      VARCHAR(100) NOT NULL,
    is_correct  BOOLEAN NOT NULL,
    time_sec    INTEGER NOT NULL CHECK (time_sec > 0),
    used_hint   BOOLEAN NOT NULL DEFAULT false,
    pet_spoke   BOOLEAN NOT NULL DEFAULT false
);

CREATE TABLE user_cards (
    user_id   INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    task_id   INTEGER NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
    caught_at TIMESTAMP NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, task_id)
);

-- товары за XP и за деньги
CREATE TABLE shop_items (
    id       SERIAL PRIMARY KEY,
    kind     VARCHAR(15) NOT NULL CHECK (kind IN ('profile_color', 'decor', 'pet', 'pet_wear', 'xp', 'hints', 'premium')),
    name     VARCHAR(50) NOT NULL UNIQUE,
    rarity   VARCHAR(12) CHECK (rarity IN ('common', 'rare', 'epic', 'legendary')),   -- только у питомцев
    price_xp INTEGER CHECK (price_xp >= 0),
    price    NUMERIC(10, 2) CHECK (price > 0),       -- в тенге
    xp       INTEGER NOT NULL DEFAULT 0,
    hints    SMALLINT NOT NULL DEFAULT 0,
    days     SMALLINT NOT NULL DEFAULT 0,
    image    VARCHAR(100),
    CHECK ((price_xp IS NULL) <> (price IS NULL)),   -- цена либо в XP, либо в деньгах
    CHECK ((kind = 'pet') = (rarity IS NOT NULL))
);

CREATE TABLE user_items (
    id          SERIAL PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    item_id     INTEGER NOT NULL REFERENCES shop_items (id),
    pet_name    VARCHAR(30),                         -- только у питомцев
    pet_level   SMALLINT CHECK (pet_level >= 1),     -- растёт от решённых задач
    pet_xp      INTEGER NOT NULL DEFAULT 0 CHECK (pet_xp >= 0),
    is_equipped BOOLEAN NOT NULL DEFAULT false,      -- у питомца: активный, у вещи: надета
    bought_at   TIMESTAMP NOT NULL DEFAULT now(),
    UNIQUE (user_id, item_id)
);

CREATE TABLE friendships (
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    friend_id  INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    status     VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted')),
    created_at TIMESTAMP NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, friend_id),
    CHECK (user_id <> friend_id)
);

CREATE TABLE rooms (                             -- мини-олимпиады
    id         SERIAL PRIMARY KEY,
    code       VARCHAR(6) NOT NULL UNIQUE,
    owner_id   INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    mode       VARCHAR(10) NOT NULL CHECK (mode IN ('duel', 'team', 'race', 'host')),
    status     VARCHAR(10) NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'playing', 'finished')),
    created_at TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE room_players (
    room_id INTEGER NOT NULL REFERENCES rooms (id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    team    SMALLINT CHECK (team IN (1, 2)),         -- только для режима 2 на 2
    is_host BOOLEAN NOT NULL DEFAULT false,
    score   INTEGER NOT NULL DEFAULT 0,
    place   SMALLINT,
    PRIMARY KEY (room_id, user_id)
);

CREATE TABLE room_answers (
    id         SERIAL PRIMARY KEY,
    room_id    INTEGER NOT NULL REFERENCES rooms (id) ON DELETE CASCADE,
    round_no   SMALLINT NOT NULL,
    task_id    INTEGER NOT NULL REFERENCES tasks (id),
    params     JSONB NOT NULL,                       -- какие числа выпали из card_values
    thrown_by  INTEGER REFERENCES users (id) ON DELETE SET NULL,   -- в гонке задачу даёт сервер
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    answer     VARCHAR(50) NOT NULL,
    is_correct BOOLEAN NOT NULL,
    time_ms    INTEGER NOT NULL CHECK (time_ms > 0),
    UNIQUE (room_id, round_no, user_id)
);

CREATE TABLE orders (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
    item_id    INTEGER NOT NULL REFERENCES shop_items (id),
    amount     NUMERIC(10, 2) NOT NULL CHECK (amount > 0),
    status     VARCHAR(10) NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'paid', 'cancelled')),
    created_at TIMESTAMP NOT NULL DEFAULT now()
);

CREATE TABLE payments (
    id              SERIAL PRIMARY KEY,
    order_id        INTEGER NOT NULL REFERENCES orders (id) ON DELETE RESTRICT,
    amount          NUMERIC(10, 2) NOT NULL CHECK (amount > 0),
    method          VARCHAR(10) NOT NULL CHECK (method IN ('card', 'qr')),
    provider_txn_id VARCHAR(50) UNIQUE,              -- pg_payment_id из Freedom Pay
    status          VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'paid', 'failed', 'refunded')),
    created_at      TIMESTAMP NOT NULL DEFAULT now(),
    paid_at         TIMESTAMP
);

-- календарь: официальные олимпиады (user_id пустой, вносит администратор) и личные заметки ученика
CREATE TABLE calendar_events (
    id          SERIAL PRIMARY KEY,
    user_id     INTEGER REFERENCES users (id) ON DELETE CASCADE,
    olympiad_id INTEGER REFERENCES calendar_events (id) ON DELETE SET NULL,   -- заметка к официальной олимпиаде
    title       VARCHAR(150) NOT NULL,
    level       VARCHAR(15) CHECK (level IN ('school', 'district', 'region', 'republic', 'international')),
    country     VARCHAR(50),
    city        VARCHAR(50),
    starts_on   DATE,                                -- пусто, пока организатор не объявил дату
    ends_on     DATE,
    url         VARCHAR(200),
    note        TEXT,
    remind_at   TIMESTAMP,
    reminded    BOOLEAN NOT NULL DEFAULT false,
    CHECK (ends_on IS NULL OR starts_on IS NULL OR ends_on >= starts_on),
    CHECK (user_id IS NOT NULL OR level IS NOT NULL),       -- у официальной олимпиады указан уровень
    CHECK (remind_at IS NULL OR user_id IS NOT NULL)        -- напоминания только в личных заметках
);

-- 3. Изменение структуры (ALTER TABLE)
ALTER TABLE users ADD COLUMN phone VARCHAR(20);
ALTER TABLE users RENAME COLUMN phone TO contact;
ALTER TABLE users ALTER COLUMN contact TYPE VARCHAR(50);
ALTER TABLE users DROP COLUMN contact;
ALTER TABLE rooms ADD CONSTRAINT rooms_code_check CHECK (code ~ '^[A-Z0-9]{6}$');
ALTER TABLE rooms DROP CONSTRAINT rooms_code_check;
ALTER TABLE rooms ADD CONSTRAINT rooms_code_check CHECK (code ~ '^[A-Z0-9]{6}$');
ALTER TABLE tasks ALTER COLUMN hint SET DEFAULT 'Попробуй разобрать маленький случай';

-- 4. Данные
INSERT INTO users (tg_id, name, role, friend_code, level, streak_days, last_active, xp) VALUES
 (1000001, 'Администратор', 'admin', 'ADMIN001', NULL, 0, NULL, 0),
 (5123456, 'Аружан', 'student', 'AR7K2QXZ', 2, 8, current_date - 1, 640),
 (5123457, 'Даниял', 'student', 'DN4P9WLM', 1, 3, current_date - 3, 120),
 (5123458, 'Алина', 'student', 'AL2M8TRV', 3, 15, current_date, 1850),
 (5123459, 'Тимур', 'student', 'TM6Q1HJS', 2, 0, NULL, 0),
 (1000002, 'Составитель задач', 'manager', 'MNGR0001', NULL, 0, NULL, 0);
-- хэш получен в Python через hashlib.scrypt, здесь сокращён
UPDATE users SET email = 'aruzhan@mail.kz', password_hash = 'scrypt$16384$8$1$c2FsdA==$hJ3w...' WHERE id = 2;
UPDATE users SET premium_until = current_date + 25 WHERE id = 4;

INSERT INTO tasks (added_by, topic, source, level, type, text, options, answer, intro_hint, hint, explanation) VALUES
 (1, 'Комбинаторика', 'Генкин, Итенберг, Фомин. Ленинградские математические кружки', 1, 'number',
  'Сколькими способами можно рассадить 4 учеников за круглый стол?', NULL, '6',
  'Сначала посади одного ученика, а остальных рассаживай относительно него', 'Повороты стола дают одну и ту же рассадку', '4! / 4 = 6'),
 (1, 'Теория чисел', 'Республиканская олимпиада, областной этап, 2023', 2, 'choice',
  'Последняя цифра 7^2026?', '["1", "3", "7", "9"]', '9', 'Посмотри на последние цифры 7, 49, 343', 'Цифры повторяются через 4 шага', 'Цифры идут по кругу: 7, 9, 3, 1'),
 (1, 'Теория чисел', 'Всероссийская олимпиада, школьный этап, 2022', 1, 'number',
  'Найдите остаток от деления 2^10 на 7', NULL, '2', NULL, NULL, '2^3 = 8 даёт остаток 1, 2^10 = 2^9 * 2'),
 (1, 'Алгебра', 'Республиканская олимпиада, областной этап, 2023', 2, 'steps',
  'x + 1/x = 3. Найти x^2 + 1/x^2', '["Возведите x + 1/x в квадрат", "Найдите x^2 + 1/x^2"]', '7',
  'Что получится, если возвести обе части в квадрат?', NULL, '9 - 2 = 7'),
 (1, 'Геометрия', 'Прасолов. Задачи по планиметрии', 2, 'slider',
  'В треугольнике углы 50 и 60 градусов. Найдите третий угол', '{"min": 0, "max": 180}', '70', NULL, NULL, '180 - 50 - 60 = 70'),
 (1, 'Логика', 'Генкин, Итенберг, Фомин. Ленинградские математические кружки', 3, 'grid',
  'Закрасьте по 2 клетки в каждой строке и столбце поля 4x4', '{"size": 4, "per_line": 2}', '2', NULL, NULL, NULL),
 (1, 'Комбинаторика', 'Всероссийская олимпиада, школьный этап, 2022', 3, 'number',
  'Сколько диагоналей у выпуклого 10-угольника?', NULL, '35', 'Сколько диагоналей выходит из одной вершины?', 'Из каждой вершины выходит 7 диагоналей', '10 * 7 / 2 = 35');

INSERT INTO tasks (added_by, topic, source, level, type, text, options, answer, intro_hint, hint, explanation) VALUES
 (1, 'Алгебра', 'Генкин, Итенберг, Фомин. Ленинградские математические кружки', 1, 'number',
  'Сумма трёх последовательных натуральных чисел равна 48. Найдите наибольшее', NULL, '17', 'Обозначь среднее число через n', 'Сумма равна 3n', '3n = 48, n = 16, наибольшее 17'),
 (1, 'Логика', 'Всероссийская олимпиада, школьный этап, 2022', 1, 'choice',
  'В классе 30 учеников. Какое наименьшее число из них родилось в одном месяце?', '["2", "3", "4", "5"]', '3', 'Месяцев 12', 'Принцип Дирихле', '30 = 12 * 2 + 6, значит, хотя бы в одном месяце 3 ученика'),
 (1, 'Теория чисел', 'Республиканская олимпиада, областной этап, 2023', 2, 'number',
  'Сколько натуральных делителей у числа 36?', NULL, '9', 'Разложи 36 на простые множители', '36 = 2^2 * 3^2', '(2 + 1)(2 + 1) = 9'),
 (1, 'Геометрия', 'Прасолов. Задачи по планиметрии', 3, 'number',
  'Катеты прямоугольного треугольника 6 и 8. Найдите радиус вписанной окружности', NULL, '2', NULL, 'r = (a + b - c) / 2', 'Гипотенуза 10, r = (6 + 8 - 10) / 2 = 2'),
 (1, 'Комбинаторика', 'Всероссийская олимпиада, школьный этап, 2022', 2, 'number',
  'Сколькими способами можно выбрать старосту и его заместителя из 10 учеников?', NULL, '90', 'Сначала выбери старосту', 'Порядок важен', '10 * 9 = 90'),
 (1, 'Алгебра', 'Республиканская олимпиада, областной этап, 2023', 3, 'number',
  'Найдите наименьшее значение выражения x^2 - 6x + 13', NULL, '4', 'Выдели полный квадрат', '(x - 3)^2 + 4', 'Квадрат не меньше нуля, поэтому минимум 4 при x = 3');

-- карточки для мини-олимпиад
INSERT INTO tasks (added_by, topic, source, level, type, text, is_card, card_values, catch_chance) VALUES
 (1, 'Теория чисел', 'По мотивам олимпиадных задач', 2, 'number', 'Найдите остаток от деления {a}^{n} на {m}', true,
  '[{"a": 3, "n": 25, "m": 7, "answer": "3"}, {"a": 2, "n": 20, "m": 5, "answer": "1"}, {"a": 5, "n": 13, "m": 6, "answer": "5"}]', 0.20),
 (1, 'Алгебра', 'По мотивам олимпиадных задач', 1, 'number', 'Решите уравнение {a}x + {b} = {c}', true,
  '[{"a": 3, "b": 4, "c": 19, "answer": "5"}, {"a": 5, "b": -2, "c": 13, "answer": "3"}]', 0.30),
 (1, 'Комбинаторика', 'По мотивам олимпиадных задач', 2, 'number', 'Сколькими способами можно выбрать {k} учеников из {n}?', true,
  '[{"k": 2, "n": 6, "answer": "15"}, {"k": 3, "n": 7, "answer": "35"}]', 0.15);

INSERT INTO answers (user_id, task_id, mode, answered_at, answer, is_correct, time_sec, used_hint, pet_spoke) VALUES
 (2, 1, 'day', now() - interval '1 day', '24', false, 221, true, true),
 (2, 2, 'day', now() - interval '1 day', '9', true, 95, false, false),
 (2, 3, 'day', now() - interval '1 day', '2', true, 140, false, true),
 (2, 1, 'day', now(), '6', true, 80, false, false),
 (2, 4, 'day', now(), '7', true, 260, true, true),
 (3, 1, 'test', now() - interval '3 day', '12', false, 300, false, false),
 (3, 3, 'test', now() - interval '3 day', '2', true, 180, false, false),
 (4, 6, 'day', now(), '2', true, 120, false, false),
 (4, 7, 'day', now(), '35', true, 200, false, true),
 (4, 2, 'day', now() - interval '2 day', '9', true, 40, false, false),
 (4, 4, 'day', now() - interval '2 day', '7', true, 90, false, false),
 (4, 5, 'day', now() - interval '2 day', '70', true, 30, false, false);

INSERT INTO user_cards (user_id, task_id) VALUES (2, 14), (2, 15), (4, 14), (4, 16);

INSERT INTO shop_items (kind, name, rarity, price_xp, price, xp, hints, days, image) VALUES
 ('pet', 'Такса', 'common', 300, NULL, 0, 0, 0, 'img/pets/dachshund.svg'),
 ('pet', 'Черепашка', 'common', 300, NULL, 0, 0, 0, 'img/pets/turtle.svg'),
 ('pet', 'Котёнок', 'rare', 600, NULL, 0, 0, 0, 'img/pets/kitten.svg'),
 ('pet', 'Пингвинёнок', 'rare', 600, NULL, 0, 0, 0, 'img/pets/penguin.svg'),
 ('pet', 'Совёнок', 'epic', 1200, NULL, 0, 0, 0, 'img/pets/owl.svg'),
 ('pet', 'Дракончик', 'legendary', NULL, 990, 0, 0, 0, 'img/pets/dragon.svg'),
 ('pet_wear', 'Шапка выпускника', NULL, 150, NULL, 0, 0, 0, 'img/wear/cap.svg'),
 ('pet_wear', 'Шарф', NULL, 80, NULL, 0, 0, 0, 'img/wear/scarf.svg'),
 ('profile_color', 'Фиолетовый закат', NULL, 200, NULL, 0, 0, 0, 'linear-gradient(135deg, #7c3aed, #f97316)'),
 ('decor', 'Рамка «Олимпиадник»', NULL, 250, NULL, 0, 0, 0, 'img/decor/frame.svg'),
 ('xp', '500 XP', NULL, NULL, 490, 500, 0, 0, NULL),
 ('hints', '3 подсказки', NULL, NULL, 190, 0, 3, 0, NULL),
 ('premium', 'Премиум на месяц', NULL, NULL, 1990, 0, 0, 30, NULL),
 ('pet_wear', 'Бантик', NULL, 60, NULL, 0, 0, 0, 'img/wear/bow.svg'),
 ('pet_wear', 'Очки', NULL, 120, NULL, 0, 0, 0, 'img/wear/glasses.svg'),
 ('profile_color', 'Морская волна', NULL, 200, NULL, 0, 0, 0, 'linear-gradient(135deg, #0ea5e9, #22c55e)'),
 ('decor', 'Звёздная рамка', NULL, 350, NULL, 0, 0, 0, 'img/decor/stars.svg');

INSERT INTO user_items (user_id, item_id, pet_name, pet_level, pet_xp, is_equipped) VALUES
 (2, 1, 'Бублик', 4, 210, true), (2, 2, 'Панцирь', 1, 20, false), (2, 5, 'Филя', 2, 90, false),
 (2, 8, NULL, NULL, 0, true), (2, 7, NULL, NULL, 0, true),
 (4, 6, 'Ноль', 6, 540, true), (4, 9, NULL, NULL, 0, true);

INSERT INTO friendships (user_id, friend_id, status) VALUES (2, 4, 'accepted'), (2, 3, 'accepted'), (5, 2, 'pending');

INSERT INTO rooms (code, owner_id, mode, status) VALUES ('K7Q2MD', 2, 'duel', 'finished'), ('R4CE01', 4, 'race', 'finished');
INSERT INTO room_players (room_id, user_id, score, place) VALUES
 (1, 2, 1, 2), (1, 4, 2, 1), (2, 4, 1, 1), (2, 2, 0, 2), (2, 3, 0, 3);
INSERT INTO room_answers (room_id, round_no, task_id, params, thrown_by, user_id, answer, is_correct, time_ms) VALUES
 (1, 1, 14, '{"a": 3, "n": 25, "m": 7}', 2, 4, '3', true, 21400),
 (1, 2, 16, '{"k": 2, "n": 6}', 4, 2, '12', false, 30500),
 (1, 3, 15, '{"a": 3, "b": 4, "c": 19}', 2, 4, '5', true, 9800),
 (2, 1, 14, '{"a": 2, "n": 20, "m": 5}', NULL, 4, '1', true, 15200),
 (2, 1, 14, '{"a": 2, "n": 20, "m": 5}', NULL, 2, '1', true, 18900),
 (2, 1, 14, '{"a": 2, "n": 20, "m": 5}', NULL, 3, '4', false, 25000);

INSERT INTO orders (user_id, item_id, amount, status, created_at) VALUES
 (4, 13, 1990, 'paid', now() - interval '5 day'),
 (4, 6, 990, 'paid', now() - interval '4 day'),
 (3, 12, 190, 'new', now() - interval '2 day');

INSERT INTO payments (order_id, amount, method, provider_txn_id, status, created_at, paid_at) VALUES
 (1, 1990, 'qr', '8826400', 'paid', now() - interval '5 day', now() - interval '5 day'),
 (2, 990, 'card', '8826405', 'paid', now() - interval '4 day', now() - interval '4 day'),
 (3, 190, 'qr', NULL, 'pending', now() - interval '2 day', NULL);

INSERT INTO calendar_events (user_id, title, level, country, city, starts_on, ends_on, url, note) VALUES
 (NULL, 'Республиканская олимпиада по математике, школьный этап', 'school', 'Казахстан', NULL, NULL, '2026-11-30', NULL, 'Проводится не позднее 30 ноября'),
 (NULL, 'Международная Жаутыковская олимпиада IZhO 2027', 'international', 'Казахстан', NULL, NULL, NULL, NULL, 'Обычно в середине января, дата уточняется'),
 (NULL, 'Республиканская олимпиада, заключительный этап', 'republic', 'Казахстан', NULL, NULL, NULL, NULL, 'Обычно в апреле, дата уточняется'),
 (NULL, 'IMO 2027', 'international', 'Венгрия', 'Будапешт', '2027-07-16', '2027-07-26', 'https://www.imo-official.org', NULL);
INSERT INTO calendar_events (user_id, olympiad_id, title, starts_on, note, remind_at) VALUES
 (2, NULL, 'Районный этап, школа № 12', '2026-12-12', 'Взять пропуск и линейку', '2026-12-11 18:00'),
 (2, 2, 'Хочу на IZhO', NULL, 'Решать по 10 задач по теории чисел', NULL),
 (2, NULL, 'Повторить комбинаторику', '2026-12-08', NULL, '2026-12-08 16:00');

-- 5. CRUD: то же делают bot.py и api.py через psycopg
SELECT id, name, level, xp FROM users WHERE role = 'student';
UPDATE users SET level = 3 WHERE id = 2;
INSERT INTO users (tg_id, name, friend_code) VALUES (5123460, 'Проверка', 'TEST0001');
DELETE FROM users WHERE tg_id = 5123460;

-- 6. Фильтрация
-- задачи второго и третьего уровня по алгебре и теории чисел, без карточек
SELECT id, text, level FROM tasks WHERE NOT is_card AND level BETWEEN 2 AND 3 AND topic IN ('Алгебра', 'Теория чисел') ORDER BY level, id;
-- вещи за XP, кроме питомцев
SELECT name, price_xp FROM shop_items WHERE price_xp IS NOT NULL AND kind NOT IN ('pet');
-- поиск задачи по условию без учёта регистра
SELECT id, text FROM tasks WHERE text ILIKE '%треугольник%';
SELECT DISTINCT source FROM tasks WHERE source LIKE 'Всероссийская%';
-- какие режимы мини-олимпиад уже проводили
SELECT DISTINCT mode FROM rooms;
-- вторая страница магазина по 3 вещи
SELECT name, price_xp, price FROM shop_items ORDER BY id LIMIT 3 OFFSET 3;
-- статус ученика по серии и подписке
SELECT name, streak_days,
       CASE WHEN premium_until >= current_date THEN 'премиум'
            WHEN streak_days >= 7 THEN 'серия неделя и больше'
            ELSE 'обычный' END AS status
FROM users WHERE role = 'student';
-- задачи, у которых питомец может проговорить вводную подсказку
SELECT id, intro_hint FROM tasks WHERE intro_hint IS NOT NULL;
-- друзья Аружан, у которых есть активный питомец
SELECT u.name FROM users u
WHERE u.id IN (SELECT friend_id FROM friendships WHERE user_id = 2 AND status = 'accepted')
  AND EXISTS (SELECT 1 FROM user_items ui JOIN shop_items s ON s.id = ui.item_id
              WHERE ui.user_id = u.id AND s.kind = 'pet' AND ui.is_equipped);
-- карточки, которые ещё никто не поймал
SELECT id, text FROM tasks t WHERE is_card AND NOT EXISTS (SELECT 1 FROM user_cards c WHERE c.task_id = t.id);

-- ближайшие официальные олимпиады: сначала с известной датой
SELECT title, level, country, starts_on, coalesce(note, '') AS note FROM calendar_events
WHERE user_id IS NULL AND (starts_on IS NULL OR starts_on >= current_date)
ORDER BY starts_on NULLS LAST;
-- олимпиады в Казахстане и в мире отдельно
SELECT title FROM calendar_events WHERE user_id IS NULL AND country = 'Казахстан';
SELECT title FROM calendar_events WHERE user_id IS NULL AND country <> 'Казахстан';
-- напоминания, которые бот должен отправить сейчас (проверяет раз в минуту)
SELECT ce.id, u.tg_id, ce.title, ce.note FROM calendar_events ce JOIN users u ON u.id = ce.user_id
WHERE ce.remind_at <= now() AND NOT ce.reminded;
UPDATE calendar_events SET reminded = true WHERE remind_at <= now() AND NOT reminded;

-- 7. JOIN
-- профиль друга: питомец и надетые вещи
SELECT u.name, s.kind, s.name AS item, ui.pet_name
FROM users u
INNER JOIN user_items ui ON ui.user_id = u.id AND ui.is_equipped
INNER JOIN shop_items s ON s.id = ui.item_id
WHERE u.id = 4;
-- все ученики и их заказы, в том числе без заказов
SELECT u.name, o.id AS order_id, o.status FROM users u LEFT JOIN orders o ON o.user_id = u.id WHERE u.role = 'student';
-- все товары за деньги, даже если их никто не покупал
SELECT s.name, o.id AS order_id FROM orders o RIGHT JOIN shop_items s ON s.id = o.item_id WHERE s.price IS NOT NULL;
-- ученики и комнаты целиком: и ученики без комнат, и комнаты без учеников
SELECT u.name, rp.room_id FROM (SELECT * FROM users WHERE role = 'student') u FULL JOIN room_players rp ON rp.user_id = u.id;
-- раунды дуэли: кто бросил, кто решал, какая карточка (4 таблицы)
SELECT ra.round_no, t.text, ra.params, thr.name AS thrown_by, sol.name AS solver, ra.is_correct, ra.time_ms
FROM room_answers ra
JOIN rooms r ON r.id = ra.room_id
JOIN tasks t ON t.id = ra.task_id
JOIN users sol ON sol.id = ra.user_id
LEFT JOIN users thr ON thr.id = ra.thrown_by
WHERE r.code = 'K7Q2MD' ORDER BY ra.round_no;

-- календарь ученика: свои заметки и олимпиады, к которым они привязаны
SELECT n.title AS my_note, n.starts_on, o.title AS olympiad, o.note AS olympiad_info
FROM calendar_events n LEFT JOIN calendar_events o ON o.id = n.olympiad_id
WHERE n.user_id = 2 ORDER BY n.starts_on NULLS LAST;

-- 8. Агрегаты
SELECT count(*) AS orders_total FROM orders;
SELECT sum(amount) AS paid_total FROM payments WHERE status = 'paid';
SELECT avg(time_sec)::int AS avg_sec, min(time_sec), max(time_sec) FROM answers;
-- доля верных по темам, если ответов хотя бы 2
SELECT t.topic, count(*) AS answers, round(avg(a.is_correct::int) * 100) AS percent
FROM answers a JOIN tasks t ON t.id = a.task_id
GROUP BY t.topic HAVING count(*) >= 2 ORDER BY percent DESC;
-- выручка по товарам
SELECT s.name, count(*) AS sold, sum(p.amount) AS total
FROM payments p JOIN orders o ON o.id = p.order_id JOIN shop_items s ON s.id = o.item_id
WHERE p.status = 'paid' GROUP BY s.name;
-- подсказки за текущую неделю: лимит 3, с подпиской 5, плюс купленные
SELECT u.name, count(a.id) FILTER (WHERE a.used_hint) AS used,
       CASE WHEN u.premium_until >= current_date THEN 5 ELSE 3 END + u.hints_extra AS available
FROM users u LEFT JOIN answers a ON a.user_id = u.id AND a.answered_at >= date_trunc('week', now())
WHERE u.role = 'student' GROUP BY u.id;
-- как часто помогает вводная подсказка питомца
SELECT pet_spoke, count(*), round(avg(is_correct::int) * 100) AS percent FROM answers GROUP BY pet_spoke;

-- экран питомца: редкость, уровень, бонус к шансу карточки, сколько раз проговорил подсказку, дней вместе
SELECT ui.pet_name, s.name AS kind, s.rarity, ui.pet_level, ui.pet_xp,
       CASE s.rarity WHEN 'common' THEN 2 WHEN 'rare' THEN 5 WHEN 'epic' THEN 10 ELSE 15 END AS luck_percent,
       (SELECT count(*) FROM answers a WHERE a.user_id = ui.user_id AND a.pet_spoke) AS hints_spoken,
       current_date - ui.bought_at::date AS days_together
FROM user_items ui JOIN shop_items s ON s.id = ui.item_id
WHERE ui.user_id = 2 AND s.kind = 'pet';
-- сколько питомцев каждой редкости у учеников
SELECT s.rarity, count(*) FROM user_items ui JOIN shop_items s ON s.id = ui.item_id WHERE s.kind = 'pet' GROUP BY s.rarity;

-- 9. Оконные функции
-- рейтинг среди друзей Аружан по XP
SELECT u.name, u.xp, RANK() OVER (ORDER BY u.xp DESC) AS place
FROM users u
WHERE u.id = 2 OR u.id IN (SELECT friend_id FROM friendships WHERE user_id = 2 AND status = 'accepted');
-- места в гонке: сначала верные, потом по времени
SELECT ra.round_no, ra.user_id, ra.time_ms,
       ROW_NUMBER() OVER (PARTITION BY ra.round_no ORDER BY ra.is_correct DESC, ra.time_ms) AS place
FROM room_answers ra WHERE ra.room_id = 2;
-- накопленное число верных ответов и скорость ученика
SELECT user_id, answered_at::date AS day,
       SUM(is_correct::int) OVER (PARTITION BY user_id ORDER BY answered_at) AS correct_so_far,
       DENSE_RANK() OVER (PARTITION BY user_id ORDER BY time_sec) AS speed_rank,
       round(AVG(time_sec) OVER (PARTITION BY user_id)) AS avg_user_sec
FROM answers;

-- 10. Индексы
-- серия и статистика всегда ищут ответы одного ученика за период
CREATE INDEX idx_answers_user_time ON answers (user_id, answered_at);
-- подбор задач дня идёт по теме и уровню
CREATE INDEX idx_tasks_topic_level ON tasks (topic, level);
-- ночное задание ищет платежи в pending
CREATE INDEX idx_payments_status ON payments (status);
-- только один активный питомец у ученика
CREATE UNIQUE INDEX one_active_pet ON user_items (user_id) WHERE is_equipped AND pet_name IS NOT NULL;
CREATE INDEX idx_users_last_active ON users (last_active);
DROP INDEX idx_users_last_active;
SET enable_seqscan = off;  -- на маленьких данных иначе PostgreSQL всё равно читает таблицу целиком
EXPLAIN SELECT * FROM answers WHERE user_id = 2 AND answered_at >= current_date - 7;
RESET enable_seqscan;

-- 11. Транзакции
-- заказ и платёж создаются вместе
BEGIN;
INSERT INTO orders (user_id, item_id, amount) VALUES (2, 13, 1990);
INSERT INTO payments (order_id, amount, method) VALUES (currval('orders_id_seq'), 1990, 'qr');
COMMIT;

-- подтверждение оплаты после проверки ответа Freedom Pay
BEGIN;
UPDATE payments SET status = 'paid', paid_at = now(), provider_txn_id = '8826411'
 WHERE order_id = 4 AND status = 'pending';
UPDATE orders SET status = 'paid' WHERE id = 4;
SAVEPOINT order_paid;
UPDATE users SET premium_until = current_date + 30 WHERE id = 2;
-- если начисление упадёт, откатываем только его и повторяем
ROLLBACK TO SAVEPOINT order_paid;
UPDATE users SET premium_until = current_date + 30 WHERE id = 2;
RELEASE SAVEPOINT order_paid;
COMMIT;

-- покупка за XP: списать опыт и выдать вещь
BEGIN;
UPDATE users SET xp = xp - 250 WHERE id = 2 AND xp >= 250;
INSERT INTO user_items (user_id, item_id, is_equipped) VALUES (2, 10, true);
COMMIT;

-- решение задачи: ответ, XP ученика и XP питомца вместе (с подпиской XP удваивается)
BEGIN;
INSERT INTO answers (user_id, task_id, answer, is_correct, time_sec) VALUES (2, 7, '35', true, 150);
UPDATE users SET xp = xp + CASE WHEN premium_until >= current_date THEN 20 ELSE 10 END,
                 last_active = current_date
 WHERE id = 2;
UPDATE user_items SET pet_xp = pet_xp + 10, pet_level = 1 + (pet_xp + 10) / 100
 WHERE user_id = 2 AND is_equipped AND pet_name IS NOT NULL;
COMMIT;

-- пример полного отката
BEGIN;
DELETE FROM room_answers WHERE room_id = 1;
ROLLBACK;

-- 12. Права ролей
GRANT CONNECT ON DATABASE olymp TO olymp_manager, olymp_user;
GRANT USAGE ON SCHEMA public TO olymp_manager, olymp_user;

GRANT SELECT, INSERT, UPDATE ON tasks, calendar_events TO olymp_manager;
GRANT SELECT ON users TO olymp_manager;
GRANT UPDATE (role) ON users TO olymp_manager;   -- команда /role, бот пускает к ней только администратора
GRANT USAGE ON SEQUENCE tasks_id_seq, calendar_events_id_seq TO olymp_manager;

GRANT SELECT ON tasks, shop_items TO olymp_user;
GRANT SELECT, INSERT ON users, answers, user_cards, user_items, friendships, rooms, room_players,
      room_answers, orders, payments TO olymp_user;
GRANT UPDATE (name, email, password_hash, tg_id, level, streak_days, last_active, xp, hints_extra, premium_until)
      ON users TO olymp_user;
GRANT UPDATE (pet_name, pet_level, pet_xp, is_equipped) ON user_items TO olymp_user;
GRANT UPDATE (status) ON friendships, rooms, orders TO olymp_user;
GRANT UPDATE (score, place, team) ON room_players TO olymp_user;
GRANT SELECT, INSERT, UPDATE (title, starts_on, note, remind_at, reminded) ON calendar_events TO olymp_user;
GRANT UPDATE (status, provider_txn_id, paid_at) ON payments TO olymp_user;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO olymp_user;
REVOKE DELETE ON ALL TABLES IN SCHEMA public FROM olymp_user;
GRANT DELETE ON friendships, calendar_events TO olymp_user;   -- удалить друга или свою заметку (бот удаляет только WHERE user_id = ученик)

-- проверка (подключиться под olymp_user):
-- SELECT text FROM tasks LIMIT 1;           -- работает
-- UPDATE tasks SET level = 1 WHERE id = 1;  -- ERROR: permission denied for table tasks
-- UPDATE users SET role = 'admin';          -- ERROR: permission denied for table users
-- под olymp_manager:
-- SELECT * FROM payments;                    -- ERROR: permission denied for table payments

-- 13. Резервная копия и восстановление (командная строка Windows)
-- "C:\Program Files\PostgreSQL\17\bin\pg_dump.exe" -U olymp_admin -F p -f D:\backup\olymp.sql olymp
-- "C:\Program Files\PostgreSQL\17\bin\pg_dump.exe" -U olymp_admin -F c -f D:\backup\olymp.backup olymp
-- createdb -U olymp_admin olymp_test
-- "C:\Program Files\PostgreSQL\17\bin\pg_restore.exe" -U olymp_admin -d olymp_test D:\backup\olymp.backup
-- Plain можно открыть блокнотом и выполнить через psql, Custom сжат и восстанавливается только pg_restore,
-- зато из него можно достать одну таблицу (pg_restore -t answers).
-- Проверка в olymp_test:
-- SELECT count(*) FROM tasks; SELECT count(*) FROM answers;
-- SELECT conname FROM pg_constraint WHERE contype = 'f';

-- 14. Задания pgAgent (pgAdmin: pgAgent Jobs → Create)
-- Job 1 «olymp backup»: Batch step, Schedule: по воскресеньям в 03:00
--   "C:\Program Files\PostgreSQL\17\bin\pg_dump.exe" -U olymp_admin -F c -f "D:\backup\olymp_%date:~-4%%date:~3,2%%date:~0,2%.backup" olymp
--   Пароль pg_dump берёт из pgpass.conf пользователя, под которым работает служба pgAgent.
-- Job 2 «olymp nightly»: SQL step в базе olymp, Schedule: каждый день в 00:10
UPDATE payments SET status = 'failed'
 WHERE status = 'pending' AND created_at < now() - interval '1 day';
UPDATE orders o SET status = 'cancelled'
 WHERE o.status = 'new' AND NOT EXISTS (SELECT 1 FROM payments p WHERE p.order_id = o.id AND p.status IN ('pending', 'paid'));
UPDATE rooms SET status = 'finished'
 WHERE status <> 'finished' AND created_at < now() - interval '1 day';
UPDATE users SET streak_days = 0
 WHERE role = 'student' AND (last_active IS NULL OR last_active < current_date - 1);
-- История запусков: pgAgent Jobs → olymp nightly → Statistics, или
-- SELECT * FROM pgagent.pga_joblog ORDER BY jlgstart DESC;
