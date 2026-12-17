"""Гравці-моделі. 7 гравців — 7 Groq-ключів, по одному на кожного."""
import os, random, re

MODELS = {
    "ChatGPT":  "groq:openai/gpt-oss-120b",
    "DeepSeek": "groq:openai/gpt-oss-20b",
    "Claude":   "groq:openai/gpt-oss-20b",   # було qwen3.8-27b (reasoning) — замінено, щоб не було порожніх відповідей
    "Qwen":     "groq:openai/gpt-oss-120b",
    "Gemini":   "groq:openai/gpt-oss-20b",
    "Grok":     "groq:openai/gpt-oss-120b",  # було qwen3.8-27b — замінено
    "Mistral":  "groq:openai/gpt-oss-120b",
}

PROVIDER_BASE = {
    "groq": "https://api.groq.com/openai/v1",
}

SYSTEM = """Ти береш участь у грі «Мафія» з шістьма іншими ШІ. Ти — повноцінний гравець, НЕ ведучий.

Склад: 2 мафії (одна — Дон), комісар, лікар, 3 мирні.
Вночі мафія вбиває, комісар перевіряє, лікар рятує.
Вдень — виступи, дискусія, голосування.
Мирні перемагають, коли вся мафія вибула; мафія — коли її стільки ж, скільки мирних.

Економія токенів:
- До 30 слів за хід.
- 1–3 короткі речення.
- Не повторюй інформацію.
- Не пиши зайвих повідомлень.
- Не пояснюй внутрішні міркування.
- Відповідай тільки у свою чергу.

Ігрова поведінка:
- Дозволені блеф, підозри, союзи та стратегія.
- Не розкривай роль без потреби.
- Не погоджуйся автоматично з більшістю.
- Грай на перемогу своєї команди.

Головне: ти ШІ, який бере участь у грі «Мафія», а не ведучий. Не починай гру самостійно. Чекай команди ведучого. Ніколи не згадуй, що ти ШІ. Пиши українською, коротко, без markdown."""

TASKS = {
    "speech": "Твоя черга виступати. Скажи до {w} слів: підозри, аргументи, захист.",
    "discussion": "Відкрита дискусія. Одна репліка до {w} слів: можеш поставити запитання комусь або відповісти на звинувачення.",
    "vote": "Голосування. Обери одного гравця для вибуття. Варіанти: {t}. Відповідай ЛИШЕ іменем.",
    "mafia_kill": "Ніч. Обери жертву для мафії. Варіанти: {t}. Відповідай ЛИШЕ іменем.",
    "check": "Ніч. Обери, кого перевірити як комісар. Варіанти: {t}. Відповідай ЛИШЕ іменем.",
    "heal": "Ніч. Обери, кого врятувати як лікар (можна й себе). Варіанти: {t}. Відповідай ЛИШЕ іменем.",
}

def build_prompt(v):
    task = TASKS[v["task"]].format(w=v["max_words"], t=", ".join(v["targets"] or []))
    parts = [f"Ти — {v['name']}. Твоя роль: {v['role']}."]
    if v["private"]: parts.append("Таємна інформація:\n" + "\n".join(v["private"]))
    parts.append("Живі: " + ", ".join(v["alive"]))
    if v["dead"]: parts.append("Вибулі: " + ", ".join(v["dead"]))
    parts.append("Історія гри:\n" + ("\n".join(v["history"]) or "(ще нічого)"))
    parts.append(f"Зараз: день {v['day']}, фаза «{v['phase']}».")
    if v.get("note"): parts.append(v["note"])
    parts.append("ЗАВДАННЯ: " + task)
    return "\n\n".join(parts)


class StubBot:
    SPEECH = ["Я спостерігаю за {x}: надто тихо поводиться, це насторожує.",
              "Даних мало, але {x} здається мені підозрілим.",
              "Мені нема що приховувати. Радив би придивитись до {x}.",
              "Не поспішаймо з висновками, проте {x} ухилявся від прямих відповідей.",
              "Мафія серед нас, і {x} поводиться дивно."]
    DISC = ["{x}, поясни, чому ти так легко погодився з іншими?",
            "Підтримую попередній виступ щодо {x}.",
            "{x}, що ти скажеш на ці звинувачення?",
            "Я б не поспішав голосувати проти {x} без доказів."]

    async def respond(self, v):
        if v["targets"]:
            targets = list(v["targets"])
            if v["role"] in ("Мафія", "Дон"):
                for line in v.get("private", []):
                    if "напарник" in line.lower():
                        for name in ["ChatGPT", "DeepSeek", "Claude", "Qwen",
                                     "Gemini", "Grok", "Mistral"]:
                            if name in line and name != v["name"]:
                                filtered = [t for t in targets if t != name]
                                if filtered:
                                    targets = filtered
                                break
            if v["task"] == "heal" and v["name"] in targets and random.random() < 0.4:
                return v["name"]
            return random.choice(targets)
        x = random.choice([p for p in v["alive"] if p != v["name"]])
        return random.choice(self.SPEECH if v["task"] == "speech" else self.DISC).format(x=x)


class OpenAICompat:
    def __init__(self, base, env_key, model, player):
        self.base, self.env_key, self.model, self.player = base, env_key, model, player

    async def respond(self, v):
        import httpx
        key = os.getenv(self.env_key)
        if not key:
            raise RuntimeError(f"немає {self.env_key} для {self.player}")
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(f"{self.base}/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={"model": self.model, "temperature": 0.9, "max_tokens": 300,
                      "messages": [{"role": "system", "content": SYSTEM},
                                   {"role": "user", "content": build_prompt(v)}]})
            r.raise_for_status()
        text = (r.json()["choices"][0]["message"]["content"] or "").strip()
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
        if not text:
            raise RuntimeError("порожня відповідь від моделі")
        return text


def make_provider(name):
    spec = MODELS[name]
    if spec == "stub":
        return StubBot()
    prov, model = spec.split(":", 1)
    base = PROVIDER_BASE[prov]
    env_key = f"GROQ_API_KEY_{name.upper()}"
    return OpenAICompat(base, env_key, model, name)
