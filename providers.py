"""Гравці-моделі. Кожен гравець має власний API-ключ у змінних середовища."""
import os, random, re

MODELS = {
    "ChatGPT":  "groq:openai/gpt-oss-120b",
    "DeepSeek": "groq:openai/gpt-oss-20b",
    "Claude":   "groq:qwen/qwen3.8-27b",
    "Qwen":     "cloudflare:@cf/openai/gpt-oss-20b",
    "Gemini":   "cloudflare:@cf/google/gemma-4-26b-a4b-it",
    "Grok":     "cloudflare:@cf/meta/llama-3.3-70b-instruct-fp8-fast",
    "Mistral":  "openrouter:openai/gpt-oss-20b:free",
}

PROVIDER_BASE = {
    "groq":       "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "nvidia":     "https://integrate.api.nvidia.com/v1",
    "mistral":    "https://api.mistral.ai/v1",
    "gemini":     "https://generativelanguage.googleapis.com/v1beta/openai",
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
                json={"model": self.model, "temperature": 0.9, "max_tokens": 500,
                      "messages": [{"role": "system", "content": SYSTEM},
                                   {"role": "user", "content": build_prompt(v)}]})
            r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"] or ""
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


class CloudflareAI:
    def __init__(self, model, player):
        self.model, self.player = model, player
        self.token_env = f"CLOUDFLARE_API_TOKEN_{player.upper()}"
        self.account_env = f"CLOUDFLARE_ACCOUNT_ID_{player.upper()}"

    async def respond(self, v):
        import httpx
        token = os.getenv(self.token_env) or os.getenv("CLOUDFLARE_API_TOKEN")
        account = os.getenv(self.account_env) or os.getenv("CLOUDFLARE_ACCOUNT_ID")
        if not token:
            raise RuntimeError(f"немає {self.token_env} для {self.player}")
        if not account:
            raise RuntimeError(f"немає {self.account_env} для {self.player}")
        base = f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1"
        async with httpx.AsyncClient(timeout=60) as c:
            r = await c.post(f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {token}"},
                json={"model": self.model, "temperature": 0.9, "max_tokens": 500,
                      "messages": [{"role": "system", "content": SYSTEM},
                                   {"role": "user", "content": build_prompt(v)}]})
            r.raise_for_status()
        text = r.json()["choices"][0]["message"]["content"] or ""
        return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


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
    env_key = f"{prov.upper()}_API_KEY_{name.upper()}"
    return OpenAICompat(base, env_key, model, name)

# --- DEBUG ---
print("ENV CHECK:", [k for k in os.environ if k.startswith(("CLOUDFLARE_", "GROQ_", "OPENROUTER_"))])
