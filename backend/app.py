import os, time, json, math, sqlite3, asyncio, secrets, contextlib, requests, hashlib, hmac
from pathlib import Path
from typing import Dict, Set

from datetime import datetime, timedelta
from urllib.parse import parse_qsl

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from tonsdk.utils import Address
import telebot
import config


app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://giftsrocket.online",
        "https://api.giftsrocket.online",
        "http://localhost:3000",
    ],
    allow_origin_regex=r"https://.*trycloudflare\.com",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_PATH = "/srv/giftsrocket/app/backend/db.sqlite"
FORCED_CRASH_AT = None
FORCE_NEXT_ONCE = None

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# =========================================================
# Миграции (idempotent)
# =========================================================
with db() as conn:
    # базовые таблицы
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY,
            ton_balance REAL DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS bets(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            round_id TEXT,
            user_id INTEGER,
            amount REAL,
            cashout_mult REAL,
            cashed_out INTEGER DEFAULT 0,
            created_at INTEGER
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS rounds(
            round_id TEXT PRIMARY KEY,
            crashed_at REAL,
            created_at INTEGER
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS invoices(
            id TEXT PRIMARY KEY,
            user_id INTEGER,
            asset TEXT,
            amount_input REAL,
            amount_ton REAL,
            status TEXT,
            cp_invoice_id TEXT,
            cp_pay_url TEXT,
            created_at INTEGER
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS profiles(
            id INTEGER PRIMARY KEY,
            first_name TEXT,
            last_name TEXT,
            photo_url TEXT,
            updated_at INTEGER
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

    # ensure missing columns
    user_cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "referrer_id" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN referrer_id INTEGER")
    if "referral_balance" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN referral_balance REAL DEFAULT 0")
    if "referral_earned" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN referral_earned REAL DEFAULT 0")
    if "wallet_address" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN wallet_address TEXT")
    if "wallet_app" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN wallet_app TEXT")
    if "created_at" not in user_cols:
        conn.execute("ALTER TABLE users ADD COLUMN created_at INTEGER DEFAULT 0")

    cols = {r["name"] for r in conn.execute("PRAGMA table_info(bets)").fetchall()}
    if "auto_mult" not in cols:
        conn.execute("ALTER TABLE bets ADD COLUMN auto_mult REAL")
    if "cashout_mult" not in cols:
        conn.execute("ALTER TABLE bets ADD COLUMN cashout_mult REAL")
    if "cashed_out" not in cols:
        conn.execute("ALTER TABLE bets ADD COLUMN cashed_out INTEGER DEFAULT 0")

    cols = {r["name"] for r in conn.execute("PRAGMA table_info(withdrawals)").fetchall()}
    for missing, ddl in [
        ("fee_percent", "ALTER TABLE withdrawals ADD COLUMN fee_percent REAL"),
        ("check_sent_at", "ALTER TABLE withdrawals ADD COLUMN check_sent_at INTEGER"),
        ("reported_at", "ALTER TABLE withdrawals ADD COLUMN reported_at INTEGER"),
        ("archived", "ALTER TABLE withdrawals ADD COLUMN archived INTEGER DEFAULT 0"),
    ]:
        if missing not in cols:
            conn.execute(ddl)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS ton_deposits(
            id TEXT PRIMARY KEY,
            user_id INTEGER,
            wallet_address TEXT,
            wallet_app TEXT,
            expected_ton REAL,
            amount_received REAL,
            status TEXT,
            tx_hash TEXT,
            tx_lt TEXT,
            tx_utime INTEGER,
            created_at INTEGER,
            confirmed_at INTEGER
        )
    """)

    conn.commit()


# =========================================================
# Crash game state
# =========================================================
class GState:
    def __init__(self):
        self.lock = asyncio.Lock()
        self.clients: Set[WebSocket] = set()
        self.round_id = os.urandom(4).hex()
        self.phase = "waiting"  # waiting | running | crashed
        self.started_at = time.time()
        self.mult = 1.0
        self.crashed_at = 1.0
        self.history = []                     # новая -> старая
        self.current_bets: Dict[int, Dict] = {}  # uid -> {amount, auto?, cashed_out?, cashout_mult?}
        self.pending_bets: Dict[int, Dict] = {}  # очередь на следующий раунд (средства уже зарезервированы)
        self.viewers = 0                      # онлайн (SSE/WS)
        self.last_public: Dict | None = None

GS = GState()

FORCED_CRASH_AT = None
ADMIN_BOT = telebot.TeleBot(config.BOT_TOKEN)
ADMIN_CHAT_ID = int(getattr(config, "ADMIN_ID", 0) or 0)
WITHDRAW_FEE_PERCENT = float(getattr(config, "WITHDRAW_FEE_PERCENT", 3.0))
MIN_WITHDRAW_TON = float(getattr(config, "MIN_WITHDRAW_TON", 0.5))
MIN_BET_AMOUNT = float(getattr(config, "MIN_BET_AMOUNT", 0.1))
REFERRAL_PERCENT = float(getattr(config, "REFERRAL_PERCENT", 0.03))
REFERRAL_MIN_WITHDRAW = float(getattr(config, "REFERRAL_MIN_WITHDRAW", 1.0))
BOT_USERNAME = getattr(config, "BOT_USERNAME", "")
TG_SECRET = hashlib.sha256(config.BOT_TOKEN.encode()).digest()
STATE_HASH_SECRET = getattr(config, "STATE_HASH_SECRET", "giftsrocket_salt")
TON_WALLET_ADDRESS = getattr(config, "TON_WALLET_ADDRESS", "")
TONCENTER_BASE_URL = getattr(config, "TONCENTER_BASE_URL", "https://toncenter.com/api/v2")
TONCENTER_API_KEY = getattr(config, "TONCENTER_API_KEY", "")
TON_DEPOSIT_POLL_INTERVAL = int(getattr(config, "TON_DEPOSIT_POLL_INTERVAL", 5))
TON_DEPOSIT_TTL = int(getattr(config, "TON_DEPOSIT_TTL", 900))
TON_DEPOSIT_MIN_AMOUNT = float(getattr(config, "TON_DEPOSIT_MIN_AMOUNT", 0.5))
TON_DEPOSIT_TOLERANCE = float(getattr(config, "TON_DEPOSIT_TOLERANCE", 0.02))
TON_DEPOSIT_STATUS_PUSH_INTERVAL = int(getattr(config, "TON_DEPOSIT_STATUS_PUSH_INTERVAL", 5))
DEPOSIT_STATUS_CACHE: dict[str, int] = {}


def ensure_user_record(uid: int):
    if not uid:
        return
    now = int(time.time())
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO users(id, ton_balance) VALUES(?, ?)", (uid, 0.0))
        conn.execute(
            """
            UPDATE users
            SET created_at = CASE WHEN created_at IS NULL OR created_at = 0 THEN ? ELSE created_at END
            WHERE id=?
            """,
            (now, uid),
        )
        conn.commit()


def normalize_address(addr: str | None) -> str | None:
    if not addr:
        return None
    addr = addr.strip()
    if not addr:
        return None
    with contextlib.suppress(Exception):
        normalized = Address(addr)
        return normalized.to_string(is_user_friendly=True, is_bounceable=True, is_url_safe=True).lower()
    return addr.replace(" ", "").replace("\n", "").lower()


def toncenter_headers() -> dict:
    headers = {}
    if TONCENTER_API_KEY:
        headers["X-API-Key"] = TONCENTER_API_KEY
    return headers


def verify_tg_init(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        data = dict(parse_qsl(raw, keep_blank_values=True))
    except Exception:
        return None
    hash_value = data.pop("hash", None) or data.pop("signature", None)
    if not hash_value:
        return None
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    signer = hmac.new(TG_SECRET, data_check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signer, hash_value):
        return None
    auth_date = int(data.get("auth_date", "0") or 0)
    if auth_date and (time.time() - auth_date) > 60 * 60 * 24:
        return None
    user_raw = data.get("user")
    if not user_raw:
        return None
    try:
        user = json.loads(user_raw)
    except json.JSONDecodeError:
        return None
    return user


async def require_telegram(request: Request) -> dict:
    raw = request.headers.get("X-TG-Init") or request.query_params.get("init")
    user = verify_tg_init(raw) or {}
    request.state.tg_user = user
    return user


def ensure_same_user(requested_id: int | None, tg_user: dict):
    if requested_id is None:
        raise HTTPException(status_code=400, detail="userId required")
    if tg_user and tg_user.get("id") and int(requested_id) != int(tg_user.get("id")):
        raise HTTPException(status_code=403, detail="User mismatch")


ADMIN_IDS = getattr(config, "ADMIN_IDS", [])
if isinstance(ADMIN_IDS, (int, str)):
    ADMIN_IDS = [int(ADMIN_IDS)]

async def notify_admin(text: str):
    if not ADMIN_IDS:
        return
    for admin_id in ADMIN_IDS:
        try:
            await asyncio.to_thread(
                ADMIN_BOT.send_message,
                admin_id,
                text,
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
        except Exception as exc:
            print(f"admin notify failed for {admin_id}:", exc)


def calc_withdraw_totals(amount: float) -> tuple[float, float]:
    fee = round(float(amount) * WITHDRAW_FEE_PERCENT / 100.0, 2)
    total = round(float(amount) - fee, 2)
    return fee, total



def heavy_tail_crash() -> float:
    """
    Чуть меньше мгновенных сливов, чаще 1.6‑2.0x.
    """
    r = secrets.randbelow(1000)
    if r < 50:  # 10%
        x = 1.00
    elif r < 280:  # +34%
        x = 1.01 + secrets.randbelow(30) / 100
    elif r < 520:  # +30%
        x = 1.31 + secrets.randbelow(40) / 100
    elif r < 920:  # +18%
        x = 1.71 + secrets.randbelow(130) / 100
    elif r < 980:  # +6%
        x = 3.01 + secrets.randbelow(399) / 100
    else:
        x = 7.01 + secrets.randbelow(801) / 100
    return round(min(15.0, x), 2)


def new_round_id() -> str:
    return os.urandom(6).hex()


async def broadcast(payload: dict):
    """Шлём WS-клиентам (если подключатся)."""
    if not GS.clients:
        return
    data = json.dumps(payload, ensure_ascii=False)
    dead = []
    for ws in GS.clients:
        try:
            await ws.send_text(data)
        except Exception:
            dead.append(ws)
    for ws in dead:
        with contextlib.suppress(Exception):
            await ws.close()
        GS.clients.discard(ws)


def topN(limit=30):
    items = []
    for uid, b in GS.current_bets.items():
        items.append({
            "userId": uid,
            "amount": b["amount"],
            "cashed": b.get("cashed_out", False),
            "cashout_mult": b.get("cashout_mult"),
            "payout": round(b["amount"] * b["cashout_mult"], 2) if b.get("cashout_mult") else None,
        })
    items.sort(key=lambda x: (x["payout"] or x["amount"]), reverse=True)
    return items[:limit]


def round_hash(round_id: str, crashed_at: float) -> str:
    payload = f"{round_id}:{crashed_at:.4f}:{STATE_HASH_SECRET}"
    return hashlib.sha256(payload.encode()).hexdigest()


def current_round_hash() -> str:
    return round_hash(GS.round_id, GS.crashed_at)


def apply_referral_losses(losers: list[tuple[int, float]]):
    if REFERRAL_PERCENT <= 0 or not losers:
        return
    bonuses: Dict[int, float] = {}
    with db() as conn:
        for uid, amount in losers:
            if amount <= 0:
                continue
            row = conn.execute("SELECT referrer_id FROM users WHERE id=?", (uid,)).fetchone()
            if not row:
                continue
            ref_id = row["referrer_id"]
            if not ref_id or ref_id == uid:
                continue
            bonus = round(amount * REFERRAL_PERCENT, 6)
            if bonus <= 0:
                continue
            bonuses[ref_id] = bonuses.get(ref_id, 0.0) + bonus
        for rid, bonus in bonuses.items():
            conn.execute(
                "UPDATE users SET referral_balance = referral_balance + ?, referral_earned = referral_earned + ? WHERE id=?",
                (bonus, bonus, rid),
            )
        conn.commit()


async def perform_cashout(uid: int, mult: float):
    """Единый кэш-аут (и авто, и ручной)."""
    b = GS.current_bets.get(uid)
    if not b or b.get("cashed_out"):
        return None
    b["cashed_out"] = True
    b["cashout_mult"] = mult
    payout = round(b["amount"] * mult, 2)
    with db() as conn:
        conn.execute("UPDATE users SET ton_balance=ton_balance+? WHERE id=?", (payout, uid))
        conn.execute(
            "UPDATE bets SET cashed_out=1, cashout_mult=? WHERE round_id=? AND user_id=?",
            (mult, GS.round_id, uid),
        )
        conn.commit()
    await broadcast({"type": "cashout", "userId": uid, "mult": mult, "payout": payout})
    return payout


# =========================================================
# Game loop
# =========================================================
async def game_loop():
    await asyncio.sleep(0.2)
    global FORCED_CRASH_AT, FORCE_NEXT_ONCE

    while True:
        # ---------- WAITING ----------
        async with GS.lock:
            GS.phase = "waiting"
            GS.mult = 1.0
            GS.round_id = new_round_id()

            # обычный краш по вероятности
            GS.crashed_at = heavy_tail_crash()

            # если вручную назначен краш текущей игры
            if FORCED_CRASH_AT is not None:
                GS.crashed_at = FORCED_CRASH_AT
                FORCED_CRASH_AT = None

            # если был назначен краш только на следующий — применяем и сбрасываем
            elif FORCE_NEXT_ONCE is not None:
                GS.crashed_at = FORCE_NEXT_ONCE
                FORCE_NEXT_ONCE = None

            GS.started_at = time.time()

            # переносим очередь ставок (если хватает средств)
            survivors: Dict[int, Dict] = {}
            removed = []
            with db() as conn:
                for uid, b in GS.pending_bets.items():
                    amt = float(b["amount"])
                    row = conn.execute("SELECT ton_balance FROM users WHERE id=?", (uid,)).fetchone()
                    bal = float(row["ton_balance"]) if row else 0.0
                    if bal + 1e-9 >= amt:
                        survivors[uid] = b
                    else:
                        removed.append((uid, amt))
                for uid, amt in removed:
                    conn.execute("UPDATE users SET ton_balance = ton_balance + ? WHERE id=?", (amt, uid))
                conn.commit()

            GS.current_bets = dict(survivors)
            GS.pending_bets = {}

            with db() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO rounds(round_id, crashed_at, created_at) VALUES(?,?,?)",
                    (GS.round_id, GS.crashed_at, int(time.time())),
                )
                for uid, b in GS.current_bets.items():
                    conn.execute(
                        "INSERT INTO bets(round_id,user_id,amount,auto_mult,created_at) VALUES(?,?,?,?,?)",
                        (GS.round_id, uid, float(b['amount']), float(b.get('auto') or 0) or None, int(time.time())),
                    )
                conn.commit()

        # ожидание перед запуском
        while True:
            tl = max(0.0, 5 - (time.time() - GS.started_at))
            await broadcast({
                "type": "state",
                "phase": "waiting",
                "round": GS.round_id,
                "mult": 1.0,
                "time_left": round(tl, 2),
                "history": GS.history,
                "online": GS.viewers,
                "top": topN(30),
                "public_round": GS.last_public,
                "current_hash": current_round_hash(),
            })
            if tl <= 0:
                break
            await asyncio.sleep(0.10)

        # ---------- RUNNING ----------
        async with GS.lock:
            GS.phase = "running"
            GS.started_at = time.time()

        base_speed = 0.085
        while True:
            elapsed = time.time() - GS.started_at
            mult = round(max(1.0, math.exp(base_speed * elapsed)), 2)
            auto_to_cash = []

            async with GS.lock:
                GS.mult = mult
                crash_at = GS.crashed_at
                for uid, b in GS.current_bets.items():
                    if not b.get("cashed_out"):
                        auto = b.get("auto")
                        if auto and mult >= float(auto):
                            auto_to_cash.append(uid)

            for uid in auto_to_cash:
                async with GS.lock:
                    if GS.current_bets.get(uid) and not GS.current_bets[uid].get("cashed_out"):
                        await perform_cashout(uid, mult)

            await broadcast({
                "type": "tick",
                "phase": "running",
                "round": GS.round_id,
                "mult": mult,
                "crash_at": None,
                "history": GS.history,
                "online": GS.viewers,
                "top": topN(30),
                "public_round": GS.last_public,
                "current_hash": current_round_hash(),
            })

            if mult >= crash_at:
                break

            if mult < 1.5: dt = 0.020
            elif mult < 2.5: dt = 0.030
            elif mult < 4.0: dt = 0.045
            else: dt = 0.060
            await asyncio.sleep(dt)

        # ---------- CRASHED ----------
        losers = []
        async with GS.lock:
            GS.phase = "crashed"
            crashed = GS.mult
            GS.history = ([round(crashed, 2)] + GS.history)[:30]
            for uid, b in GS.current_bets.items():
                if not b.get("cashed_out"):
                    losers.append((uid, float(b["amount"])))
            GS.last_public = {
                "round": GS.round_id,
                "crash_at": round(crashed, 2),
                "top": topN(30),
                "hash": round_hash(GS.round_id, crashed),
                "finished_at": int(time.time()),
            }

        await broadcast({
            "type": "crash",
            "phase": "crashed",
            "round": GS.round_id,
            "crashed_at": round(crashed, 2),
            "history": GS.history,
            "online": GS.viewers,
            "top": topN(30),
            "public_round": GS.last_public,
            "current_hash": current_round_hash(),
        })

        if losers:
            await asyncio.to_thread(apply_referral_losses, losers)

        await asyncio.sleep(2.2)

# =========================================================
# Schemas
# =========================================================
class BetIn(BaseModel):
    userId: int
    amount: float
    first_name: str | None = None
    last_name: str | None = None
    photo_url: str | None = None
    auto_cashout: float | None = None

class CashIn(BaseModel):
    userId: int

class WithdrawIn(BaseModel):
    userId: int
    amount: float

class ReferralBindIn(BaseModel):
    userId: int
    referrerId: int

class ReferralClaimIn(BaseModel):
    userId: int
    amount: float | None = None

class TonConnectBindIn(BaseModel):
    userId: int
    address: str
    walletName: str | None = None

class TonConnectDepositIn(BaseModel):
    userId: int
    amount: float


# =========================================================
# TON Connect deposits
# =========================================================
def fetch_ton_wallet_transactions(limit: int = 40) -> list[dict]:
    if not TON_WALLET_ADDRESS:
        return []
    url = f"{TONCENTER_BASE_URL.rstrip('/')}/getTransactions"
    params = {"address": TON_WALLET_ADDRESS, "limit": limit}
    try:
        resp = requests.get(url, params=params, headers=toncenter_headers(), timeout=15)
        data = resp.json()
    except Exception as exc:
        print("toncenter request failed:", exc)
        return []
    result = data.get("result") or data.get("transactions")
    return result or []


def settle_ton_deposits_from_chain():
    credited: list[dict] = []
    if not TON_WALLET_ADDRESS:
        return credited
    with db() as conn:
        pending = conn.execute(
            "SELECT * FROM ton_deposits WHERE status='pending' ORDER BY created_at"
        ).fetchall()
    if not pending:
        return credited
    pending_rows = [dict(r) for r in pending]
    now_ts = int(time.time())
    stale_ids = [
        row["id"]
        for row in pending_rows
        if now_ts - (row.get("created_at") or 0) > TON_DEPOSIT_TTL * 2
    ]
    if stale_ids:
        with db() as conn:
            conn.executemany(
                "UPDATE ton_deposits SET status='expired' WHERE id=?",
                [(rid,) for rid in stale_ids],
            )
        pending_rows = [row for row in pending_rows if row["id"] not in stale_ids]
    grouped: dict[str, list[dict]] = {}
    for row in pending_rows:
        key = normalize_address(row.get("wallet_address"))
        if not key:
            continue
        grouped.setdefault(key, []).append(row)

    for rows in grouped.values():
        rows.sort(key=lambda r: r.get("created_at") or 0)

    tolerance = TON_DEPOSIT_TOLERANCE
    txs = fetch_ton_wallet_transactions()
    if not txs:
        return credited

    for tx in txs:
        in_msg = tx.get("in_msg") or {}
        src = normalize_address(in_msg.get("source"))
        if not src or src not in grouped:
            continue
        value_raw = in_msg.get("value") or 0
        try:
            value = int(value_raw) / 1e9
        except Exception:
            value = float(value_raw) if value_raw else 0.0
        if value <= 0:
            continue
        utime = int(tx.get("utime") or 0)
        tx_id = tx.get("transaction_id") or {}
        targets = grouped.get(src, [])
        match = None
        for dep in targets:
            created_at = dep.get("created_at") or 0
            expected = float(dep.get("expected_ton") or 0.0)
            if utime and created_at and utime + 5 < created_at:
                continue
            if value + tolerance < expected:
                continue
            match = dep
            break
        if not match:
            continue
        with db() as conn:
            row = conn.execute("SELECT status FROM ton_deposits WHERE id=?", (match["id"],)).fetchone()
            if not row or row["status"] != "pending":
                continue
            conn.execute(
                """
                UPDATE ton_deposits
                SET status='paid',
                    amount_received=?,
                    tx_hash=?,
                    tx_lt=?,
                    tx_utime=?,
                    confirmed_at=?
                WHERE id=?
                """,
                (
                    value,
                    tx_id.get("hash"),
                    tx_id.get("lt"),
                    utime,
                    int(time.time()),
                    match["id"],
                ),
            )
            conn.execute(
                "UPDATE users SET ton_balance = ton_balance + ? WHERE id=?",
                (value, match["user_id"]),
            )
            conn.commit()
        credited.append({
            "deposit_id": match["id"],
            "user_id": match["user_id"],
            "amount": value,
        })
        targets.remove(match)
    return credited


async def push_pending_deposit_status():
    now = int(time.time())
    with db() as conn:
        pending_rows = conn.execute(
            "SELECT id,user_id,wallet_address,expected_ton,created_at FROM ton_deposits WHERE status='pending'"
        ).fetchall()
    active_ids = set()
    for row in pending_rows:
        row = dict(row)
        deposit_id = row["id"]
        active_ids.add(deposit_id)
        last = DEPOSIT_STATUS_CACHE.get(deposit_id, 0)
        if now - last < TON_DEPOSIT_STATUS_PUSH_INTERVAL:
            continue
        age = now - (row.get("created_at") or now)
        mins = age // 60
        secs = age % 60
        await notify_admin(
            "⌛ <b>Ожидание TON пополнения</b>\n"
            f"Депозит <code>{deposit_id}</code>\n"
            f"Пользователь: <code>{row['user_id']}</code>\n"
            f"Сумма: <b>{float(row['expected_ton'] or 0):.3f} TON</b>\n"
            f"Прошло: {mins} мин {secs} сек"
        )
        DEPOSIT_STATUS_CACHE[deposit_id] = now

    stale = [dep for dep in list(DEPOSIT_STATUS_CACHE.keys()) if dep not in active_ids]
    for dep in stale:
        DEPOSIT_STATUS_CACHE.pop(dep, None)


# =========================================================
# API
# =========================================================
@app.post("/api/bet")
async def place_bet(data: BetIn, tg=Depends(require_telegram)):
    """
    Всегда принимает:
      - если waiting и нет активной — в текущий раунд,
      - иначе — в очередь на следующий.
    Перезапись очереди корректно регулирует резерв по Δ (delta/refund).
    """
    ensure_same_user(data.userId, tg)
    if data.amount < MIN_BET_AMOUNT:
        raise HTTPException(400, f"Минимальная ставка {MIN_BET_AMOUNT} TON")

    ensure_user_record(data.userId)

    auto_val = float(data.auto_cashout) if (data.auto_cashout or 0) >= 1.01 else None

    # решаем, куда пойдёт ставка (current/pending) и считаем дельту к резерву
    async with GS.lock:
        has_current = data.userId in GS.current_bets
        has_pending = data.userId in GS.pending_bets
        target = "current" if (GS.phase == "waiting" and not has_current) else "pending"

        if target == "pending" and has_pending:
            raise HTTPException(status_code=409, detail="У вас уже есть активная ставка")
        new_amt = float(data.amount)
        delta = new_amt

    # баланс вне lock (уменьшение/возврат)
    with db() as conn:
        row = conn.execute("SELECT ton_balance FROM users WHERE id=?", (data.userId,)).fetchone()
        bal = float(row["ton_balance"]) if row else 0.0

        if delta > 0 and bal < delta:
            raise HTTPException(402, "Insufficient funds")

        if delta > 0:
            if row:
                conn.execute("UPDATE users SET ton_balance = ton_balance - ? WHERE id=?", (delta, data.userId))
            else:
                conn.execute("INSERT INTO users(id, ton_balance) VALUES(?,?)", (data.userId, -delta))

        # сохраним профиль для ав/имён (чтобы /api/users/lookup мог отдать всем)
        if data.first_name or data.last_name or data.photo_url:
            conn.execute("""
                INSERT INTO profiles(id, first_name, last_name, photo_url, updated_at)
                VALUES(?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    first_name=excluded.first_name,
                    last_name=excluded.last_name,
                    photo_url=excluded.photo_url,
                    updated_at=excluded.updated_at
            """, (data.userId, data.first_name or '', data.last_name or '', data.photo_url or None, int(time.time())))
        conn.commit()

    # фиксируем в памяти и, если надо, в bets
    async with GS.lock:
        if target == "current":
            GS.current_bets[data.userId] = {"amount": new_amt, "auto": auto_val}
            with db() as conn:
                conn.execute(
                    "INSERT INTO bets(round_id,user_id,amount,auto_mult,created_at) VALUES(?,?,?,?,?)",
                    (GS.round_id, data.userId, new_amt, auto_val, int(time.time())),
                )
                conn.commit()
            return {"ok": True, "queued": False}
        else:
            GS.pending_bets[data.userId] = {"amount": new_amt, "auto": auto_val}
            return {"ok": True, "queued": True}


@app.post("/api/cashout")
async def cashout(data: CashIn, tg=Depends(require_telegram)):
    ensure_same_user(data.userId, tg)
    async with GS.lock:
        if GS.phase != "running":
            raise HTTPException(409, "Not running")
        if data.userId not in GS.current_bets:
            raise HTTPException(404, "No active bet")
        mult = GS.mult
        await perform_cashout(data.userId, mult)
    return {"ok": True, "mult": mult}


async def build_state():
    async with GS.lock:
        time_left = None
        if GS.phase == "waiting":
            time_left = max(0.0, round(5 - (time.time() - GS.started_at), 2))
        return {
            "phase": GS.phase,
            "round": GS.round_id,
            "mult": GS.mult,
            "crash_at": GS.crashed_at if GS.phase == "crashed" else None,
            "time_left": time_left,
            "history": GS.history,
            "online": GS.viewers,
            "top": topN(30),
            "public_round": GS.last_public,
            "current_hash": current_round_hash(),
        }


@app.get("/api/state")
async def state(tg=Depends(require_telegram)):
    return await build_state()


@app.get("/api/online")
async def online(tg=Depends(require_telegram)):
    return {"online": max(GS.viewers, len(GS.clients))}


@app.get("/api/balance/{user_id}")
def get_balance(user_id: int, tg=Depends(require_telegram)):
    ensure_same_user(user_id, tg)
    with db() as conn:
        row = conn.execute("SELECT ton_balance FROM users WHERE id=?", (user_id,)).fetchone()
    return {"ton_balance": float(row["ton_balance"]) if row else 0.0}


# ------ Профили (для ников/аватарок) ------
@app.post("/api/users/lookup")
async def users_lookup_post(req: Request, tg=Depends(require_telegram)):
    js = await req.json()
    ids = js.get("ids", [])
    ids = [int(x) for x in ids if str(x).isdigit()]
    if not ids:
        return []
    q = f"SELECT id, first_name, last_name, photo_url FROM profiles WHERE id IN ({','.join('?'*len(ids))})"
    with db() as conn:
        rows = conn.execute(q, ids).fetchall()
    return [{
        "userId": r["id"],
        "first_name": r["first_name"],
        "last_name": r["last_name"],
        "photo_url": r["photo_url"],
    } for r in rows]

@app.get("/api/users/lookup")
def users_lookup_get(ids: str | None = None, tg=Depends(require_telegram)):
    if not ids:
        return []
    arr = [int(x) for x in ids.split(",") if x.strip().isdigit()]
    if not arr:
        return []
    q = f"SELECT id, first_name, last_name, photo_url FROM profiles WHERE id IN ({','.join('?'*len(arr))})"
    with db() as conn:
        rows = conn.execute(q, arr).fetchall()
    return [{
        "userId": r["id"],
        "first_name": r["first_name"],
        "last_name": r["last_name"],
        "photo_url": r["photo_url"],
    } for r in rows]


# ------ /api/me для профиля на фронте ------
@app.get("/api/me")
def me(userId: int, tg=Depends(require_telegram)):
    ensure_same_user(userId, tg)
    ensure_user_record(userId)
    with db() as conn:
        u = conn.execute(
            "SELECT ton_balance, referral_balance, referral_earned, wallet_address, wallet_app FROM users WHERE id=?",
            (userId,),
        ).fetchone()
        p = conn.execute("SELECT first_name,last_name,photo_url FROM profiles WHERE id=?", (userId,)).fetchone()
        # статистика
        rows = conn.execute("SELECT amount, cashed_out, cashout_mult FROM bets WHERE user_id=?", (userId,)).fetchall()
        ref_count = conn.execute("SELECT COUNT(1) FROM users WHERE referrer_id=?", (userId,)).fetchone()[0]
    balance_ton = float(u["ton_balance"]) if u else 0.0
    referral_balance = float(u["referral_balance"]) if u else 0.0
    first = p["first_name"] if p else ""
    last = p["last_name"] if p else ""
    photo = p["photo_url"] if p else None

    total_amount = 0.0
    total_payout = 0.0
    best_mult = 0.0
    for r in rows:
        amt = float(r["amount"] or 0)
        total_amount += amt
        if r["cashed_out"]:
            mult = float(r["cashout_mult"] or 0)
            total_payout += amt * mult
            if mult > best_mult:
                best_mult = mult
    net = round(total_payout - total_amount, 2)
    ref_link = f"https://t.me/{BOT_USERNAME}?startapp={userId}" if BOT_USERNAME else None

    return {
        "first_name": first, "last_name": last, "photo_url": photo,
        "balances": {"ton": balance_ton, "usdt": 0.0},
        "stats": {"played": len(rows), "best_mult": best_mult, "net": net},
        "achievements": [],
        "recent": [],
        "referral": {
            "balance": referral_balance,
            "count": ref_count,
            "percent": REFERRAL_PERCENT,
            "min_withdraw": REFERRAL_MIN_WITHDRAW,
            "link": ref_link,
            "earned": float(u["referral_earned"]) if u else 0.0,
        },
        "wallet": {
            "address": u["wallet_address"] if u else None,
            "app": u["wallet_app"] if u else None,
        },
    }


# =========================================================
# WS + SSE
# =========================================================
@app.websocket("/ws")
async def ws(ws: WebSocket):
    await ws.accept()
    GS.clients.add(ws)
    try:
        await ws.send_text(json.dumps(await build_state()))
        while True:
            await asyncio.sleep(30)
            await ws.send_text(json.dumps({"type": "ping"}))
    except WebSocketDisconnect:
        pass
    finally:
        GS.clients.discard(ws)


@app.get("/api/crash/stream")
async def crash_stream(tg=Depends(require_telegram)):
    GS.viewers += 1

    async def eventgen():
        last = ""
        try:
            while True:
                data = json.dumps(await build_state(), ensure_ascii=False)
                if data != last:
                    yield f"data: {data}\n\n"
                    last = data
                await asyncio.sleep(0.12)
        except asyncio.CancelledError:
            pass
        finally:
            GS.viewers = max(0, GS.viewers - 1)

    return StreamingResponse(eventgen(), media_type="text/event-stream")


# =========================================================
# CryptoPay
# =========================================================
def new_id() -> str:
    return os.urandom(8).hex() + hex(int(time.time()))[2:]


def cp_request(method: str, payload: dict):
    host = (config.CRYPTOPAY_TEST_HOST if config.USE_TESTNET else config.CRYPTOPAY_API_HOST)
    url = f"{host}/{method}"
    headers = {"Crypto-Pay-API-Token": config.CRYPTOPAY_TOKEN}
    resp = requests.post(url, json=payload, headers=headers, timeout=20)
    try:
        js = resp.json()
    except Exception:
        raise HTTPException(400, "CryptoPay error: bad response")
    if not js.get("ok"):
        raise HTTPException(status_code=400, detail=f"CryptoPay error: {js}")
    return js["result"]


def mark_invoice_paid(conn, invoice_row) -> bool:
    if not invoice_row or invoice_row["status"] == "paid":
        return False
    conn.execute("UPDATE invoices SET status='paid' WHERE id=?", (invoice_row["id"],))
    uid = invoice_row["user_id"]
    amount_ton = float(invoice_row["amount_ton"] or 0.0)
    if amount_ton <= 0:
        return False
    existing = conn.execute("SELECT id FROM users WHERE id=?", (uid,)).fetchone()
    if existing:
        conn.execute("UPDATE users SET ton_balance = ton_balance + ? WHERE id=?", (amount_ton, uid))
    else:
        conn.execute("INSERT INTO users(id, ton_balance) VALUES(?, ?)", (uid, amount_ton))
    return True


def poll_pending_invoices(batch: int = 40) -> int:
    with db() as conn:
        rows = conn.execute(
            "SELECT id, cp_invoice_id FROM invoices WHERE status!='paid' ORDER BY created_at DESC LIMIT ?",
            (batch,),
        ).fetchall()
    if not rows:
        return 0

    def chunked(seq, size):
        for i in range(0, len(seq), size):
            yield seq[i : i + size]

    settled = 0
    for chunk in chunked(rows, 32):
        invoice_ids = [str(r["cp_invoice_id"] or r["id"]) for r in chunk if r["cp_invoice_id"] or r["id"]]
        if not invoice_ids:
            continue
        try:
            cp_status = cp_request("getInvoices", {"invoice_ids": invoice_ids})
        except HTTPException as exc:
            print("cryptopay poll error:", exc.detail if hasattr(exc, "detail") else exc)
            continue
        except Exception as exc:
            print("cryptopay poll error:", exc)
            continue

        items = cp_status.get("items") or cp_status
        if isinstance(items, dict):
            items = [items]
        lookup = {}
        for item in items or []:
            if not item:
                continue
            key = str(item.get("invoice_id") or item.get("id") or "")
            if key:
                lookup[key] = item

        with db() as conn:
            for row in chunk:
                cp_item = lookup.get(str(row["cp_invoice_id"])) or lookup.get(str(row["id"]))
                if not cp_item or cp_item.get("status") != "paid":
                    continue
                inv = conn.execute("SELECT * FROM invoices WHERE id=?", (row["id"],)).fetchone()
                if inv and mark_invoice_paid(conn, inv):
                    settled += 1
            conn.commit()
    return settled


class InvoiceIn(BaseModel):
    userId: int
    amount: float
    currency: str


@app.post("/api/invoice")
def create_invoice(data: InvoiceIn, tg=Depends(require_telegram)):
    ensure_same_user(data.userId, tg)
    if data.amount <= 0:
        raise HTTPException(status_code=400, detail="Bad amount")

    asset = data.currency.upper()
    amount_ton = (data.amount if asset == "TON" else data.amount * config.RATE_USDT_TO_TON)
    inv_id = new_id()
    description = f"Пополнение баланса user {data.userId}"

    cp_payload = {
        "asset": asset,
        "amount": f"{data.amount}",
        "description": description,
        "payload": inv_id,
        "paid_btn_name": "viewItem",
        "paid_btn_url": f"{config.PUBLIC_BASE_URL}/api/paid",
        "allow_comments": False,
        "expires_in": 1800,
    }
    cp = cp_request("createInvoice", cp_payload)

    with db() as conn:
        conn.execute("""
            INSERT INTO invoices(
                id, user_id, asset, amount_input, amount_ton,
                status, cp_invoice_id, cp_pay_url, created_at
            ) VALUES(?,?,?,?,?,?,?,?,?)
        """, (
            inv_id, data.userId, asset, data.amount, amount_ton,
            cp.get("status", "pending"), str(cp.get("invoice_id")), cp.get("pay_url"), int(time.time()),
        ))
        conn.commit()

    return {"invoiceId": inv_id, "paymentUrl": cp.get("pay_url")}


@app.get("/api/invoice/{invoice_id}")
def get_invoice(invoice_id: str, tg=Depends(require_telegram)):
    with db() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Not found")
        ensure_same_user(row["user_id"], tg)
        status = row["status"]
        if status != "paid":
            try:
                cp_data = cp_request("getInvoices", {"invoice_ids": [row["cp_invoice_id"] or invoice_id]})
            except HTTPException:
                cp_data = None
            except Exception:
                cp_data = None
            if cp_data:
                items = cp_data.get("items") or cp_data
                item = None
                if isinstance(items, list) and items:
                    item = items[0]
                elif isinstance(items, dict):
                    item = items
                if item and item.get("status") == "paid":
                    if mark_invoice_paid(conn, row):
                        conn.commit()
                        row = conn.execute("SELECT * FROM invoices WHERE id=?", (invoice_id,)).fetchone()
                    status = "paid"
        return {"status": row["status"]}


@app.post("/api/withdraw")
async def create_withdraw(data: WithdrawIn, tg=Depends(require_telegram)):
    ensure_same_user(data.userId, tg)
    ensure_user_record(data.userId)
    amount = round(float(data.amount or 0), 2)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Bad amount")
    if amount < MIN_WITHDRAW_TON:
        raise HTTPException(
            status_code=400,
            detail=f"Минимальная сумма вывода {MIN_WITHDRAW_TON:.2f} TON",
        )

    with db() as conn:
        row = conn.execute("SELECT ton_balance FROM users WHERE id=?", (data.userId,)).fetchone()
        bal = float(row["ton_balance"]) if row else 0.0
        if bal < amount:
            raise HTTPException(status_code=402, detail="Недостаточно средств")
        conn.execute("UPDATE users SET ton_balance = ton_balance - ? WHERE id=?", (amount, data.userId))
        fee, total = calc_withdraw_totals(amount)
        withdraw_id = new_id()
        now_ts = int(time.time())
        conn.execute(
            """
            INSERT INTO withdrawals(
                id,user_id,amount,amount_with_fee,fee_percent,status,created_at
            ) VALUES(?,?,?,?,?,?,?)
            """,
            (withdraw_id, data.userId, amount, total, WITHDRAW_FEE_PERCENT, "pending", now_ts),
        )
        prof = conn.execute(
            "SELECT first_name,last_name FROM profiles WHERE id=?",
            (data.userId,),
        ).fetchone()
        conn.commit()

    fullname = " ".join(filter(None, [
        prof["first_name"] if prof else "",
        prof["last_name"] if prof else "",
    ])).strip() or f"ID {data.userId}"
    await notify_admin(
        "💸 <b>Новая заявка на вывод</b>\n"
        f"ID заявки: <code>{withdraw_id}</code>\n"
        f"Пользователь: <b>{fullname}</b> (ID {data.userId})\n"
        f"Сумма: <b>{amount:.2f} TON</b>\n"
        f"К выдаче с комиссией ({WITHDRAW_FEE_PERCENT:.1f}%): <b>{total:.2f} TON</b>\n"
        "Команды: <code>/approve {0}</code> или <code>/reject {0}</code>".format(withdraw_id)
    )

    return {"ok": True, "withdrawId": withdraw_id}


@app.post("/api/referral/bind")
async def referral_bind(data: ReferralBindIn, tg=Depends(require_telegram)):
    ensure_same_user(data.userId, tg)
    ensure_user_record(data.userId)
    if data.referrerId == data.userId:
        raise HTTPException(400, "Нельзя указать себя")
    with db() as conn:
        row = conn.execute("SELECT referrer_id FROM users WHERE id=?", (data.userId,)).fetchone()
        current = row["referrer_id"] if row else None
        if current is not None:
            return {"ok": True, "referrerId": current}
        ref = conn.execute("SELECT id FROM users WHERE id=?", (data.referrerId,)).fetchone()
        if not ref:
            raise HTTPException(404, "Referrer not found")
        conn.execute("UPDATE users SET referrer_id=? WHERE id=?", (data.referrerId, data.userId))
        conn.commit()

    await notify_admin(
        "👥 <b>Новый реферал</b>\n"
        f"Игрок <code>{data.userId}</code> закреплён за <code>{data.referrerId}</code>"
    )
    return {"ok": True, "referrerId": data.referrerId}


@app.post("/api/referral/claim")
async def referral_claim(data: ReferralClaimIn, tg=Depends(require_telegram)):
    ensure_same_user(data.userId, tg)
    ensure_user_record(data.userId)
    with db() as conn:
        row = conn.execute("SELECT referral_balance FROM users WHERE id=?", (data.userId,)).fetchone()
        balance = float(row["referral_balance"] or 0.0) if row else 0.0
        if balance < REFERRAL_MIN_WITHDRAW:
            raise HTTPException(400, f"Минимальная сумма вывода {REFERRAL_MIN_WITHDRAW} TON")
        amount = float(data.amount or balance)
        if amount > balance:
            amount = balance
        if amount < REFERRAL_MIN_WITHDRAW:
            raise HTTPException(400, f"Минимальная сумма вывода {REFERRAL_MIN_WITHDRAW} TON")
        conn.execute(
            "UPDATE users SET referral_balance = referral_balance - ?, ton_balance = ton_balance + ? WHERE id=?",
            (amount, amount, data.userId),
        )
        conn.commit()
    return {"ok": True, "amount": amount}


@app.post("/api/tonconnect/bind")
async def tonconnect_bind(data: TonConnectBindIn, tg=Depends(require_telegram)):
    ensure_same_user(data.userId, tg)
    ensure_user_record(data.userId)
    addr = normalize_address(data.address)
    if not addr:
        raise HTTPException(400, "Некорректный адрес кошелька")
    with db() as conn:
        conn.execute(
            "UPDATE users SET wallet_address=?, wallet_app=? WHERE id=?",
            (addr, data.walletName, data.userId),
        )
        conn.commit()
    return {"ok": True, "address": addr}


@app.post("/api/tonconnect/deposit")
async def tonconnect_deposit(data: TonConnectDepositIn, tg=Depends(require_telegram)):
    ensure_same_user(data.userId, tg)
    ensure_user_record(data.userId)
    if not TON_WALLET_ADDRESS:
        raise HTTPException(503, "TON кошелёк не настроен")
    amount = float(data.amount or 0)
    if amount < TON_DEPOSIT_MIN_AMOUNT:
        raise HTTPException(400, f"Минимальное пополнение {TON_DEPOSIT_MIN_AMOUNT} TON")

    now = int(time.time())
    with db() as conn:
        u = conn.execute(
            "SELECT wallet_address, wallet_app FROM users WHERE id=?",
            (data.userId,),
        ).fetchone()
        wallet_address = normalize_address(u["wallet_address"]) if u else None
        wallet_app = u["wallet_app"] if u else None
        if not wallet_address:
            raise HTTPException(400, "Сначала подключи TON-кошелёк")

        existing = conn.execute(
            "SELECT * FROM ton_deposits WHERE user_id=? AND status='pending' ORDER BY created_at DESC LIMIT 1",
            (data.userId,),
        ).fetchone()
        if existing:
            created_at = existing["created_at"] or now
            if now - created_at < TON_DEPOSIT_TTL:
                valid_until = created_at + TON_DEPOSIT_TTL
                return {
                    "depositId": existing["id"],
                    "address": TON_WALLET_ADDRESS,
                    "walletAddress": wallet_address,
                    "amountTon": float(existing["expected_ton"] or 0),
                    "amountNano": int(float(existing["expected_ton"] or 0) * 1e9),
                    "validUntil": valid_until,
                    "walletApp": wallet_app,
                }
            else:
                conn.execute(
                    "UPDATE ton_deposits SET status='expired' WHERE id=?",
                    (existing["id"],),
                )

        deposit_id = secrets.token_hex(6)
        conn.execute(
            """
            INSERT INTO ton_deposits(id, user_id, wallet_address, wallet_app, expected_ton, status, created_at)
            VALUES(?,?,?,?,?,'pending',?)
            """,
            (deposit_id, data.userId, wallet_address, wallet_app, amount, now),
        )
        conn.commit()

    try:
        await notify_admin(
            "🛰 <b>Запрос пополнения (TON)</b>\n"
            f"Пользователь: <code>{data.userId}</code>\n"
            f"Сумма: <b>{amount:.3f} TON</b>\n"
            f"Депозит: <code>{deposit_id}</code>\n"
            f"Кошелёк: <code>{wallet_address}</code>"
        )
    except Exception as exc:
        print("notify admin deposit create failed:", exc)

    with contextlib.suppress(Exception):
        asyncio.create_task(asyncio.to_thread(settle_ton_deposits_from_chain))

    amount_nano = int(amount * 1e9)
    return {
        "depositId": deposit_id,
        "address": TON_WALLET_ADDRESS,
        "walletAddress": wallet_address,
        "walletApp": wallet_app,
        "amountTon": amount,
        "amountNano": amount_nano,
        "validUntil": now + TON_DEPOSIT_TTL,
    }


def seconds_until_msk_midnight() -> int:
    now_utc = datetime.utcnow()
    msk_now = now_utc + timedelta(hours=3)
    next_midnight = (msk_now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    delta = (next_midnight - msk_now).total_seconds()
    return max(60, int(delta))


async def report_and_cleanup_checks():
    with db() as conn:
        rows = conn.execute("""
            SELECT id,user_id,amount,amount_with_fee,check_id,check_url
            FROM withdrawals
            WHERE status='issued' AND check_id IS NOT NULL AND archived=0
        """).fetchall()
    if not rows:
        return

    now_ts = int(time.time())
    summary = []
    for r in rows:
        summary.append(
            f"#{r['id']} • user {r['user_id']} • {r['amount']:.2f} TON → чек {r['amount_with_fee']:.2f} TON"
        )
        if r["check_id"]:
            with contextlib.suppress(Exception):
                cp_request("deleteCheck", {"check_id": r["check_id"]})

    with db() as conn:
        for r in rows:
            conn.execute(
                "UPDATE withdrawals SET archived=1, reported_at=? WHERE id=?",
                (now_ts, r["id"]),
            )
        conn.commit()

    await notify_admin("🕛 <b>Ночной отчёт по чекам</b>\n" + "\n".join(summary))


async def cleanup_checks_loop():
    await asyncio.sleep(5)
    while True:
        await asyncio.sleep(seconds_until_msk_midnight())
        await report_and_cleanup_checks()


async def cryptopay_invoice_watcher():
    await asyncio.sleep(8)
    while True:
        try:
            await asyncio.to_thread(poll_pending_invoices)
        except Exception as exc:
            print("cryptopay invoice watcher error:", exc)
        await asyncio.sleep(20)


async def ton_deposit_watcher():
    if not TON_WALLET_ADDRESS:
        return
    await asyncio.sleep(3)
    while True:
        try:
            credited = await asyncio.to_thread(settle_ton_deposits_from_chain)
            for entry in credited:
                await notify_admin(
                    "💠 <b>TON пополнение</b>\n"
                    f"Депозит <code>{entry['deposit_id']}</code>\n"
                    f"Пользователь: <b>{entry['user_id']}</b>\n"
                    f"Сумма: <b>{entry['amount']:.3f} TON</b>"
                )
            await push_pending_deposit_status()
        except Exception as exc:
            print("ton deposit watcher error:", exc)
            with contextlib.suppress(Exception):
                await notify_admin(f"⚠️ TON watcher error: <code>{exc}</code>")
        await asyncio.sleep(max(3, TON_DEPOSIT_POLL_INTERVAL))


@app.post("/api/cryptopay/webhook")
async def cryptopay_webhook(update: dict):
    print("📦 RAW WEBHOOK:", update)
    payload = (update["payload"] if update.get("update_id") and isinstance(update.get("payload"), dict) else update)
    if payload.get("status") != "paid" and payload.get("update_type") != "invoice_paid":
        return {"ok": True}

    local_id = payload.get("payload") or payload.get("invoice_payload")
    cp_id = payload.get("invoice_id")

    cp_status = cp_request("getInvoices", {"invoice_ids": [cp_id]})
    items = cp_status.get("items") or cp_status
    item = items[0]
    if item.get("status") != "paid":
        return {"ok": True}

    with db() as conn:
        inv = conn.execute("SELECT * FROM invoices WHERE id=? OR cp_invoice_id=?", (local_id, str(cp_id))).fetchone()
        if not inv or inv["status"] == "paid":
            return {"ok": True}
        changed = mark_invoice_paid(conn, inv)
        conn.commit()
    return {"ok": True}

@app.post("/api/force_crash")
async def force_crash(data: dict):
    """Мгновенно крашит текущий раунд."""
    global FORCED_CRASH_AT
    mult = float(data.get("mult", 1.00))
    FORCED_CRASH_AT = max(1.00, min(50.0, mult))
    async with GS.lock:
        if GS.phase == "running":
            GS.crashed_at = FORCED_CRASH_AT
    return {"ok": True, "forced": FORCED_CRASH_AT}


@app.post("/api/force_crash_next")
async def force_crash_next(data: dict):
    """Следующий раунд крашнется один раз, потом всё нормально."""
    global FORCE_NEXT_ONCE
    mult = float(data.get("mult", 1.00))
    FORCE_NEXT_ONCE = max(1.00, min(50.0, mult))
    return {"ok": True, "next_forced_once": FORCE_NEXT_ONCE}

# =========================================================
# Startup
# =========================================================
@app.on_event("startup")
async def _start():
    asyncio.create_task(game_loop())
    asyncio.create_task(cleanup_checks_loop())
    asyncio.create_task(cryptopay_invoice_watcher())
    if TON_WALLET_ADDRESS:
        asyncio.create_task(ton_deposit_watcher())
