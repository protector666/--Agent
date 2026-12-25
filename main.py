"""交互式 CLI 演示入口：支持真实人工确认（Human-in-the-loop）执行高风险保存动作。"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta

from agent import TravelAgent
from config import DEEPSEEK_MODEL, WEATHER_MODE
from tools import WEEKDAY_ZH, WEEKDAYS


def _is_valid_query(text: str) -> bool:
    """本地零成本前置校验：拦截空输入、纯符号或过短误触，避免白白消耗 API 额度。"""
    cleaned = text.strip()
    if len(cleaned) < 4:
        return False
    # 至少包含 2 个中文字符或字母
    meaningful = re.findall(r"[\u4e00-\u9fffa-zA-Z]", cleaned)
    return len(meaningful) >= 2


def cli_confirm(tool_name: str, args: dict) -> bool:
    print("\n" + "=" * 60)
    print(f"[Harness 人工确认] Agent 请求执行高风险写入工具: {tool_name}")
    print(f"计划编号: {args.get('plan_id')}")
    print(f"备注: {args.get('notes', '')}")
    itinerary = args.get("itinerary", {})
    print("行程摘要:", json.dumps(itinerary, ensure_ascii=False)[:400])
    ans = input("是否批准写入本地预订草稿？(y/n): ").strip().lower()
    print("=" * 60)
    return ans in ("y", "yes")


def main() -> None:
    now = datetime.now()
    sat_offset = (5 - now.weekday()) % 7 or 7
    sat = (now + timedelta(days=sat_offset)).strftime("%Y-%m-%d")
    sun = (now + timedelta(days=sat_offset + 1)).strftime("%Y-%m-%d")
    wd_zh = WEEKDAY_ZH[WEEKDAYS[now.weekday()]]
    print("=== 广州多约束城市旅行行程规划 Agent（原生 ReAct + Harness）===")
    print(f"当前日期: {now.strftime('%Y-%m-%d')}（{wd_zh}） | 模型: {DEEPSEEK_MODEL} | 天气模式: {WEATHER_MODE}")
    print(f"示例输入：我想 {sat} 到 {sun} 去广州 2 日游，从广州东站出发，预算 1000 元，想看博物馆和老街早茶。")
    print("提示：支持多轮续聊（如回复“确认保存”或“换一家餐厅”）；输入 exit / quit / 退出 可结束会话。")

    agent = TravelAgent(group="A", confirm_fn=cli_confirm, verbose=True)
    history: list[dict] = []
    first_turn = True
    cli_arg_query = " ".join(sys.argv[1:]).strip()

    while True:
        try:
            if first_turn and cli_arg_query:
                query = cli_arg_query
            else:
                prompt_label = "\n请输入你的旅行需求：\n> " if first_turn else "\n继续追问或确认（输入 退出 结束）：\n> "
                query = input(prompt_label).strip()
        except EOFError:
            break

        if query.lower() in ("exit", "quit", "q", "退出", "结束"):
            print("已退出会话。")
            break

        if not _is_valid_query(query):
            print(f"输入“{query}”似乎不是有效的旅行需求（太短或仅含符号），已本地拦截（0 API 消耗），请重新输入。")
            if first_turn and cli_arg_query:
                break
            continue

        result = agent.run(query, case_id="CLI_DEMO", save_log=True, history=history)
        history = result.trajectory
        first_turn = False

        print("\n" + "=" * 60)
        print("【最终回复】")
        print(result.final_answer)
        print("\n" + "-" * 60)
        print(
            f"状态: {result.stop_reason} | 轮次: {result.steps} | 工具调用: {result.total_tool_calls} | "
            f"校验通过: {result.validation_passed} | 纠正次数: {result.correction_count} | "
            f"拦截: {len(result.blocked_actions)} | 耗时: {result.latency_sec}s"
        )
        print(
            f"Tokens: prompt={result.prompt_tokens} (cache_hit={result.cache_hit_tokens}), "
            f"completion={result.completion_tokens} | 估算费用: {result.cost_primary} {result.cost_currency} "
            f"(≈ ¥{result.cost_cny_ref})"
        )
        # 若通过命令行参数一次性传入，保持单次调用友好退出
        if cli_arg_query:
            break


if __name__ == "__main__":
    main()
