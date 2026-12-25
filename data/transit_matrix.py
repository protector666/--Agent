"""基于球面距离（Haversine）与广州常见通行速度模型的确定性通勤耗时与费用估算器。"""
from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0

# 绕路系数与速度/计费模型（用于课程大作业的可复现本地环境）
MODE_PARAMS = {
    "walk": {
        "detour": 1.25,
        "speed_kmh": 4.2,
        "overhead_min": 2,
    },
    "metro": {
        "detour": 1.32,
        "speed_kmh": 30.0,
        "overhead_min": 14,  # 含进出站、安检与候车平均耗时
    },
    "taxi": {
        "detour": 1.35,
        "speed_kmh": 26.0,   # 市区综合车速（含红绿灯）
        "overhead_min": 6,   # 等车与上下客
    },
}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """计算两点经纬度之间的大圆距离（千米）。"""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def estimate_transit(
    origin: dict,
    destination: dict,
    mode: str = "metro",
) -> dict:
    """估算两个 POI 之间的通勤距离、耗时与参考费用（元）。"""
    if mode not in MODE_PARAMS:
        raise ValueError(f"不支持的出行方式 '{mode}'，仅支持: {', '.join(MODE_PARAMS)}")

    if origin["poi_id"] == destination["poi_id"]:
        return {
            "from_id": origin["poi_id"],
            "to_id": destination["poi_id"],
            "mode": mode,
            "distance_km": 0.0,
            "duration_min": 0,
            "cost_cny": 0,
            "note": "同一点位，无需通勤。",
        }

    straight_km = haversine_km(origin["lat"], origin["lon"], destination["lat"], destination["lon"])
    p = MODE_PARAMS[mode]
    road_km = straight_km * p["detour"]
    duration_min = max(5, round(road_km / p["speed_kmh"] * 60 + p["overhead_min"]))

    if mode == "walk":
        cost_cny = 0
        # 超过 3.5 km 时提醒步行耗时过长
        note = "步行距离较远，建议改乘地铁或打车。" if road_km > 3.5 else "适合步行。"
    elif mode == "metro":
        # 参考广州地铁按里程阶梯计价
        if road_km <= 4:
            cost_cny = 2
        elif road_km <= 12:
            cost_cny = 2 + math.ceil((road_km - 4) / 4)
        elif road_km <= 24:
            cost_cny = 4 + math.ceil((road_km - 12) / 6)
        else:
            cost_cny = 6 + math.ceil((road_km - 24) / 8)
        # 相邻 1km 内走地铁反而绕路，提示可步行
        note = "距离很近，步行可能更快。" if road_km < 1.0 else "含进出站与候车估算。"
    else:
        # 广州出租车参考：起步 12 元/3km，续程约 2.6 元/km
        cost_cny = 12 if road_km <= 3 else round(12 + (road_km - 3) * 2.6)
        note = "已含等车与市区拥堵综合估算。"

    return {
        "from_id": origin["poi_id"],
        "from_name": origin["name"],
        "to_id": destination["poi_id"],
        "to_name": destination["name"],
        "mode": mode,
        "distance_km": round(road_km, 2),
        "duration_min": int(duration_min),
        "cost_cny": int(cost_cny),
        "note": note,
    }
