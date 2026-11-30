import asyncio, random, sqlite3, os, time, contextlib, string, math
from html import escape
from threading import Thread
from flask import Flask
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

# ═══════════════════════════════════════════════════════════
BOT_TOKEN = "9088817673:AAHgnHoqqt7SMEhSI9gHy1MRdpsYkt4VeZg"
ADMIN_ID = 8907438590

START_TOKENS = 5
GEN_REWARD = 1
GEN_COOLDOWN = 45 * 60 * 60
REF_REWARD = 2
REF_NEWBIE = 1
REF_MILESTONES = {1: 2, 3: 5, 5: 10, 10: 25, 25: 60}
CODE_PREFIX = "SF"

MIN_STARS = 5
MAX_STARS = 1500

MINES_BET_MIN = 10
MINES_BET_MAX = 1000
MINES_FIELD = 25
MINES_OPTIONS = [3, 5, 10, 15, 20]

CRAFT_RECIPES = {
    "common": {"name": "🎁 Обычный подарок", "wood": 5, "metal": 3, "crystal": 0, "income": 5},
    "rare": {"name": "🎀 Редкий подарок", "wood": 10, "metal": 5, "crystal": 1, "income": 20},
    "legendary": {"name": "👑 Легендарный", "wood": 20, "metal": 10, "crystal": 3, "income": 100},
}

WITHDRAW_MIN = 400
WITHDRAW_DELAY = 48 * 60 * 60

SHOP_BONUSES = {
    "bonus15": {"name": "Бонус +15%", "price": 50, "mult": 0.15},
    "bonus23": {"name": "Бонус +23%", "price": 85, "mult": 0.23},
}
# ═══════════════════════════════════════════════════════════

if BOT_TOKEN == "ВСТАВЬ_ТОКЕН" or ":" not in BOT_TOKEN:
    raise SystemExit("\n❌ Вставь токен в строку BOT_TOKEN наверху файла.\n")

DB_PATH = "bot.db"
BOT_USERNAME = ""
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

bot = Bot(BOT_TOKEN)
dp = Dispatcher()

class St(StatesGroup):
    mines_playing = State()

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
            tokens INTEGER DEFAULT 0, stars INTEGER DEFAULT 0,
            last_gen REAL DEFAULT 0, gens INTEGER DEFAULT 0,
            created_at REAL DEFAULT 0, referrer_id INTEGER DEFAULT 0,
            ref_paid INTEGER DEFAULT 0, activated INTEGER DEFAULT 0,
            ref_earned INTEGER DEFAULT 0, welcome INTEGER DEFAULT 0,
            wood INTEGER DEFAULT 0, metal INTEGER DEFAULT 0, crystal INTEGER DEFAULT 0,
            bonus_mult REAL DEFAULT 1.0, last_withdraw REAL DEFAULT 0,
            withdraw_pending INTEGER DEFAULT 0, banned INTEGER DEFAULT 0
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS codes (
            code TEXT PRIMARY KEY, user_id INTEGER, created_at REAL,
            stars INTEGER DEFAULT 0, max_uses INTEGER DEFAULT 1,
            used_count INTEGER DEFAULT 0, is_admin INTEGER DEFAULT 0
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS code_uses (
            code TEXT, user_id INTEGER, ts REAL, PRIMARY KEY (code, user_id)
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS ref_ms (user_id INTEGER, n INTEGER, PRIMARY KEY (user_id, n))""")
        c.execute("""CREATE TABLE IF NOT EXISTS mines_games (
            user_id INTEGER, bet INTEGER, mines_count INTEGER,
            opened INTEGER DEFAULT 0, multiplier REAL DEFAULT 1.0,
            created_at REAL, PRIMARY KEY (user_id)
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS crafts (
            user_id INTEGER, craft_type TEXT, qty INTEGER DEFAULT 1, created_at REAL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS withdrawals (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER,
            amount INTEGER, status TEXT DEFAULT 'pending',
            created_at REAL, processed_at REAL
        )""")
        
        cols = [
            ("tokens","INTEGER DEFAULT 0"), ("stars","INTEGER DEFAULT 0"),
            ("last_gen","REAL DEFAULT 0"), ("gens","INTEGER DEFAULT 0"),
            ("created_at","REAL DEFAULT 0"), ("referrer_id","INTEGER DEFAULT 0"),
            ("ref_paid","INTEGER DEFAULT 0"), ("activated","INTEGER DEFAULT 0"),
            ("ref_earned","INTEGER DEFAULT 0"), ("welcome","INTEGER DEFAULT 0"),
            ("wood","INTEGER DEFAULT 0"), ("metal","INTEGER DEFAULT 0"),
            ("crystal","INTEGER DEFAULT 0"), ("bonus_mult","REAL DEFAULT 1.0"),
            ("last_withdraw","REAL DEFAULT 0"), ("withdraw_pending","INTEGER DEFAULT 0"),
            ("banned","INTEGER DEFAULT 0"),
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

def add_tokens(conn, uid, n): conn.execute("UPDATE users SET tokens = MAX(0, tokens + ?) WHERE user_id=?", (n, uid))
def add_stars(conn, uid, n): conn.execute("UPDATE users SET stars = MAX(0, stars + ?) WHERE user_id=?", (n, uid))

def apply_bonus(conn, uid, amount):
    u = conn.execute("SELECT bonus_mult FROM users WHERE user_id=?", (uid,)).fetchone()
    return int(amount * (u["bonus_mult"] if u else 1.0))

def add_stars_with_bonus(conn, uid, amount):
    final = apply_bonus(conn, uid, amount)
    add_stars(conn, uid, final)
    return final

def plural(n, a, b, c):
    n = abs(n) % 100; d = n % 10
    if 10 < n < 20: return c
    if 1 < d < 5: return b
    if d == 1: return a
    return c

def fmt_left(sec):
    sec = int(max(0, sec)); h, m = sec // 3600, (sec % 3600) // 60
    if h: return f"{h} ч {m} мин"
    if m: return f"{m} мин"
    return f"{sec} сек"

def gen_left(u):
    if not u["last_gen"]: return 0
    return GEN_COOLDOWN - (time.time() - u["last_gen"])

def roll_stars():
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
    conn.execute("UPDATE users SET wood = wood + 2 WHERE user_id=?", (uid,))
    ref = u["referrer_id"]
    if not ref or u["ref_paid"]: return None
    c.execute("UPDATE users SET ref_paid=1 WHERE user_id=?", (uid,))
    add_tokens(conn, ref, REF_REWARD)
    conn.execute("UPDATE users SET ref_earned = ref_earned + ? WHERE user_id=?", (REF_REWARD, ref))
    active = c.execute("SELECT COUNT(*) n FROM users WHERE referrer_id=? AND activated=1", (ref,)).fetchone()["n"]
    bonus = 0
    for n, reward in REF_MILESTONES.items():
        if active >= n and not c.execute("SELECT 1 FROM ref_ms WHERE user_id=? AND n=?", (ref, n)).fetchone():
            c.execute("INSERT INTO ref_ms (user_id, n) VALUES (?,?)", (ref, n))
            add_tokens(conn, ref, reward)
            c.execute("UPDATE users SET ref_earned = ref_earned + ? WHERE user_id=?", (reward, ref))
            bonus += reward
    return {"ref": ref, "active": active, "bonus": bonus}

def get_passive_income(conn, uid):
    crafts = conn.execute("SELECT craft_type, qty FROM crafts WHERE user_id=?", (uid,)).fetchall()
    return sum(CRAFT_RECIPES[c["craft_type"]]["income"] * c["qty"] for c in crafts if c["craft_type"] in CRAFT_RECIPES)

# ═══════════ КЛАВИАТУРЫ ═══════════

KB = ReplyKeyboardMarkup(keyboard=[
    [KeyboardButton(text="🎟 Сгенерировать"), KeyboardButton(text="🏆 Топ")],
    [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="👥 Рефералы")],
    [KeyboardButton(text="📋 Мои коды"), KeyboardButton(text="💣 Мины")],
    [KeyboardButton(text="🎨 Крафт"), KeyboardButton(text="🛍 Магазин")],
    [KeyboardButton(text="💸 Вывод")],
], resize_keyboard=True)

def get_admin_kb(page=0):
    pages = [
        [
            [KeyboardButton(text="📊 Статистика"), KeyboardButton(text="🎁 Создать промокод")],
            [KeyboardButton(text="📋 Список кодов"), KeyboardButton(text="📣 Рассылка")],
            [KeyboardButton(text="➡️ Далее >")]
        ],
        [
            [KeyboardButton(text="💰 Выдать ресурсы"), KeyboardButton(text="👤 Пользователи")],
            [KeyboardButton(text="💸 Заявки на вывод"), KeyboardButton(text="🔙 Назад")],
            [KeyboardButton(text="< ⬅️ Назад")]
        ]
    ]
    return ReplyKeyboardMarkup(keyboard=pages[page % len(pages)], resize_keyboard=True)

HELP = (
    "📖 <b>КАК ЭТО РАБОТАЕТ</b>\n\n"
    "<b>1 · Генерация</b>\n/generate — создать промокод (5–1500 ⭐)\n\n"
    "<b>2 · Активация</b>\n/use CODE — забрать звёзды\n\n"
    "<b>3 · Мины 💣</b>\n/mines СТАВКА МИНЫ — игра на звёзды\n/open — открыть клетку\n/cashout — забрать\n\n"
    "<b>4 · Крафт 🎨</b>\n/craft — создать подарки из ресурсов\n/craft common/rare/legendary\n\n"
    "<b>5 · Магазин 🛍</b>\n/shop — купить бонусы к прибыли\n/buy bonus15/bonus23\n\n"
    "<b>6 · Вывод 💸</b>\n/withdraw — заявка от 400 ⭐ (ожидание 48ч)\n\n"
    "/profile · /top · /codes · /ref"
)

# ═══════════ МИНЫ ═══════════

def calc_mines_multiplier(opened, total_cells, mines_count):
    if opened == 0: return 1.0
    safe_cells = total_cells - mines_count
    if opened > safe_cells: return 0
    mult = 1.0
    for i in range(opened):
        mult *= (total_cells - i) / (safe_cells - i)
    return round(mult * 0.97, 2)

async def do_mines(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
    await message.answer(
        f"💣 <b>МИНЫ</b>\n\nОткрывай клетки 5×5, избегай мин!\n"
        f"💳 Баланс: <b>{u['stars']} ⭐</b>\n\n"
        f"<code>/mines СТАВКА МИНЫ</code>\nПример: <code>/mines 50 5</code>\n"
        f"Мины: {', '.join(str(m) for m in MINES_OPTIONS)} | Ставка: {MINES_BET_MIN}-{MINES_BET_MAX} ⭐",
        reply_markup=KB, parse_mode="HTML"
    )

async def do_mines_start(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    args = message.text.split()
    if len(args) < 3:
        return await message.answer("❌ Используй: <code>/mines СТАВКА МИНЫ</code>", reply_markup=KB, parse_mode="HTML")
    try:
        bet, mines_count = int(args[1]), int(args[2])
    except ValueError:
        return await message.answer("❌ Числа нужны", reply_markup=KB)
    if not (MINES_BET_MIN <= bet <= MINES_BET_MAX):
        return await message.answer(f"❌ Ставка {MINES_BET_MIN}-{MINES_BET_MAX}", reply_markup=KB)
    if mines_count not in MINES_OPTIONS:
        return await message.answer(f"❌ Мины: {MINES_OPTIONS}", reply_markup=KB)
    
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        if u["stars"] < bet: return await message.answer(f"❌ Нужно {bet} ⭐", reply_markup=KB)
        if conn.execute("SELECT 1 FROM mines_games WHERE user_id=?", (uid,)).fetchone():
            return await message.answer("⚠️ Есть активная игра", reply_markup=KB)
        add_stars(conn, uid, -bet)
        conn.execute("INSERT INTO mines_games (user_id, bet, mines_count, opened, multiplier, created_at) VALUES (?,?,?,?,1.0,?)",
                     (uid, bet, mines_count, 0, time.time()))
    
    await state.update_data(mines_bet=bet, mines_count=mines_count, opened=0, multiplier=1.0)
    await state.set_state(St.mines_playing)
    await message.answer(
        f"💣 <b>ИГРА НАЧАЛАСЬ</b>\nСтавка: {bet} ⭐ | Мин: {mines_count}\n"
        f"Открыто: 0 | Множитель: x1.0 | Выигрыш: {bet} ⭐\n\n"
        f"<code>/open</code> — открыть | <code>/cashout</code> — забрать",
        reply_markup=KB, parse_mode="HTML"
    )

async def do_mines_open(message: types.Message, state: FSMContext):
    if await state.get_state() != St.mines_playing.state:
        return await message.answer("❌ Нет активной игры", reply_markup=KB)
    uid = message.from_user.id
    data = await state.get_data()
    bet, mines_count, opened = data["mines_bet"], data["mines_count"], data["opened"]
    
    with db() as conn:
        game = conn.execute("SELECT * FROM mines_games WHERE user_id=?", (uid,)).fetchone()
        if not game:
            await state.clear(); return await message.answer("❌ Игра не найдена", reply_markup=KB)
        
        hit_chance = mines_count / MINES_FIELD
        if random.random() < hit_chance:
            conn.execute("DELETE FROM mines_games WHERE user_id=?", (uid,))
            await state.clear()
            return await message.answer(f"💥 <b>ПОДОРВАЛСЯ!</b>\nОткрыто {opened} клеток. Ставка {bet} ⭐ сгорела.", reply_markup=KB, parse_mode="HTML")
        
        opened += 1
        multiplier = calc_mines_multiplier(opened, MINES_FIELD, mines_count)
        conn.execute("UPDATE mines_games SET opened=?, multiplier=? WHERE user_id=?", (opened, multiplier, uid))
        await state.update_data(opened=opened, multiplier=multiplier)
    
    win = int(bet * multiplier)
    await message.answer(f"✅ <b>ОТКРЫТО!</b>\nКлеток: {opened} | x{multiplier} | Выигрыш: {win} ⭐\n\n<code>/open</code> или <code>/cashout</code>", reply_markup=KB, parse_mode="HTML")

async def do_mines_cashout(message: types.Message, state: FSMContext):
    if await state.get_state() != St.mines_playing.state:
        return await message.answer("❌ Нет активной игры", reply_markup=KB)
    uid = message.from_user.id
    data = await state.get_data()
    bet, multiplier, opened = data["mines_bet"], data["multiplier"], data["opened"]
    win = int(bet * multiplier)
    
    with db() as conn:
        conn.execute("DELETE FROM mines_games WHERE user_id=?", (uid,))
        final = add_stars_with_bonus(conn, uid, win)
        bal = conn.execute("SELECT stars FROM users WHERE user_id=?", (uid,)).fetchone()["stars"]
    await state.clear()
    await message.answer(f"🎉 <b>ВЫИГРЫШ!</b>\n+{final} ⭐ (с бонусом)\nБаланс: {bal} ⭐", reply_markup=KB, parse_mode="HTML")

# ═══════════ КРАФТ И МАГАЗИН ═══════════

async def do_craft(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        income = get_passive_income(conn, uid)
    
    recipes = []
    for key, r in CRAFT_RECIPES.items():
        can = u["wood"]>=r["wood"] and u["metal"]>=r["metal"] and u["crystal"]>=r["crystal"]
        recipes.append(f"{'✅' if can else '❌'} <b>{r['name']}</b>\n   🪵{r['wood']} 🔩{r['metal']} 💎{r['crystal']} → +{r['income']}⭐/день\n   <code>/craft {key}</code>")
    
    await message.answer(
        f"🎨 <b>КРАФТ</b>\n🪵{u['wood']} 🔩{u['metal']} 💎{u['crystal']}\nПассив: {income}⭐/день\n\n" + "\n".join(recipes) +
        "\n\nРесурсы: генерация(+🪵), активация(+🔩), код 100+⭐(+💎)",
        reply_markup=KB, parse_mode="HTML"
    )

async def do_craft_item(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    args = message.text.split()
    if len(args)<2 or args[1].lower() not in CRAFT_RECIPES:
        return await message.answer("❌ <code>/craft common/rare/legendary</code>", reply_markup=KB, parse_mode="HTML")
    
    recipe = CRAFT_RECIPES[args[1].lower()]
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        if u["wood"]<recipe["wood"] or u["metal"]<recipe["metal"] or u["crystal"]<recipe["crystal"]:
            return await message.answer(f"❌ Мало ресурсов. Нужно: 🪵{recipe['wood']} 🔩{recipe['metal']} 💎{recipe['crystal']}", reply_markup=KB, parse_mode="HTML")
        conn.execute("UPDATE users SET wood=wood-?, metal=metal-?, crystal=crystal-? WHERE user_id=?", (recipe["wood"], recipe["metal"], recipe["crystal"], uid))
        conn.execute("INSERT INTO crafts (user_id, craft_type, qty, created_at) VALUES (?,?,1,?)", (uid, args[1].lower(), time.time()))
        income = get_passive_income(conn, uid)
    await message.answer(f"✅ <b>{recipe['name']} СОЗДАН!</b>\n+{recipe['income']}⭐/день. Всего: {income}⭐/день", reply_markup=KB, parse_mode="HTML")

async def do_shop(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
    items = [f"<b>{i['name']}</b>\n   Цена: {i['price']}⭐ | +{int(i['mult']*100)}%\n   <code>/buy {k}</code>" for k,i in SHOP_BONUSES.items()]
    await message.answer(f"🛍 <b>МАГАЗИН</b>\n💳{u['stars']}⭐ | Бонус: +{int((u['bonus_mult']-1)*100)}%\n\n"+"\n".join(items), reply_markup=KB, parse_mode="HTML")

async def do_buy(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    args = message.text.split()
    if len(args)<2 or args[1].lower() not in SHOP_BONUSES:
        return await message.answer("❌ <code>/buy bonus15/bonus23</code>", reply_markup=KB, parse_mode="HTML")
    
    item = SHOP_BONUSES[args[1].lower()]
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        if u["stars"] < item["price"]: return await message.answer(f"❌ Нужно {item['price']}⭐", reply_markup=KB)
        add_stars(conn, uid, -item["price"])
        new_mult = u["bonus_mult"] + item["mult"]
        conn.execute("UPDATE users SET bonus_mult=? WHERE user_id=?", (new_mult, uid))
        bal = conn.execute("SELECT stars FROM users WHERE user_id=?", (uid,)).fetchone()["stars"]
    await message.answer(f"✅ <b>{item['name']} КУПЛЕН!</b>\nБонус: +{int((new_mult-1)*100)}% | Баланс: {bal}⭐", reply_markup=KB, parse_mode="HTML")

# ═══════════ ВЫВОД ═══════════

async def do_withdraw(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
    
    if u["stars"] < WITHDRAW_MIN:
        return await message.answer(f"❌ Минимум {WITHDRAW_MIN}⭐. У тебя: {u['stars']}⭐", reply_markup=KB, parse_mode="HTML")
    if u["last_withdraw"] and (time.time()-u["last_withdraw"]) < WITHDRAW_DELAY:
        left = WITHDRAW_DELAY - (time.time()-u["last_withdraw"])
        return await message.answer(f"⏳ Жди {fmt_left(left)}", reply_markup=KB, parse_mode="HTML")
    if u["withdraw_pending"]:
        return await message.answer("⏳ Уже есть заявка", reply_markup=KB, parse_mode="HTML")
    
    with db() as conn:
        conn.execute("INSERT INTO withdrawals (user_id, amount, status, created_at) VALUES (?,'pending',?)", (uid, u["stars"], time.time()))
        conn.execute("UPDATE users SET withdraw_pending=1, last_withdraw=? WHERE user_id=?", (time.time(), uid))
    
    await message.answer(f"✅ Заявка на {u['stars']}⭐ создана. Жди до 48ч.", reply_markup=KB, parse_mode="HTML")
    try: await bot.send_message(ADMIN_ID, f"💸 Вывод: {esc(message.from_user.first_name)} (id:{uid}) {u['stars']}⭐\n/approve_withdraw {uid}", parse_mode="HTML")
    except: pass

async def do_approve_withdraw(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID: return
    args = message.text.split()
    if len(args)<2: return await message.answer("/approve_withdraw ID")
    try: uid = int(args[1])
    except: return await message.answer("❌ Неверный ID")
    
    with db() as conn:
        w = conn.execute("SELECT * FROM withdrawals WHERE user_id=? AND status='pending' ORDER BY id DESC LIMIT 1", (uid,)).fetchone()
        if not w: return await message.answer("❌ Нет заявки")
        conn.execute("UPDATE withdrawals SET status='approved', processed_at=? WHERE id=?", (time.time(), w["id"]))
        conn.execute("UPDATE users SET stars=0, withdraw_pending=0 WHERE user_id=?", (uid,))
    await message.answer(f"✅ Вывод {w['amount']}⭐ для {uid} подтверждён")
    try: await bot.send_message(uid, f"✅ Вывод {w['amount']}⭐ подтверждён!", parse_mode="HTML")
    except: pass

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
        ts = conn.execute("SELECT COALESCE(SUM(stars),0) s FROM users").fetchone()["s"]
        pw = conn.execute("SELECT COUNT(*) n FROM withdrawals WHERE status='pending'").fetchone()["n"]
        tb = conn.execute("SELECT COUNT(*) n FROM users WHERE banned=1").fetchone()["n"]
    
    await message.answer(
        f"📊 <b>СТАТИСТИКА</b>\n\n"
        f"<blockquote>👥 Всего: {tu} | Активных: {au}\n"
        f"🚫 Забанено: {tb}\n"
        f"🎟 Кодов: {tc} | Активных: {ac}\n"
        f"⭐ Звёзд: {ts}\n"
        f"💸 Заявок: {pw}</blockquote>",
        reply_markup=get_admin_kb(0), parse_mode="HTML"
    )

async def do_admin_create_info(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    await message.answer(
        f"🎁 <b>СОЗДАТЬ ПРОМОКОД</b>\n<code>/mkpromo СУММА КОЛ-ВО</code>\n\n"
        f"Пример: <code>/mkpromo 100 50</code>\nСумма: {MIN_STARS}-{MAX_STARS}⭐ | Кол-во: 1-10000",
        reply_markup=get_admin_kb(0), parse_mode="HTML"
    )

async def do_mkpromo(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    args = message.text.split()
    if len(args)<3: return await message.answer("❌ <code>/mkpromo СУММА КОЛ-ВО</code>", reply_markup=get_admin_kb(0), parse_mode="HTML")
    try: stars, count = int(args[1]), int(args[2])
    except: return await message.answer("❌ Числа нужны", reply_markup=get_admin_kb(0))
    if not (MIN_STARS<=stars<=MAX_STARS and 1<=count<=10000):
        return await message.answer(f"❌ Сумма {MIN_STARS}-{MAX_STARS}, Кол-во 1-10000", reply_markup=get_admin_kb(0))
    
    with db() as conn:
        code = make_code(conn)
        conn.execute("INSERT INTO codes (code,user_id,created_at,stars,max_uses,used_count,is_admin) VALUES (?,?,?,?,?,0,1)",
                     (code, ADMIN_ID, time.time(), stars, count))
    await message.answer(f"✅ <b>КОД СОЗДАН</b>\n<code>{code}</code>\n{stars}⭐ × {count} активаций", reply_markup=get_admin_kb(0), parse_mode="HTML")

async def do_admin_list_promos(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    with db() as conn:
        rows = conn.execute("SELECT code,stars,max_uses,used_count,is_admin FROM codes ORDER BY created_at DESC LIMIT 30").fetchall()
    if not rows: return await message.answer("📋 Пусто", reply_markup=get_admin_kb(0))
    lines = [f"{'👨‍💼' if r['is_admin'] else '👤'} <code>{r['code']}</code> {r['stars']}⭐ {r['used_count']}/{r['max_uses']}" for r in rows]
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

async def do_admin_give_resources(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    await message.answer(
        "💰 <b>ВЫДАЧА РЕСУРСОВ</b>\n\n"
        "<code>/give ID ТИП СУММА</code>\n\n"
        "Типы:\n"
        "• stars — звёзды ⭐\n"
        "• tokens — токены 🪙\n"
        "• wood — дерево 🪵\n"
        "• metal — металл 🔩\n"
        "• crystal — кристалл 💎\n"
        "• bonus — бонус % (0.15 = +15%)\n\n"
        "Или ответь на сообщение игрока:\n"
        "<code>/give ТИП СУММА</code>\n\n"
        "Пример: <code>/give 123456 stars 100</code>",
        reply_markup=get_admin_kb(1), parse_mode="HTML"
    )

async def do_give_handler(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    args = message.text.split()
    
    if message.reply_to_message:
        target_id = message.reply_to_message.from_user.id
        if len(args) < 3: return await message.answer("❌ /give ТИП СУММА", reply_markup=get_admin_kb(1))
        res_type, amount_str = args[1].lower(), args[2]
    else:
        if len(args) < 4: return await message.answer("❌ /give ID ТИП СУММА", reply_markup=get_admin_kb(1))
        try: target_id = int(args[1])
        except: return await message.answer("❌ Неверный ID", reply_markup=get_admin_kb(1))
        res_type, amount_str = args[2].lower(), args[3]
    
    try: amount = float(amount_str)
    except: return await message.answer("❌ Неверная сумма", reply_markup=get_admin_kb(1))
    
    RES_MAP = {
        "stars": ("stars", int), "tokens": ("tokens", int),
        "wood": ("wood", int), "metal": ("metal", int), "crystal": ("crystal", int),
        "bonus": ("bonus_mult", float)
    }
    
    if res_type not in RES_MAP:
        return await message.answer(f"❌ Типы: {', '.join(RES_MAP.keys())}", reply_markup=get_admin_kb(1))
    
    col, converter = RES_MAP[res_type]
    amount = converter(amount)
    
    with db() as conn:
        ensure_user(conn, target_id)
        if col == "bonus_mult":
            cur = conn.execute("SELECT bonus_mult FROM users WHERE user_id=?", (target_id,)).fetchone()["bonus_mult"]
            new_val = cur + amount
            conn.execute("UPDATE users SET bonus_mult=? WHERE user_id=?", (new_val, target_id))
            label = f"Бонус: +{int(amount*100)}% (стало {int(new_val*100)}%)"
        else:
            conn.execute(f"UPDATE users SET {col}={col}+? WHERE user_id=?", (amount, target_id))
            val = conn.execute(f"SELECT {col} FROM users WHERE user_id=?", (target_id,)).fetchone()[col]
            label = f"{res_type}: {'+' if amount>0 else ''}{amount} (стало {val})"
        
        name = conn.execute("SELECT first_name FROM users WHERE user_id=?", (target_id,)).fetchone()["first_name"]
    
    await message.answer(f"✅ Выдано {name} (id:{target_id})\n{label}", reply_markup=get_admin_kb(1), parse_mode="HTML")
    try: await bot.send_message(target_id, f"🎁 Админ выдал тебе: {label}", parse_mode="HTML")
    except: pass

async def do_admin_users(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    await message.answer(
        "👤 <b>УПРАВЛЕНИЕ ПОЛЬЗОВАТЕЛЯМИ</b>\n\n"
        "<code>/ban ID</code> — забанить\n"
        "<code>/unban ID</code> — разбанить\n"
        "<code>/reset ID</code> — сбросить баланс и ресурсы\n"
        "<code>/cancel_withdraw ID</code> — отменить заявку на вывод\n\n"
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
            conn.execute("UPDATE users SET stars=0,tokens=0,wood=0,metal=0,crystal=0,bonus_mult=1.0,withdraw_pending=0 WHERE user_id=?", (target_id,))
            conn.execute("DELETE FROM mines_games WHERE user_id=?", (target_id,))
            conn.execute("DELETE FROM crafts WHERE user_id=?", (target_id,))
            msg = f"♻️ {name} (id:{target_id}) сброшен"
        elif action == "cancel_withdraw":
            conn.execute("UPDATE withdrawals SET status='cancelled' WHERE user_id=? AND status='pending'", (target_id,))
            conn.execute("UPDATE users SET withdraw_pending=0 WHERE user_id=?", (target_id,))
            msg = f"❌ {name} (id:{target_id}) заявка отменена"
        else:
            return
    
    await message.answer(msg, reply_markup=get_admin_kb(1))

async def do_admin_withdrawals(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    with db() as conn:
        rows = conn.execute("SELECT w.id,w.user_id,w.amount,u.first_name,u.username FROM withdrawals w JOIN users u ON w.user_id=u.user_id WHERE w.status='pending' ORDER BY w.created_at DESC LIMIT 20").fetchall()
    if not rows: return await message.answer("💸 Нет pending заявок", reply_markup=get_admin_kb(1))
    lines = [f"#{r['id']} | {esc(r['first_name'])} (@{r['username'] or '?'}) | {r['amount']}⭐\n/approve_withdraw {r['user_id']}" for r in rows]
    await message.answer("💸 <b>ЗАЯВКИ</b>\n<blockquote>"+"\n\n".join(lines)+"</blockquote>", reply_markup=get_admin_kb(1), parse_mode="HTML")

# ═══════════ ТАБЛИЦА ЛИДЕРОВ ═══════════

async def do_top(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        top = conn.execute("SELECT user_id,username,first_name,stars FROM users WHERE banned=0 ORDER BY stars DESC LIMIT 10").fetchall()
        my_pos = conn.execute("SELECT COUNT(*)+1 as pos FROM users WHERE stars>(SELECT stars FROM users WHERE user_id=?) AND banned=0", (uid,)).fetchone()["pos"]
        my_stars = conn.execute("SELECT stars FROM users WHERE user_id=?", (uid,)).fetchone()["stars"]
    
    if not top: return await message.answer("🏆 Пусто", reply_markup=KB)
    medals = ["🥇","🥈","🥉"]
    lines = [f"{medals[i] if i<3 else f'<b>{i+1}.</b>'} @{esc(u['username']) or esc(u['first_name'])} — <b>{u['stars']}⭐</b>" for i,u in enumerate(top)]
    await message.answer(f"🏆 <b>ТОП</b>\n<blockquote>"+"\n".join(lines)+f"</blockquote>\n\n📍 Ты: #{my_pos} | {my_stars}⭐", reply_markup=KB, parse_mode="HTML")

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
        bal = conn.execute("SELECT tokens,stars FROM users WHERE user_id=?", (uid,)).fetchone()
    
    text = f"👋 <b>Привет, {esc(message.from_user.first_name)}!</b>\n\n"
    if welcome: text += f"🎁 Стартовый: <b>{welcome}🪙</b>\n"
    if bound: text += f"👥 По приглашению. Первый код = ещё <b>+{REF_NEWBIE}🪙</b>\n"
    if welcome or bound: text += f"💳 {bal['tokens']}🪙 · {bal['stars']}⭐\n"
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
        left = gen_left(u)
        if left>0:
            return await message.answer(f"⏳ Через {fmt_left(left)}\n💳 {u['tokens']}🪙 {u['stars']}⭐\n🪵{u['wood']} 🔩{u['metal']} 💎{u['crystal']}", reply_markup=KB, parse_mode="HTML")
        
        code = make_code(conn); stars, tier = roll_stars(); t=time.time()
        conn.execute("INSERT INTO codes (code,user_id,created_at,stars,max_uses,used_count,is_admin) VALUES (?,?,?,?,?,0,0)", (code,uid,t,stars,1,0))
        conn.execute("UPDATE users SET last_gen=?,gens=gens+1 WHERE user_id=?", (t,uid))
        add_tokens(conn, uid, GEN_REWARD)
        conn.execute("UPDATE users SET wood=wood+2 WHERE user_id=?", (uid,))
        if tier=="big": conn.execute("UPDATE users SET crystal=crystal+1 WHERE user_id=?", (uid,))
        
        was_active = u["activated"]; info = activate_user(conn, uid)
        u2 = conn.execute("SELECT tokens,stars,gens,wood,metal,crystal FROM users WHERE user_id=?", (uid,)).fetchone()
    
    if info:
        try:
            extra = f"\n🏅 За {info['active']} друзей: +{info['bonus']}🪙" if info["bonus"] else ""
            await bot.send_message(info["ref"], f"🎉 Друг активировался!\n+{REF_REWARD}🪙{extra}", parse_mode="HTML")
        except: pass
    
    act_line = f"\n🎁 Бонус за первый код: +{REF_NEWBIE}🪙" if not was_active else ""
    tier_line = "🔥 <b>РЕДКИЙ!</b>\n" if tier=="big" else ""
    await message.answer(
        f"✅ <b>КОД СОЗДАН</b>\n<code>{code}</code>\n{tier_line}Награда: <b>{stars}⭐</b>\n/use {code}\n\n"
        f"<blockquote>🪙+{GEN_REWARD} токен{act_line}\n🪵+2 дерева{' +💎кристалл' if tier=='big' else ''}\n"
        f"💳 {u2['tokens']}🪙 {u2['stars']}⭐ | 🎟{u2['gens']} кодов</blockquote>\nСледующая через 45ч",
        reply_markup=KB, parse_mode="HTML"
    )

async def do_use(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    args = message.text.split()
    if len(args)<2: return await message.answer("🎁 <code>/use CODE</code>", reply_markup=KB, parse_mode="HTML")
    code = args[1].strip().upper()
    
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        row = conn.execute("SELECT * FROM codes WHERE code=?", (code,)).fetchone()
        if not row: return await message.answer("❌ Не найден", reply_markup=KB)
        if row["used_count"]>=row["max_uses"]: return await message.answer("⚠️ Лимит исчерпан", reply_markup=KB)
        if conn.execute("SELECT 1 FROM code_uses WHERE code=? AND user_id=?", (code,uid)).fetchone():
            return await message.answer("⚠️ Уже активировал", reply_markup=KB)
        
        stars = row["stars"]
        conn.execute("INSERT INTO code_uses (code,user_id,ts) VALUES (?,?,?)", (code,uid,time.time()))
        conn.execute("UPDATE codes SET used_count=used_count+1 WHERE code=?", (code,))
        final = add_stars_with_bonus(conn, uid, stars)
        conn.execute("UPDATE users SET metal=metal+1 WHERE user_id=?", (uid,))
        if stars>=100: conn.execute("UPDATE users SET crystal=crystal+1 WHERE user_id=?", (uid,))
        bal = conn.execute("SELECT stars,tokens FROM users WHERE user_id=?", (uid,)).fetchone()
    
    big = stars>=100
    await message.answer(f"{'🔥' if big else '🎉'} <b>АКТИВИРОВАН</b>\n<code>{code}</code>\n+{final}⭐ (с бонусом)\n🔩+1 металла{' +💎кристалл' if big else ''}\n💳 {bal['stars']}⭐ {bal['tokens']}🪙", reply_markup=KB, parse_mode="HTML")

async def do_profile(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        u = ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        total, active = ref_stats(conn, uid)
        used = conn.execute("SELECT COUNT(*) n,COALESCE(SUM(c.stars),0) s FROM code_uses cu JOIN codes c ON cu.code=c.code WHERE cu.user_id=?", (uid,)).fetchone()
        income = get_passive_income(conn, uid)
        wd = u["last_withdraw"]; wd_left = WITHDRAW_DELAY-(time.time()-wd) if wd else 0
    
    left = gen_left(u)
    status = "🟢 готова" if left<=0 else f"⏳ {fmt_left(left)}"
    name = f"@{esc(u['username'])}" if u["username"] else esc(u["first_name"] or "Игрок")
    since = time.strftime("%d.%m.%Y", time.localtime(u["created_at"] or time.time()))
    wd_status = f"⏳ {fmt_left(wd_left)}" if wd_left>0 else "✅ доступен"
    
    await message.answer(
        f"👤 <b>ПРОФИЛЬ</b>\n{name} | id:{uid}\n\n"
        f"<blockquote>⭐{u['stars']} | 🪙{u['tokens']} | 📈+{int((u['bonus_mult']-1)*100)}%\n"
        f"🎁 Пассив: {income}⭐/день | 💸 {wd_status}</blockquote>\n\n"
        f"<b>Ресурсы</b>\n<blockquote>🪵{u['wood']} 🔩{u['metal']} 💎{u['crystal']}</blockquote>\n\n"
        f"<b>Статистика</b>\n<blockquote>🎟{u['gens']} кодов | 🎁{used['n']} активаций ({used['s']}⭐)\n"
        f"👥{total} приглашено ({active} активных) | 💰{u['ref_earned']}🪙 заработано</blockquote>\n\n"
        f"Генерация: {status}\n📅 С {since}",
        reply_markup=KB, parse_mode="HTML"
    )

async def do_codes(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    with db() as conn:
        ensure_user(conn, uid, message.from_user.username, message.from_user.first_name)
        rows = conn.execute("SELECT code,stars,max_uses,used_count FROM codes WHERE user_id=? ORDER BY created_at DESC LIMIT 15", (uid,)).fetchall()
        n = conn.execute("SELECT COUNT(*) n FROM codes WHERE user_id=?", (uid,)).fetchone()["n"]
    if not rows: return await message.answer("📋 Пусто. /generate", reply_markup=KB)
    lines = [f"<code>{r['code']}</code> {r['stars']}⭐ {r['used_count']}/{r['max_uses']}" for r in rows]
    await message.answer(f"📋 <b>МОИ КОДЫ</b> ({n})\n<blockquote>"+"\n".join(lines)+"</blockquote>\n/use CODE", reply_markup=KB, parse_mode="HTML")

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
        if n in done: ms.append(f"✅ {n} — +{reward}🪙")
        elif active>=n: ms.append(f"🔓 {n} — +{reward}🪙 скоро")
        else: ms.append(f"🔒 {n} — +{reward}🪙 (ещё {n-active})")
    nxt = next((n for n in REF_MILESTONES if n not in done), None)
    prog = f"\nДо след. награды: <b>{max(0,nxt-active)}</b> {plural(max(0,nxt-active),'друг','друга','друзей')}" if nxt else "\nВсе получены 🏅"
    
    ppl = ""
    if people:
        rows = [f"@{esc(p['username']) or esc(p['first_name'])} — {'✅' if p['activated'] else 'ждёт'}" for p in people]
        ppl = "\n\n<b>Приглашённые</b>\n<blockquote>"+"\n".join(rows)+"</blockquote>"
    
    await message.answer(f"👥 <b>РЕФЕРАЛЫ</b>\n<code>{link}</code>\n\n<blockquote>Друг создаёт код → тебе +{REF_REWARD}🪙\nДругу +{REF_NEWBIE}🪙\nПриглашено: {total} ({active} активных)\nЗаработано: {earned}🪙</blockquote>\n\n<b>Награды</b>\n<blockquote>"+"\n".join(ms)+f"</blockquote>{prog}{ppl}", reply_markup=KB, parse_mode="HTML")

async def fallback(message: types.Message, state: FSMContext):
    await message.answer("🤔 Нажми кнопку или /help", reply_markup=KB)

# ═══════════ РЕГИСТРАЦИЯ ═══════════

dp.message.register(do_start, Command("start"))
dp.message.register(do_help, Command("help"))
dp.message.register(do_generate, Command("generate","gen"))
dp.message.register(do_use, Command("use","activate"))
dp.message.register(do_profile, Command("profile"))
dp.message.register(do_top, Command("top"))
dp.message.register(do_codes, Command("codes"))
dp.message.register(do_ref, Command("ref"))
dp.message.register(do_mines, Command("mines"))
dp.message.register(do_mines_open, Command("open"))
dp.message.register(do_mines_cashout, Command("cashout"))
dp.message.register(do_craft, Command("craft"))
dp.message.register(do_shop, Command("shop"))
dp.message.register(do_buy, Command("buy"))
dp.message.register(do_withdraw, Command("withdraw"))
dp.message.register(do_approve_withdraw, Command("approve_withdraw"))

dp.message.register(do_admin, Command("admin"))
dp.message.register(do_mkpromo, Command("mkpromo"))
dp.message.register(do_admin_delete_promo, Command("delpromo"))
dp.message.register(do_admin_broadcast, Command("send"))
dp.message.register(do_give_handler, Command("give"))
dp.message.register(lambda m: do_user_action(m,"ban"), Command("ban"))
dp.message.register(lambda m: do_user_action(m,"unban"), Command("unban"))
dp.message.register(lambda m: do_user_action(m,"reset"), Command("reset"))
dp.message.register(lambda m: do_user_action(m,"cancel_withdraw"), Command("cancel_withdraw"))

dp.message.register(do_admin_stats, F.text=="📊 Статистика" & is_admin_filter)
dp.message.register(do_admin_create_info, F.text=="🎁 Создать промокод" & is_admin_filter)
dp.message.register(do_admin_list_promos, F.text=="📋 Список кодов" & is_admin_filter)
dp.message.register(do_admin_give_resources, F.text=="💰 Выдать ресурсы" & is_admin_filter)
dp.message.register(do_admin_users, F.text=="👤 Пользователи" & is_admin_filter)
dp.message.register(do_admin_withdrawals, F.text=="💸 Заявки на вывод" & is_admin_filter)
dp.message.register(do_admin_broadcast, F.text=="📣 Рассылка" & is_admin_filter)
dp.message.register(do_admin_back, F.text=="🔙 Назад" & is_admin_filter)
dp.message.register(do_admin_nav_next, F.text=="➡️ Далее >" & is_admin_filter)
dp.message.register(do_admin_nav_prev, F.text=="< ⬅️ Назад" & is_admin_filter)

dp.message.register(do_generate, F.text=="🎟 Сгенерировать")
dp.message.register(do_top, F.text=="🏆 Топ")
dp.message.register(do_profile, F.text=="👤 Профиль")
dp.message.register(do_ref, F.text=="👥 Рефералы")
dp.message.register(do_codes, F.text=="📋 Мои коды")
dp.message.register(do_mines, F.text=="💣 Мины")
dp.message.register(do_craft, F.text=="🎨 Крафт")
dp.message.register(do_shop, F.text=="🛍 Магазин")
dp.message.register(do_withdraw, F.text=="💸 Вывод")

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
