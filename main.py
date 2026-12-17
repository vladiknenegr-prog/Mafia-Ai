import asyncio, os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from game import Game
import tg

BASE = Path(__file__).parent

def _float_env(name, default):
    try: return float(os.getenv(name, str(default)))
    except (ValueError, TypeError): return default

S = {"paused": False, "delay": _float_env("MAFIA_DELAY", 3)}
lock = asyncio.Lock()
game = Game()

async def autoplay():
    while True:
        await asyncio.sleep(0.5)
        if S["paused"] or game.winner: continue
        async with lock:
            try:
                await game.step()
            except Exception as e:
                print("autoplay error:", e)
        await asyncio.sleep(S["delay"])

@asynccontextmanager
async def lifespan(app):
    ts = [asyncio.create_task(autoplay()), asyncio.create_task(tg.run())]
    yield
    for t in ts:
        t.cancel()
        try: await t
        except asyncio.CancelledError: pass

app = FastAPI(lifespan=lifespan)
if (BASE / "static").exists():
    app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

@app.get("/")
def index():
    f = BASE / "static" / "index.html"
    return FileResponse(f) if f.exists() else {"ok": True, "bot": "Мафія для ШІ"}

@app.post("/tg/{secret}")
async def tg_hook(secret: str, update: dict):
    if tg.TOKEN and secret == tg.SECRET:
        asyncio.create_task(tg.on_update(update))
    return {"ok": True}

@app.get("/api/state")
def state(since: int = 0, reveal: int = 0):
    return {**game.snapshot(bool(reveal), since), "paused": S["paused"]}

@app.post("/api/new")
async def new():
    global game
    async with lock: game = Game()
    S["paused"] = False
    return {"ok": True}

@app.post("/api/pause")
def pause():
    S["paused"] = not S["paused"]; return {"paused": S["paused"]}

@app.post("/api/next")
async def nxt():
    async with lock:
        if not game.winner: await game.step()
    return {"ok": True}
