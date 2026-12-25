"""全局配置模块：从环境变量与 .env 读取 API 参数、天气模式、单价与 Harness 保护阈值。"""
from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"
DRAFTS_DIR = LOGS_DIR / "drafts"
FIGURES_DIR = BASE_DIR / "figures"

# 加载 .env（若存在）
load_dotenv(BASE_DIR / ".env")

# 确保输出目录存在
LOGS_DIR.mkdir(parents=True, exist_ok=True)
DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
FIGURES_DIR.mkdir(parents=True, exist_ok=True)

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "").strip()
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip()
DEEPSEEK_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-flash").strip()

# 天气数据源：auto（交互优先实时 Open-Meteo）/ live / mock（可复现基准）
WEATHER_MODE = os.getenv("WEATHER_MODE", "auto").strip().lower()
WEATHER_CACHE_TTL_MIN = int(os.getenv("WEATHER_CACHE_TTL_MIN", "30"))
WEATHER_CACHE_FILE = LOGS_DIR / "weather_cache.json"

PRICE_CURRENCY = os.getenv("PRICE_CURRENCY", "USD").strip().upper()
PRICE_INPUT_CACHE_MISS_PER_M = float(os.getenv("PRICE_INPUT_CACHE_MISS_PER_M", "0.15"))
PRICE_INPUT_CACHE_HIT_PER_M = float(os.getenv("PRICE_INPUT_CACHE_HIT_PER_M", "0.003"))
PRICE_OUTPUT_PER_M = float(os.getenv("PRICE_OUTPUT_PER_M", "0.60"))
USD_TO_CNY = float(os.getenv("USD_TO_CNY", "7.2"))

AGENT_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "12"))
AGENT_CIRCUIT_BREAKER_THRESHOLD = int(os.getenv("AGENT_CIRCUIT_BREAKER_THRESHOLD", "2"))
AGENT_TEMPERATURE = float(os.getenv("AGENT_TEMPERATURE", "0.2"))


def estimate_cost(
    prompt_tokens: int,
    completion_tokens: int,
    cache_hit_tokens: int = 0,
) -> dict[str, float | str]:
    """根据 token 用量估算 API 调用成本（区分缓存命中与未命中）。"""
    hit = max(0, min(cache_hit_tokens, prompt_tokens))
    miss = max(0, prompt_tokens - hit)
    cost = (
        hit / 1_000_000.0 * PRICE_INPUT_CACHE_HIT_PER_M
        + miss / 1_000_000.0 * PRICE_INPUT_CACHE_MISS_PER_M
        + completion_tokens / 1_000_000.0 * PRICE_OUTPUT_PER_M
    )
    cost_cny = cost * USD_TO_CNY if PRICE_CURRENCY == "USD" else cost
    return {
        "currency": PRICE_CURRENCY,
        "cache_hit_tokens": hit,
        "cache_miss_tokens": miss,
        "completion_tokens": completion_tokens,
        "cost_primary": round(cost, 6),
        "cost_cny_ref": round(cost_cny, 5),
    }
