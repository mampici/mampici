import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN")

# Optional: set this to your server ID to make slash commands appear
# instantly on that server (instead of up to an hour for global commands).
GUILD_ID = int(os.getenv("GUILD_ID")) if os.getenv("GUILD_ID") else None

# Names of roles allowed to use mod-only commands (case-insensitive match).
# Server Administrators can always use them too, regardless of role.
MOD_ROLE_NAMES = [
    name.strip().lower()
    for name in os.getenv("MOD_ROLE_NAMES", "Owner,Second Owner").split(",")
    if name.strip()
]

# --- AI Q&A (optional) ---
# The bot's ai.py is wired for OpenRouter (https://openrouter.ai — free tier, keys look like sk-or-v1-...).
# Any OpenRouter key in AI_API_KEY is detected automatically; set AI_PROVIDER to use something else.
# Presets: protocol, base URL, default model, how much remembered text to send per question, max answer tokens.
AI_PRESETS = {
    "openrouter": {
        "protocol": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o",
        "context_chars": 24_000,
        "max_tokens": 2_500,
    },
    "mistral": {
        "protocol": "openai",
        "base_url": "https://api.mistral.ai/v1",
        "model": "mistral-small-latest",
        "context_chars": 60_000,
        "max_tokens": 800,
    },
    # Groq's free tier only allows ~8,000 tokens per minute, so it gets a much smaller memory.
    "groq": {
        "protocol": "openai",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "openai/gpt-oss-20b",
        "context_chars": 12_000,
        "max_tokens": 1_500,
    },
    "anthropic": {
        "protocol": "anthropic",
        "base_url": "https://api.anthropic.com/v1",
        "model": "claude-haiku-5-5",
        "context_chars": 60_000,
        "max_tokens": 2_000,
    },
    # Any other OpenAI-compatible service: also set AI_BASE_URL and AI_MODEL.
    "openai": {
        "protocol": "openai",
        "base_url": None,
        "model": None,
        "context_chars": 40_000,
        "max_tokens": 1_000,
    },
}

AI_API_KEY = os.getenv("AI_API_KEY") or os.getenv("ANTHROPIC_API_KEY") or None
_default_provider = "anthropic" if (os.getenv("ANTHROPIC_API_KEY") and not os.getenv("AI_API_KEY")) else "mistral"
if AI_API_KEY and AI_API_KEY.startswith("sk-or-"):
    _default_provider = "openrouter"  # OpenRouter keys always start with sk-or-
AI_PROVIDER = (os.getenv("AI_PROVIDER") or _default_provider).strip().lower()
_preset = AI_PRESETS.get(AI_PROVIDER, AI_PRESETS["openai"])  # unknown names behave like the generic one
AI_PROTOCOL = _preset["protocol"]
AI_BASE_URL = os.getenv("AI_BASE_URL") or _preset["base_url"]
AI_MODEL = os.getenv("AI_MODEL") or _preset["model"]
AI_CONTEXT_CHARS = int(os.getenv("AI_CONTEXT_CHARS") or _preset["context_chars"])
AI_MAX_TOKENS = _preset["max_tokens"]

if not BOT_TOKEN:
    raise RuntimeError(
        "DISCORD_BOT_TOKEN is not set. Copy .env.example to .env and fill it in."
    )
