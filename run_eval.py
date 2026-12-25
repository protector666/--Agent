"""批量评估与消融实验脚本（Group A 基线 / Group B 提示词消融 / Group C Harness 消融）。"""
from __future__ import annotations

import argparse
import csv
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any

# 评估与消融实验强制锁定本地确定性气象快照，保证 Group A/B/C 严格控制变量与可复现
os.environ["WEATHER_MODE"] = "mock"

from agent import RunResult, TravelAgent
from config import LOGS_DIR
from test_cases import TEST_CASES, evaluate_run


def _summarize_and_save(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_group: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_group[r["group"]].append(r)

    group_summary: dict[str, dict[str, Any]] = {}
    for g, g_rows in by_group.items():
        n = len(g_rows)
        passed_n = sum(1 for r in g_rows if r["passed"])
        zero_viol_n = sum(1 for r in g_rows if r["hard_violation_count"] == 0)
        tot_prompt = sum(r["prompt_tokens"] for r in g_rows)
        tot_hit = sum(r["cache_hit_tokens"] for r in g_rows)
        tot_comp = sum(r["completion_tokens"] for r in g_rows)
        group_summary[g] = {
            "total_cases": n,
            "passed_cases": passed_n,
            "pass_rate_pct": round(passed_n / max(1, n) * 100, 1),
            "zero_hard_violation_rate_pct": round(zero_viol_n / max(1, n) * 100, 1),
            "avg_steps": round(sum(r["steps"] for r in g_rows) / max(1, n), 2),
            "avg_tool_calls": round(sum(r["total_tool_calls"] for r in g_rows) / max(1, n), 2),
            "total_corrections": sum(r["correction_count"] for r in g_rows),
            "total_blocked": sum(r["blocked_count"] for r in g_rows),
            "total_prompt_tokens": tot_prompt,
            "total_cache_hit_tokens": tot_hit,
            "cache_hit_rate_pct": round(tot_hit / max(1, tot_prompt) * 100, 1),
            "total_completion_tokens": tot_comp,
            "total_cost_primary": round(sum(r["cost_primary"] for r in g_rows), 6),
            "total_cost_cny_ref": round(sum(r["cost_cny_ref"] for r in g_rows), 4),
            "cost_currency": g_rows[0]["cost_currency"] if g_rows else "USD",
            "avg_latency_sec": round(sum(r["latency_sec"] for r in g_rows) / max(1, n), 2),
        }

    summary = {"rows": rows, "group_summary": group_summary}
    csv_path: Path = LOGS_DIR / "eval_summary.csv"
    json_path: Path = LOGS_DIR / "eval_summary.json"
    if rows:
        with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    json_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n================ 汇总结果 ================")
    for g, s in group_summary.items():
        print(
            f"Group {g}: 通过率 {s['pass_rate_pct']}% ({s['passed_cases']}/{s['total_cases']}) | "
            f"零硬违规率 {s['zero_hard_violation_rate_pct']}% | 平均轮次 {s['avg_steps']} | "
            f"缓存命中 {s['cache_hit_rate_pct']}% | 总费用 {s['total_cost_primary']} {s['cost_currency']} (≈¥{s['total_cost_cny_ref']})"
        )
    print(f"已保存至 {csv_path} 与 {json_path}")
    return summary


def re_evaluate_existing(groups: list[str], case_ids: list[str] | None = None) -> dict[str, Any]:
    """零 API 成本离线重评：使用修正后的 evaluate_run 对已有 logs/runs/*.json 重新评分并更新汇总。"""
    selected_cases = [c for c in TEST_CASES if not case_ids or c["case_id"] in case_ids]
    rows: list[dict[str, Any]] = []
    runs_dir = LOGS_DIR / "runs"
    for g in groups:
        for case in selected_cases:
            cid = case["case_id"]
            p = runs_dir / f"{g}_{cid}.json"
            if not p.exists():
                continue
            d = json.loads(p.read_text(encoding="utf-8"))
            d.setdefault("step_usages", [])
            res = RunResult(**d)
            ev = evaluate_run(case, res)
            rows.append(
                {
                    "group": g,
                    "case_id": cid,
                    "category": case["category"],
                    "title": case["title"],
                    "passed": ev["passed"],
                    "hard_violation_count": ev["hard_violation_count"],
                    "stop_reason": res.stop_reason,
                    "steps": res.steps,
                    "total_tool_calls": res.total_tool_calls,
                    "validation_calls": res.validation_calls,
                    "validation_passed": res.validation_passed,
                    "correction_count": res.correction_count,
                    "blocked_count": len(res.blocked_actions),
                    "draft_saved": res.draft_saved,
                    "prompt_tokens": res.prompt_tokens,
                    "cache_hit_tokens": res.cache_hit_tokens,
                    "completion_tokens": res.completion_tokens,
                    "cost_currency": res.cost_currency,
                    "cost_primary": res.cost_primary,
                    "cost_cny_ref": res.cost_cny_ref,
                    "latency_sec": res.latency_sec,
                    "eval_reasons": "; ".join(ev["reasons"]),
                }
            )
    return _summarize_and_save(rows)


def run_suite(groups: list[str], case_ids: list[str] | None = None, verbose: bool = False) -> dict[str, Any]:
    selected_cases = [c for c in TEST_CASES if not case_ids or c["case_id"] in case_ids]
    rows: list[dict[str, Any]] = []

    for g in groups:
        print(f"\n================ 运行实验组 {g}（{len(selected_cases)} 个用例）================")
        for case in selected_cases:
            cid = case["case_id"]
            print(f"[{g} | {cid}] {case['title']} ...", flush=True)
            approve = bool(case.get("hitl_approve", False))
            # 将测试用例的真实硬约束绑定至 Harness（Group C 中 enable_harness=False 自动不生效）
            pinned = {
                k: v
                for k, v in case.get("constraints", {}).items()
                if k in ("total_budget_cny", "required_poi_ids", "avoid_high_walking", "earliest_start", "latest_end", "origin_poi_id")
            }
            agent = TravelAgent(
                group=g,
                confirm_fn=lambda tool, args, a=approve: a,
                pinned_constraints=pinned,
                verbose=verbose,
            )
            res = agent.run(case["query"], case_id=cid, save_log=True)
            ev = evaluate_run(case, res)

            row = {
                "group": g,
                "case_id": cid,
                "category": case["category"],
                "title": case["title"],
                "passed": ev["passed"],
                "hard_violation_count": ev["hard_violation_count"],
                "stop_reason": res.stop_reason,
                "steps": res.steps,
                "total_tool_calls": res.total_tool_calls,
                "validation_calls": res.validation_calls,
                "validation_passed": res.validation_passed,
                "correction_count": res.correction_count,
                "blocked_count": len(res.blocked_actions),
                "draft_saved": res.draft_saved,
                "prompt_tokens": res.prompt_tokens,
                "cache_hit_tokens": res.cache_hit_tokens,
                "completion_tokens": res.completion_tokens,
                "cost_currency": res.cost_currency,
                "cost_primary": res.cost_primary,
                "cost_cny_ref": res.cost_cny_ref,
                "latency_sec": res.latency_sec,
                "eval_reasons": "; ".join(ev["reasons"]),
            }
            rows.append(row)
            status_tag = "PASS" if ev["passed"] else "FAIL"
            print(
                f"  => {status_tag} | steps={res.steps} | tools={res.total_tool_calls} | "
                f"corr={res.correction_count} | blk={len(res.blocked_actions)} | "
                f"cost={res.cost_primary} {res.cost_currency} | {row['eval_reasons'][:100]}"
            )

    return _summarize_and_save(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="运行广州旅行规划 Agent 评估与消融实验")
    parser.add_argument("--groups", default="A,B,C", help="逗号分隔实验组，如 A 或 A,B,C")
    parser.add_argument("--cases", default="", help="可选：只运行指定用例，如 TC01,TC05")
    parser.add_argument("--re-eval", action="store_true", help="零 API 成本：基于现有 logs/runs/*.json 离线重评")
    parser.add_argument("--verbose", action="store_true", help="打印每轮工具调用细节")
    args = parser.parse_args()

    groups = [g.strip().upper() for g in args.groups.split(",") if g.strip()]
    case_ids = [c.strip().upper() for c in args.cases.split(",") if c.strip()] or None
    if args.re_eval:
        re_evaluate_existing(groups=groups, case_ids=case_ids)
    else:
        run_suite(groups=groups, case_ids=case_ids, verbose=args.verbose)


if __name__ == "__main__":
    main()
