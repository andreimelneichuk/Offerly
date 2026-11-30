"""Каталог провайдеров LLM, моделей по умолчанию и констант протоколов."""
import os

from src.core.paths import get_bundle_dir


UNIFIED_PROVIDERS = {
    "gemini": {
        "id": "gemini",
        "name": "🔵 Google Gemini API",
        "icon": "✨",
        "protocol": "gemini",
        "base_url": "https://generativelanguage.googleapis.com",
        "default_model": "gemini-3.6-flash",
        "is_free": True,
        "models": [
            {"id": "gemini-3.6-flash", "name": "gemini-3.6-flash (Рекомендуемая, актуальная)", "is_free": True, "is_default": True, "context_window": 1000000},
            {"id": "gemini-2.5-flash", "name": "gemini-2.5-flash", "is_free": True, "context_window": 1000000},
            {"id": "gemini-2.0-flash", "name": "gemini-2.0-flash", "is_free": True, "context_window": 1000000},
            {"id": "gemini-3.5-flash", "name": "gemini-3.5-flash", "is_free": True, "context_window": 1000000},
            {"id": "gemini-flash-latest", "name": "gemini-flash-latest", "is_free": True, "context_window": 1000000},
            {"id": "gemini-3.1-pro-preview", "name": "gemini-3.1-pro-preview", "is_free": True, "context_window": 2000000}
        ],
        "get_key_url": "https://aistudio.google.com/app/apikey",
        "key_prefix_hint": "AIzaSy...",
        "description": "Мультимодальные модели Google Gemini с длинным контекстом для детального анализа резюме.",
        "badge": "Gemini Flash"
    },
    "mistral": {
        "id": "mistral",
        "name": "🟠 Mistral AI",
        "icon": "🌊",
        "protocol": "mistral",
        "base_url": "https://api.mistral.ai/v1",
        "default_model": "ministral-8b-latest",
        "is_free": True,
        "models": [
            {"id": "ministral-8b-latest", "name": "ministral-8b-latest (8B, быстрая и точная)", "is_free": True, "is_default": True, "context_window": 128000},
            {"id": "open-mistral-nemo", "name": "open-mistral-nemo (12B)", "is_free": True, "context_window": 128000},
            {"id": "ministral-3b-latest", "name": "ministral-3b-latest (3B)", "is_free": True, "context_window": 128000},
            {"id": "codestral-latest", "name": "codestral-latest (IT и код)", "is_free": False, "context_window": 256000},
            {"id": "mistral-small-latest", "name": "mistral-small-latest", "is_free": False, "context_window": 128000},
            {"id": "mistral-large-latest", "name": "mistral-large-latest (Макс. качество)", "is_free": False, "context_window": 128000}
        ],
        "get_key_url": "https://console.mistral.ai/api-keys/",
        "key_prefix_hint": "mistral_...",
        "description": "Европейский провайдер моделей Mistral для анализа стека и генерации писем.",
        "badge": "Mistral AI"
    },
    "groq": {
        "id": "groq",
        "name": "⚡ Groq",
        "icon": "⚡",
        "protocol": "openai",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "qwen/qwen3.8-27b",
        "is_free": True,
        "models": [
            {"id": "qwen/qwen3.8-27b", "name": "qwen3.8-27b (Рекомендуемая)", "is_free": True, "is_default": True, "context_window": 131072},
            {"id": "openai/gpt-oss-120b", "name": "gpt-oss-120b (120B, рассуждающая)", "is_free": True, "context_window": 131072},
            {"id": "openai/gpt-oss-20b", "name": "gpt-oss-20b (быстрая)", "is_free": True, "context_window": 131072}
        ],
        "get_key_url": "https://console.groq.com/keys",
        "key_prefix_hint": "gsk_...",
        "description": "Сверхбыстрый LPU-инференс открытых моделей (Qwen, GPT-OSS) с мгновенным откликом.",
        "badge": "Groq LPU"
    },
    "openrouter": {
        "id": "openrouter",
        "name": "🌐 OpenRouter",
        "icon": "🌐",
        "protocol": "openai",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "openrouter/free",
        "is_free": True,
        "models": [
            {"id": "openrouter/free", "name": "Free Models Router (Авто-выбор)", "is_free": True, "is_default": True, "context_window": 200000},
            {"id": "nvidia/nemotron-3-super-120b-a12b:free", "name": "NVIDIA Nemotron 3 Super 120B", "is_free": True, "context_window": 262144},
            {"id": "minimax/minimax-m2.7:free", "name": "MiniMax M2.7", "is_free": True, "context_window": 196608},
            {"id": "minimax/minimax-m3:free", "name": "MiniMax M3", "is_free": True, "context_window": 1048576},
            {"id": "google/gemma-4-31b-it:free", "name": "Google Gemma 4 31B", "is_free": True, "context_window": 262144},
            {"id": "liquid/lfm-2.5-2.6b:free", "name": "LiquidAI LFM 2.5 2.6B", "is_free": True, "context_window": 65536},
            {"id": "cohere/north-mini-code:free", "name": "Cohere North Mini Code", "is_free": True, "context_window": 256000}
        ],
        "get_key_url": "https://openrouter.ai/keys",
        "key_prefix_hint": "sk-or-v1-...",
        "description": "Единый API-шлюз ко множеству нейросетей с автоматической маршрутизацией моделей.",
        "badge": "OpenRouter"
    },
    "cerebras": {
        "id": "cerebras",
        "name": "🧠 Cerebras Cloud",
        "icon": "🧠",
        "protocol": "openai",
        "base_url": "https://api.cerebras.ai/v1",
        "default_model": "qwen-3.8-27b",
        "is_free": True,
        "models": [
            {"id": "qwen-3.8-27b", "name": "qwen-3.8-27b (Рекомендуемая)", "is_free": True, "is_default": True, "context_window": 65536},
            {"id": "gpt-oss-120b", "name": "gpt-oss-120b (120B, рассуждающая)", "is_free": True, "context_window": 131072}
        ],
        "get_key_url": "https://cloud.cerebras.ai/",
        "key_prefix_hint": "csk-...",
        "description": "Аппаратный инференс моделей Llama на специализированных чипах Wafer-Scale Engine.",
        "badge": "Cerebras WSE"
    },
    "gigachat": {
        "id": "gigachat",
        "name": "🟢 GigaChat (Сбер)",
        "icon": "🟢",
        "protocol": "gigachat",
        "base_url": "https://api.giga.chat/v1",
        "default_model": "GigaChat-2-Pro",
        "is_free": True,
        "models": [
            {"id": "GigaChat-2-Pro", "name": "GigaChat-2-Pro (Рекомендуемая)", "is_free": True, "is_default": True, "context_window": 131072},
            {"id": "GigaChat-2-Max", "name": "GigaChat-2-Max (Макс. качество)", "is_free": True, "context_window": 131072},
            {"id": "GigaChat-2", "name": "GigaChat-2 Lite (быстрая, самая большая квота)", "is_free": True, "context_window": 131072},
            {"id": "GigaChat-3-Ultra", "name": "GigaChat-3-Ultra", "is_free": True, "context_window": 131072}
        ],
        "get_key_url": "https://developers.sber.ru/studio/workspaces",
        "key_prefix_hint": "Authorization key (Base64)",
        "description": "Российские модели Сбера с родным русским языком. Freemium для физлиц, работает без VPN.",
        "badge": "GigaChat"
    },
    "custom": {
        "id": "custom",
        "name": "🛠️ Пользовательский OpenAI / Ollama",
        "icon": "🛠️",
        "protocol": "openai",
        "base_url": "http://localhost:11434/v1",
        "default_model": "llama3.2",
        "is_free": True,
        "models": [
            {"id": "llama3.2", "name": "llama3.2 (локальная)", "is_free": True, "is_default": True, "context_window": 128000},
            {"id": "qwen2.5:14b", "name": "qwen2.5:14b (локальная)", "is_free": True, "context_window": 32768},
            {"id": "gpt-4o-mini", "name": "gpt-4o-mini", "is_free": False, "context_window": 128000}
        ],
        "get_key_url": "https://platform.openai.com/api-keys",
        "key_prefix_hint": "sk-...",
        "description": "Любой совместимый с OpenAI API сервер (локальный Ollama, LM Studio, vLLM или прокси).",
        "badge": "Custom API"
    }
}

PROTOCOL_DEFAULT_MODELS = {"gemini": "gemini-2.5-flash", "mistral": "open-mistral-nemo", "openai": "llama-3.3-70b-versatile",
                           "gigachat": "GigaChat-2-Pro"}

# GigaChat авторизуется в два шага: Authorization key обменивается на Access token, который живёт 30 минут
GIGACHAT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
GIGACHAT_SCOPE = "GIGACHAT_API_PERS"
# Серверы GigaChat подписаны НУЦ Минцифры, которого нет в стандартном наборе сертификатов.
# Ему доверяют только запросы к GigaChat, остальные провайдеры проверяются как обычно.
GIGACHAT_CA_BUNDLE = os.path.join(get_bundle_dir(), "assets", "certs", "russian_trusted_root_ca.pem")
OPENROUTER_HEADERS = {"HTTP-Referer": "https://github.com/andreimelneichuk/hh_job_applier", "X-Title": "HH Job Applier"}

