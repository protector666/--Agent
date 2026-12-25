"""原生 Python ReAct Agent 实现（不依赖黑盒低代码平台，对应教材第 1.1.5 / 1.2 节）。

特点：
- 静态前缀（system_prompt + tools）保持字节级稳定，利于 DeepSeek 上下文缓存命中
- 动态轨迹严格使用 system / user / assistant / tool 标准角色
- 轻量 Agent 状态栏仅附加在每次请求视图的末尾，不污染历史前缀
- 完整记录每轮 reasoning、tool_calls、tool_result、token 缓存命中、成本与 Harness 拦截
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from openai import OpenAI

from config import (
    AGENT_CIRCUIT_BREAKER_THRESHOLD,
    AGENT_MAX_STEPS,
    AGENT_TEMPERATURE,
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MODEL,
    LOGS_DIR,
    estimate_cost,
)
from harness import AgentState, ConfirmationCallback, TravelHarness
from prompts import ABLATED_SYSTEM_PROMPT, BASELINE_SYSTEM_PROMPT
from tools import execute_tool, get_tool_schemas


@dataclass
class RunResult:
    run_id: str
    group: str
    case_id: str
    model: str
    stop_reason: str
    final_answer: str
    steps: int
    total_tool_calls: int
    tool_call_names: list[str]
    validation_calls: int
    validation_passed: bool
    last_itinerary: dict[str, Any] | None
    last_validation_result: dict[str, Any] | None
    correction_count: int
    blocked_actions: list[dict[str, Any]]
    tripped_tool: str | None
    draft_saved: bool
    draft_path: str | None
    prompt_tokens: int
    cache_hit_tokens: int
    completion_tokens: int
    cost_currency: str
    cost_primary: float
    cost_cny_ref: float
    latency_sec: float
    trajectory: list[dict[str, Any]] = field(default_factory=list)
    step_usages: list[dict[str, Any]] = field(default_factory=list)
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))
    error_message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _extract_cache_hit_tokens(usage: Any) -> int:
    """兼容 DeepSeek 与 OpenAI 标准 usage 字段提取缓存命中 token 数。"""
    if not usage:
        return 0
    hit = getattr(usage, "prompt_cache_hit_tokens", None)
    if isinstance(hit, int):
        return hit
    details = getattr(usage, "prompt_tokens_details", None)
    if details is not None:
        cached = getattr(details, "cached_tokens", None)
        if isinstance(cached, int):
            return cached
    return 0


class TravelAgent:
    """支持 A/B/C 三组实验配置的多约束广州旅行规划 Agent。"""

    def __init__(
        self,
        group: str = "A",
        model: str | None = None,
        api_key: str | None = None,
        base_url: str | None = None,
        max_steps: int = AGENT_MAX_STEPS,
        cb_threshold: int = AGENT_CIRCUIT_BREAKER_THRESHOLD,
        temperature: float = AGENT_TEMPERATURE,
        confirm_fn: ConfirmationCallback | None = None,
        pinned_constraints: dict[str, Any] | None = None,
        verbose: bool = False,
    ) -> None:
        self.group = group.upper()
        self.model = model or DEEPSEEK_MODEL
        self.api_key = api_key if api_key is not None else DEEPSEEK_API_KEY
        self.base_url = base_url or DEEPSEEK_BASE_URL
        self.max_steps = max_steps
        self.cb_threshold = cb_threshold
        self.temperature = temperature
        self.pinned_constraints = dict(pinned_constraints or {})
        self.verbose = verbose

        # 严格控制变量：
        # A: 完整基线（SOP + 完整 ACI + Harness）
        # B: 仅消融提示词与工具描述（Harness/状态栏/未校验提醒与 A 组完全一致）
        # C: 仅消融 Harness（提示词与工具描述与 A 组完全一致）
        if self.group == "B":
            self.system_prompt = ABLATED_SYSTEM_PROMPT
            self.tool_schemas = get_tool_schemas(detailed=False)
            self.harness = TravelHarness(
                enable_harness=True,
                confirm_fn=confirm_fn,
                pinned_constraints=self.pinned_constraints,
            )
        elif self.group == "C":
            self.system_prompt = BASELINE_SYSTEM_PROMPT
            self.tool_schemas = get_tool_schemas(detailed=True)
            self.harness = TravelHarness(enable_harness=False, confirm_fn=confirm_fn)
        else:
            self.system_prompt = BASELINE_SYSTEM_PROMPT
            self.tool_schemas = get_tool_schemas(detailed=True)
            self.harness = TravelHarness(
                enable_harness=True,
                confirm_fn=confirm_fn,
                pinned_constraints=self.pinned_constraints,
            )

        if not self.api_key:
            raise ValueError("未检测到 DEEPSEEK_API_KEY，请在项目根目录创建 .env 并填入有效密钥。")

        self.client = OpenAI(api_key=self.api_key, base_url=self.base_url, timeout=90.0)

    def _build_request_messages(
        self,
        trajectory: list[dict[str, Any]],
        state: AgentState,
    ) -> list[dict[str, Any]]:
        """组装发给 LLM 的完整上下文：静态 system 前缀 + 追加式轨迹 + 可选末尾状态栏。"""
        messages: list[dict[str, Any]] = [{"role": "system", "content": self.system_prompt}]
        messages.extend(trajectory)
        status_bar = self.harness.build_status_bar(state)
        if status_bar:
            # 以只读 user 元提示追加在最末尾，不改动前序消息（但动态内容本身可能影响最末段缓存）
            messages.append({"role": "user", "content": status_bar})
        return messages

    def run(
        self,
        user_query: str,
        case_id: str = "INTERACTIVE",
        save_log: bool = True,
        history: list[dict[str, Any]] | None = None,
        pinned_constraints: dict[str, Any] | None = None,
    ) -> RunResult:
        t0 = time.time()
        effective_pinned = dict(pinned_constraints if pinned_constraints is not None else self.pinned_constraints)
        state = AgentState(
            max_steps=self.max_steps,
            cb_threshold=self.cb_threshold,
            enable_harness=self.harness.enable_harness,
            pinned_constraints=effective_pinned,
        )
        trajectory: list[dict[str, Any]] = list(history or [])
        trajectory.append({"role": "user", "content": user_query})
        tool_call_names: list[str] = []
        last_itinerary: dict[str, Any] | None = None
        last_validation_result: dict[str, Any] | None = None
        step_usages: list[dict[str, Any]] = []

        total_prompt_tokens = 0
        total_cache_hit_tokens = 0
        total_completion_tokens = 0
        stop_reason = "max_steps"
        final_answer = ""
        error_message: str | None = None

        for step in range(1, self.max_steps + 1):
            state.current_step = step
            req_messages = self._build_request_messages(trajectory, state)
            if self.verbose:
                print(f"\n[Step {step}/{self.max_steps}] 调用 {self.model} ...")

            try:
                resp = self.client.chat.completions.create(
                    model=self.model,
                    messages=req_messages,
                    tools=self.tool_schemas,
                    tool_choice="auto",
                    temperature=self.temperature,
                )
            except Exception as exc:
                stop_reason = "api_error"
                error_message = str(exc)
                final_answer = f"调用 LLM API 失败：{exc}"
                break

            usage = getattr(resp, "usage", None)
            if usage:
                pt = int(getattr(usage, "prompt_tokens", 0) or 0)
                ct = int(getattr(usage, "completion_tokens", 0) or 0)
                ht = _extract_cache_hit_tokens(usage)
                total_prompt_tokens += pt
                total_completion_tokens += ct
                total_cache_hit_tokens += ht
                step_usages.append(
                    {
                        "step": step,
                        "prompt_tokens": pt,
                        "cache_hit_tokens": ht,
                        "completion_tokens": ct,
                    }
                )

            msg = resp.choices[0].message
            reasoning = getattr(msg, "reasoning_content", None)
            content = msg.content or ""
            raw_tool_calls = msg.tool_calls or []

            assistant_entry: dict[str, Any] = {"role": "assistant", "content": content}
            if reasoning:
                assistant_entry["reasoning_content"] = reasoning
            if raw_tool_calls:
                assistant_entry["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in raw_tool_calls
                ]
            trajectory.append(assistant_entry)

            # 无工具调用 -> 尝试结束
            if not raw_tool_calls:
                allowed, remind_text = self.harness.check_final_response_allowed(user_query, state)
                if not allowed:
                    if self.verbose:
                        print(f"  [Harness 提醒] {remind_text}")
                    trajectory.append({"role": "user", "content": remind_text})
                    continue
                stop_reason = "completed"
                final_answer = content
                break

            # 依次约束、执行并验证工具调用
            for tc in raw_tool_calls:
                t_name = tc.function.name
                tool_call_names.append(t_name)
                try:
                    t_args = json.loads(tc.function.arguments) if tc.function.arguments else {}
                    if not isinstance(t_args, dict):
                        raise ValueError("tool arguments 必须是 JSON 对象")
                    parse_error: str | None = None
                except Exception as exc:
                    t_args = {}
                    parse_error = f"工具参数 JSON 解析失败: {exc}；原始输入: {tc.function.arguments}"

                if parse_error is not None:
                    raw_res = {"error": parse_error}
                    obs = self.harness.verify_and_wrap(t_name, raw_res, state)
                else:
                    if self.verbose:
                        print(f"  -> Tool Call: {t_name}({json.dumps(t_args, ensure_ascii=False)[:180]})")

                    # 0. 运行时硬约束绑定（防止模型漏传/删减 validate_itinerary 的约束参数）
                    t_args = self.harness.enforce_constraints_on_args(t_name, t_args, state)

                    # 1. 执行前约束
                    allowed, block_reason = self.harness.constrain(t_name, t_args, state)
                    if not allowed:
                        obs = {"error": block_reason, "blocked_by_harness": True}
                        state.total_tool_calls += 1
                        if self.verbose:
                            print(f"  <- [BLOCKED] {block_reason}")
                    else:
                        # 2. 执行工具（保持参数保真性）
                        raw_res = execute_tool(t_name, t_args)
                        # 记录最新一次被核验的行程，方便离线确定性评估
                        if t_name == "validate_itinerary" and isinstance(t_args.get("itinerary"), dict):
                            last_itinerary = t_args["itinerary"]
                            last_validation_result = raw_res
                        # 3. 执行后验证与来源隔离
                        obs = self.harness.verify_and_wrap(t_name, raw_res, state)
                        if self.verbose:
                            preview = json.dumps(obs, ensure_ascii=False)[:220]
                            print(f"  <- Result: {preview}")

                trajectory.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": t_name,
                        "content": self.harness.format_tool_result(obs),
                    }
                )

                # 熔断器触发检查（同时覆盖 JSON 解析失败与工具执行失败分支）
                if state.tripped_tool:
                    stop_reason = "circuit_breaker"
                    final_answer = (
                        f"【熔断器已触发】工具 `{state.tripped_tool}` 连续失败达到阈值 "
                        f"({self.cb_threshold} 次)，为防止无限重试浪费成本已安全中止。"
                        "请检查输入约束或人工介入处理。"
                    )
                    break

            if stop_reason == "circuit_breaker":
                break

        if stop_reason == "max_steps" and not final_answer:
            final_answer = (
                f"【达到最大轮次上限 {self.max_steps}】任务未能在预算轮次内完成核验，"
                "已停止执行以控制 API 开销。建议放宽约束或拆分需求重试。"
            )

        cost_info = estimate_cost(
            prompt_tokens=total_prompt_tokens,
            completion_tokens=total_completion_tokens,
            cache_hit_tokens=total_cache_hit_tokens,
        )
        run_id = f"{self.group}_{case_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        result = RunResult(
            run_id=run_id,
            group=self.group,
            case_id=case_id,
            model=self.model,
            stop_reason=stop_reason,
            final_answer=final_answer,
            steps=state.current_step,
            total_tool_calls=state.total_tool_calls,
            tool_call_names=tool_call_names,
            validation_calls=state.validation_calls,
            validation_passed=state.validation_passed,
            last_itinerary=last_itinerary,
            last_validation_result=last_validation_result,
            correction_count=state.correction_count,
            blocked_actions=state.blocked_actions,
            tripped_tool=state.tripped_tool,
            draft_saved=state.draft_saved,
            draft_path=state.draft_path,
            prompt_tokens=total_prompt_tokens,
            cache_hit_tokens=total_cache_hit_tokens,
            completion_tokens=total_completion_tokens,
            cost_currency=str(cost_info["currency"]),
            cost_primary=float(cost_info["cost_primary"]),
            cost_cny_ref=float(cost_info["cost_cny_ref"]),
            latency_sec=round(time.time() - t0, 2),
            trajectory=trajectory,
            step_usages=step_usages,
            error_message=error_message,
        )

        if save_log:
            runs_dir = LOGS_DIR / "runs"
            runs_dir.mkdir(parents=True, exist_ok=True)
            out_path = runs_dir / f"{self.group}_{case_id}.json"
            out_path.write_text(
                json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        return result
