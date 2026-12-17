"""Ведучий: уся логіка гри тут, моделі лише відповідають на запити."""
import random, uuid
from providers import make_provider, StubBot, MODELS

ORDER = ["ChatGPT", "DeepSeek", "Claude", "Qwen", "Gemini", "Grok", "Mistral"]
MAFIA, DON, SHERIFF, DOCTOR, CIV = "Мафія", "Дон", "Комісар", "Лікар", "Мирний"
MAF = {MAFIA, DON}
LEAKS = ["я лікар", "я комісар", "я мафія", "я дон", "я врятував", "я перевірив",
         "мій напарник", "моя роль", "я рятував", "я перевіряла", "я лікував"]


class Game:
    def __init__(self):
        roles = [MAFIA, DON, SHERIFF, DOCTOR, CIV, CIV, CIV]
        random.shuffle(roles)
        self.gid = uuid.uuid4().hex[:8]
        self.role = dict(zip(ORDER, roles))
        self.alive = set(ORDER)
        self.events, self.public = [], []
        self.private = {n: [] for n in ORDER}
        self.day, self.phase, self.winner, self.current = 0, "Підготовка", None, None
        self.checked = set()
        self.prov = {n: make_provider(n) for n in ORDER}
        self.stub = StubBot()
        team = [n for n in ORDER if self.role[n] in MAF]
        for n in team:
            o = [p for p in team if p != n][0]
            self.private[n].append(
                f"Твій напарник по мафії: {o} (роль: {self.role[o]}). "
                f"ЦЕ ТАЄМНА ІНФОРМАЦІЯ — НІКОЛИ не називай її публічно."
            )
        self.flow = self._flow()

    # ---------- допоміжне ----------
    def alive_list(self): return [n for n in ORDER if n in self.alive]
    def by_role(self, *roles): return [n for n in self.alive_list() if self.role[n] in roles]

    def emit(self, kind, text, who=None, secret=False, public=True):
        self.events.append(dict(id=len(self.events) + 1, day=self.day, phase=self.phase,
                                kind=kind, who=who, text=text, secret=secret))
        if public and not secret:
            self.public.append(f"{who + ': ' if who else ''}{text}")

    def _leak_filter(self, text):
        low = text.lower()
        if any(l in low for l in LEAKS):
            return "Я мирний, доказів не маю. Підозрюю тих, хто мовчить."
        return text

    async def ask(self, name, task, targets=None, words=60, note=None):
        self.current = name
        v = dict(name=name, role=self.role[name], private=list(self.private[name]),
                 phase=self.phase, day=self.day, task=task, alive=self.alive_list(),
                 dead=[f"{n} ({self.role[n]})" for n in ORDER if n not in self.alive],
                 history=self.public[-70:], targets=targets, max_words=words, note=note)
        try:
            text = await self.prov[name].respond(v)
        except Exception as e:
            self.emit("err", f"{name}: помилка ({type(e).__name__}: {e}), взято резервну відповідь.", public=False)
            text = await self.stub.respond(v)
        self.current = None
        text = " ".join(text.split())
        if targets:
            low = text.lower()
            hits = sorted((low.find(t.lower()), t) for t in targets if t.lower() in low)
            return hits[0][1] if hits else random.choice(targets)
        text = self._leak_filter(text)
        w = text.split()
        return " ".join(w[:words]) + ("…" if len(w) > words else "")

    def eliminate(self, name, how):
        self.alive.discard(name)
        self.emit("sys", f"{name} вибуває ({how}). Роль: {self.role[name]}.")

    def check_win(self):
        m = len(self.by_role(*MAF)); c = len(self.alive) - m
        if m == 0: self.winner = "Мирні"
        elif m >= c: self.winner = "Мафія"
        else: return False
        self.phase = "Кінець гри"
        self.emit("sys", f"Перемога: {self.winner}! Ролі: " +
                  ", ".join(f"{n} — {self.role[n]}" for n in ORDER))
        return True

    # ---------- перебіг гри ----------
    async def _flow(self):
        self.emit("sys", "Гра починається. Сім гравців сідають за стіл.")
        yield
        while True:
            self.day += 1
            # --- НІЧ ---
            self.phase = "Ніч"
            self.emit("sys", f"Настає ніч {self.day}. Місто засинає.")
            yield

            # ===== ЧАТ МАФІЇ =====
            targets = [n for n in self.alive_list() if self.role[n] not in MAF]
            mafia = sorted(self.by_role(*MAF), key=lambda n: self.role[n] == DON)
            kill = None

            if len(mafia) > 1 and targets:
                self.emit("night", f"🌑 Мафіозний чат: {', '.join(mafia)} обговорюють, кого вбити.", secret=True)
                yield
                proposals = []
                for m in mafia:
                    note = ("Це мафіозний чат. Запропонуй жертву та коротко поясни чому. "
                            f"Напарник: {', '.join(p for p in mafia if p != m)}.")
                    prop = await self.ask(m, "mafia_kill", targets, words=25, note=note)
                    proposals.append((m, prop))
                    self.emit("night", f"💬 {m}: пропонує вбити {prop}.", secret=True)
                    yield

                don = next((m for m in mafia if self.role[m] == DON), mafia[-1])
                props_text = "; ".join(f"{m} → {p}" for m, p in proposals if m != don)
                note = (f"Це мафіозний чат. Пропозиції напарників: {props_text or 'немає'}. "
                        "Обери остаточну жертву.")
                kill = await self.ask(don, "mafia_kill", targets, note=note)
                self.emit("night", f"☠️ Дон {don} вирішує: вбити {kill}.", secret=True)
                yield
            else:
                for m in mafia:
                    if not targets:
                        break
                    kill = await self.ask(m, "mafia_kill", targets)
                    self.emit("night", f"🌙 {m} ({self.role[m]}) обирає жертву: {kill}.", secret=True)
                    yield

            # ===== КОМІСАР =====
            sh = self.by_role(SHERIFF)
            if sh:
                s = sh[0]
                opts = [n for n in self.alive_list() if n != s and n not in self.checked] \
                    or [n for n in self.alive_list() if n != s]
                if opts:
                    t = await self.ask(s, "check", opts)
                    self.checked.add(t)
                    res = "МАФІЯ" if self.role[t] in MAF else "НЕ мафія"
                    self.private[s].append(f"Ніч {self.day}: ти перевірив {t} — {res}. ЦЕ ТАЄМНО.")
                    self.emit("night", f"🔎 Комісар {s} перевіряє {t}: {res}.", secret=True)
                    yield

            # ===== ЛІКАР =====
            dc = self.by_role(DOCTOR)
            saved = None
            if dc:
                saved = await self.ask(dc[0], "heal", self.alive_list())
                self.private[dc[0]].append(f"Ніч {self.day}: ти рятував {saved}. ЦЕ ТАЄМНО.")
                self.emit("night", f"🩺 Лікар {dc[0]} рятує {saved}.", secret=True)
                yield

            # --- РАНОК ---
            self.phase = "День"
            self.emit("sys", f"Настає день {self.day}.")
            if kill and kill != saved:
                self.eliminate(kill, "убитий вночі")
            else:
                self.emit("sys", "Цієї ночі ніхто не загинув.")
            yield
            if self.check_win(): return

            # --- ВИСТУПИ ---
            self.phase = "Виступи"
            for n in self.alive_list():
                t = await self.ask(n, "speech", words=60)
                self.emit("speech", t, who=n); yield

            # --- ДИСКУСІЯ ---
            self.phase = "Дискусія"
            for n in self.alive_list():
                t = await self.ask(n, "discussion", words=60)
                self.emit("discuss", t, who=n); yield

            # --- ГОЛОСУВАННЯ ---
            self.phase = "Голосування"
            cands = self.alive_list()
            out = None
            for rnd in (1, 2):
                votes = {}
                for n in self.alive_list():
                    opts = [c for c in cands if c != n]
                    if not opts:
                        continue
                    t = await self.ask(n, "vote", opts)
                    votes[t] = votes.get(t, 0) + 1
                    self.emit("vote", f"{n} голосує проти {t}.", who=n); yield
                if not votes:
                    break
                top = max(votes.values())
                leaders = [c for c in cands if votes.get(c, 0) == top]
                self.emit("sys", "Підсумок: " + ", ".join(f"{k} — {v}" for k, v in votes.items()) + ".")
                if len(leaders) == 1:
                    out = leaders[0]; break
                if rnd == 1:
                    cands = leaders
                    self.emit("sys", f"Нічия між: {', '.join(leaders)}. Переголосування.")
                else:
                    self.emit("sys", "Друга нічия: цього дня ніхто не вибуває.")
                yield
            if out: self.eliminate(out, "за рішенням голосування")
            yield
            if self.check_win(): return

    async def step(self):
        try: await self.flow.__anext__()
        except StopAsyncIteration: pass

    def snapshot(self, reveal, since):
        show = reveal or self.winner
        return dict(gid=self.gid, day=self.day, phase=self.phase, winner=self.winner,
                    current=self.current, alive_count=len(self.alive),
                    players=[dict(name=n, alive=n in self.alive, model=MODELS[n],
                                  role=self.role[n] if (show or n not in self.alive) else None)
                             for n in ORDER],
                    events=[e for e in self.events if e["id"] > since and (reveal or not e["secret"])])
