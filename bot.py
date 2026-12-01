import asyncio, random, sqlite3, os, time, contextlib, string
from html import escape
from threading import Thread
from flask import Flask
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.context import FSMContext

# ═══════════════════════════════════════════════════════════
BOT_TOKEN = "9088817673:AAFLOplmHBvFsH4JhemsqFQEfwA64hN38-A"
ADMIN_ID = 8907438590

START_TOKENS = 25              # Стартовый бонус
GEN_COST = 3                   # Стоимость генерации
GEN_COOLDOWN = 25 * 60         # Кулдаун 25 минут
REF_REWARD = 10                # Награда за реферала
REF_NEWBIE = 5                 # Бонус новичку
REF_MILESTONES = {1: 15, 3: 40, 5: 80, 10: 200, 25: 600}
CODE_PREFIX = "SF"

MIN_TOKENS = 5
MAX_TOKENS = 1500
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
            username TEXT, first_name TEXT,
            tokens INTEGER DEFAULT 0,
            last_gen REAL DEFAULT 0, gens INTEGER DEFAULT 0,
            created_at REAL DEFAULT 0, referrer_id INTEGER DEFAULT 0,
            ref_paid INTEGER DEFAULT 0, activated INTEGER DEFAULT 0,
            ref_earned INTEGER DEFAULT 0, welcome INTEGER DEFAULT 0,
            banned INTEGER DEFAULT 0
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS codes (
            code TEXT PRIMARY KEY, user_id INTEGER, created_at REAL,
            tokens INTEGER DEFAULT 0, max_uses INTEGER DEFAULT 1,
            used_count INTEGER DEFAULT 0, is_admin INTEGER DEFAULT 0
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS code_uses (
            code TEXT, user_id INTEGER, ts REAL, PRIMARY KEY (code, user_id)
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS ref_ms (user_id INTEGER, n INTEGER, PRIMARY KEY (user_id, n))""")
        
        cols = [
            ("tokens","INTEGER DEFAULT 0"), ("last_gen","REAL DEFAULT 0"),
            ("gens","INTEGER DEFAULT 0"), ("created_at","REAL DEFAULT 0"),
            ("referrer_id","INTEGER DEFAULT 0"), ("ref_paid","INTEGER DEFAULT 0"),
            ("activated","INTEGER DEFAULT 0"), ("ref_earned","INTEGER DEFAULT 0"),
            ("welcome","INTEGER DEFAULT 0"), ("banned","INTEGER DEFAULT 0"),
            ("max_uses","INTEGER DEFAULT 1"), ("used_count","INTEGER DEFAULT 0"),
            ("is_admin","INTEGER DEFAULT 0"),
        ]
        for col, ddl in cols:
            try: c.execute(f"ALTER TABLE users ADD COLUMN {col} {ddl}")
            except: pass
            try: c.execute(f"ALTER TABLE codes ADD COLUMN {col} {ddl}")
            except: pass
            
        c.execute("CREATE INDEX IF NOT EXISTS idx_codes_user ON codes(user_id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_ref ON users(referrer_id)")

def ensure_user(conn, uid, un=None, fn=None):
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id=?", (uid,))
    row = c.fetchone()
    t = time.time()
    if row is None:
        c.execute("INSERT INTO users (user_id, username, first_name, created_at) VALUES (?,?,?,?)", (uid, un, fn, t))
    elif un is not None or fn is not None:
        c.execute("UPDATE users SET username=?, first_name=? WHERE user_id=?", (un, fn, uid))
    c.execute("SELECT * FROM users WHERE user_id=?", (uid,))
    return c.fetchone()

def add_tokens(conn, uid, n):
    conn.execute("UPDATE users SET tokens = MAX(0, tokens + ?) WHERE user_id=?", (n, uid))

def plural(n, a, b, c):
    n = abs(n) % 100; d = n % 10
    if 10 < n < 20: return c
    if 1 < d < 5: return b
    if d == 1: return a
    return c

def fmt_left(sec):
    sec = int(max(0, sec)); m, s = sec // 60, sec % 60
    if m: return f"{m} мин {s} сек"
    return f"{s} сек"

def gen_left(u):
    if not u["last_gen"]: return 0
    return GEN_COOLDOWN - (time.time() - u["last_gen"])

def roll_tokens():
    r = random.random()
    if r < 0.05: return random.randint(100, 1500), "big"
    if r < 0.25: return random.randint(31, 99), "mid"
    return random.randint(5, 30), "small"

def ref_stats(conn, uid):
    total = conn.execute("SELECT COUNT(*) n FROM users WHERE referrer_id=?", (uid,)).fetchone()["n"]
    active = conn.execute("SELECT COUNT(*) n FROM users WHERE referrer_id=? AND activated=1", (uid,)).fetchone()["n"]
    return total, active

def make_code(conn):
    while True:
        raw = "".join(random.choices(ALPHABET, k=8))
        code = f"{CODE_PREFIX}-{raw[:4]}-{raw[4:]}"
        if not conn.execute("SELECT 1 FROM codes WHERE code=?", (code,)).fetchone(): return code

def bind_referrer(conn, uid, ref_id):
    if not ref_id or ref_id == uid: return False
    c = conn.cursor()
    if not c.execute("SELECT 1 FROM users WHERE user_id=?", (ref_id,)).fetchone(): return False
    c.execute("SELECT referrer_id FROM users WHERE user_id=?", (uid,))
    if c.fetchone()["referrer_id"] != 0: return False
    c.execute("SELECT referrer_id FROM users WHERE user_id=?", (ref_id,))
    if c.fetchone()["referrer_id"] == uid: return False
    c.execute("UPDATE users SET referrer_id=? WHERE user_id=?", (ref_id, uid))
    return True

def activate_user(conn, uid):
    c = conn.cursor()
    c.execute("SELECT activated, referrer_id, ref_paid FROM users WHERE user_id=?", (uid,))
    u = c.fetchone()
    if u["activated"]: return None
    c.execute("UPDATE users SET activated=1 WHERE user_id=?", (uid,))
    add_tokens(conn, uid, REF_NEWBIE)
    ref = u["referrer_id"]
    if not ref or u["ref_paid"]: return None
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
], resize_keyboard=True)

def get_admin_kb(page=0):
    pages = [
        [
            [KeyboardButton(text="📊 Статистика"), KeyboardButton(text="🎁 Создать промокод")],
            [KeyboardButton(text="📋 Список кодов"), KeyboardButton(text="📣 Рассылка")],
            [KeyboardButton(text="➡️ Далее >")]
        ],
        [
            [KeyboardButton(text="💰 Выдать токены"), KeyboardButton(text="👤 Пользователи")],
            [KeyboardButton(text="🔙 Назад")],
            [KeyboardButton(text="< ⬅️ Назад")]
        ]
    ]
    return ReplyKeyboardMarkup(keyboard=pages[page % len(pages)], resize_keyboard=True)

HELP = (
    "📖 <b>КАК ЭТО РАБОТАЕТ</b>\n\n"
    "<b>1 · Генерация</b>\n"
    "/generate — создать промокод (5–1500 🪙)\n"
    "Стоимость: 3 🪙 | Кулдаун: 25 минут\n\n"
    "<b>2 · Активация</b>\n"
    "/use CODE — забрать токены с кода\n\n"
    "<b>3 · Профиль и рефералы</b>\n"
    "/profile — баланс и статистика\n"
    "/ref — ссылка и награды за друзей\n"
    "/top — таблица лидеров\n"
    "/codes — созданные коды"
)

# ═══════════ АДМИН ПАНЕЛЬ ═══════════

def is_admin(msg): return msg.from_user.id == ADMIN_ID
def is_admin_filter(msg): return msg.from_user.id == ADMIN_ID

async def show_admin_page(message: types.Message, page: int):
    kb = get_admin_kb(page)
    texts = {
        0: "🛠 <b>АДМИН-ПАНЕЛЬ (1/2)</b>\nВыбери действие:",
        1: "🛠 <b>АДМИН-ПАНЕЛЬ (2/2)</b>\nВыбери действие:"
    }
    await message.answer(texts.get(page, texts[0]), reply_markup=kb, parse_mode="HTML")

async def do_admin(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    await state.clear()
    await show_admin_page(message, 0)

async def do_admin_nav_next(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    await show_admin_page(message, 1)

async def do_admin_nav_prev(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    await show_admin_page(message, 0)

async def do_admin_back(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    await state.clear()
    await message.answer("✅ Возврат в обычное меню", reply_markup=KB)

async def do_admin_stats(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    with db() as conn:
        tu = conn.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
        au = conn.execute("SELECT COUNT(*) n FROM users WHERE activated=1").fetchone()["n"]
        tc = conn.execute("SELECT COUNT(*) n FROM codes").fetchone()["n"]
        ac = conn.execute("SELECT COUNT(*) n FROM codes WHERE used_count<max_uses").fetchone()["n"]
        tt = conn.execute("SELECT COALESCE(SUM(tokens),0) s FROM users").fetchone()["s"]
        tb = conn.execute("SELECT COUNT(*) n FROM users WHERE banned=1").fetchone()["n"]
    
    await message.answer(
        f"📊 <b>СТАТИСТИКА</b>\n\n"
        f"<blockquote>👥 Всего: {tu} | Активных: {au}\n"
        f"🚫 Забанено: {tb}\n"
        f"🎟 Кодов: {tc} | Активных: {ac}\n"
        f"🪙 Токенов у игроков: {tt}</blockquote>",
        reply_markup=get_admin_kb(0), parse_mode="HTML"
    )

async def do_admin_create_info(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    await message.answer(
        f"🎁 <b>СОЗДАТЬ ПРОМОКОД</b>\n<code>/mkpromo СУММА КОЛ-ВО</code>\n\n"
        f"Пример: <code>/mkpromo 100 50</code>\nСумма: {MIN_TOKENS}-{MAX_TOKENS}🪙 | Кол-во: 1-10000",
        reply_markup=get_admin_kb(0), parse_mode="HTML"
    )

async def do_mkpromo(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    args = message.text.split()
    if len(args)<3: return await message.answer("❌ <code>/mkpromo СУММА КОЛ-ВО</code>", reply_markup=get_admin_kb(0), parse_mode="HTML")
    try: tokens, count = int(args[1]), int(args[2])
    except: return await message.answer("❌ Числа нужны", reply_markup=get_admin_kb(0))
    if not (MIN_TOKENS<=tokens<=MAX_TOKENS and 1<=count<=10000):
        return await message.answer(f"❌ Сумма {MIN_TOKENS}-{MAX_TOKENS}, Кол-во 1-10000", reply_markup=get_admin_kb(0))
    
    with db() as conn:
        code = make_code(conn)
        conn.execute("INSERT INTO codes (code,user_id,created_at,tokens,max_uses,used_count,is_admin) VALUES (?,?,?,?,?,0,1)",
                     (code, ADMIN_ID, time.time(), tokens, count))
    await message.answer(f"✅ <b>КОД СОЗДАН</b>\n<code>{code}</code>\n{tokens}🪙 × {count} активаций", reply_markup=get_admin_kb(0), parse_mode="HTML")

async def do_admin_list_promos(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    with db() as conn:
        rows = conn.execute("SELECT code,tokens,max_uses,used_count,is_admin FROM codes ORDER BY created_at DESC LIMIT 30").fetchall()
    if not rows: return await message.answer("📋 Пусто", reply_markup=get_admin_kb(0))
    lines = [f"{'👨‍💼' if r['is_admin'] else '👤'} <code>{r['code']}</code> {r['tokens']}🪙 {r['used_count']}/{r['max_uses']}" for r in rows]
    await message.answer(f"📋 <b>КОДЫ</b>\n<blockquote>"+"\n".join(lines)+"</blockquote>\n/delpromo CODE", reply_markup=get_admin_kb(0), parse_mode="HTML")

async def do_admin_delete_promo(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    args = message.text.split()
    if len(args)<2: return await message.answer("/delpromo CODE", reply_markup=get_admin_kb(0))
    with db() as conn:
        if not conn.execute("SELECT 1 FROM codes WHERE code=?", (args[1].upper(),)).fetchone():
            return await message.answer("❌ Не найден", reply_markup=get_admin_kb(0))
        conn.execute("DELETE FROM codes WHERE code=?", (args[1].upper(),))
        conn.execute("DELETE FROM code_uses WHERE code=?", (args[1].upper(),))
    await message.answer(f"✅ Удалён", reply_markup=get_admin_kb(0))

async def do_admin_broadcast(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    ct = message.content_type
    
    if ct == "text":
        parts = message.text.split(maxsplit=1)
        if len(parts)<2: return await message.answer("📣 <b>РАССЫЛКА</b>\n/send ТЕКСТ\nИли перешли фото/видео с подписью", reply_markup=get_admin_kb(0), parse_mode="HTML")
        text_to_send = parts[1]
        copy_msg = None
    elif ct in ("photo", "video", "document", "animation", "sticker", "voice", "audio"):
        text_to_send = message.caption or ""
        copy_msg = message
    else:
        return await message.answer("❌ Поддерживается текст, фото, видео, документы", reply_markup=get_admin_kb(0))

    with db() as conn:
        users = [r["user_id"] for r in conn.execute("SELECT user_id FROM users WHERE banned=0").fetchall()]
    
    total = len(users)
    if total==0: return await message.answer("❌ Нет юзеров", reply_markup=get_admin_kb(0))
    
    status = await message.answer(f"🚀 0/{total}")
    ok=fail=0
    
    for i, uid in enumerate(users, 1):
        try:
            if copy_msg:
                await copy_msg.copy(chat_id=uid, caption=text_to_send, parse_mode="HTML" if text_to_send else None)
            else:
                await bot.send_message(uid, text_to_send, parse_mode="HTML")
            ok+=1
        except: fail+=1
        
        if i%20==0:
            try: await status.edit_text(f"🚀 {i}/{total} | ✅{ok} ❌{fail}")
            except: pass
        await asyncio.sleep(0.05)
    
    await status.edit_text(f"✅ Готово\nВсего:{total} | Доставлено:{ok} | Ошибок:{fail}", reply_markup=get_admin_kb(0), parse_mode="HTML")

async def do_admin_give_tokens(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    await message.answer(
        "💰 <b>ВЫДАЧА ТОКЕНОВ</b>\n\n"
        "<code>/give ID СУММА</code>\n\n"
        "Или ответь на сообщение игрока:\n"
        "<code>/give СУММА</code>\n\n"
        "Пример: <code>/give 123456 100</code>",
        reply_markup=get_admin_kb(1), parse_mode="HTML"
    )

async def do_give_handler(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    args = message.text.split()
    
    if message.reply_to_message:
        target_id = message.reply_to_message.from_user.id
        if len(args) < 2: return await message.answer("❌ /give СУММА", reply_markup=get_admin_kb(1))
        try: amount = int(args[1])
        except: return await message.answer("❌ Неверная сумма", reply_markup=get_admin_kb(1))
    else:
        if len(args) < 3: return await message.answer("❌ /give ID СУММА", reply_markup=get_admin_kb(1))
        try: target_id = int(args[1]); amount = int(args[2])
        except: return await message.answer("❌ Неверный ID или сумма", reply_markup=get_admin_kb(1))
    
    with db() as conn:
        ensure_user(conn, target_id)
        add_tokens(conn, target_id, amount)
        val = conn.execute("SELECT tokens FROM users WHERE user_id=?", (target_id,)).fetchone()["tokens"]
        name = conn.execute("SELECT first_name FROM users WHERE user_id=?", (target_id,)).fetchone()["first_name"]
    
    await message.answer(f"✅ Выдано {name} (id:{target_id})\n🪙: {'+' if amount>0 else ''}{amount} (стало {val})", reply_markup=get_admin_kb(1), parse_mode="HTML")
    try: await bot.send_message(target_id, f"🎁 Админ выдал тебе {amount} 🪙\nБаланс: {val} 🪙", parse_mode="HTML")
    except: pass

async def do_admin_users(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    await message.answer(
        "👤 <b>УПРАВЛЕНИЕ ПОЛЬЗОВАТЕЛЯМИ</b>\n\n"
        "<code>/ban ID</code> — забанить\n"
        "<code>/unban ID</code> — разбанить\n"
        "<code>/reset ID</code> — сбросить баланс\n\n"
        "Или ответь на сообщение игрока:\n"
        "<code>/ban</code>, <code>/unban</code>, <code>/reset</code>",
        reply_markup=get_admin_kb(1), parse_mode="HTML"
    )

async def do_user_action(message: types.Message, action: str):
    if not is_admin(message): return
    args = message.text.split()
    
    if message.reply_to_message:
        target_id = message.reply_to_message.from_user.id
    else:
        if len(args)<2: return await message.answer(f"❌ Ответь на сообщение или укажи ID: /{action} ID")
        try: target_id = int(args[1])
        except: return await message.answer("❌ Неверный ID")
    
    with db() as conn:
        ensure_user(conn, target_id)
        name = conn.execute("SELECT first_name FROM users WHERE user_id=?", (target_id,)).fetchone()["first_name"]
        
        if action == "ban":
            conn.execute("UPDATE users SET banned=1 WHERE user_id=?", (target_id,))
            msg = f"🚫 {name} (id:{target_id}) забанен"
        elif action == "unban":
            conn.execute("UPDATE users SET banned=0 WHERE user_id=?", (target_id,))
            msg = f"✅ {name} (id:{target_id}) разбанен"
        elif action == "reset":
            conn.execute("UPDATE users SET tokens=0 WHERE user_id=?", (target_id,))
            msg = f"♻️ {name} (id:{target_id}) сброшен"
        else:
            return
    
    await message.answer(msg, reply_markup=get_admin_kb(1))

# ═══════════ ТАБЛИЦА ЛИДЕРОВ ═══════════

async def do_top(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        top = conn.execute("SELECT user_id,username,first_name,tokens FROM users WHERE banned=0 ORDER BY tokens DESC LIMIT 10").fetchall()
        my_pos = conn.execute("SELECT COUNT(*)+1 as pos FROM users WHERE tokens>(SELECT tokens FROM users WHERE user_id=?) AND banned=0", (uid,)).fetchone()["pos"]
        my_tokens = conn.execute("SELECT tokens FROM users WHERE user_id=?", (uid,)).fetchone()["tokens"]
    
    if not top: return await message.answer("🏆 Пусто", reply_markup=KB)
    medals = ["🥇","🥈","🥉"]
    lines = [f"{medals[i] if i<3 else f'<b>{i+1}.</b>'} @{esc(u['username']) or esc(u['first_name'])} — <b>{u['tokens']}🪙</b>" for i,u in enumerate(top)]
    await message.answer(f"🏆 <b>ТОП ПО ТОКЕНАМ</b>\n<blockquote>"+"\n".join(lines)+f"</blockquote>\n\n📍 Ты: #{my_pos} | {my_tokens}🪙", reply_markup=KB, parse_mode="HTML")

# ═══════════ ОСНОВНЫЕ КОМАНДЫ ═══════════

async def do_start(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    args = message.text.split()
    ref_id = int(args[1][4:]) if len(args)>1 and args[1].startswith("ref_") else None
    
    welcome, bound = 0, False
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        if not u["welcome"]:
            welcome = START_TOKENS; add_tokens(conn, uid, START_TOKENS)
            conn.execute("UPDATE users SET welcome=1 WHERE user_id=?", (uid,))
        if ref_id: bound = bind_referrer(conn, uid, ref_id)
        bal = conn.execute("SELECT tokens FROM users WHERE user_id=?", (uid,)).fetchone()
    
    text = f"👋 <b>Привет, {esc(message.from_user.first_name)}!</b>\n\n"
    if welcome: text += f"🎁 Стартовый бонус: <b>{welcome} 🪙</b>\n"
    if bound: text += f"👥 Ты по приглашению. Создай первый код — получишь ещё <b>+{REF_NEWBIE} 🪙</b>\n"
    if welcome or bound: text += f"💳 Баланс: <b>{bal['tokens']} 🪙</b>\n"
    text += "\n"+HELP
    await message.answer(text, reply_markup=KB, parse_mode="HTML")

async def do_help(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer(HELP, reply_markup=KB, parse_mode="HTML")

async def do_generate(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        
        if u["tokens"] < GEN_COST:
            return await message.answer(f"❌ Недостаточно токенов\nНужно: {GEN_COST} 🪙 | У тебя: {u['tokens']} 🪙\n\nПригласи друга: /ref", reply_markup=KB, parse_mode="HTML")
        
        left = gen_left(u)
        if left>0:
            return await message.answer(f"⏳ Генерация будет доступна через {fmt_left(left)}\n💳 Баланс: {u['tokens']} 🪙", reply_markup=KB, parse_mode="HTML")
        
        code = make_code(conn); tokens, tier = roll_tokens(); t=time.time()
        conn.execute("INSERT INTO codes (code,user_id,created_at,tokens,max_uses,used_count,is_admin) VALUES (?,?,?,?,?,0,0)", (code,uid,t,tokens,1,0))
        conn.execute("UPDATE users SET last_gen=?,gens=gens+1,tokens=tokens-? WHERE user_id=?", (t,uid,GEN_COST))
        
        was_active = u["activated"]; info = activate_user(conn, uid)
        u2 = conn.execute("SELECT tokens,gens FROM users WHERE user_id=?", (uid,)).fetchone()
    
    if info:
        try:
            extra = f"\n🏅 За {info['active']} друзей: +{info['bonus']}🪙" if info["bonus"] else ""
            await bot.send_message(info["ref"], f"🎉 Друг активировался!\n+{REF_REWARD}🪙{extra}", parse_mode="HTML")
        except: pass
    
    act_line = f"\n🎁 Бонус за первый код: +{REF_NEWBIE}🪙" if not was_active else ""
    tier_line = "🔥 <b>РЕДКИЙ!</b>\n" if tier=="big" else ""
    await message.answer(
        f"✅ <b>ПРОМОКОД СОЗДАН</b>\n\n<code>{code}</code>\n\n"
        f"{tier_line}Награда: <b>{tokens} 🪙</b>\n"
        f"Активировать: <code>/use {code}</code>\n\n"
        f"<blockquote>Списано: {GEN_COST} 🪙{act_line}\n"
        f"💳 Баланс: {u2['tokens']} 🪙\n"
        f"🎟 Всего кодов: {u2['gens']}</blockquote>\n\n"
        f"Следующая генерация через <b>25 мин</b>",
        reply_markup=KB, parse_mode="HTML"
    )

async def do_use(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    args = message.text.split()
    if len(args)<2: return await message.answer("🎁 <b>Активация кода</b>\n\nФормат: <code>/use CODE</code>\nПример: <code>/use SF-ABCD-EFGH</code>", reply_markup=KB, parse_mode="HTML")
    code = args[1].strip().upper()
    
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        row = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
        if not row: return await message.answer("❌ <b>Код не найден</b>", reply_markup=KB, parse_mode="HTML")
        if row["used_count"]>=row["max_uses"]: return await message.answer("⚠️ <b>Лимит активаций исчерпан</b>", reply_markup=KB, parse_mode="HTML")
        if conn.execute("SELECT 1 FROM code_uses WHERE code=? AND user_id=?", (code,uid)).fetchone():
            return await message.answer("⚠️ <b>Ты уже активировал этот код</b>", reply_markup=KB, parse_mode="HTML")
        
        tokens = row["tokens"]
        conn.execute("INSERT INTO code_uses (code,user_id,ts) VALUES (?,?,?)", (code,uid,time.time()))
        conn.execute("UPDATE codes SET used_count=used_count+1 WHERE code=?", (code,))
        add_tokens(conn, uid, tokens)
        bal = conn.execute("SELECT tokens FROM users WHERE user_id=?", (uid,)).fetchone()
    
    big = tokens>=100
    await message.answer(f"{'🔥' if big else '🎉'} <b>КОД АКТИВИРОВАН</b>\n\n<code>{code}</code>\n\nПолучено: <b>+{tokens} 🪙</b>\n💳 Баланс: <b>{bal['tokens']} 🪙</b>", reply_markup=KB, parse_mode="HTML")

async def do_profile(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        total, active = ref_stats(conn, uid)
        used = conn.execute("SELECT COUNT(*) n,COALESCE(SUM(c.tokens),0) s FROM code_uses cu JOIN codes c ON cu.code=c.code WHERE cu.user_id=?", (uid,)).fetchone()
    
    left = gen_left(u)
    status = "🟢 готова сейчас" if left<=0 else f"⏳ через {fmt_left(left)}"
    name = f"@{esc(u['username'])}" if u["username"] else esc(u["first_name"] or "Игрок")
    since = time.strftime("%d.%m.%Y", time.localtime(u["created_at"] or time.time()))
    
    await message.answer(
        f"👤 <b>ПРОФИЛЬ</b>\n\n"
        f"{name}\n"
        f"id {uid}\n\n"
        f"<blockquote>🪙 Токены: {u['tokens']}\n"
        f"🎟 Кодов создано: {u['gens']}\n"
        f"🎁 Активировано кодов: {used['n']} на {used['s']} 🪙\n"
        f"👥 Приглашено: {total} · активных: {active}\n"
        f"💰 Заработано на друзьях: {u['ref_earned']} 🪙</blockquote>\n\n"
        f"<b>Генерация</b>\n{status}\n\n"
        f"📅 С нами с {since}",
        reply_markup=KB, parse_mode="HTML"
    )

async def do_codes(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        rows = conn.execute("SELECT code,tokens,max_uses,used_count FROM codes WHERE user_id=? ORDER BY created_at DESC LIMIT 15", (uid,)).fetchall()
        n = conn.execute("SELECT COUNT(*) n FROM codes WHERE user_id=?", (uid,)).fetchone()["n"]
    if not rows: return await message.answer("📋 <b>Мои коды</b>\n\nПока пусто. Создай первый — /generate", reply_markup=KB, parse_mode="HTML")
    lines = [f"<code>{r['code']}</code> {r['tokens']}🪙 {r['used_count']}/{r['max_uses']}" for r in rows]
    await message.answer(f"📋 <b>МОИ КОДЫ</b> · всего {n}\n\n<blockquote>"+"\n".join(lines)+"</blockquote>\n\nАктивировать: <code>/use CODE</code>", reply_markup=KB, parse_mode="HTML")

async def do_ref(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        total, active = ref_stats(conn, uid)
        earned = conn.execute("SELECT ref_earned FROM users WHERE user_id=?", (uid,)).fetchone()["ref_earned"]
        people = conn.execute("SELECT username,first_name,activated FROM users WHERE referrer_id=? ORDER BY created_at DESC LIMIT 10", (uid,)).fetchall()
        done = {r["n"] for r in conn.execute("SELECT n FROM ref_ms WHERE user_id=?", (uid,)).fetchall()}
    
    link = f"https://t.me/{BOT_USERNAME}?start=ref_{uid}"
    ms = []
    for n,reward in REF_MILESTONES.items():
        if n in done: ms.append(f"✅ {n} — +{reward}🪙 получено")
        elif active>=n: ms.append(f"🔓 {n} — +{reward}🪙 скоро")
        else: ms.append(f"🔒 {n} — +{reward}🪙 (ещё {n-active})")
    nxt = next((n for n in REF_MILESTONES if n not in done), None)
    prog = f"\nДо следующей награды: <b>{max(0,nxt-active)}</b> {plural(max(0,nxt-active),'друг','друга','друзей')}" if nxt else "\nВсе награды получены 🏅"
    
    ppl = ""
    if people:
        rows = [f"@{esc(p['username']) or esc(p['first_name'])} — {'✅ активен' if p['activated'] else '⏳ ждёт первый код'}" for p in people]
        ppl = "\n\n<b>Приглашённые</b>\n<blockquote>"+"\n".join(rows)+"</blockquote>"
    
    await message.answer(
        f"👥 <b>РЕФЕРАЛЬНЫЙ КАБИНЕТ</b>\n\n"
        f"Твоя ссылка:\n<code>{link}</code>\n\n"
        f"<blockquote>Друг создаёт первый код → тебе +{REF_REWARD} 🪙\n"
        f"Другу за активацию +{REF_NEWBIE} 🪙\n"
        f"Приглашено: {total} · активных: {active}\n"
        f"Заработано: {earned} 🪙</blockquote>\n\n"
        f"<b>Награды за друзей</b>\n<blockquote>"+"\n".join(ms)+f"</blockquote>{prog}{ppl}\n\n"
        f"Повторный переход по ссылке награду не даёт.",
        reply_markup=KB, parse_mode="HTML"
    )

async def fallback(message: types.Message, state: FSMContext):
    await message.answer("🤔 <b>Не понял команду</b>\n\nНажми кнопку внизу или открой /help", reply_markup=KB, parse_mode="HTML")

# ═══════════ РЕГИСТРАЦИЯ ═══════════

dp.message.register(do_start, Command("start"))
dp.message.register(do_help, Command("help"))
dp.message.register(do_generate, Command("generate","gen"))
dp.message.register(do_use, Command("use","activate"))
dp.message.register(do_profile, Command("profile"))
dp.message.register(do_top, Command("top"))
dp.message.register(do_codes, Command("codes"))
dp.message.register(do_ref, Command("ref"))

dp.message.register(do_admin, Command("admin"))
dp.message.register(do_mkpromo, Command("mkpromo"))
dp.message.register(do_admin_delete_promo, Command("delpromo"))
dp.message.register(do_admin_broadcast, Command("send"))
dp.message.register(do_give_handler, Command("give"))
dp.message.register(lambda m: do_user_action(m,"ban"), Command("ban"))
dp.message.register(lambda m: do_user_action(m,"unban"), Command("unban"))
dp.message.register(lambda m: do_user_action(m,"reset"), Command("reset"))

dp.message.register(do_admin_stats, F.text=="📊 Статистика" & is_admin_filter)
dp.message.register(do_admin_create_info, F.text=="🎁 Создать промокод" & is_admin_filter)
dp.message.register(do_admin_list_promos, F.text=="📋 Список кодов" & is_admin_filter)
dp.message.register(do_admin_give_tokens, F.text=="💰 Выдать токены" & is_admin_filter)
dp.message.register(do_admin_users, F.text=="👤 Пользователи" & is_admin_filter)
dp.message.register(do_admin_broadcast, F.text=="📣 Рассылка" & is_admin_filter)
dp.message.register(do_admin_back, F.text=="🔙 Назад" & is_admin_filter)
dp.message.register(do_admin_nav_next, F.text=="➡️ Далее >" & is_admin_filter)
dp.message.register(do_admin_nav_prev, F.text=="< ⬅️ Назад" & is_admin_filter)

dp.message.register(do_generate, F.text=="🎟 Сгенерировать")
dp.message.register(do_top, F.text=="🏆 Топ")
dp.message.register(do_profile, F.text=="👤 Профиль")
dp.message.register(do_ref, F.text=="👥 Рефералы")
dp.message.register(do_codes, F.text=="📋 Мои коды")

dp.message.register(fallback, F.text)

async def main():
    global BOT_USERNAME
    init_db()
    me = await bot.get_me(); BOT_USERNAME = me.username
    await bot.delete_webhook(drop_pending_updates=True)
    Thread(target=run_flask, daemon=True).start()
    print(f"🚀 @{BOT_USERNAME} запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
