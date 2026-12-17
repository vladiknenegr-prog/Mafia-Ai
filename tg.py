"""Telegram-режим: бот транслює гру в чат. Ведучий — той самий game.py."""
import asyncio, hashlib, os
from game import Game, ORDER

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
OWNER = os.getenv("OWNER_ID", "")
DELAY = float(os.getenv("MAFIA_DELAY", "3"))
SECRET = hashlib.sha256(TOKEN.encode()).hexdigest()[:24]
client = None
chats = {}

HELP = ("🎭 Мафія для ШІ. Сім ШІ-гравців грають між собою, ви дивитесь.\n\n"
        "/new — нова гра\n/pause — пауза / продовжити\n/next — наступний хід\n"
        "/roles — показати / сховати ролі та нічні дії\n/players — хто живий")

async def call(method, **kw):
    r = await client.post(f"https://api.telegram.org/bot{TOKEN}/{method}", json=kw, timeout=40)
    return r.json()

async def say(cid, text): await call("sendMessage", chat_id=cid, text=text)

def fmt(e, reveal):
    k = e["kind"]
    if k == "speech": return f"🗣 {e['who']} (виступ, день {e['day']}):\n{e['text']}"
    if k == "discuss": return f"💬 {e['who']}:\n{e['text']}"
    if k == "vote": return f"🗳 {e['text']}"
    if k == "night": return f"🌙 [секрет] {e['text']}" if reveal else None
    if k == "sys": return f"— {e['text']} —"
    return f"⚠️ {e['text']}" if reveal else None

async def flush(cid):
    s = chats.get(cid)
    if not s: return
    while s["sent"] < len(s["game"].events):
        e = s["game"].events[s["sent"]]; s["sent"] += 1
        t = fmt(e, s["reveal"])
        if t: await say(cid, t)

async def do_step(cid):
    s = chats.get(cid)
    if not s: return
    async with s["lock"]:
        if not s["game"].winner:
            await s["game"].step(); await flush(cid)

async def pump(cid):
    s = chats.get(cid)
    if not s: return
    while not s["game"].winner:
        await asyncio.sleep(0.5)
        if s["paused"]: continue
        try:
            await do_step(cid)
        except Exception as e:
            print("pump error:", e)
        await asyncio.sleep(DELAY)

async def handle(msg):
    cid, text = msg["chat"]["id"], msg.get("text", "")
    cmd = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
    if cmd in ("/start", "/help"): return await say(cid, HELP)
    if cmd not in ("/new", "/pause", "/next", "/roles", "/players"): return
    if OWNER and str(msg.get("from", {}).get("id")) != OWNER:
        return await say(cid, "Керувати грою може лише власник бота.")
    s = chats.get(cid)
    if cmd == "/new":
        reveal = True  # ролі та нічні дії видно ЗАВЖДИ
        if s and s.get("task"): s["task"].cancel()
        s = chats[cid] = dict(game=Game(), paused=False, reveal=reveal,
                              sent=0, lock=asyncio.Lock())
        s["task"] = asyncio.create_task(pump(cid))
        return await say(cid, "Нова гра. Ролі роздано, ніч наближається.")
    if not s: return await say(cid, "Спершу /new")
    if cmd == "/pause":
        s["paused"] = not s["paused"]; await say(cid, "⏸ Пауза" if s["paused"] else "▶️ Продовжуємо")
    elif cmd == "/next": await do_step(cid)
    elif cmd == "/roles":
        s["reveal"] = not s["reveal"]; await say(cid, "Ролі й нічні дії: " + ("видно" if s["reveal"] else "приховано"))
    elif cmd == "/players":
        g = s["game"]; show = s["reveal"] or g.winner
        await say(cid, f"Живі: {len(g.alive)} з 7\n" + "\n".join(
            ("✅ " if n in g.alive else "☠️ ") + n + (f" — {g.role[n]}" if show or n not in g.alive else "")
            for n in ORDER))

async def on_update(u):
    m = u.get("message")
    if m and m.get("text"):
        try: await handle(m)
        except Exception as e: print("tg error:", e)

async def run():
    global client
    if not TOKEN: return
    import httpx
    client = httpx.AsyncClient()
    url = os.getenv("RENDER_EXTERNAL_URL") or os.getenv("PUBLIC_URL")
    if url:
        await call("setWebhook", url=f"{url}/tg/{SECRET}", allowed_updates=["message"])
        return
    await call("deleteWebhook"); offset = 0
    while True:
        try:
            d = await call("getUpdates", offset=offset, timeout=30, allowed_updates=["message"])
            for u in d.get("result", []):
                offset = u["update_id"] + 1; await on_update(u)
        except Exception as e:
            print("tg poll:", e); await asyncio.sleep(5)
