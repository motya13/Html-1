# bot_admin.py
import os
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

import requests
from telebot import TeleBot
from telebot.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo, InputFile

import config

# === настройки ===
BOT_TOKEN = getattr(config, "BOT_TOKEN", None)
if not BOT_TOKEN:
    raise RuntimeError("В config.py отсутствует BOT_TOKEN")

ADMIN_ID = config.ADMIN_IDS
ADMIN_IDS = config.ADMIN_IDS
WITHDRAW_FEE_PERCENT = float(getattr(config, "WITHDRAW_FEE_PERCENT", 3.0))
CRYPTOPAY_HOST = (getattr(config, "CRYPTOPAY_TEST_HOST", None) if getattr(config, "USE_TESTNET", False)
                  else getattr(config, "CRYPTOPAY_API_HOST", None))
CRYPTOPAY_TOKEN = getattr(config, "CRYPTOPAY_TOKEN", None)

DB_PATH = Path(__file__).with_name("db.sqlite")
bot = TeleBot(BOT_TOKEN, parse_mode="HTML")
BROADCAST_WAITING: set[int] = set()

def db():
    conn = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn

# миграции "на всякий"
with db() as conn:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY,
            ton_balance REAL DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS withdrawals(
            id TEXT PRIMARY KEY,
            user_id INTEGER,
            amount REAL,
            amount_with_fee REAL,
            fee_percent REAL,
            status TEXT,
            created_at INTEGER,
            resolved_at INTEGER,
            check_id TEXT,
            check_url TEXT,
            check_sent_at INTEGER,
            reported_at INTEGER,
            archived INTEGER DEFAULT 0
        )
    """)
    user_cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "created_at" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN created_at INTEGER DEFAULT 0")
    if "wallet_address" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN wallet_address TEXT")
    if "wallet_app" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN wallet_app TEXT")
    conn.commit()


def cp_request(method: str, payload: dict):
    if not (CRYPTOPAY_HOST and CRYPTOPAY_TOKEN):
        raise RuntimeError("CryptoPay credentials not configured")
    url = f"{CRYPTOPAY_HOST}/{method}"
    headers = {"Crypto-Pay-API-Token": CRYPTOPAY_TOKEN}
    resp = requests.post(url, json=payload, headers=headers, timeout=20)
    data = resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"CryptoPay error: {data}")
    return data["result"]

def ensure_user(uid: int):
    now = int(time.time())
    with db() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users(id, ton_balance, created_at) VALUES(?,?,?)",
            (uid, 0.0, now),
        )
        conn.execute(
            """
            UPDATE users
            SET created_at = CASE WHEN created_at IS NULL OR created_at = 0 THEN ? ELSE created_at END
            WHERE id=?
            """,
            (now, uid),
        )

# === хелперы ===
def only_admin(message) -> bool:
    if message.from_user and message.from_user.id in ADMIN_ID:
        return True
    bot.reply_to(message, "⛔ Доступ только для администратора.")
    return False

def get_balance(uid: int) -> float:
    with db() as conn:
        row = conn.execute("SELECT ton_balance FROM users WHERE id=?", (uid,)).fetchone()
        return float(row["ton_balance"]) if row else 0.0


def get_withdraw(withdraw_id: str):
    with db() as conn:
        return conn.execute("SELECT * FROM withdrawals WHERE id=?", (withdraw_id,)).fetchone()


def list_pending_withdraws(limit: int = 5):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM withdrawals WHERE status='pending' ORDER BY created_at LIMIT ?",
            (limit,),
        ).fetchall()

def user_stats():
    now = datetime.utcnow()
    today = datetime(now.year, now.month, now.day)
    yesterday = today - timedelta(days=1)
    week = now - timedelta(days=7)
    month = now - timedelta(days=30)

    def ts(dt):
        return int(dt.timestamp())

    with db() as conn:
        total = conn.execute("SELECT COUNT(1) FROM users").fetchone()[0]
        today_cnt = conn.execute(
            "SELECT COUNT(1) FROM users WHERE created_at >= ?",
            (ts(today),),
        ).fetchone()[0]
        yesterday_cnt = conn.execute(
            "SELECT COUNT(1) FROM users WHERE created_at >= ? AND created_at < ?",
            (ts(yesterday), ts(today)),
        ).fetchone()[0]
        week_cnt = conn.execute(
            "SELECT COUNT(1) FROM users WHERE created_at >= ?",
            (ts(week),),
        ).fetchone()[0]
        month_cnt = conn.execute(
            "SELECT COUNT(1) FROM users WHERE created_at >= ?",
            (ts(month),),
        ).fetchone()[0]

    return {
        "total": total,
        "today": today_cnt,
        "yesterday": yesterday_cnt,
        "week": week_cnt,
        "month": month_cnt,
    }


def format_withdraw(row) -> str:
    return (
        f"#{row['id']} • user {row['user_id']} • "
        f"{row['amount']:.2f} TON → чек {row['amount_with_fee']:.2f} TON"
    )

@bot.message_handler(commands=["start"])
def cmd_start(message):
    uid = message.from_user.id
    ensure_user(uid)
    bal = get_balance(uid)

    kb = InlineKeyboardMarkup()
    webapp = "https://t.me/GiftsRocketBot?startapp=start"
    btn = InlineKeyboardButton("🎰 Play", url=webapp)
    kb.add(btn)

    caption = (
        f"🎰 The Best Crash Game in Telegram!"
    )

    with open("start.png", "rb") as photo:
        bot.send_photo(
            message.chat.id,
            photo=photo,
            caption=caption,
            parse_mode="HTML",
            reply_markup=kb
        )

@bot.message_handler(commands=["me"])
def cmd_me(message):
    uid = message.from_user.id
    ensure_user(uid)
    bal = get_balance(uid)
    bot.reply_to(message, f"💰 Твой баланс: <b>{bal:.2f} TON</b>")

@bot.message_handler(commands=["bal"])
def cmd_bal(message):
    if not only_admin(message):
        return
    parts = message.text.strip().split()
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Использование: <code>/bal &lt;id&gt;</code>")
        return
    uid = int(parts[1])
    bal = get_balance(uid)
    bot.reply_to(message, f"🧾 ID <b>{uid}</b>\nБаланс: <b>{bal:.2f} TON</b>")

@bot.message_handler(commands=["add"])
def cmd_add(message):
    if not only_admin(message):
        return
    parts = message.text.strip().split()
    if len(parts) != 3:
        bot.reply_to(message, "Использование: <code>/add &lt;id&gt; &lt;sum&gt;</code>")
        return
    try:
        uid = int(parts[1])
        amt = float(parts[2])
    except ValueError:
        bot.reply_to(message, "ID — целое число, сумма — число.")
        return
    if amt == 0:
        bot.reply_to(message, "Сумма должна быть ненулевой.")
        return
    with db() as conn:
        row = conn.execute("SELECT id FROM users WHERE id=?", (uid,)).fetchone()
        if row:
            conn.execute("UPDATE users SET ton_balance = ton_balance + ? WHERE id=?", (amt, uid))
        else:
            conn.execute("INSERT INTO users(id, ton_balance) VALUES(?,?)", (uid, amt))
    new_bal = get_balance(uid)
    bot.reply_to(message, f"✅ Готово. ID <b>{uid}</b> пополнен на <b>{amt:.2f} TON</b>\n"
                          f"Новый баланс: <b>{new_bal:.2f} TON</b>")

@bot.message_handler(commands=["reset"])
def cmd_reset(message):
    if not only_admin(message):
        return
    parts = message.text.strip().split()
    if len(parts) != 2 or not parts[1].isdigit():
        bot.reply_to(message, "Использование: <code>/reset &lt;id&gt;</code>")
        return
    uid = int(parts[1])
    with db() as conn:
        row = conn.execute("SELECT id FROM users WHERE id=?", (uid,)).fetchone()
        if row:
            conn.execute("UPDATE users SET ton_balance = 0 WHERE id=?", (uid,))
        else:
            conn.execute("INSERT INTO users(id, ton_balance) VALUES(?,?)", (uid, 0.0))
    bot.reply_to(message, f"♻️ Баланс ID <b>{uid}</b> обнулён (0.00 TON).")


@bot.message_handler(commands=["withdraws", "wd"])
def cmd_withdraws(message):
    if not only_admin(message):
        return
    rows = list_pending_withdraws(10)
    if not rows:
        bot.reply_to(message, "Очередь на вывод пуста.")
        return
    text = "⏳ <b>Ожидают подтверждения:</b>\n" + "\n".join(format_withdraw(r) for r in rows)
    bot.reply_to(message, text)


@bot.message_handler(commands=["approve"])
def cmd_approve(message):
    if not only_admin(message):
        return

    parts = message.text.strip().split()
    if len(parts) != 2:
        bot.reply_to(message, "Использование: <code>/approve &lt;withdraw_id&gt;</code>")
        return

    wid = parts[1]
    row = get_withdraw(wid)
    if not row:
        bot.reply_to(message, "❌ Заявка не найдена.")
        return
    if row["status"] != "pending":
        bot.reply_to(message, "ℹ️ Заявка уже обработана.")
        return

    # === создаём чек ===
    try:
        result = cp_request("createCheck", {
            "asset": "TON",
            "amount": f"{row['amount_with_fee']:.2f}",
            "pin_to_user_id": row["user_id"],
            "description": f"Вывод {row['amount']:.2f} TON (+{WITHDRAW_FEE_PERCENT:.1f}%)"
        })
    except Exception as exc:
        bot.reply_to(message, f"⚠️ Ошибка при создании чека: {exc}")
        return

    check_id = result.get("check_id") or result.get("id")
    check_url = result.get("bot_check_url") or result.get("link") or result.get("url")

    if not check_url:
        bot.reply_to(message, f"❌ Ошибка: ссылка на чек не получена ({result})")
        return

    # === сохраняем в БД ===
    ts = int(time.time())
    with db() as conn:
        conn.execute("""
            UPDATE withdrawals
            SET status='issued', resolved_at=?, check_id=?, check_url=?, check_sent_at=?
            WHERE id=?
        """, (ts, str(check_id), check_url, ts, wid))
        conn.commit()

    # === сообщение пользователю ===
    bot.send_message(
        row["user_id"],
        f"🎁 <b>Выплата готова!</b>\n"
        f"Сумма: <b>{row['amount']:.2f} TON</b>\n\n"
        f"Активируйте чек: {check_url}\n\n"
        "⚠️ Только вы можете активировать этот чек.",
        disable_web_page_preview=True,
    )

    # === уведомляем всех админов ===
    for admin_id in ADMIN_IDS:
        try:
            bot.send_message(
                admin_id,
                f"✅ <b>Заявка на вывод обработана!</b>\n\n"
                f"Активируйте данный чек: {check_url}\n\n"
                "⚠️ Внимание, активировать чек можете только Вы",
                disable_web_page_preview=True,
            )
        except Exception as e:
            print(f"Ошибка уведомления админа {admin_id}: {e}")

    bot.reply_to(message, f"✅ Чек создан и отправлен пользователю.\n🔗 Ссылка: {check_url}")



@bot.message_handler(commands=["reject"])
def cmd_reject(message):
    if not only_admin(message):
        return
    parts = message.text.strip().split()
    if len(parts) != 2:
        bot.reply_to(message, "Использование: <code>/reject &lt;withdraw_id&gt;</code>")
        return
    wid = parts[1]
    row = get_withdraw(wid)
    if not row:
        bot.reply_to(message, "Заявка не найдена.")
        return
    if row["status"] != "pending":
        bot.reply_to(message, "Заявка уже обработана.")
        return
    ts = int(time.time())
    with db() as conn:
        conn.execute("UPDATE users SET ton_balance = ton_balance + ? WHERE id=?", (row["amount"], row["user_id"]))
        conn.execute("UPDATE withdrawals SET status='rejected', resolved_at=? WHERE id=?", (ts, wid))
    bot.send_message(
        row["user_id"],
        "❌ <b>Заявка на вывод отклонена.</b>\n"
        "Средства возвращены на баланс.",
    )
    bot.reply_to(message, "↩️ Средства возвращены пользователю.")


@bot.message_handler(commands=["stats"])
def cmd_stats(message):
    if not only_admin(message):
        return
    stats = user_stats()
    text = (
        "📊 <b>Статистика бота</b>\n"
        f"Всего пользователей: <b>{stats['total']}</b>\n"
        f"Сегодня: <b>{stats['today']}</b>\n"
        f"Вчера: <b>{stats['yesterday']}</b>\n"
        f"7 дней: <b>{stats['week']}</b>\n"
        f"30 дней: <b>{stats['month']}</b>"
    )
    bot.reply_to(message, text)


@bot.message_handler(commands=["crash"])
def cmd_force_crash(message):
    if not only_admin(message):
        return
    parts = message.text.strip().split()
    mult = 1.00
    if len(parts) == 2:
        try:
            mult = float(parts[1])
        except ValueError:
            bot.reply_to(message, "Неверное значение множителя. Пример: /crash 1.25")
            return

    try:
        r = requests.post("http://127.0.0.1:8000/api/force_crash", json={"mult": mult}, timeout=3)
        if r.status_code == 200:
            bot.reply_to(message, f"💥 Игра принудительно крашнута на {mult:.2f}x.")
        else:
            bot.reply_to(message, f"⚠️ Ошибка: {r.text}")
    except Exception as e:
        bot.reply_to(message, f"❌ Не удалось связаться с сервером: {e}")


@bot.message_handler(commands=["crash"])
def cmd_force_crash(message):
    if not only_admin(message):
        return

    parts = message.text.strip().split()
    mult = 1.00
    if len(parts) == 2:
        try:
            mult = float(parts[1])
        except ValueError:
            bot.reply_to(message, "Неверный множитель. Пример: /crash 1.25")
            return

    try:
        resp = requests.post(
            "http://127.0.0.1:8000/api/force_crash",
            json={"mult": mult},
            timeout=2,
        )
        if resp.status_code == 200:
            bot.reply_to(message, f"💥 Игра немедленно крашнута на {mult:.2f}x.")
        else:
            bot.reply_to(message, "⚠️ Ошибка при выполнении запроса.")
    except Exception:
        bot.reply_to(message, "❌ Не удалось связаться с сервером.")


@bot.message_handler(commands=["crashnext"])
def cmd_force_crash_next(message):
    if not only_admin(message):
        return

    parts = message.text.strip().split()
    mult = 1.00
    if len(parts) == 2:
        try:
            mult = float(parts[1])
        except ValueError:
            bot.reply_to(message, "Неверный множитель. Пример: /crashnext 1.25")
            return

    try:
        resp = requests.post(
            "http://127.0.0.1:8000/api/force_crash_next",
            json={"mult": mult},
            timeout=2,
        )
        if resp.status_code == 200:
            bot.reply_to(message, f"💣 Следующий раунд крашнется один раз на {mult:.2f}x.")
        else:
            bot.reply_to(message, "⚠️ Ошибка при выполнении запроса.")
    except Exception:
        bot.reply_to(message, "❌ Не удалось связаться с сервером.")


def perform_broadcast(message):
    with db() as conn:
        ids = [row["id"] for row in conn.execute("SELECT id FROM users").fetchall()]
    ok = fail = 0
    for uid in ids:
        try:
            bot.copy_message(uid, message.chat.id, message.message_id)
            ok += 1
            time.sleep(0.05)
        except Exception as exc:
            print(f"broadcast error for {uid}: {exc}")
            fail += 1
    return ok, fail


@bot.message_handler(commands=["broadcast", "sendall"])
def cmd_broadcast(message):
    if not only_admin(message):
        return
    BROADCAST_WAITING.add(message.from_user.id)
    bot.reply_to(message, "📢 Пришлите сообщение (текст или медиа), которое нужно разослать всем пользователям.")


@bot.message_handler(
    func=lambda m: m.from_user and m.from_user.id in BROADCAST_WAITING,
    content_types=["text", "photo", "video", "animation", "document", "audio", "voice", "sticker"],
)
def handle_broadcast_payload(message):
    if not only_admin(message):
        BROADCAST_WAITING.discard(message.from_user.id)
        return
    BROADCAST_WAITING.discard(message.from_user.id)
    sent, failed = perform_broadcast(message)
    bot.reply_to(
        message,
        f"✅ Рассылка завершена.\nУспешно: <b>{sent}</b>\nОшибок: <b>{failed}</b>",
    )


if __name__ == "__main__":
    print("✅ Admin bot running…")
    bot.infinity_polling(skip_pending=True)
