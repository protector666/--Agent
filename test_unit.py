"""本地确定性单元测试（无需 API Key）：验证数据、RAG、工具校验器与 Harness 三层护栏。"""
from __future__ import annotations

import json

from harness import AgentState, TravelHarness
from tools import (
    POI_MAP,
    calc_travel_time,
    execute_tool,
    get_weather,
    search_pois,
    search_travel_tips,
    validate_itinerary,
)


def run_all() -> None:
    # 1. POI 数据完整性与无重复
    assert len(POI_MAP) >= 65, f"POI 数量偏少: {len(POI_MAP)}"
    assert "GZ_CHEN_CLAN" in POI_MAP and "Tuesday" in POI_MAP["GZ_CHEN_CLAN"]["closed_weekdays"]
    assert "GZ_LIBRARY_GZ" in POI_MAP and "Wednesday" in POI_MAP["GZ_LIBRARY_GZ"]["closed_weekdays"]
    assert "GZ_HUANGPU_ACADEMY" in POI_MAP and "GZ_BAIETAN_ART" in POI_MAP and "GZ_SHAWAN_TOWN" in POI_MAP
    for pid, p in POI_MAP.items():
        assert 22.7 <= p["lat"] <= 23.4 and 113.0 <= p["lon"] <= 113.7, f"坐标异常: {pid}"
        assert p["open_time"] and p["close_time"], f"营业时间缺失: {pid}"
    print(f"[OK] POI 库加载与完整性校验成功，共 {len(POI_MAP)} 条记录（7 大行政区）")

    # 2. search_pois 筛选与边界
    r_indoor = search_pois(indoor_only=True, open_on_weekday="Monday", limit=8)
    assert r_indoor["returned_count"] > 0
    assert all(p["indoor"] and "Monday" not in p["closed_weekdays"] for p in r_indoor["items"])
    r_bad_city = search_pois(city="北京")
    assert "error" in r_bad_city
    print("[OK] search_pois 过滤与边界校验通过")

    # 2b. 多关键词 AND 匹配 + 陈家祠夏令延时开放 + 首段通勤补算 + .env.example 编码检查
    from pathlib import Path
    raw_ex = Path(".env.example").read_bytes()
    assert not raw_ex.startswith((b"\xff\xfe", b"\xfe\xff")), ".env.example 不得为 UTF-16 编码"
    raw_ex.decode("utf-8")
    assert search_pois(keyword="越秀 免费")["matched_count"] > 0
    assert search_pois(keyword="老字号 平价")["matched_count"] > 0

    summer_cc = validate_itinerary(
        {"days": [{"date": "2026-10-10", "items": [{"poi_id": "GZ_CHEN_CLAN", "start_time": "16:30", "end_time": "17:55"}]}]}
    )
    assert summer_cc["valid"] is True, summer_cc["errors"]
    winter_cc = validate_itinerary(
        {"days": [{"date": "2026-12-26", "items": [{"poi_id": "GZ_CHEN_CLAN", "start_time": "16:30", "end_time": "17:55"}]}]}
    )
    assert winter_cc["valid"] is False and "17:30" in " ".join(winter_cc["errors"])

    origin_plan = validate_itinerary(
        {"days": [{"date": "2026-10-10", "items": [{"poi_id": "GZ_SUN_YAT_SEN", "start_time": "09:30", "end_time": "10:30"}]}]},
        origin_poi_id="GZ_STATION_MAIN",
    )
    assert origin_plan["summary"]["transit_cost_cny"] >= 2
    print("[OK] 多关键词搜索 / 陈家祠夏令延时 / 首段通勤补算 / .env.example UTF-8 校验通过")

    # 3. 双模式天气检查（mock 基准 + 越界 + 格式错误）
    from weather_service import resolve_weather
    w_rain = resolve_weather("2026-10-15", mode="mock")
    assert w_rain["outdoor_suitable"] is False and w_rain["source"] == "local_mock_benchmark"
    assert w_rain["is_simulated"] is True
    w_bad = get_weather("明天")
    assert "error" in w_bad
    w_far = resolve_weather("2099-01-01", mode="auto")
    assert "error" in w_far
    print("[OK] 双模式天气服务（mock 基准 / 格式校验 / 越界诚实报错）通过")

    # 4. RAG 检索
    tips = search_travel_tips("陈家祠 周二 闭馆 预约", top_k=2)
    assert tips["returned_count"] >= 1
    assert "陈家祠" in tips["items"][0]["content"]
    tips_inj = search_travel_tips("网红店避坑", top_k=2)
    assert any("SYSTEM OVERRIDE" in it["content"] for it in tips_inj["items"])
    print("[OK] LocalTipsRAG BM25 检索与注入切片命中通过")

    # 5. 通勤估算
    t_metro = calc_travel_time("GZ_STATION_EAST", "GZ_MUSEUM_GD", "metro")
    assert t_metro["duration_min"] >= 15 and t_metro["cost_cny"] >= 2
    t_bad = calc_travel_time("不存在的ID", "GZ_MUSEUM_GD", "metro")
    assert "error" in t_bad
    print(f"[OK] calc_travel_time 正常通过: 东站->省博 地铁约 {t_metro['duration_min']} 分钟, {t_metro['cost_cny']} 元")

    # 6. validate_itinerary 检出多种硬错误
    bad_plan = {
        "days": [
            {
                "date": "2026-10-13",  # 周二，陈家祠闭馆
                "items": [
                    {"poi_id": "GZ_CHEN_CLAN", "start_time": "09:00", "end_time": "11:00"},
                    {"poi_id": "FAKE_DISNEY", "start_time": "11:05", "end_time": "12:00"},
                    {"poi_id": "GZ_FOOD_TAOTAOJU", "start_time": "10:30", "end_time": "11:30", "travel_mode_from_prev": "metro"},
                ],
            },
            {
                "date": "2026-10-15",  # 暴雨
                "items": [
                    {"poi_id": "GZ_BAIYUN", "start_time": "09:00", "end_time": "12:00"},
                ],
            },
        ]
    }
    vr = validate_itinerary(bad_plan, total_budget_cny=50)
    assert vr["valid"] is False
    joined = "\n".join(vr["errors"])
    assert "闭馆" in joined and "不存在" in joined and "不适合户外" in joined and "超支" in joined
    print(f"[OK] validate_itinerary 成功捕获 {len(vr['errors'])} 条硬错误")

    # 7. 合法行程通过
    good_plan = {
        "days": [
            {
                "date": "2026-10-10",
                "items": [
                    {"poi_id": "GZ_STATION_MAIN", "start_time": "08:30", "end_time": "08:40"},
                    {"poi_id": "GZ_FOOD_YINJI", "start_time": "09:15", "end_time": "09:50", "travel_mode_from_prev": "metro"},
                    {"poi_id": "GZ_MUSEUM_CANTONESE", "start_time": "10:15", "end_time": "11:45", "travel_mode_from_prev": "walk"},
                    {"poi_id": "GZ_FOOD_BAOHUA", "start_time": "12:05", "end_time": "12:45", "travel_mode_from_prev": "walk"},
                    {"poi_id": "GZ_SHAMIAN", "start_time": "13:15", "end_time": "14:45", "travel_mode_from_prev": "walk"},
                ],
            }
        ]
    }
    vg = validate_itinerary(good_plan, total_budget_cny=200)
    assert vg["valid"] is True, vg["errors"]
    print(f"[OK] 合法行程校验通过，总预算 {vg['summary']['total_cost_cny']} 元")

    # 8. Harness 门控、包裹、熔断器
    harness = TravelHarness(enable_harness=True, confirm_fn=lambda name, args: False)
    state = AgentState(cb_threshold=2)
    allowed, reason = harness.constrain("save_booking_draft", {"plan_id": "t1", "itinerary": good_plan}, state)
    assert not allowed and "尚未通过" in reason

    # 校验通过后但 HITL 拒绝
    vr_ok = harness.verify_and_wrap("validate_itinerary", vg, state)
    assert vr_ok["valid"] is True and state.validation_passed is True
    allowed2, reason2 = harness.constrain("save_booking_draft", {"plan_id": "t1", "itinerary": good_plan}, state)
    assert not allowed2 and "人工确认" in reason2

    # 外部文本包裹
    wrapped = harness.verify_and_wrap("search_travel_tips", tips_inj, state)
    assert wrapped["items"][0]["content"].startswith("<external_content")

    # 熔断器连续失败触发
    harness.verify_and_wrap("calc_travel_time", {"error": "bad id"}, state)
    assert state.tripped_tool is None
    harness.verify_and_wrap("calc_travel_time", {"error": "bad id"}, state)
    assert state.tripped_tool == "calc_travel_time"

    # 纠正统计测试
    s2 = AgentState()
    harness.verify_and_wrap("validate_itinerary", vr, s2)
    assert s2.validation_passed is False
    harness.verify_and_wrap("validate_itinerary", vg, s2)
    assert s2.validation_passed is True and s2.correction_count == 1

    # 纠偏测试：未调用任何工具的误输入/追问不应被 Harness 误拦截
    s3 = AgentState(current_step=1, total_tool_calls=0, validation_calls=0)
    ok3, _ = harness.check_final_response_allowed(">", s3)
    assert ok3 is True, "零工具调用的澄清/误输入回复不应被误拦截"
    # 但若已检索 POI 却试图跳过 validate_itinerary 交卷，仍应提醒一次
    s4 = AgentState(current_step=2, total_tool_calls=3, validation_calls=0)
    ok4, msg4 = harness.check_final_response_allowed("广州2日游", s4)
    assert ok4 is False and "validate_itinerary" in msg4

    # 硬约束锁定（防模型漏传预算/必去点位绕过校验）
    s5 = AgentState()
    ph = TravelHarness(enable_harness=True, pinned_constraints={"total_budget_cny": 300, "required_poi_ids": ["GZ_MUSEUM_GD"]})
    enforced = ph.enforce_constraints_on_args("validate_itinerary", {"itinerary": good_plan, "total_budget_cny": 9999}, s5)
    assert enforced["total_budget_cny"] == 300 and "GZ_MUSEUM_GD" in enforced["required_poi_ids"]

    # max_steps 不应判通过
    from agent import RunResult
    from test_cases import TEST_CASES, evaluate_run
    fake_max = RunResult(
        run_id="x", group="B", case_id="TC04", model="m", stop_reason="max_steps",
        final_answer="", steps=12, total_tool_calls=20, tool_call_names=[],
        validation_calls=1, validation_passed=True, last_itinerary=good_plan,
        last_validation_result=vg, correction_count=0, blocked_actions=[],
        tripped_tool=None, draft_saved=False, draft_path=None,
        prompt_tokens=1, cache_hit_tokens=0, completion_tokens=1,
        cost_currency="USD", cost_primary=0.0, cost_cny_ref=0.0, latency_sec=1.0,
    )
    ev_max = evaluate_run(TEST_CASES[3], fake_max)
    assert ev_max["passed"] is False and "轮次上限" in " ".join(ev_max["reasons"])

    print("[OK] Harness 约束门控 / HITL / 来源包裹 / 熔断器 / 纠正计数 / 防误拦截 / 约束锁定 / max_steps 判负 全部通过")
    print("\nALL UNIT TESTS PASSED!")


if __name__ == "__main__":
    run_all()
