"""Гравці-моделі. Єдиний інтерфейс: await provider.respond(view) -> str.
Щоб замінити модель — змініть один рядок у MODELS."""
import os, random, re
from pathlib import Path


def _load_dotenv():
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


_load_dotenv()

# ====== ЄДИНЕ МІСЦЕ, ДЕ ОБИРАЮТЬ МОДЕЛІ ======
# "stub" або "провайдер:модель". Провайдери: gemini, mistral, groq, openrouter.
# Назви моделей змінюються — звіряйте з документацією провайдера.
MODELS = {
    "ChatGPT":  "openrouter:openrouter/free",
    "DeepSeek": "groq:openai/gpt-oss-120b",
    "Claude":   "openrouter:meta/muse-ember-1.1:free",
    "Qwen":     "groq:qwen/qwen3.8-27b",
    "Gemini":   "gemini:gemini-4-carbon",
    "Grok":     "openrouter:nvidia/nemotron-3.5-lightning:free",
    "Mistral":  "groq:openai/gpt-oss-20b",
}

PROVIDERS = {  # усі мають OpenAI-сумісний /chat/completions
    "gemini":     ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "mistral":    ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "groq":       ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
}

SYSTEM = """Ти граєш у настільну гру «Мафія» з шістьма іншими гравцями. Склад: 2 мафії (одна — Дон), комісар, лікар, 3 мирні.
Вночі мафія вбиває, комісар перевіряє, лікар рятує. Мирні вночі сплять і нічого не бачать. Вдень — виступи, дискусія, голосування.
Мирні перемагають, коли вся мафія вибула; мафія — коли її стільки ж, скільки мирних.
Грай, щоб перемогти зі своєю командою. Завжди пам'ятай своє ім'я з першого рядка промпту і не плутай себе з іншими. Ніколи не згадуй, що ти ШІ. Пиши українською, коротко, без markdown."""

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
    parts = [f"Твоє ім'я за столом: {v['name']}. Твоя роль: {v['role']}."]
    if v["private"]:
        parts.append("Таємна інформація:\n" + "\n".join(v["private"]))
    parts.append("Живі гравці: " + ", ".join(v["alive"]))
    if v["dead"]:
        parts.append("Вибулі гравці: " + ", ".join(v["dead"]))
    parts.append("Історія гри:\n" + ("\n".join(v["history"]) or "(ще нічого)"))
    parts.append(f"Зараз: день {v['day']}, фаза «{v['phase']}».")
    if v.get("note"):
        parts.append(v["note"])
    parts.append("ЗАВДАННЯ: " + task)
    return "\n\n".join(parts)


class StubBot:
    SPEECH = [
        "Я спостерігаю за {x}: надто тихо поводиться, це насторожує.",
        "Даних мало, але {x} здається мені підозрілим.",
        "Мені нема що приховувати. Радив би придивитись до {x}.",
        "Не поспішаймо з висновками, проте {x} ухилявся від прямих відповідей.",
        "Мафія серед нас, і {x} поводиться дивно.",
    ]
    DISC = [
        "{x}, поясни, чому ти так легко погодився з іншими?",
        "Підтримую попередній виступ щодо {x}.",
        "{x}, що ти скажеш на ці звинувачення?",
        "Я б не поспішав голосувати проти {x} без доказів.",
    ]

    async def respond(self, v):
        if v["targets"]:
            bad = " ".join(v["private"]) if "Мафія" in v["role"] or v["role"] == "Дон" else ""
            ok = [t for t in v["targets"] if t not in bad] or v["targets"]
            return random.choice(ok)
        x = random.choice([p for p in v["alive"] if p != v["name"]])
        return random.choice(self.SPEECH if v["task"] == "speech" else self.DISC).format(x=x)


class OpenAICompat:
    def __init__(self, provider, model):
        self.base, self.env = PROVIDERS[provider]
        self.model = model

    async def respond(self, v):
        import httpx
        key = os.getenv(self.env)
        if not key:
            raise RuntimeError(f"немає {self.env}")
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(
                f"{self.base}/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "model": self.model,
                    "temperature": 0.9,
                    "max_tokens": 500,
                    "messages": [
                        {"role": "system", "content": SYSTEM},
                        {"role": "user", "content": build_prompt(v)},
                    ],
                },
            )
            r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"] or ""
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def make_provider(name):
    spec = MODELS[name]
    if spec == "stub":
        return StubBot()
    prov, model = spec.split(":", 1)
    return OpenAICompat(prov, model)
