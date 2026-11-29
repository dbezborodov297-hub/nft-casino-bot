import asyncio, random, sqlite3, os, time, contextlib, string
from html import escape
from threading import Thread
from flask import Flask
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.context import FSMContext

# ═══════════════════════════════════════════════════════════
BOT_TOKEN = "9088817673:AAHu06D2C2_-ae0urDlKLZ3LLI-Z1bngTMw"      # 👈 токен от @BotFather
ADMIN_ID = 8907438590            # 👈 твой Telegram ID

START_TOKENS   = 5
GEN_REWARD     = 1
GEN_COOLDOWN   = 45 * 60 * 60
REF_REWARD     = 2
REF_NEWBIE     = 1
REF_MILESTONES = {1: 2, 3: 5, 5: 10, 10: 25, 25: 60}
CODE_PREFIX    = "SF"

MIN_STARS = 5
MAX_STARS = 1500
# ═══════════════════════════════════════════════════════════

if BOT_TOKEN == "ВСТАВЬ_ТОКЕН" or ":" not in BOT_TOKEN:
    raise SystemExit("\n❌ Вставь токен в строку BOT_TOKEN наверху файла.\n")

DB_PATH = "bot.db"
BOT_USERNAME = ""
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

bot = Bot(BOT_TOKEN)
dp = Dispatcher()

def esc(s):
    return escape(str(s)) if s else ""

app = Flask(__name__)
@app.route("/")
def health(): return "OK", 200
def run_flask(): app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))

@contextlib.contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def init_db():
    with db() as conn:
        c = conn.cursor()
        c.execute("""CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            tokens INTEGER DEFAULT 0,
            stars INTEGER DEFAULT 0,
            last_gen REAL DEFAULT 0,
            gens INTEGER DEFAULT 0,
            created_at REAL DEFAULT 0,
            referrer_id INTEGER DEFAULT 0,
            ref_paid INTEGER DEFAULT 0,
            activated INTEGER DEFAULT 0,
            ref_earned INTEGER DEFAULT 0,
            welcome INTEGER DEFAULT 0
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS codes (
            code TEXT PRIMARY KEY,
            user_id INTEGER,
            created_at REAL,
            stars INTEGER DEFAULT 0,
            max_uses INTEGER DEFAULT 1,
            used_count INTEGER DEFAULT 0,
            is_admin INTEGER DEFAULT 0
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS code_uses (
            code TEXT, user_id INTEGER, ts REAL,
            PRIMARY KEY (code, user_id)
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS ref_ms (
            user_id INTEGER,
            n INTEGER,
            PRIMARY KEY (user_id, n)
        )""")
        for col, ddl in [
            ("tokens", "INTEGER DEFAULT 0"), ("stars", "INTEGER DEFAULT 0"),
            ("last_gen", "REAL DEFAULT 0"), ("gens", "INTEGER DEFAULT 0"),
            ("created_at", "REAL DEFAULT 0"), ("referrer_id", "INTEGER DEFAULT 0"),
            ("ref_paid", "INTEGER DEFAULT 0"), ("activated", "INTEGER DEFAULT 0"),
            ("ref_earned", "INTEGER DEFAULT 0"), ("welcome", "INTEGER DEFAULT 0"),
        ]:
            try:
                c.execute(f"ALTER TABLE users ADD COLUMN {col} {ddl}")
            except sqlite3.OperationalError:
                pass
        for col, ddl in [
            ("max_uses", "INTEGER DEFAULT 1"), ("used_count", "INTEGER DEFAULT 0"),
            ("is_admin", "INTEGER DEFAULT 0"),
        ]:
            try:
                c.execute(f"ALTER TABLE codes ADD COLUMN {col} {ddl}")
            except sqlite3.OperationalError:
                pass
        c.execute("CREATE INDEX IF NOT EXISTS idx_codes_user ON codes(user_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_ref ON users(referrer_id)")

def ensure_user(conn, uid, un=None, fn=None):
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id=?", (uid,))
    row = c.fetchone()
    t = time.time()
    if row is None:
        c.execute("INSERT INTO users (user_id, username, first_name, created_at) VALUES (?,?,?,?)",
                  (uid, un, fn, t))
    elif un is not None or fn is not None:
        c.execute("UPDATE users SET username=?, first_name=? WHERE user_id=?", (un, fn, uid))
    c.execute("SELECT * FROM users WHERE user_id=?", (uid,))
    return c.fetchone()

def add_tokens(conn, uid, n):
    conn.execute("UPDATE users SET tokens = MAX(0, tokens + ?) WHERE user_id=?", (n, uid))

def add_stars(conn, uid, n):
    conn.execute("UPDATE users SET stars = MAX(0, stars + ?) WHERE user_id=?", (n, uid))

def plural(n, a, b, c):
    n = abs(n) % 100
    d = n % 10
    if 10 < n < 20: return c
    if 1 < d < 5: return b
    if d == 1: return a
    return c

def fmt_left(sec):
    sec = int(max(0, sec))
    h, m = sec // 3600, (sec % 3600) // 60
    if h: return f"{h} ч {m} мин"
    if m: return f"{m} мин"
    return f"{sec} сек"

def gen_left(u):
    if not u["last_gen"]: return 0
    return GEN_COOLDOWN - (time.time() - u["last_gen"])

def roll_stars():
    r = random.random()
    if r < 0.05:
        return random.randint(100, 1500), "big"
    if r < 0.25:
        return random.randint(31, 99), "mid"
    return random.randint(5, 30), "small"

def ref_stats(conn, uid):
    total = conn.execute("SELECT COUNT(*) n FROM users WHERE referrer_id=?", (uid,)).fetchone()["n"]
    active = conn.execute("SELECT COUNT(*) n FROM users WHERE referrer_id=? AND activated=1", (uid,)).fetchone()["n"]
    return total, active

def make_code(conn):
    while True:
        raw = "".join(random.choices(ALPHABET, k=8))
        code = f"{CODE_PREFIX}-{raw[:4]}-{raw[4:]}"
        if not conn.execute("SELECT 1 FROM codes WHERE code=?", (code,)).fetchone():
            return code

def bind_referrer(conn, uid, ref_id):
    if not ref_id or ref_id == uid:
        return False
    c = conn.cursor()
    if not c.execute("SELECT 1 FROM users WHERE user_id=?", (ref_id,)).fetchone():
        return False
    c.execute("SELECT referrer_id FROM users WHERE user_id=?", (uid,))
    if c.fetchone()["referrer_id"] != 0:
        return False
    c.execute("SELECT referrer_id FROM users WHERE user_id=?", (ref_id,))
    if c.fetchone()["referrer_id"] == uid:
        return False
    c.execute("UPDATE users SET referrer_id=? WHERE user_id=?", (ref_id, uid))
    return True

def activate_user(conn, uid):
    c = conn.cursor()
    c.execute("SELECT activated, referrer_id, ref_paid FROM users WHERE user_id=?", (uid,))
    u = c.fetchone()
    if u["activated"]:
        return None
    c.execute("UPDATE users SET activated=1 WHERE user_id=?", (uid,))
    add_tokens(conn, uid, REF_NEWBIE)
    ref = u["referrer_id"]
    if not ref or u["ref_paid"]:
        return None
    c.execute("UPDATE users SET ref_paid=1 WHERE user_id=?", (uid,))
    add_tokens(conn, ref, REF_REWARD)
    c.execute("UPDATE users SET ref_earned = ref_earned + ? WHERE user_id=?", (REF_REWARD, ref))
    active = c.execute("SELECT COUNT(*) n FROM users WHERE referrer_id=? AND activated=1", (ref,)).fetchone()["n"]
    bonus = 0
    for n, reward in REF_MILESTONES.items():
        if active >= n and not c.execute("SELECT 1 FROM ref_ms WHERE user_id=? AND n=?", (ref, n)).fetchone():
            c.execute("INSERT INTO ref_ms (user_id, n) VALUES (?,?)", (ref, n))
            add_tokens(conn, ref, reward)
            c.execute("UPDATE users SET ref_earned = ref_earned + ? WHERE user_id=?", (reward, ref))
            bonus += reward
    return {"ref": ref, "active": active, "bonus": bonus}

# ═══════════ КЛАВИАТУРЫ ═══════════

KB = ReplyKeyboardMarkup(keyboard=[
    [KeyboardButton(text="🎟 Сгенерировать"), KeyboardButton(text="🏆 Топ")],
    [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="👥 Рефералы")],
    [KeyboardButton(text="📋 Мои коды")],
], resize_keyboard=True, input_field_placeholder="Выбери действие")

ADMIN_KB = ReplyKeyboardMarkup(keyboard=[
    [KeyboardButton(text="📊 Статистика"), KeyboardButton(text="🎁 Создать промокод")],
    [KeyboardButton(text="📋 Список кодов"), KeyboardButton(text="📣 Рассылка")],
    [KeyboardButton(text="💰 Выдать звёзды"), KeyboardButton(text="🔙 Обычное меню")],
], resize_keyboard=True)

HELP = (
    "📖 <b>КАК ЭТО РАБОТАЕТ</b>\n\n"
    "<b>1 · Генерация</b>\n"
    "/generate — создать промокод\n"
    "Каждый код несёт от <b>5 до 1500 ⭐</b>\n"
    "Большие суммы 100–1500 ⭐ выпадают с шансом <b>5%</b>\n"
    "Генерация доступна раз в <b>45 часов</b>\n"
    "За генерацию также +1 🪙 токен\n\n"
    "<b>2 · Активация</b>\n"
    "/use CODE — забрать звёзды с кода\n"
    "Код можно активировать несколько раз (если админ так настроил)\n\n"
    "<b>3 · Профиль и рефералы</b>\n"
    "/profile — баланс и таймер\n"
    "/top — таблица лидеров по звёздам\n"
    "/codes — созданные коды\n"
    "/ref — ссылка и награды за друзей\n\n"
    "<b>Админ-команды</b>\n"
    "/admin — админ-панель\n"
    "/mkpromo СУММА КОЛИЧЕСТВО — создать промокод\n"
    "/promos — список всех кодов\n"
    "/delpromo CODE — удалить код\n"
    "/give ID СУММА — выдать звёзды\n"
    "/send ТЕКСТ — рассылка всем"
)

# ═══════════ ТАБЛИЦА ЛИДЕРОВ ═══════════

async def do_top(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        
        # Получаем топ-10 игроков
        top = conn.execute(
            "SELECT user_id, username, first_name, stars FROM users ORDER BY stars DESC LIMIT 10"
        ).fetchall()
        
        # Получаем позицию текущего пользователя
        my_pos = conn.execute(
            "SELECT COUNT(*) + 1 as pos FROM users WHERE stars > (SELECT stars FROM users WHERE user_id = ?)",
            (uid,)
        ).fetchone()["pos"]
        
        my_stars = conn.execute(
            "SELECT stars FROM users WHERE user_id = ?", (uid,)
        ).fetchone()["stars"]
    
    if not top:
        return await message.answer("🏆 <b>Таблица лидеров</b>\n\nПока нет игроков.", reply_markup=KB, parse_mode="HTML")
    
    medals = ["🥇", "🥈", "🥉"]
    lines = []
    
    for i, user in enumerate(top, 1):
        medal = medals[i-1] if i <= 3 else f"<b>{i}.</b>"
        name = f"@{esc(user['username'])}" if user["username"] else esc(user["first_name"] or "Игрок")
        lines.append(f"{medal} {name} — <b>{user['stars']} ⭐</b>")
    
    await message.answer(
        f"🏆 <b>ТОП ПО ЗВЁЗДАМ</b>\n\n"
        f"<blockquote>" + "\n".join(lines) + "</blockquote>\n\n"
        f"📍 <b>Твоё место:</b> {my_pos}\n"
        f"⭐ <b>Твои звёзды:</b> {my_stars}",
        reply_markup=KB, parse_mode="HTML"
    )

# ═══════════ АДМИН ПАНЕЛЬ ═══════════

def is_admin(msg):
    return msg.from_user.id == ADMIN_ID

async def do_admin(message: types.Message, state: FSMContext):
    if not is_admin(message):
        return await message.answer("❌ Доступ запрещён")
    await state.clear()
    
    with db() as conn:
        total_users = conn.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        total_codes = conn.execute("SELECT COUNT(*) n FROM codes").fetchone()["n"]
        active_codes = conn.execute("SELECT COUNT(*) n FROM codes WHERE used_count < max_uses").fetchone()["n"]
        total_stars = conn.execute("SELECT COALESCE(SUM(stars),0) s FROM users").fetchone()["s"]
        total_tokens = conn.execute("SELECT COALESCE(SUM(tokens),0) t FROM users").fetchone()["t"]
    
    await message.answer(
        f"🛠 <b>АДМИН-ПАНЕЛЬ</b>\n\n"
        f"<blockquote>👥 Пользователей: {total_users}\n"
        f"🎟 Всего кодов: {total_codes}\n"
        f"🟢 Активных кодов: {active_codes}\n"
        f"⭐ Звёзд у игроков: {total_stars}\n"
        f"🪙 Токенов у игроков: {total_tokens}</blockquote>\n\n"
        f"Выбери действие или введи команду:",
        reply_markup=ADMIN_KB, parse_mode="HTML"
    )

async def do_admin_stats(message: types.Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    
    with db() as conn:
        total_users = conn.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        active_users = conn.execute("SELECT COUNT(*) n FROM users WHERE activated=1").fetchone()["n"]
        total_codes = conn.execute("SELECT COUNT(*) n FROM codes").fetchone()["n"]
        admin_codes = conn.execute("SELECT COUNT(*) n FROM codes WHERE is_admin=1").fetchone()["n"]
        user_codes = conn.execute("SELECT COUNT(*) n FROM codes WHERE is_admin=0").fetchone()["n"]
        total_stars_given = conn.execute("SELECT COALESCE(SUM(stars * used_count),0) s FROM codes").fetchone()["s"]
    
    await message.answer(
        f"📊 <b>СТАТИСТИКА</b>\n\n"
        f"<b>Пользователи</b>\n"
        f"<blockquote>Всего: {total_users}\n"
        f"Активированных: {active_users}\n"
        f"Новичков: {total_users - active_users}</blockquote>\n\n"
        f"<b>Промокоды</b>\n"
        f"<blockquote>Всего создано: {total_codes}\n"
        f"Админских: {admin_codes}\n"
        f"Пользовательских: {user_codes}\n"
        f"Активаций совершено: {conn.execute('SELECT COALESCE(SUM(used_count),0) n FROM codes').fetchone()['n']}</blockquote>\n\n"
        f"<b>Экономика</b>\n"
        f"<blockquote>⭐ Роздано звёзд: {total_stars_given}\n"
        f"⭐ На балансах: {conn.execute('SELECT COALESCE(SUM(stars),0) s FROM users').fetchone()['s']}\n"
        f"🪙 Токенов у игроков: {conn.execute('SELECT COALESCE(SUM(tokens),0) t FROM users').fetchone()['t']}</blockquote>",
        reply_markup=ADMIN_KB, parse_mode="HTML"
    )

async def do_admin_create_info(message: types.Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    await message.answer(
        f"🎁 <b>СОЗДАНИЕ ПРОМОКОДА</b>\n\n"
        f"Используй команду:\n"
        f"<code>/mkpromo СУММА КОЛИЧЕСТВО</code>\n\n"
        f"<b>Примеры:</b>\n"
        f"<code>/mkpromo 100 50</code> — код на 100⭐, 50 активаций\n"
        f"<code>/mkpromo 1500 10</code> — код на 1500⭐, 10 активаций\n"
        f"<code>/mkpromo 50 1</code> — код на 50⭐, 1 активация\n\n"
        f"<b>Ограничения:</b>\n"
        f"• Сумма: от {MIN_STARS} до {MAX_STARS} ⭐\n"
        f"• Количество активаций: от 1 до 10000\n\n"
        f"Введи команду прямо в чат 👇",
        reply_markup=ADMIN_KB, parse_mode="HTML"
    )

async def do_mkpromo(message: types.Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    
    args = message.text.split()
    if len(args) < 3:
        return await message.answer(
            "❌ <b>Неверный формат</b>\n\n"
            "Используй: <code>/mkpromo СУММА КОЛИЧЕСТВО</code>\n\n"
            "Пример: <code>/mkpromo 100 50</code>\n"
            "• Сумма: от 5 до 1500 ⭐\n"
            "• Количество: от 1 до 10000",
            reply_markup=ADMIN_KB, parse_mode="HTML"
        )
    
    try:
        stars = int(args[1])
        count = int(args[2])
    except ValueError:
        return await message.answer("❌ Сумма и количество должны быть числами", reply_markup=ADMIN_KB)
    
    if stars < MIN_STARS or stars > MAX_STARS:
        return await message.answer(f"❌ Сумма должна быть от {MIN_STARS} до {MAX_STARS} ⭐", reply_markup=ADMIN_KB)
    
    if count < 1 or count > 10000:
        return await message.answer("❌ Количество активаций должно быть от 1 до 10000", reply_markup=ADMIN_KB)
    
    with db() as conn:
        code = make_code(conn)
        t = time.time()
        conn.execute("INSERT INTO codes (code, user_id, created_at, stars, max_uses, used_count, is_admin) VALUES (?,?,?,?,?,0,1)",
                     (code, ADMIN_ID, t, stars, count))
    
    await message.answer(
        f"✅ <b>ПРОМОКОД СОЗДАН</b>\n\n"
        f"<code>{code}</code>\n\n"
        f"<blockquote>💰 Сумма: <b>{stars} ⭐</b>\n"
        f"👥 Активаций: <b>{count}</b>\n"
        f"📅 Создан: {time.strftime('%d.%m.%Y %H:%M', time.localtime(t))}</blockquote>\n\n"
        f"Отправь этот код игрокам!\n"
        f"Они активируют командой: <code>/use {code}</code>",
        reply_markup=ADMIN_KB, parse_mode="HTML"
    )

async def do_admin_list_promos(message: types.Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    
    with db() as conn:
        rows = conn.execute("SELECT code, stars, max_uses, used_count, created_at, is_admin FROM codes ORDER BY created_at DESC LIMIT 30").fetchall()
    
    if not rows:
        return await message.answer("📋 <b>Промокоды</b>\n\nПока нет созданных кодов.", reply_markup=ADMIN_KB, parse_mode="HTML")
    
    lines = []
    for r in rows:
        status = f"✅ {r['used_count']}/{r['max_uses']}" if r['used_count'] > 0 else f"🟢 0/{r['max_uses']}"
        creator = "👨‍💼" if r["is_admin"] else "👤"
        lines.append(f"{creator} <code>{r['code']}</code> · {r['stars']} ⭐ · {status}")
    
    await message.answer(
        f"📋 <b>ПОСЛЕДНИЕ 30 КОДОВ</b>\n\n"
        f"<blockquote>" + "\n".join(lines) + "</blockquote>\n\n"
        f"Удалить код: <code>/delpromo CODE</code>",
        reply_markup=ADMIN_KB, parse_mode="HTML"
    )

async def do_admin_delete_promo(message: types.Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    
    args = message.text.split()
    if len(args) < 2:
        return await message.answer("❌ Формат: <code>/delpromo CODE</code>\n\nПример: <code>/delpromo SF-ABCD-EFGH</code>", reply_markup=ADMIN_KB, parse_mode="HTML")
    
    code = args[1].upper()
    
    with db() as conn:
        row = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
        if not row:
            return await message.answer(f"❌ Код <code>{code}</code> не найден", reply_markup=ADMIN_KB, parse_mode="HTML")
        
        conn.execute("DELETE FROM codes WHERE code=?", (code,))
        conn.execute("DELETE FROM code_uses WHERE code=?", (code,))
    
    await message.answer(f"✅ Код <code>{code}</code> удалён", reply_markup=ADMIN_KB, parse_mode="HTML")

async def do_admin_give_stars(message: types.Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    
    args = message.text.split()
    
    if message.reply_to_message:
        uid = message.reply_to_message.from_user.id
        if len(args) < 2:
            return await message.answer("❌ Формат: <code>/give СУММА</code> (ответом на сообщение игрока)", reply_markup=ADMIN_KB, parse_mode="HTML")
        try:
            stars = int(args[1])
        except:
            return await message.answer("❌ Неверная сумма", reply_markup=ADMIN_KB)
    else:
        if len(args) < 3:
            return await message.answer(
                "💰 <b>ВЫДАЧА ЗВЁЗД</b>\n\n"
                "Формат: <code>/give ID СУММА</code>\n\n"
                "Пример: <code>/give 123456789 100</code>\n\n"
                "Или ответь на сообщение игрока:\n"
                "<code>/give 100</code>",
                reply_markup=ADMIN_KB, parse_mode="HTML"
            )
        try:
            uid = int(args[1])
            stars = int(args[2])
        except:
            return await message.answer("❌ Неверный ID или сумма", reply_markup=ADMIN_KB)
    
    with db() as conn:
        ensure_user(conn, uid)
        add_stars(conn, uid, stars)
        bal = conn.execute("SELECT stars FROM users WHERE user_id=?", (uid,)).fetchone()["stars"]
    
    await message.answer(f"✅ Выдано <b>{stars} ⭐</b>\n\nНовый баланс игрока: {bal} ⭐", reply_markup=ADMIN_KB, parse_mode="HTML")
    
    try:
        await bot.send_message(uid, f"🎁 <b>Администратор начислил тебе {stars} ⭐</b>\n\n💳 Баланс: {bal} ⭐", parse_mode="HTML")
    except:
        pass

async def do_admin_broadcast(message: types.Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    
    args = message.text.split(maxsplit=1)
    if len(args) < 2:
        return await message.answer(
            "📣 <b>РАССЫЛКА</b>\n\n"
            "Формат: <code>/send ТЕКСТ</code>\n\n"
            "Пример: <code>/send Всем привет! Новый промокод: SF-ABCD-EFGH</code>",
            reply_markup=ADMIN_KB, parse_mode="HTML"
        )
    
    text = args[1]
    
    with db() as conn:
        users = conn.execute("SELECT user_id FROM users").fetchall()
    
    total = len(users)
    if total == 0:
        return await message.answer("❌ Нет пользователей для рассылки", reply_markup=ADMIN_KB)
    
    status_msg = await message.answer(f"🚀 Рассылка начата... 0/{total}")
    
    success = 0
    failed = 0
    
    for i, user in enumerate(users, 1):
        try:
            await bot.send_message(user["user_id"], text, parse_mode="HTML")
            success += 1
        except:
            failed += 1
        
        if i % 10 == 0:
            try:
                await status_msg.edit_text(f"🚀 Рассылка... {i}/{total}\n✅ {success} · ❌ {failed}")
            except:
                pass
        await asyncio.sleep(0.05)
    
    await status_msg.edit_text(
        f"✅ <b>Рассылка завершена</b>\n\n"
        f"<blockquote>Всего: {total}\n"
        f"Доставлено: {success}\n"
        f"Ошибок: {failed}</blockquote>",
        reply_markup=ADMIN_KB, parse_mode="HTML"
    )

async def do_admin_back(message: types.Message, state: FSMContext):
    if not is_admin(message):
        return
    await state.clear()
    await message.answer("✅ Возврат в обычное меню", reply_markup=KB)

# ═══════════ ОСНОВНЫЕ КОМАНДЫ ═══════════

async def do_start(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    args = message.text.split()
    ref_id = None
    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            ref_id = int(args[1][4:])
        except ValueError:
            pass

    welcome, bound = 0, False
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        if not u["welcome"]:
            welcome = START_TOKENS
            add_tokens(conn, uid, START_TOKENS)
            conn.execute("UPDATE users SET welcome=1 WHERE user_id=?", (uid,))
        if ref_id:
            bound = bind_referrer(conn, uid, ref_id)
        bal = conn.execute("SELECT tokens, stars FROM users WHERE user_id=?", (uid,)).fetchone()

    text = f"👋 <b>Привет, {esc(message.from_user.first_name)}!</b>\n\n"
    if welcome:
        text += f"🎁 Стартовый баланс: <b>{welcome} 🪙</b>\n"
    if bound:
        text += f"👥 Ты по приглашению. Создай первый код — получишь ещё <b>+{REF_NEWBIE} 🪙</b>\n"
    if welcome or bound:
        text += f"💳 Сейчас: <b>{bal['tokens']} 🪙</b> · <b>{bal['stars']} ⭐</b>\n"
    text += "\n" + HELP
    await message.answer(text, reply_markup=KB, parse_mode="HTML")

async def do_help(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer(HELP, reply_markup=KB, parse_mode="HTML")

async def do_generate(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        left = gen_left(u)
        if left > 0:
            ready = time.strftime("%d.%m в %H:%M", time.localtime(time.time() + left))
            await message.answer(
                f"⏳ <b>Генерация ещё не готова</b>\n\n"
                f"Осталось: <b>{fmt_left(left)}</b>\n"
                f"Будет доступна {ready}\n\n"
                f"<blockquote>💳 Баланс: {u['tokens']} 🪙 · {u['stars']} ⭐\n"
                f"🎟 Создано кодов: {u['gens']}</blockquote>\n\n"
                f"Пока ждёшь — пригласи друга: /ref",
                reply_markup=KB, parse_mode="HTML")
            return

        code = make_code(conn)
        stars, tier = roll_stars()
        t = time.time()
        conn.execute("INSERT INTO codes (code, user_id, created_at, stars, max_uses, used_count, is_admin) VALUES (?,?,?,?,?,0,0)",
                     (code, uid, t, stars, 1, 0))
        conn.execute("UPDATE users SET last_gen=?, gens=gens+1 WHERE user_id=?", (t, uid))
        add_tokens(conn, uid, GEN_REWARD)
        was_active = u["activated"]
        info = activate_user(conn, uid)
        u2 = conn.execute("SELECT tokens, stars, gens FROM users WHERE user_id=?", (uid,)).fetchone()

    if info:
        try:
            extra = f"\n🏅 Награда за {info['active']} {plural(info['active'],'друга','друзей','друзей')}: +{info['bonus']} 🪙" if info["bonus"] else ""
            await bot.send_message(
                info["ref"],
                f"🎉 <b>Друг активировался</b>\n\n"
                f"{esc(message.from_user.first_name)} создал первый код.\n"
                f"Тебе начислено <b>+{REF_REWARD} 🪙</b>{extra}",
                parse_mode="HTML")
        except Exception:
            pass

    act_line = f"\n🎁 Бонус за первый код: <b>+{REF_NEWBIE} 🪙</b>" if not was_active else ""
    tier_line = "🔥 <b>Редкая крупная сумма!</b>\n" if tier == "big" else ""
    await message.answer(
        f"✅ <b>ПРОМОКОД СОЗДАН</b>\n\n"
        f"<code>{code}</code>\n\n"
        f"{tier_line}"
        f"Награда кода: <b>{stars} ⭐</b>\n"
        f"Активировать: <code>/use {code}</code>\n\n"
        f"<blockquote>🪙 +{GEN_REWARD} токен{act_line}\n"
        f"💳 Баланс: {u2['tokens']} 🪙 · {u2['stars']} ⭐\n"
        f"🎟 Всего кодов: {u2['gens']}</blockquote>\n\n"
        f"Следующая генерация через <b>45 ч</b>\n"
        f"Все коды — /codes",
        reply_markup=KB, parse_mode="HTML")

async def do_use(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    args = message.text.split()
    if len(args) < 2:
        await message.answer(
            "🎁 <b>Активация кода</b>\n\n"
            "Формат: <code>/use CODE</code>\n"
            "Пример: <code>/use SF-ABCD-EFGH</code>\n\n"
            "Создать код — /generate",
            reply_markup=KB, parse_mode="HTML")
        return
    code = args[1].strip().upper()
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        row = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
        if not row:
            await message.answer("❌ <b>Код не найден</b>\n\nПроверь написание или создай свой — /generate",
                                 reply_markup=KB, parse_mode="HTML")
            return
        if row["used_count"] >= row["max_uses"]:
            await message.answer("⚠️ <b>Лимит активаций исчерпан</b>\n\nЭтот код больше нельзя использовать.",
                                 reply_markup=KB, parse_mode="HTML")
            return
        if conn.execute("SELECT 1 FROM code_uses WHERE code=? AND user_id=?", (code, uid)).fetchone():
            await message.answer("⚠️ <b>Ты уже активировал этот код</b>\n\nОдин код — один раз на человека.",
                                 reply_markup=KB, parse_mode="HTML")
            return
        stars = row["stars"]
        conn.execute("INSERT INTO code_uses (code, user_id, ts) VALUES (?,?,?)", (code, uid, time.time()))
        conn.execute("UPDATE codes SET used_count = used_count + 1 WHERE code=?", (code,))
        add_stars(conn, uid, stars)
        bal = conn.execute("SELECT stars, tokens FROM users WHERE user_id=?", (uid,)).fetchone()
    big = stars >= 100
    await message.answer(
        f"{'🔥' if big else '🎉'} <b>КОД АКТИВИРОВАН</b>\n\n"
        f"<code>{code}</code>\n\n"
        f"Получено: <b>+{stars} ⭐</b>\n"
        f"💳 Баланс: <b>{bal['stars']} ⭐</b> · {bal['tokens']} 🪙",
        reply_markup=KB, parse_mode="HTML")

async def do_profile(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        total, active = ref_stats(conn, uid)
        used = conn.execute("SELECT COUNT(*) n, COALESCE(SUM(c.stars),0) s FROM code_uses cu JOIN codes c ON cu.code=c.code WHERE cu.user_id=?", (uid,)).fetchone()
        last = conn.execute("SELECT code, stars FROM codes WHERE user_id=? ORDER BY created_at DESC LIMIT 1",
                            (uid,)).fetchone()
    left = gen_left(u)
    status = "🟢 готова сейчас" if left <= 0 else f"⏳ через {fmt_left(left)}"
    name = f"@{esc(u['username'])}" if u["username"] else esc(u["first_name"] or "Игрок")
    since = time.strftime("%d.%m.%Y", time.localtime(u["created_at"] or time.time()))
    last_line = f"\n🎟 Последний: <code>{last['code']}</code> · {last['stars']} ⭐" if last else ""

    await message.answer(
        f"👤 <b>ПРОФИЛЬ</b>\n\n"
        f"{name}\n"
        f"id {uid}\n\n"
        f"<blockquote>⭐ Звёзды: {u['stars']}\n"
        f"🪙 Токены: {u['tokens']}\n"
        f"🎟 Кодов создано: {u['gens']}\n"
        f"🎁 Активировано кодов: {used['n']} на {used['s']} ⭐\n"
        f"👥 Приглашено: {total} · активных: {active}\n"
        f"💰 Заработано на друзьях: {u['ref_earned']} 🪙</blockquote>\n\n"
        f"<b>Генерация</b>\n{status}{last_line}\n\n"
        f"📅 С нами с {since}",
        reply_markup=KB, parse_mode="HTML")

async def do_codes(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        rows = conn.execute("SELECT code, stars, max_uses, used_count, created_at FROM codes "
                            "WHERE user_id=? ORDER BY created_at DESC LIMIT 15", (uid,)).fetchall()
        n = conn.execute("SELECT COUNT(*) n FROM codes WHERE user_id=?", (uid,)).fetchone()["n"]
    if not rows:
        await message.answer(
            "📋 <b>Мои коды</b>\n\n"
            "Пока пусто. Создай первый — /generate",
            reply_markup=KB, parse_mode="HTML")
        return
    lines = []
    for r in rows:
        status = f"✅ {r['used_count']}/{r['max_uses']}" if r['used_count'] > 0 else f"🟢 {r['used_count']}/{r['max_uses']}"
        lines.append(f"<code>{r['code']}</code> · {r['stars']} ⭐ · {status}")
    await message.answer(
        f"📋 <b>МОИ КОДЫ</b> · всего {n}\n\n"
        f"<blockquote>" + "\n".join(lines) + "</blockquote>\n\n"
        f"Активировать: <code>/use CODE</code>",
        reply_markup=KB, parse_mode="HTML")

async def do_ref(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        total, active = ref_stats(conn, uid)
        earned = conn.execute("SELECT ref_earned FROM users WHERE user_id=?", (uid,)).fetchone()["ref_earned"]
        people = conn.execute("SELECT username, first_name, activated FROM users "
                              "WHERE referrer_id=? ORDER BY created_at DESC LIMIT 10", (uid,)).fetchall()
        done = {r["n"] for r in conn.execute("SELECT n FROM ref_ms WHERE user_id=?", (uid,)).fetchall()}

    link = f"https://t.me/{BOT_USERNAME}?start=ref_{uid}"
    ms_lines = []
    for n, reward in REF_MILESTONES.items():
        if n in done:
            ms_lines.append(f"✅ {n} — +{reward} 🪙 получено")
        elif active >= n:
            ms_lines.append(f"🔓 {n} — +{reward} 🪙 скоро")
        else:
            ms_lines.append(f"🔒 {n} — +{reward} 🪙 (ещё {n - active})")
    nxt = next((n for n in REF_MILESTONES if n not in done), None)
    progress = f"\nДо следующей награды: <b>{max(0, nxt - active)}</b> {plural(max(0, nxt-active),'друг','друга','друзей')}" if nxt else "\nВсе награды получены 🏅"

    ppl = ""
    if people:
        rows = []
        for p in people:
            nm = f"@{esc(p['username'])}" if p["username"] else esc(p["first_name"] or "Игрок")
            rows.append(f"{nm} — {'активен ✅' if p['activated'] else 'ждёт первый код'}")
        ppl = "\n\n<b>Приглашённые</b>\n<blockquote>" + "\n".join(rows) + "</blockquote>"

    await message.answer(
        f"👥 <b>РЕФЕРАЛЫ</b>\n\n"
        f"Твоя ссылка:\n<code>{link}</code>\n\n"
        f"<blockquote>Друг создаёт первый код → тебе +{REF_REWARD} 🪙\n"
        f"Другу за активацию +{REF_NEWBIE} 🪙\n"
        f"Приглашено: {total} · активных: {active}\n"
        f"Заработано: {earned} 🪙</blockquote>\n\n"
        f"<b>Награды за друзей</b>\n<blockquote>" + "\n".join(ms_lines) + "</blockquote>"
        f"{progress}{ppl}\n\n"
        f"Повторный переход по ссылке награду не даёт.",
        reply_markup=KB, parse_mode="HTML")

async def fallback(message: types.Message, state: FSMContext):
    await message.answer(
        "🤔 <b>Не понял команду</b>\n\n"
        "Нажми кнопку внизу или открой /help",
        reply_markup=KB, parse_mode="HTML")

# ═══════════ РЕГИСТРАЦИЯ ═══════════

dp.message.register(do_start, Command("start"))
dp.message.register(do_help, Command("help"))
dp.message.register(do_generate, Command("generate", "gen"))
dp.message.register(do_use, Command("use", "activate"))
dp.message.register(do_profile, Command("profile"))
dp.message.register(do_top, Command("top"))
dp.message.register(do_codes, Command("codes"))
dp.message.register(do_ref, Command("ref"))

# Админ-команды
dp.message.register(do_admin, Command("admin"))
dp.message.register(do_admin_stats, F.text == "📊 Статистика")
dp.message.register(do_admin_create_info, F.text == "🎁 Создать промокод")
dp.message.register(do_mkpromo, Command("mkpromo"))
dp.message.register(do_admin_list_promos, F.text == "📋 Список кодов")
dp.message.register(do_admin_delete_promo, Command("delpromo"))
dp.message.register(do_admin_give_stars, Command("give"))
dp.message.register(do_admin_broadcast, Command("send"))
dp.message.register(do_admin_back, F.text == "🔙 Обычное меню")

# Кнопки обычного меню
dp.message.register(do_generate, F.text == "🎟 Сгенерировать")
dp.message.register(do_top, F.text == "🏆 Топ")
dp.message.register(do_profile, F.text == "👤 Профиль")
dp.message.register(do_ref, F.text == "👥 Рефералы")
dp.message.register(do_codes, F.text == "📋 Мои коды")

# Фолбэк
dp.message.register(fallback, F.text)

async def main():
    global BOT_USERNAME
    init_db()
    me = await bot.get_me()
    BOT_USERNAME = me.username
    await bot.delete_webhook(drop_pending_updates=True)
    Thread(target=run_flask, daemon=True).start()
    print(f"🚀 Бот @{BOT_USERNAME} запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
