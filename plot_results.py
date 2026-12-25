"""图表生成脚本：生成系统架构图、ReAct 流程图与实验/消融结果对比图（高清 PNG）。"""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

from config import FIGURES_DIR, LOGS_DIR
from tools import POI_MAP

# Windows 常见中文字体回退
plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "PingFang SC", "Noto Sans CJK SC", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

# 配色方案（学术清爽蓝灰 + 暖橙强调）
C_BG = "#F8FAFC"
C_BLUE = "#1D4ED8"
C_BLUE_LIGHT = "#DBEAFE"
C_TEAL = "#0F766E"
C_TEAL_LIGHT = "#CCFBF1"
C_AMBER = "#B45309"
C_AMBER_LIGHT = "#FEF3C7"
C_RED = "#B91C1C"
C_RED_LIGHT = "#FEE2E2"
C_SLATE = "#334155"
C_BORDER = "#94A3B8"


def _box(ax, x, y, w, h, title, subtitle="", fc="#FFFFFF", ec=C_BORDER, lw=1.4, title_color=C_SLATE, fontsize=10):
    rect = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.02,rounding_size=0.14",
        facecolor=fc, edgecolor=ec, linewidth=lw, zorder=3
    )
    ax.add_patch(rect)
    if subtitle:
        ax.text(x + w / 2, y + h * 0.65, title, ha="center", va="center",
                fontsize=fontsize, fontweight="bold", color=title_color, zorder=4)
        ax.text(x + w / 2, y + h * 0.30, subtitle, ha="center", va="center",
                fontsize=fontsize - 2.0, color="#475569", zorder=4)
    else:
        ax.text(x + w / 2, y + h / 2, title, ha="center", va="center",
                fontsize=fontsize, fontweight="bold", color=title_color, zorder=4)


def _arrow(ax, x1, y1, x2, y2, label="", color=C_SLATE, rad=0.0, label_offset=(0, 0.12)):
    arr = FancyArrowPatch(
        (x1, y1), (x2, y2),
        arrowstyle="-|>,head_length=6,head_width=3.5",
        connectionstyle=f"arc3,rad={rad}",
        linewidth=1.5, color=color, zorder=5
    )
    ax.add_patch(arr)
    if label:
        mx, my = (x1 + x2) / 2 + label_offset[0], (y1 + y2) / 2 + label_offset[1]
        ax.text(mx, my, label, ha="center", va="center", fontsize=8, color=color,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.85), zorder=6)


def draw_architecture(out_path: Path) -> None:
    fig, ax = plt.subplots(figsize=(11, 6.2), dpi=220)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 6.8)
    ax.axis("off")

    ax.text(6.0, 6.45, "广州多约束城市旅行行程规划 Agent 总体架构（Model–Harness–Environment）",
            ha="center", va="center", fontsize=13.5, fontweight="bold", color="#0F172A")

    # Agent 外框
    agent_frame = FancyBboxPatch(
        (2.3, 1.85), 6.2, 4.15,
        boxstyle="round,pad=0.04,rounding_size=0.2",
        facecolor=C_BG, edgecolor=C_BLUE, linewidth=1.8, linestyle="--", zorder=1
    )
    ax.add_patch(agent_frame)
    ax.text(5.4, 5.80, "Agent 边界内（Model + Harness 运行与治理层）",
            ha="center", va="center", fontsize=10, fontweight="bold", color=C_BLUE, zorder=2)

    # Environment 外框
    env_frame = FancyBboxPatch(
        (8.95, 1.85), 2.75, 4.15,
        boxstyle="round,pad=0.04,rounding_size=0.2",
        facecolor="#F0FDFA", edgecolor=C_TEAL, linewidth=1.8, linestyle="--", zorder=1
    )
    ax.add_patch(env_frame)
    ax.text(10.32, 5.80, "Environment 本地环境",
            ha="center", va="center", fontsize=10, fontweight="bold", color=C_TEAL, zorder=2)

    # 用户
    _box(ax, 0.25, 3.6, 1.65, 1.15, "用户请求", "天数 / 预算 / 偏好\n人群 / 特殊约束", fc="#EFF6FF", ec=C_BLUE)

    # Agent 内部组件
    _box(ax, 2.65, 4.35, 2.65, 1.1, "上下文构造 (Context)", "静态前缀(SOP+Schema)\n动态轨迹 + 状态栏 + 安全标记",
         fc=C_BLUE_LIGHT, ec=C_BLUE, fontsize=9.5)
    _box(ax, 5.65, 4.35, 2.55, 1.1, "LLM 大脑 (Model)", "DeepSeek API\n推理 / 规划 / 工具调用决策",
         fc="#E0E7FF", ec="#4338CA", title_color="#312E81", fontsize=9.5)

    _box(ax, 2.65, 2.8, 2.65, 1.0, "纠正 (Correct)", "结构化错误回传引导\n提前交卷提醒 / 局部重排",
         fc=C_AMBER_LIGHT, ec=C_AMBER, title_color=C_AMBER, fontsize=9.5)
    _box(ax, 5.65, 2.8, 2.55, 1.0, "约束 (Constrain)", "高风险门控 / 熔断器\nmax_steps=12 / 参数校验",
         fc=C_RED_LIGHT, ec=C_RED, title_color=C_RED, fontsize=9.5)

    _box(ax, 4.1, 2.02, 2.85, 0.56, "验证 (Verify): 确定性 JSON 规则核验",
         fc="#FEF9C3", ec="#A16207", title_color="#713F12", fontsize=8.8)

    # 人工确认
    _box(ax, 0.25, 2.0, 1.65, 1.0, "人工确认 (HITL)", "save_booking_draft\n批准(y) / 拒绝(n)", fc=C_RED_LIGHT, ec=C_RED, title_color=C_RED, fontsize=9)

    # Environment 工具列表
    tools_info = [
        ("search_pois", f"感知 | {len(POI_MAP)}条广州POI"),
        ("get_weather", "感知 | 实时/基准双模"),
        ("search_travel_tips", "RAG | BM25攻略库"),
        ("calc_travel_time", "计算 | 距离/耗时/费用"),
        ("validate_itinerary", "校验 | 闭馆/预算/冲突"),
        ("save_booking_draft", "高风险写入 | 预订草稿"),
    ]
    for i, (tn, ts) in enumerate(tools_info):
        yy = 5.00 - i * 0.59
        is_high = tn == "save_booking_draft"
        _box(ax, 9.15, yy, 2.35, 0.49, tn, ts,
             fc=C_RED_LIGHT if is_high else C_TEAL_LIGHT,
             ec=C_RED if is_high else C_TEAL,
             title_color=C_RED if is_high else C_TEAL,
             fontsize=8.2)

    # 底部日志与评估
    _box(ax, 2.3, 0.35, 9.4, 0.95, "可观测性与评估闭环（Logs & Evaluator）",
         "完整轨迹 JSON（reasoning / tool_calls / observations / cache_hit / 成本）  →  独立确定性评估器  →  Group A/B/C 消融对比",
         fc="#F1F5F9", ec="#64748B", fontsize=9.5)

    # 连线（清晰无穿框、无压字）
    _arrow(ax, 1.90, 4.35, 2.65, 4.80, "")
    _arrow(ax, 5.30, 4.90, 5.65, 4.90, "")
    _arrow(ax, 6.92, 4.35, 6.92, 3.80, "action", label_offset=(0.38, 0))
    _arrow(ax, 8.20, 3.35, 8.95, 3.85, "放行(6工具)", color=C_TEAL, label_offset=(0.0, 0.30))
    # 观察结果：从 Environment 整体边界左侧引出，表示全部 6 个工具均返回观察结果
    _arrow(ax, 8.95, 2.30, 6.95, 2.30, "观察结果", color=C_TEAL, label_offset=(0.0, -0.22))
    # errors：从验证框左侧沿清晰折线指向纠正框底边，避开红色审批线
    _arrow(ax, 4.10, 2.30, 3.55, 2.80, "", color=C_AMBER)
    ax.text(3.38, 2.33, "errors", ha="center", va="center", fontsize=8, color=C_AMBER,
            bbox=dict(boxstyle="round,pad=0.14", fc="white", ec=C_AMBER, lw=0.6, alpha=0.95), zorder=6)
    _arrow(ax, 3.97, 3.80, 3.97, 4.35, "上下文", color=C_BLUE, label_offset=(-0.40, 0))
    # 高风险审批：从约束框底边绕至下方空白通道再连入人工确认框底边（完全不穿过任何箭头与标签）
    ax.plot([6.20, 6.20, 7.20, 7.20, 1.08, 1.08], [2.80, 2.66, 2.66, 1.62, 1.62, 2.00], color=C_RED, linewidth=1.45, zorder=4)
    ax.annotate("", xy=(1.08, 2.00), xytext=(1.08, 1.92),
                arrowprops=dict(arrowstyle="-|>,head_length=0.5,head_width=0.3", color=C_RED, lw=1.45), zorder=5)
    ax.text(3.85, 1.62, "高风险审批 (save_booking_draft)", ha="center", va="center", fontsize=7.8, color=C_RED,
            bbox=dict(boxstyle="round,pad=0.14", fc="white", ec=C_RED, lw=0.5, alpha=0.96), zorder=6)
    _arrow(ax, 5.40, 1.85, 5.40, 1.30, "轨迹落盘", color="#475569", label_offset=(0.48, 0))

    fig.tight_layout(pad=0.3)
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def draw_react_flow(out_path: Path) -> None:
    fig, ax = plt.subplots(figsize=(10.5, 4.8), dpi=220)
    fig.patch.set_facecolor("white")
    ax.set_facecolor("white")
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 5.2)
    ax.axis("off")

    ax.text(6.0, 4.82, "ReAct 决策循环与三类停止条件",
            ha="center", va="center", fontsize=13.5, fontweight="bold", color="#0F172A")

    _box(ax, 0.25, 2.5, 1.60, 1.0, "1. 初始化轨迹", "system前缀 +\nuser需求", fc="#EFF6FF", ec=C_BLUE, fontsize=9)
    _box(ax, 2.30, 2.5, 1.72, 1.0, "2. 思考 (Think)", "LLM 结合状态栏\n规划下一步行动", fc="#E0E7FF", ec="#4338CA", title_color="#312E81", fontsize=9)
    _box(ax, 4.78, 2.5, 1.72, 1.0, "3. 约束检查", "高风险门控 /\nHITL 人工确认", fc=C_RED_LIGHT, ec=C_RED, title_color=C_RED, fontsize=9)
    _box(ax, 7.12, 2.5, 1.72, 1.0, "4. 行动 (Act)", "调用工具执行\n(保持参数保真)", fc=C_TEAL_LIGHT, ec=C_TEAL, title_color=C_TEAL, fontsize=9)
    _box(ax, 9.42, 2.5, 2.25, 1.0, "5. 观察与验证", "更新状态/纠正提示\n包裹external_content", fc=C_AMBER_LIGHT, ec=C_AMBER, title_color=C_AMBER, fontsize=9)

    _arrow(ax, 1.85, 3.0, 2.30, 3.0)
    _arrow(ax, 4.02, 3.0, 4.78, 3.0, "有工具调用", label_offset=(0, 0.28))
    _arrow(ax, 6.50, 3.0, 7.12, 3.0, "放行", color=C_TEAL, label_offset=(0, 0.28))
    _arrow(ax, 8.84, 3.0, 9.42, 3.0)

    # 循环回箭头
    _arrow(ax, 10.35, 3.5, 3.25, 3.5, "结果追加至轨迹 → 进入下一轮 ReAct", color=C_BLUE, rad=0.22, label_offset=(0, 0.48))

    # 三个停止条件
    _box(ax, 1.8, 0.55, 2.8, 1.0, "停止条件 ① 正常完成", "无 tool_calls 且已完成\nvalidate_itinerary 核验", fc="#DCFCE7", ec="#15803D", title_color="#14532D", fontsize=8.8)
    _box(ax, 4.95, 0.55, 2.8, 1.0, "停止条件 ② 熔断中止", "同一工具连续报错 ≥ 2 次\n防止死循环烧费", fc=C_RED_LIGHT, ec=C_RED, title_color=C_RED, fontsize=8.8)
    _box(ax, 8.1, 0.55, 2.8, 1.0, "停止条件 ③ 轮次上限", "step 达到 max_steps=12\n返回安全降级提示", fc=C_AMBER_LIGHT, ec=C_AMBER, title_color=C_AMBER, fontsize=8.8)

    _arrow(ax, 3.25, 2.5, 3.2, 1.55, "无工具调用", color="#15803D", label_offset=(-0.65, 0.05))
    _arrow(ax, 10.0, 2.5, 6.35, 1.55, "连续失败", color=C_RED, label_offset=(-0.3, -0.18))
    _arrow(ax, 10.7, 2.5, 9.5, 1.55, "超限", color=C_AMBER, label_offset=(0.35, 0))

    fig.tight_layout(pad=0.3)
    fig.savefig(out_path, bbox_inches="tight")
    plt.close(fig)


def draw_eval_charts(summary_path: Path) -> None:
    if not summary_path.exists():
        print(f"[SKIP] 未找到 {summary_path}，仅生成架构图与流程图。")
        return

    data = json.loads(summary_path.read_text(encoding="utf-8"))
    gs = data.get("group_summary", {})
    rows = data.get("rows", [])
    if not gs:
        return

    groups = [g for g in ["A", "B", "C"] if g in gs]
    group_labels = {
        "A": "Group A\n(完整基线)",
        "B": "Group B\n(提示词消融)",
        "C": "Group C\n(Harness消融)",
    }
    labels = [group_labels.get(g, g) for g in groups]

    # 图3：消融实验核心指标对比（通过率 + 零硬违规率 + 缓存命中率）
    fig, axes = plt.subplots(1, 2, figsize=(10.6, 4.4), dpi=220)
    fig.patch.set_facecolor("white")

    x = list(range(len(groups)))
    w = 0.25
    pass_rates = [gs[g]["pass_rate_pct"] for g in groups]
    zero_rates = [gs[g]["zero_hard_violation_rate_pct"] for g in groups]
    cache_rates = [gs[g]["cache_hit_rate_pct"] for g in groups]

    ax = axes[0]
    b1 = ax.bar([i - w for i in x], pass_rates, width=w, label="任务通过率 (%)", color=C_BLUE)
    b2 = ax.bar(x, zero_rates, width=w, label="零硬违规率 (%)", color=C_TEAL)
    b3 = ax.bar([i + w for i in x], cache_rates, width=w, label="缓存命中率 (%)", color="#6366F1")
    for bars in (b1, b2, b3):
        for bar in bars:
            hv = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, hv + 1.8, f"{hv:.0f}", ha="center", va="bottom", fontsize=8)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9)
    ax.set_ylim(0, 134)
    ax.set_ylabel("百分比 (%)", fontsize=9.5)
    ax.set_title("(a) 消融实验：通过率、合规率与缓存命中率", fontsize=10.5, fontweight="bold")
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend(fontsize=7.8, loc="upper center", ncol=3, frameon=True, facecolor="white", framealpha=0.92)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    ax2 = axes[1]
    avg_steps = [gs[g]["avg_steps"] for g in groups]
    avg_tools = [gs[g]["avg_tool_calls"] for g in groups]
    ba = ax2.bar([i - 0.18 for i in x], avg_steps, width=0.35, label="平均运行轮次", color=C_AMBER)
    bb = ax2.bar([i + 0.18 for i in x], avg_tools, width=0.35, label="平均工具调用次数", color="#0EA5E9")
    for bars in (ba, bb):
        for bar in bars:
            hv = bar.get_height()
            ax2.text(bar.get_x() + bar.get_width() / 2, hv + 0.15, f"{hv:.1f}", ha="center", va="bottom", fontsize=8)
    ax2.set_xticks(x)
    ax2.set_xticklabels(labels, fontsize=9)
    ax2.set_ylim(0, max(avg_tools + avg_steps + [4]) * 1.28)
    ax2.set_ylabel("次数", fontsize=9.5)
    ax2.set_title("(b) 消融实验：平均轮次与工具调用次数", fontsize=10.5, fontweight="bold")
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    ax2.legend(fontsize=8, loc="upper right")
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.tight_layout(pad=1.2)
    fig.savefig(FIGURES_DIR / "ablation_comparison.png", bbox_inches="tight")
    plt.close(fig)

    # 图4：Group A 逐用例运行轮次与工具调用分布
    a_rows = [r for r in rows if r["group"] == "A"]
    if a_rows:
        fig, ax = plt.subplots(figsize=(10.2, 4.1), dpi=220)
        fig.patch.set_facecolor("white")
        cids = [r["case_id"] for r in a_rows]
        xi = list(range(len(cids)))
        colors = [C_TEAL if r["passed"] else C_RED for r in a_rows]
        bars = ax.bar([i - 0.18 for i in xi], [r["steps"] for r in a_rows], width=0.35, color=colors, label="ReAct 轮次（绿=通过 / 红=失败）")
        bars2 = ax.bar([i + 0.18 for i in xi], [r["total_tool_calls"] for r in a_rows], width=0.35, color=C_BLUE_LIGHT, edgecolor=C_BLUE, label="工具调用次数")
        for b in bars:
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.15, f"{int(b.get_height())}", ha="center", va="bottom", fontsize=8)
        for b in bars2:
            ax.text(b.get_x() + b.get_width() / 2, b.get_height() + 0.15, f"{int(b.get_height())}", ha="center", va="bottom", fontsize=8)
        max_y = max([r["total_tool_calls"] for r in a_rows] + [r["steps"] for r in a_rows] + [10])
        ax.set_ylim(0, max_y * 1.28)
        ax.set_xticks(xi)
        ax.set_xticklabels(cids, fontsize=9)
        ax.set_ylabel("次数", fontsize=9.5)
        ax.set_title("Group A（完整基线）逐用例运行轮次与工具调用统计", fontsize=11, fontweight="bold")
        ax.grid(axis="y", linestyle="--", alpha=0.4)
        ax.legend(fontsize=8.5, loc="upper center", ncol=2, frameon=True, facecolor="white", framealpha=0.92)
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        fig.tight_layout(pad=0.8)
        fig.savefig(FIGURES_DIR / "group_a_cases.png", bbox_inches="tight")
        plt.close(fig)


def main() -> None:
    draw_architecture(FIGURES_DIR / "system_architecture.png")
    draw_react_flow(FIGURES_DIR / "react_loop.png")
    draw_eval_charts(LOGS_DIR / "eval_summary.json")
    print(f"图表已生成至: {FIGURES_DIR}")


if __name__ == "__main__":
    main()
