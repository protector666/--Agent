"""双模式天气服务（Hybrid Weather Service）：

支持三种模式（通过 .env 的 WEATHER_MODE 控制）：
- live : 仅调用免费免 API Key 的 Open-Meteo 实时天气接口（广州未来 16 天逐日预报），失败时明确报错
- mock : 仅使用本地确定性气象快照 data/weather.json（用于评估与消融实验，保证 100% 可复现）
- auto : 交互演示默认模式——优先查询 Open-Meteo 实时天气（含 TTL 缓存）；
         若日期在本地基准快照内且实时接口不可达/超出窗口，显式标注 source=local_mock_benchmark 与 is_simulated=true，
         绝不静默伪造实时数据。
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any

from config import DATA_DIR, WEATHER_CACHE_FILE, WEATHER_CACHE_TTL_MIN, WEATHER_MODE

# 广州市中心经纬度（用于 Open-Meteo 查询）
GZ_LAT = 23.1291
GZ_LON = 113.2644
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

# WMO 天气码中文映射与是否适宜户外
WMO_MAP: dict[int, tuple[str, bool, str]] = {
    0: ("晴", True, "日照充足，适合户外公园与老街步行，注意防晒补水。"),
    1: ("晴间多云", True, "天气舒适，全天适合室内外结合游览。"),
    2: ("多云", True, "体感较舒适，适合城市漫步与户外景点。"),
    3: ("阴", True, "云量较多，适合老街漫步与观景，建议随身备伞。"),
    45: ("雾", True, "能见度一般，高空观景台或登山视野可能受限。"),
    48: ("冻雾", True, "能见度较低，注意保暖与出行安全。"),
    51: ("毛毛雨", True, "有轻微小雨，建议携带雨伞并优先安排室内外结合路线。"),
    53: ("小雨", True, "有持续小雨，建议随身备伞并穿防滑鞋。"),
    55: ("中雨", False, "降水较明显，建议减少露天停留，优先安排博物馆与室内商圈。"),
    61: ("小雨", True, "短时小雨，建议备伞，户外步行留意路面湿滑。"),
    63: ("中雨", False, "全天雨势偏大，建议将核心户外景点替换为室内场馆。"),
    65: ("大雨", False, "强降水天气，不适合登山或户外长距离步行，请改排全室内方案。"),
    80: ("阵雨", True, "局部短时阵雨，建议备伞并安排就近室内备选点。"),
    81: ("强阵雨", False, "阵性降水较强，不适合露天游览，优先切换室内行程。"),
    82: ("暴雨", False, "强暴雨预警，取消户外公园、登山与游船，请全部替换为室内场所。"),
    95: ("雷阵雨", False, "伴有雷电风险，请避开登山、江边及珠江夜游等户外活动。"),
    96: ("雷阵雨伴冰雹", False, "强对流恶劣天气，严禁安排户外核心行程。"),
    99: ("强雷暴伴冰雹", False, "极端恶劣天气，请全天在安全室内场所活动。"),
}

_MOCK_RAW = json.loads((DATA_DIR / "weather.json").read_text(encoding="utf-8"))
MOCK_WEATHER_MAP: dict[str, dict[str, Any]] = _MOCK_RAW["forecasts"]


def _weekday_en(date_str: str) -> str:
    return WEEKDAYS[datetime.strptime(date_str, "%Y-%m-%d").weekday()]


def _load_live_cache() -> dict[str, Any] | None:
    if not WEATHER_CACHE_FILE.exists():
        return None
    try:
        cached = json.loads(WEATHER_CACHE_FILE.read_text(encoding="utf-8"))
        age_sec = time.time() - float(cached.get("fetched_epoch", 0))
        if age_sec <= WEATHER_CACHE_TTL_MIN * 60:
            return cached
    except Exception:
        return None
    return None


def fetch_open_meteo_forecasts(force_refresh: bool = False) -> dict[str, Any]:
    """拉取 Open-Meteo 广州未来 16 天逐日天气（免 API Key，带本地 TTL 缓存）。"""
    if not force_refresh:
        cached = _load_live_cache()
        if cached and cached.get("forecasts"):
            return cached

    params = urllib.parse.urlencode(
        {
            "latitude": GZ_LAT,
            "longitude": GZ_LON,
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "forecast_days": 16,
            "timezone": "Asia/Shanghai",
        }
    )
    url = f"https://api.open-meteo.com/v1/forecast?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "GuangzhouTravelAgent/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    daily = raw.get("daily", {})
    dates = daily.get("time", [])
    codes = daily.get("weather_code", [])
    t_max = daily.get("temperature_2m_max", [])
    t_min = daily.get("temperature_2m_min", [])
    probs = daily.get("precipitation_probability_max", [])

    forecasts: dict[str, dict[str, Any]] = {}
    for i, d in enumerate(dates):
        code = int(codes[i]) if i < len(codes) and codes[i] is not None else 2
        prob_pct = float(probs[i]) if i < len(probs) and probs[i] is not None else 0.0
        cond, outdoor_ok, adv = WMO_MAP.get(code, (f"多云/WMO-{code}", True, "天气一般，建议根据实时情况调整。"))
        # 高降水概率兜底保护
        if prob_pct >= 80 and outdoor_ok:
            outdoor_ok = False
            adv = f"降水概率高达 {int(prob_pct)}%，建议优先安排室内场馆或准备室内备选方案。"
        forecasts[d] = {
            "weekday": _weekday_en(d),
            "condition": cond,
            "weather_code": code,
            "temp_min_c": round(float(t_min[i]), 1) if i < len(t_min) and t_min[i] is not None else None,
            "temp_max_c": round(float(t_max[i]), 1) if i < len(t_max) and t_max[i] is not None else None,
            "rain_prob": round(prob_pct / 100.0, 2),
            "outdoor_suitable": outdoor_ok,
            "advisory": adv,
        }

    payload = {
        "source": "open_meteo_live",
        "is_simulated": False,
        "fetched_epoch": time.time(),
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "forecasts": forecasts,
    }
    try:
        WEATHER_CACHE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return payload


def resolve_weather(date_key: str, mode: str | None = None) -> dict[str, Any]:
    """按指定模式解析某日天气，明确标注数据来源与是否模拟。"""
    active_mode = (mode or WEATHER_MODE or "auto").strip().lower()

    if active_mode == "mock":
        info = MOCK_WEATHER_MAP.get(date_key)
        if not info:
            return {
                "error": f"本地基准气象快照不包含日期 '{date_key}'（仅覆盖 {min(MOCK_WEATHER_MAP)} 至 {max(MOCK_WEATHER_MAP)}）。",
                "source": "local_mock_benchmark",
                "is_simulated": True,
                "available_dates": sorted(MOCK_WEATHER_MAP.keys()),
            }
        return {
            "date": date_key,
            **info,
            "source": "local_mock_benchmark",
            "is_simulated": True,
        }

    # live 或 auto 模式优先尝试 Open-Meteo
    live_error: str | None = None
    live_range: str = ""
    try:
        live_data = fetch_open_meteo_forecasts()
        fmap = live_data.get("forecasts", {})
        if date_key in fmap:
            return {
                "date": date_key,
                **fmap[date_key],
                "source": "open_meteo_live",
                "is_simulated": False,
                "fetched_at": live_data.get("fetched_at"),
            }
        if fmap:
            live_range = f"{min(fmap)} 至 {max(fmap)}"
        live_error = f"日期 '{date_key}' 超出 Open-Meteo 实时预报窗口（当前支持 {live_range}）。"
    except Exception as exc:
        live_error = f"Open-Meteo 实时天气接口请求失败：{exc}"

    if active_mode == "live":
        return {
            "error": live_error or "无法获取实时天气。",
            "source": "open_meteo_live",
            "is_simulated": False,
        }

    # auto 模式：仅当该日期在本地基准库中存在时，显式标注回退（绝不冒充实时数据）
    mock_info = MOCK_WEATHER_MAP.get(date_key)
    if mock_info:
        return {
            "date": date_key,
            **mock_info,
            "source": "local_mock_benchmark_fallback",
            "is_simulated": True,
            "fallback_reason": live_error,
            "warning": "注意：该结果为本地模拟基准气象（非实时预报），仅用于演示或历史测试。",
        }

    return {
        "error": f"{live_error} 且本地基准快照也不包含该日期（快照范围：{min(MOCK_WEATHER_MAP)} 至 {max(MOCK_WEATHER_MAP)}）。",
        "source": "unavailable",
        "is_simulated": False,
    }
