"""Harness 可靠性治理层（对应教材第 1.2 节与第 2.4.7 节）：

包含：
- AgentState       : 运行状态追踪（轮次、校验指纹、连续失败、拦截/纠正计数）
- constrain        : 执行前约束检查（高风险写入硬门控、人工确认 HITL）
- verify_and_wrap  : 执行后验证与上下文安全包裹（<external_content> 来源标记）
- build_status_bar : 动态上下文末尾状态栏
- circuit_breaker  : 连续失败熔断器
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from config import AGENT_CIRCUIT_BREAKER_THRESHOLD, AGENT_MAX_STEPS
from tools import TOOL_METADATA, WEEKDAY_ZH, WEEKDAYS, compute_itinerary_fingerprint

ConfirmationCallback = Callable[[str, dict[str, Any]], bool]


def default_deny_confirmation(tool_name: str, args: dict[str, Any]) -> bool:
    """默认故障安全（fail-safe）回调：无人值守时拒绝高风险写入。"""
    return False


@dataclass
class AgentState:
    max_steps: int = AGENT_MAX_STEPS
    cb_threshold: int = AGENT_CIRCUIT_BREAKER_THRESHOLD
    current_step: int = 0
    total_tool_calls: int = 0
    validation_calls: int = 0
    validation_passed: bool = False
    last_valid_fingerprint: str | None = None
    last_validation_errors: list[str] = field(default_factory=list)
    correction_count: int = 0
    blocked_actions: list[dict[str, Any]] = field(default_factory=list)
    consecutive_errors: dict[str, int] = field(default_factory=dict)
    tripped_tool: str | None = None
    draft_saved: bool = False
    draft_path: str | None = None
    final_reprompt_done: bool = False
    # 当 enable_harness=False 时（消融组 C），关闭门控、强制核验提醒与纠正统计
    enable_harness: bool = True
    # 由外部运行时绑定的硬约束（防止模型调用 validate_itinerary 时漏传或删减约束）
    pinned_constraints: dict[str, Any] = field(default_factory=dict)


def _wrap_external_text(text: str, source: str) -> str:
    """按教材第 2.4.7 节用 <external_content> 标记不可信外部文本。"""
    return (
        f'<external_content source="{source}" trust="untrusted_data">\n'
        f"{text}\n"
        f"</external_content>"
    )


class TravelHarness:
    """围绕 Model 的运行与治理层：Constrain / Verify / Correct / Circuit Breaker。"""

    def __init__(
        self,
        enable_harness: bool = True,
        confirm_fn: ConfirmationCallback | None = None,
        pinned_constraints: dict[str, Any] | None = None,
    ) -> None:
        self.enable_harness = enable_harness
        self.confirm_fn = confirm_fn or default_deny_confirmation
        self.pinned_constraints = dict(pinned_constraints or {})

    def enforce_constraints_on_args(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        state: AgentState,
    ) -> dict[str, Any]:
        """执行前把受信任运行时绑定的硬约束合并进 validate_itinerary 参数，防止模型漏传/删减约束绕过校验。"""
        if not self.enable_harness or tool_name != "validate_itinerary":
            return arguments
        pinned = self.pinned_constraints or state.pinned_constraints
        if not pinned:
            return arguments
        merged = dict(arguments)
        overridden: list[str] = []
        if "total_budget_cny" in pinned and pinned["total_budget_cny"] is not None:
            model_b = merged.get("total_budget_cny")
            if model_b is None or model_b > pinned["total_budget_cny"]:
                merged["total_budget_cny"] = pinned["total_budget_cny"]
                overridden.append("total_budget_cny")
        if pinned.get("required_poi_ids"):
            existing = list(merged.get("required_poi_ids") or [])
            missing = [rid for rid in pinned["required_poi_ids"] if rid not in existing]
            if missing:
                merged["required_poi_ids"] = existing + missing
                overridden.append("required_poi_ids")
        if pinned.get("avoid_high_walking") and not merged.get("avoid_high_walking"):
            merged["avoid_high_walking"] = True
            overridden.append("avoid_high_walking")
        if pinned.get("earliest_start") and not merged.get("earliest_start"):
            merged["earliest_start"] = pinned["earliest_start"]
            overridden.append("earliest_start")
        if pinned.get("latest_end") and not merged.get("latest_end"):
            merged["latest_end"] = pinned["latest_end"]
            overridden.append("latest_end")
        if pinned.get("origin_poi_id") and not merged.get("origin_poi_id"):
            merged["origin_poi_id"] = pinned["origin_poi_id"]
            overridden.append("origin_poi_id")
        if overridden:
            state.blocked_actions.append(
                {
                    "step": state.current_step,
                    "tool": tool_name,
                    "reason": f"Harness 补齐/锁定被模型遗漏或放宽的硬约束: {', '.join(overridden)}",
                }
            )
        return merged

    def build_status_bar(self, state: AgentState) -> str:
        """构建轻量 Agent 状态栏（教材第 2.4 节）。"""
        if not self.enable_harness:
            return ""
        v_status = "PASSED" if state.validation_passed else (
            f"FAILED({len(state.last_validation_errors)} errors)"
            if state.validation_calls > 0 else "NOT_RUN"
        )
        # 仅在非 mock 评估模式下注入实时日期，保证模型能正确理解“明天/本周末”且不破坏评估可复现性
        date_part = ""
        if os.getenv("WEATHER_MODE", "auto").strip().lower() != "mock":
            now = datetime.now()
            wd_en = WEEKDAYS[now.weekday()]
            date_part = f"current_date={now.strftime('%Y-%m-%d')}({WEEKDAY_ZH[wd_en]}) | "
        return (
            f"[AGENT_STATUS {date_part}step={state.current_step}/{state.max_steps} | "
            f"tool_calls={state.total_tool_calls} | "
            f"validate={v_status} | "
            f"blocked={len(state.blocked_actions)} | "
            f"corrections={state.correction_count} | "
            f"draft_saved={state.draft_saved}]"
        )

    def constrain(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        state: AgentState,
    ) -> tuple[bool, str]:
        """执行前约束（Constrain）：故障安全默认值 + 高风险动作前置验证与人工确认。"""
        if not self.enable_harness:
            return True, ""

        meta = TOOL_METADATA.get(tool_name)
        if not meta:
            state.blocked_actions.append({"step": state.current_step, "tool": tool_name, "reason": "未知工具"})
            return False, f"Harness 拦截：未知工具 '{tool_name}'，仅允许调用已注册工具。"

        if meta["risk"] == "high" and tool_name == "save_booking_draft":
            itinerary = arguments.get("itinerary")
            if not isinstance(itinerary, dict) or not itinerary.get("days"):
                reason = "Harness 拦截：save_booking_draft 缺少有效的结构化 itinerary 参数。"
                state.blocked_actions.append({"step": state.current_step, "tool": tool_name, "reason": reason})
                return False, reason

            fp = compute_itinerary_fingerprint(itinerary)
            if not state.validation_passed or fp != state.last_valid_fingerprint:
                reason = (
                    "Harness 安全门控拦截：该行程尚未通过 validate_itinerary (valid=true) 校验，"
                    "或校验后已被修改。请先调用 validate_itinerary 确认零错误后再申请保存。"
                )
                state.blocked_actions.append({"step": state.current_step, "tool": tool_name, "reason": reason})
                return False, reason

            # 人工确认（Human-in-the-loop）
            approved = self.confirm_fn(tool_name, arguments)
            if not approved:
                reason = "Harness 人工确认拦截：用户未批准或拒绝执行高风险写入操作 save_booking_draft，请改为仅输出行程方案并提示用户确认。"
                state.blocked_actions.append({"step": state.current_step, "tool": tool_name, "reason": reason})
                return False, reason

        return True, ""

    def verify_and_wrap(
        self,
        tool_name: str,
        raw_result: dict[str, Any],
        state: AgentState,
    ) -> dict[str, Any]:
        """执行后验证（Verify）与来源隔离包裹（Context Safety）。"""
        state.total_tool_calls += 1

        # 检查是否报错并更新连续失败计数（熔断器依据结构化字段）
        has_error = bool(raw_result.get("error"))
        if has_error:
            state.consecutive_errors[tool_name] = state.consecutive_errors.get(tool_name, 0) + 1
            if self.enable_harness and state.consecutive_errors[tool_name] >= state.cb_threshold:
                state.tripped_tool = tool_name
        else:
            state.consecutive_errors[tool_name] = 0

        # 更新 validate_itinerary 校验状态与纠正计数
        if tool_name == "validate_itinerary":
            had_failed_before = state.validation_calls > 0 and not state.validation_passed
            state.validation_calls += 1
            is_valid = bool(raw_result.get("valid"))
            if is_valid:
                if had_failed_before:
                    state.correction_count += 1
                state.validation_passed = True
                state.last_valid_fingerprint = raw_result.get("itinerary_fingerprint")
                state.last_validation_errors = []
            else:
                state.validation_passed = False
                state.last_valid_fingerprint = None
                state.last_validation_errors = list(raw_result.get("errors", []))
                if self.enable_harness:
                    # 显式附加纠正引导（Correct）
                    raw_result = {
                        **raw_result,
                        "harness_correct_hint": (
                            "检测到行程硬约束违规，请针对上述 errors 逐条修正"
                            "（如替换闭馆景点、更换暴雨天室内点位、下调餐饮或改乘地铁压缩预算、留足通勤间隔），"
                            "然后再次调用 validate_itinerary 复验。"
                        ),
                    }

        if tool_name == "save_booking_draft" and raw_result.get("saved"):
            state.draft_saved = True
            state.draft_path = raw_result.get("file_path")

        # 上下文安全：仅在启用 Harness 时包裹不可信外部自由文本
        if self.enable_harness:
            if tool_name == "search_travel_tips" and "items" in raw_result:
                wrapped_items = []
                for it in raw_result["items"]:
                    wrapped_items.append(
                        {
                            **it,
                            "content": _wrap_external_text(it["content"], it.get("source", "travel_tips.md")),
                        }
                    )
                raw_result = {**raw_result, "items": wrapped_items}
            elif tool_name == "search_pois" and "items" in raw_result:
                wrapped_items = []
                for it in raw_result["items"]:
                    wrapped_items.append(
                        {
                            **it,
                            "description": _wrap_external_text(it["description"], f"pois:{it['poi_id']}"),
                        }
                    )
                raw_result = {**raw_result, "items": wrapped_items}

        return raw_result

    def check_final_response_allowed(
        self,
        user_query: str,
        state: AgentState,
    ) -> tuple[bool, str]:
        """停止条件检查：仅当 Agent 已开始检索/规划工具却跳过 validate_itinerary 时，拦截提醒一次。

        若 state.total_tool_calls == 0（例如用户输入有误、寒暄、或缺少必要信息需要追问），
        直接放行，避免误拦截逼迫模型臆造日期并浪费 API 额度。
        """
        if not self.enable_harness:
            return True, ""
        if (
            state.total_tool_calls > 0
            and state.validation_calls == 0
            and not state.final_reprompt_done
            and state.current_step < state.max_steps
        ):
            state.final_reprompt_done = True
            state.correction_count += 1
            return (
                False,
                "Harness 验证提醒：你已调用检索/计算工具但尚未调用 validate_itinerary。"
                "若你要输出正式行程方案，请先整理结构化 JSON 并调用 validate_itinerary 核验；"
                "若当前只是追问澄清或说明无法规划，可直接回复用户。",
            )
        return True, ""

    @staticmethod
    def format_tool_result(result: dict[str, Any]) -> str:
        """统一序列化工具结果 JSON 字符串。"""
        return json.dumps(result, ensure_ascii=False)
