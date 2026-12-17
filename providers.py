"""Гравці-моделі. Єдиний інтерфейс: await provider.respond(view) -> str.
Щоб замінити модель — змініть один рядок у MODELS."""
import os, random, re

MODELS = {
    "ChatGPT":  "groq:openai/gpt-oss-120b",
    "DeepSeek": "cloudflare:@cf/openai/gpt-oss-20b",
    "Claude":   "groq:qwen/qwen3.8-27b",
    "Qwen":     "cloudflare:@cf/qwen/qwen3.8-27b",
    "Gemini":   "groq:openai/gpt-oss-20b",
    "Grok":     "cloudflare:@cf/google/gemma-4-26b-a4b-it",
    "Mistral":  "cloudflare:@cf/meta/llama-3.3-70b-instruct-fp8-fast",
}

PROVIDERS = {
    "gemini":     ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "mistral":    ("https://api.mistral.ai/v1", "MISTRAL_API_KEY"),
    "groq":       ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
}

SYSTEM = """Ти граєш у настільну гру «Мафія» з шістьма іншими ШІ. Склад: 2 мафії (одна — Дон), комісар, лікар, 3 мирні.
Вночі мафія вбиває, комісар перевіряє, лікар рятує. Вдень — виступи, дискусія, голосування.
Мирні перемагають, коли вся мафія вибула; мафія — коли її стільки ж, скільки мирних.
Грай, щоб перемогти зі своєю командою. Ніколи не згадуй, що ти ШІ. Пиши українською, коротко, без markdown."""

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
            # Для мафії — не голосувати проти напарника
            if v["role"] in ("Мафія", "Дон"):
                partner = None
                for line in v.get("private", []):
                    if "напарник" in line.lower():
                        # витягуємо ім'я напарника
                        for name in ["ChatGPT", "DeepSeek", "Claude", "Qwen",
                                     "Gemini", "Grok", "Mistral"]:
                            if name in line and name != v["name"]:
                                partner = name; break
                if partner:
                    filtered = [t for t in targets if t != partner]
                    if filtered:
                        targets = filtered
            # Для лікаря — іноді лікувати себе
            if v["task"] == "heal" and v["name"] in targets and random.random() < 0.4:
                return v["name"]
            return random.choice(targets)
        x = random.choice([p for p in v["alive"] if p != v["name"]])
        return random.choice(self.SPEECH if v["task"] == "speech" else self.DISC).format(x=x)


class OpenAICompat:
    def __init__(self, base, env_key, model, player_name):
        self.base = base
        self.env_key = env_key
        self.model = model
        self.player_name = player_name

    async def respond(self, v):
        import httpx
        key = os.getenv(self.env_key)
        if not key:
            raise RuntimeError(f"немає {self.env_key} для {self.player_name}")
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(f"{self.base}/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json={"model": self.model, "temperature": 0.9, "max_tokens": 500,
                      "messages": [{"role": "system", "content": SYSTEM},
                                   {"role": "user", "content": build_prompt(v)}]})
            r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"] or ""
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


class CloudflareAI:
    def __init__(self, model, player_name):
        self.model = model
        self.player_name = player_name
        self.account = os.getenv("CLOUDFLARE_ACCOUNT_ID")
        self.token_env = f"CLOUDFLARE_API_TOKEN_{player_name.upper()}"

    async def respond(self, v):
        import httpx
        token = os.getenv(self.token_env) or os.getenv("CLOUDFLARE_API_TOKEN")
        if not token:
            raise RuntimeError(f"немає {self.token_env} для {self.player_name}")
        base = f"https://api.cloudflare.com/client/v4/accounts/{self.account}/ai/v1"
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {token}"},
                json={"model": self.model, "temperature": 0.9, "max_tokens": 500,
                      "messages": [{"role": "system", "content": SYSTEM},
                                   {"role": "user", "content": build_prompt(v)}]})
            r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"] or ""
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


PROVIDER_BASE = {
    "groq":       "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "nvidia":     "https://integrate.api.nvidia.com/v1",
    "mistral":    "https://api.mistral.ai/v1",
    "gemini":     "https://generativelanguage.googleapis.com/v1beta/openai",
}


def make_provider(name):
    spec = MODELS[name]
    if spec == "stub":
        return StubBot()
    prov, model = spec.split(":", 1)

    if prov == "cloudflare":
        return CloudflareAI(model, name)

    base = PROVIDER_BASE.get(prov)
    if not base:
        raise RuntimeError(f"невідомий провайдер: {prov}")

    # ключ на гравця: GROQ_API_KEY_CHATGPT; fallback на спільний GROQ_API_KEY
    env_key = f"{prov.upper()}_API_KEY_{name.upper()}"
    return OpenAICompat(base, env_key, model, name)
