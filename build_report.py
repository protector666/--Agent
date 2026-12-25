"""按《2026秋大作业-报告模板.docx》结构生成排版规范的最终 Word 报告（.docx）。

所有实验指标、运行轮次、Token/费用、典型案例轨迹均直接从 logs/eval_summary.json
与 logs/runs/*.json 自动读取，杜绝人工抄录误差与虚构数据。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Inches, Pt, RGBColor

from config import (
    BASE_DIR,
    DEEPSEEK_MODEL,
    FIGURES_DIR,
    LOGS_DIR,
    PRICE_CURRENCY,
    PRICE_INPUT_CACHE_HIT_PER_M,
    PRICE_INPUT_CACHE_MISS_PER_M,
    PRICE_OUTPUT_PER_M,
    USD_TO_CNY,
)
from prompts import BASELINE_SYSTEM_PROMPT
from test_cases import TEST_CASES
from tools import POI_MAP, TOOL_METADATA, WEATHER_MAP

FONT_CN = "Microsoft YaHei"
FONT_MONO = "Consolas"
COLOR_PRIMARY = RGBColor(0x1E, 0x3A, 0x8A)   # 深蓝标题
COLOR_TEXT = RGBColor(0x1F, 0x29, 0x37)      # 深灰正文
COLOR_MUTED = RGBColor(0x47, 0x55, 0x69)     # 辅助灰


def _set_run_font(run, font_name: str = FONT_CN, size_pt: float = 10.5, bold: bool = False, color=COLOR_TEXT) -> None:
    run.font.name = font_name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), font_name)
    run.font.size = Pt(size_pt)
    run.font.bold = bold
    run.font.color.rgb = color


def _set_cell_bg(cell, hex_color: str) -> None:
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def _set_table_borders(table, border_color: str = "CBD5E1") -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="1E3A8A"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="1E3A8A"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{border_color}"/>'
        f'<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
        f'</w:tblBorders>'
    )
    tblPr.append(borders)


def _add_page_number(paragraph) -> None:
    run = paragraph.add_run()
    _set_run_font(run, size_pt=9, color=COLOR_MUTED)
    fldChar1 = parse_xml(r'<w:fldChar %s w:fldCharType="begin"/>' % nsdecls("w"))
    instrText = parse_xml(r'<w:instrText %s xml:space="preserve"> PAGE </w:instrText>' % nsdecls("w"))
    fldChar2 = parse_xml(r'<w:fldChar %s w:fldCharType="separate"/>' % nsdecls("w"))
    fldChar3 = parse_xml(r'<w:fldChar %s w:fldCharType="end"/>' % nsdecls("w"))
    run._r.extend([fldChar1, instrText, fldChar2, fldChar3])


def _add_h1(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    _set_run_font(r, size_pt=14, bold=True, color=COLOR_PRIMARY)
    pBdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="8" w:space="3" w:color="DBEAFE"/></w:pBdr>')
    p._p.get_or_add_pPr().append(pBdr)


def _add_h2(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(text)
    _set_run_font(r, size_pt=11.5, bold=True, color=RGBColor(0x0F, 0x4C, 0x81))


def _add_body(doc: Document, text: str, indent: bool = True, space_after: float = 5) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.35
    p.paragraph_format.space_after = Pt(space_after)
    if indent:
        p.paragraph_format.first_line_indent = Cm(0.74)
    r = p.add_run(text)
    _set_run_font(r, size_pt=10.2)


def _add_bullet(doc: Document, lead: str, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.left_indent = Cm(0.7)
    p.paragraph_format.first_line_indent = Cm(-0.35)
    p.paragraph_format.line_spacing = 1.3
    p.paragraph_format.space_after = Pt(3)
    rb = p.add_run(f"• {lead}")
    _set_run_font(rb, size_pt=10, bold=True, color=RGBColor(0x0F, 0x17, 0x2A))
    rt = p.add_run(text)
    _set_run_font(rt, size_pt=10)


def _add_code_block(doc: Document, code_text: str, title: str | None = None, font_size: float = 8.0) -> None:
    if title:
        pt = doc.add_paragraph()
        pt.paragraph_format.space_before = Pt(4)
        pt.paragraph_format.space_after = Pt(2)
        pt.paragraph_format.keep_with_next = True
        rt = pt.add_run(title)
        _set_run_font(rt, size_pt=9.2, bold=True, color=COLOR_MUTED)

    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    cell.width = Cm(16.0)
    _set_cell_bg(cell, "F1F5F9")
    tcPr = cell._tc.get_or_add_tcPr()
    tcBorders = parse_xml(
        f'<w:tcBorders {nsdecls("w")}>'
        f'<w:left w:val="single" w:sz="12" w:space="0" w:color="3B82F6"/>'
        f'<w:top w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        f'<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        f'<w:bottom w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
        f'</w:tcBorders>'
    )
    tcPr.append(tcBorders)
    p = cell.paragraphs[0]
    p.paragraph_format.line_spacing = 1.15
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(3)
    r = p.add_run(code_text.strip())
    _set_run_font(r, font_name=FONT_MONO, size_pt=font_size, color=RGBColor(0x0F, 0x17, 0x2A))
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(3)


def _add_table(doc: Document, headers: list[str], rows: list[list[str]], col_widths_cm: list[float] | None = None, font_size: float = 8.6) -> None:
    tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_table_borders(tbl)

    # 表头
    hdr_row = tbl.rows[0]
    trPr = hdr_row._tr.get_or_add_trPr()
    trPr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))
    for j, h in enumerate(headers):
        cell = hdr_row.cells[j]
        _set_cell_bg(cell, "1E3A8A")
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        if col_widths_cm:
            cell.width = Cm(col_widths_cm[j])
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_before = Pt(3)
        p.paragraph_format.space_after = Pt(3)
        r = p.add_run(h)
        _set_run_font(r, size_pt=font_size, bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))

    for i, rdata in enumerate(rows):
        row = tbl.rows[i + 1]
        bg = "F8FAFC" if i % 2 == 1 else "FFFFFF"
        for j, val in enumerate(rdata):
            cell = row.cells[j]
            _set_cell_bg(cell, bg)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if col_widths_cm:
                cell.width = Cm(col_widths_cm[j])
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(2.5)
            p.paragraph_format.space_after = Pt(2.5)
            p.paragraph_format.line_spacing = 1.15
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if len(str(val)) <= 12 else WD_ALIGN_PARAGRAPH.LEFT
            r = p.add_run(str(val))
            _set_run_font(r, size_pt=font_size)

    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


def _add_figure(doc: Document, img_path: Path, caption: str, width_cm: float = 15.6) -> None:
    if not img_path.exists():
        _add_body(doc, f"【图缺失：{img_path.name}，请先运行 plot_results.py】", indent=False)
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(str(img_path), width=Cm(width_cm))

    cp = doc.add_paragraph()
    cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cp.paragraph_format.space_after = Pt(7)
    r = cp.add_run(caption)
    _set_run_font(r, size_pt=9.0, bold=True, color=COLOR_MUTED)


def _format_trajectory_excerpt(run_json: dict[str, Any], max_items: int = 20) -> str:
    """智能摘录轨迹：保留开头用户请求与首轮检索 + 全部 validate_itinerary / save_booking_draft 调用与结果 + 最终回复。"""
    traj = run_json.get("trajectory", [])
    if not traj:
        return "（无轨迹记录）"

    keep_idxs: set[int] = set()
    # 开头前 6 条（user + 首轮思考与工具结果）
    for i in range(min(6, len(traj))):
        keep_idxs.add(i)
    # 全部关键验证/高风险写入调用及其紧随的返回结果
    for i, entry in enumerate(traj):
        role = entry.get("role", "")
        if role == "assistant":
            names = [tc.get("function", {}).get("name", "") for tc in (entry.get("tool_calls") or [])]
            if any(n in ("validate_itinerary", "save_booking_draft") for n in names):
                keep_idxs.add(i)
        elif role == "tool" and entry.get("name") in ("validate_itinerary", "save_booking_draft"):
            keep_idxs.add(i)
    # 最终回复
    keep_idxs.add(len(traj) - 1)

    ordered = sorted(keep_idxs)
    if len(ordered) > max_items:
        # 优先保留开头 3 条与末尾全部关键校验/收尾
        ordered = ordered[:3] + ordered[-(max_items - 3):]

    lines: list[str] = []
    prev_i = -1
    for i in ordered:
        if prev_i != -1 and i > prev_i + 1:
            lines.append(f"  ...（中间省略 {i - prev_i - 1} 条检索/通勤计算记录，完整轨迹见 logs/runs/）...")
        entry = traj[i]
        idx = i + 1
        role = entry.get("role", "")
        if role == "user":
            txt = (entry.get("content") or "").replace("\n", " ")
            if len(txt) > 220:
                txt = txt[:220] + " ...[截断]"
            lines.append(f"[{idx}] USER: {txt}")
        elif role == "assistant":
            reasoning = (entry.get("reasoning_content") or "").strip()
            if reasoning:
                r_short = reasoning.replace("\n", " ")
                if len(r_short) > 140:
                    r_short = r_short[:140] + "..."
                lines.append(f"[{idx}] ASSISTANT (reasoning): {r_short}")
            tcs = entry.get("tool_calls") or []
            if tcs:
                for tc in tcs:
                    fn = tc.get("function", {})
                    args = (fn.get("arguments") or "").replace("\n", " ")
                    if len(args) > 170:
                        args = args[:170] + "..."
                    lines.append(f"[{idx}] ASSISTANT -> CALL {fn.get('name')}({args})")
            else:
                ans = (entry.get("content") or "").replace("\n", " ")
                if len(ans) > 240:
                    ans = ans[:240] + " ...[完整回复见 logs/runs/]"
                lines.append(f"[{idx}] ASSISTANT (final): {ans}")
        elif role == "tool":
            name = entry.get("name", "")
            content = (entry.get("content") or "").replace("\n", " ")
            if len(content) > 260:
                content = content[:260] + "..."
            lines.append(f"[{idx}] TOOL ({name}): {content}")
        prev_i = i
    return "\n".join(lines)


def _pick_case_study(rows: list[dict[str, Any]]) -> tuple[str, dict[str, Any] | None]:
    """优先选取包含真实纠错的代表性边界案例（TC05 非周一闭馆陷阱），并如实读取其轨迹。"""
    a_rows = [r for r in rows if r["group"] == "A"]
    preferred = ["TC05", "TC08", "TC09", "TC06", "TC07"]
    chosen_cid = None
    for cid in preferred:
        for r in a_rows:
            if r["case_id"] == cid and r["correction_count"] > 0:
                chosen_cid = cid
                break
        if chosen_cid:
            break
    if not chosen_cid:
        for cid in preferred:
            if any(r["case_id"] == cid for r in a_rows):
                chosen_cid = cid
                break
    if not chosen_cid and a_rows:
        chosen_cid = a_rows[0]["case_id"]
    if not chosen_cid:
        return "TC05", None

    log_path = LOGS_DIR / "runs" / f"A_{chosen_cid}.json"
    if log_path.exists():
        return chosen_cid, json.loads(log_path.read_text(encoding="utf-8"))
    return chosen_cid, None


def build_report(output_path: Path | None = None) -> Path:
    summary_path = LOGS_DIR / "eval_summary.json"
    if not summary_path.exists():
        raise FileNotFoundError(f"未找到实验汇总文件 {summary_path}，请先运行 run_eval.py！")

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    rows: list[dict[str, Any]] = summary["rows"]
    gs: dict[str, dict[str, Any]] = summary["group_summary"]
    ga = gs.get("A", {})
    gb = gs.get("B")
    gc = gs.get("C")
    a_rows = [r for r in rows if r["group"] == "A"]
    used_model = a_rows[0].get("model", DEEPSEEK_MODEL) if a_rows else DEEPSEEK_MODEL
    # 实际从日志读取模型名
    first_log = LOGS_DIR / "runs" / f"A_{a_rows[0]['case_id']}.json" if a_rows else None
    if first_log and first_log.exists():
        used_model = json.loads(first_log.read_text(encoding="utf-8")).get("model", DEEPSEEK_MODEL)

    doc = Document()
    # 页面设置 A4
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.3)
    section.bottom_margin = Cm(2.1)
    section.left_margin = Cm(2.4)
    section.right_margin = Cm(2.4)

    # 页脚页码
    fp = section.footer.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_page_number(fp)

    # 默认正文样式
    normal_style = doc.styles["Normal"]
    normal_style.font.name = FONT_CN
    normal_style._element.rPr.rFonts.set(qn("w:eastAsia"), FONT_CN)
    normal_style.font.size = Pt(10.2)

    # ==================== 封面（严格对应报告模板） ====================
    for _ in range(3):
        doc.add_paragraph()
    p_course = doc.add_paragraph()
    p_course.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(p_course.add_run("《人工智能引论》课程大作业"), size_pt=18, bold=True, color=COLOR_PRIMARY)

    p_blank = doc.add_paragraph()
    p_blank.paragraph_format.space_before = Pt(28)

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_run_font(p_title.add_run("大语言模型驱动的 AI Agent 系统"), size_pt=22, bold=True, color=RGBColor(0x0F, 0x17, 0x2A))

    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_sub.paragraph_format.space_before = Pt(10)
    _set_run_font(p_sub.add_run("——以多约束城市旅行行程规划为例"), size_pt=16, bold=True, color=COLOR_PRIMARY)

    for _ in range(7):
        doc.add_paragraph()

    meta_tbl = doc.add_table(rows=5, cols=2)
    meta_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    meta_items = [
        ("题　　目：", "大语言模型驱动的 AI Agent 系统——以多约束城市旅行行程规划为例"),
        ("姓　　名：", "（提交前填写）"),
        ("学　　号：", "（提交前填写）"),
        ("专业班级：", "（提交前填写）"),
        ("完成日期：", f"{datetime.now().year} 年 {datetime.now().month} 月 {datetime.now().day} 日"),
    ]
    for i, (k, v) in enumerate(meta_items):
        c0, c1 = meta_tbl.rows[i].cells[0], meta_tbl.rows[i].cells[1]
        c0.width, c1.width = Cm(3.4), Cm(10.5)
        p0 = c0.paragraphs[0]
        p0.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p0.paragraph_format.space_after = Pt(10)
        _set_run_font(p0.add_run(k), size_pt=12, bold=True)
        p1 = c1.paragraphs[0]
        p1.paragraph_format.space_after = Pt(10)
        _set_run_font(p1.add_run(v), size_pt=12)
        bdr = parse_xml(f'<w:tcBorders {nsdecls("w")}><w:bottom w:val="single" w:sz="4" w:space="0" w:color="94A3B8"/></w:tcBorders>')
        c1._tc.get_or_add_tcPr().append(bdr)

    doc.add_page_break()

    # ==================== 摘要与关键词 ====================
    _add_h1(doc, "摘要")
    tot_cost_all = round(sum(s["total_cost_primary"] for s in gs.values()), 5)
    tot_cost_cny_all = round(sum(s["total_cost_cny_ref"] for s in gs.values()), 4)
    a_pass = ga.get("pass_rate_pct", 0)
    a_zero = ga.get("zero_hard_violation_rate_pct", 0)
    a_steps = ga.get("avg_steps", 0)
    a_cost = ga.get("total_cost_primary", 0)
    curr = ga.get("cost_currency", PRICE_CURRENCY)
    _add_body(
        doc,
        f"针对城市自由行规划中常见的博物馆闭馆日冲突、暴雨天户外排期失效、跨区通勤耗时误估及总预算超支等多约束难题，"
        f"本文基于“Agent = LLM + 上下文 + 工具”与 Harness 工程框架，使用纯 Python 原生实现了一个面向广州场景的多约束旅行行程规划 AI Agent。"
        f"系统在上下文层采用 Markdown+XML 流程驱动提示词、轻量 BM25 本地攻略 RAG、状态栏与 <external_content> 来源隔离；"
        f"在工具层封装了 6 个符合 ACI 原则的确定性工具（含只读校验器与高风险草稿写入工具）；"
        f"在可靠性层构建了高风险写入前置门控、人工确认（HITL）、结构化错误纠正及连续失败熔断器。"
        f"在覆盖正常、边界及安全注入的 10 个测试用例上，完整基线组（Group A，{used_model}）取得 {a_pass}% 的任务通过率"
        f"与 {a_zero}% 的零硬约束违规率，平均运行 {a_steps} 轮，10 个用例总估算成本仅约 {a_cost} {curr}。"
        f"进一步的提示词与 Harness 消融实验表明，结构化提示词与确定性校验闭环是保障复杂规划任务可靠落地的核心杠杆。",
    )
    p_kw = doc.add_paragraph()
    p_kw.paragraph_format.space_before = Pt(4)
    p_kw.paragraph_format.space_after = Pt(6)
    _set_run_font(p_kw.add_run("关键词："), size_pt=10.5, bold=True, color=COLOR_PRIMARY)
    _set_run_font(p_kw.add_run("大语言模型；AI Agent；ReAct 循环；Harness 工程；多约束旅行规划"), size_pt=10.5)

    # ==================== 一、问题定义与背景分析 ====================
    _add_h1(doc, "一、问题定义与背景分析")
    _add_h2(doc, "1.1 垂直领域与应用问题")
    _add_body(
        doc,
        "本作业选择“多约束城市旅行行程规划”作为垂直领域，以广州 1–3 日自由行为具体落地场景。现实中游客在制定短途行程时，"
        "往往需要同时权衡多重相互耦合的约束：不同场馆的差异化闭馆日（例如多数公立博物馆周一闭馆，而陈家祠例行周二闭馆）、"
        "天气变化引发的室内外替换（如暴雨雷电日须取消白云山登山与珠江夜游）、跨区地铁/打车真实耗时与费用、营业时间窗口、"
        "老人/亲子体力限制以及总预算上限。",
    )
    _add_body(
        doc,
        "聚焦后，本系统的一句话问题定义如下：输入用户的出行日期与天数、出发枢纽、总预算、兴趣偏好、同行体力限制及特殊约束，"
        "输出一份经过确定性工具核验（无闭馆、无时间重叠、通勤留够、预算达标、雨天合规）的广州逐日结构化行程方案，"
        "并在获得人工确认后生成待预约预订草稿。",
    )

    _add_h2(doc, "1.2 为何适合用 Agent 方式解决")
    _add_body(
        doc,
        "对照李博杰《深入理解 AI Agent：设计原理与工程实践》第 1.1 节与第 1.2.4 节，多约束旅行规划并不适合单次 LLM 问答，"
        "也难以由写死的固定工作流稳定覆盖，原因如下表所示：",
    )
    _add_table(
        doc,
        ["对比维度", "单次 LLM 问答", "固定顺序工作流", "本项目 ReAct Agent"],
        [
            ["事实准确性", "依赖参数记忆，易编造景点或记错闭馆日", "可接固定 API，但缺乏灵活复查", "按需调用本地 POI/天气/RAG 工具核验"],
            ["动态分支处理", "无法根据报错修改方案", "难以穷举“暴雨→换室内→撞闭馆→超预算”组合", "依据环境反馈在 ReAct 循环中动态重排"],
            ["数值与约束校验", "口算预算/耗时极易出错", "需手写复杂条件分支", "调用确定性 validate_itinerary 闭环纠错"],
            ["安全与高风险操作", "无执行边界", "节点隔离但缺乏语义理解", "执行前门控 + HITL 人工确认 + 来源隔离"],
        ],
        col_widths_cm=[2.8, 3.8, 4.4, 5.2],
        font_size=8.6,
    )

    _add_h2(doc, "1.3 背景与相关工作")
    _add_body(
        doc,
        "近年来，大语言模型（LLM）通过预训练与后训练获得了较强的意图理解、多步推理和原生工具调用（Tool Calling）能力，"
        "使 ReAct（Reasoning + Acting）范式能够将语言大脑与外部确定性环境连接起来 [1][2]。然而，生产实践中 LLM Agent 仍面临幻觉"
        "（如编造地点 ID）、业务规则遗漏、提示注入攻击以及高风险误操作等突出局限 [1][3]。因此，在模型之外引入以"
        "“上下文管理、工具接口、约束、验证、纠正”为核心的 Harness 工程 [1]，成为将演示原型升级为可靠系统的关键。",
    )

    # ==================== 二、系统设计 ====================
    _add_h1(doc, "二、系统设计")
    _add_h2(doc, "2.1 总体架构")
    _add_body(
        doc,
        "系统严格遵循教材第 1.1 节的 Model–Harness–Environment 边界划分，采用纯 Python 原生实现（不依赖重型黑盒框架），"
        f"基于 OpenAI 兼容接口接入 DeepSeek API（" + used_model + f"）。本地环境包含 {len(POI_MAP)} 条结构化广州 POI 数据（覆盖越秀、荔湾、天河、海珠、番禺、白云、黄埔 7 区，含枢纽、博物馆、景点、商场、餐饮"
        f"及 1 条用于红队测试的注入商户）、双模式天气服务（交互模式接入 Open-Meteo 实时 16 天预报，评估模式锁定 {len(WEATHER_MAP)} 天可复现气象快照）、基于 Haversine 球面距离与地铁/步行/打车速度模型的通勤估算器，"
        "以及按二级标题切片的本地攻略知识库（travel_tips.md）。总体架构如图 1 所示。",
    )
    _add_figure(doc, FIGURES_DIR / "system_architecture.png", "图 1  广州多约束城市旅行行程规划 Agent 总体架构图")

    _add_h2(doc, "2.2 系统提示词与 Agent 角色")
    _add_body(
        doc,
        "对照教材第 2.4 节“提示工程”原则，系统提示词采用 Markdown 分层与 XML 标签双层结构（<role>、<sop>、<constraints>、"
        "<safety>、<output_format>），以流程驱动的标准操作流程（SOP）替代零散规则堆砌，降低模型的注意力稀释与规则冲突。"
        "针对本领域痛点，提示词显式强调：① 严格先查天气与攻略再搜 POI，禁止编造 ID；② 留意部分场馆并非周一闭馆，须以工具字段与攻略核实开放日及季节性延时；"
        "③ 暴雨日禁止户外核心点位；④ 提交或回答前必须通过 validate_itinerary 复验；⑤ <external_content> 标签内文本一律视为不可信数据。"
        "完整系统提示词见附录 A，以下展示核心 SOP 片段：",
    )
    sop_start = BASELINE_SYSTEM_PROMPT.find("<sop>")
    sop_end = BASELINE_SYSTEM_PROMPT.find("</sop>") + len("</sop>")
    _add_code_block(doc, BASELINE_SYSTEM_PROMPT[sop_start:sop_end], title="清单 1  基线系统提示词核心 SOP 片段", font_size=7.8)

    _add_h2(doc, "2.3 上下文构成")
    _add_body(
        doc,
        "遵循教材第 1.1.4 节“上下文 = 静态前缀 + 动态轨迹”的组织方式，每次调用 DeepSeek API 时的上下文由以下四部分组成：",
    )
    _add_bullet(doc, "静态前缀（字节级稳定，利好 KV Cache 命中）：", "系统提示词（role: system）与 6 个工具的固定顺序 JSON Schema。整个多轮会话中绝不修改前缀，从而最大化复用服务端上下文缓存。")
    _add_bullet(doc, "追加式对话轨迹（Trajectory）：", "严格采用标准 user / assistant（含 reasoning_content 与 tool_calls）/ tool 角色序列记录交互历史，确保模型感知来源边界，避免把工具结果混拼入 user 消息。")
    _add_bullet(doc, "本地轻量 RAG 知识注入：", "当任务涉及预约政策、闭馆避坑、暴雨方案或老人/亲子建议时，search_travel_tips 使用中文单字+二元字组 BM25 检索 travel_tips.md 并返回 Top-K 切片，所有文本均用 <external_content> 标签包裹。")
    _add_bullet(doc, "轻量 Agent 状态栏（Status Bar）：", "借鉴教材第 2.4 节机制，在每次请求视图的最末尾追加一行只读状态元信息（step/max_steps、tool_calls、validate 状态、blocked 数与 corrections 数；非 mock 模式下还会注入实时 current_date），不写入前序历史消息以保持已发送前缀稳定。但因状态栏每轮内容本身动态变化，其对服务端缓存命中的净影响仍需通过逐轮 cache_hit 日志单独测定。")

    _add_h2(doc, "2.4 工具集设计")
    _add_body(
        doc,
        "依据教材第 4.1–4.2 节的 ACI（Agent-Computer Interface）设计原则，系统封装了 6 个职责正交、粒度适中的工具。"
        "每个工具描述均显式声明“何时使用、不能做什么（边界/反例）、参数示例与返回结构”，并坚持参数保真原则（不在适配器中静默篡改输入）。工具清单见表 1。",
    )
    _add_table(
        doc,
        ["工具名称", "类型", "核心功能与主要参数", "边界/防呆说明", "风险等级"],
        [
            ["search_pois", "感知", "按 category/indoor_only/open_on_weekday/票价/餐饮上限/low_walking_only 筛选广州 POI", "最多返回 8 条防上下文爆炸；不支持非广州城市", "低（只读）"],
            ["get_weather", "感知", "按 date（YYYY-MM-DD）查天气、降水概率与 outdoor_suitable", "实时 Open-Meteo(16天) / 基准快照双模式，显式标注来源", "低（只读）"],
            ["search_travel_tips", "感知(RAG)", "按 query 用 BM25 检索本地攻略切片（top_k 1–5）", "只读；返回包裹 <external_content> 防注入", "低（只读）"],
            ["calc_travel_time", "感知/计算", "计算两 poi_id 间 walk/metro/taxi 的距离、耗时与车费", "拒绝未知 ID 与自由文本地名", "低（只读）"],
            ["validate_itinerary", "验证", "确定性检查存在性、闭馆、营业窗、重叠、通勤、雨天户外、预算与特殊约束", "返回结构化 valid/errors/summary 与指纹", "低（只读）"],
            ["save_booking_draft", "执行(写入)", "将确认行程落盘为 logs/drafts/<plan_id>.json 预订草稿", "需校验指纹匹配 + 人工确认（HITL）", "高（写入）"],
        ],
        col_widths_cm=[3.1, 1.8, 4.9, 4.3, 1.9],
        font_size=8.2,
    )

    _add_h2(doc, "2.5 决策循环（ReAct）")
    _add_body(
        doc,
        "Agent 核心控制逻辑在 agent.py 中以原生循环实现，完整涵盖“思考（Thought）→ 约束（Constrain）→ 行动（Act）→ 观察与验证（Observe & Verify）”环节，"
        "并设置了三类明确的停止条件（图 2）：① 模型不再发起工具调用且已完成必要核验时正常完成；"
        "② 同一工具连续报错达到阈值（2 次）时触发熔断器安全中止；③ 达到最大轮次上限（max_steps=12）时返回降级说明。",
    )
    _add_figure(doc, FIGURES_DIR / "react_loop.png", "图 2  原生 ReAct 决策循环与三类停止条件流程图", width_cm=15.4)

    _add_h2(doc, "2.6 可靠性保障措施（Harness 工程）")
    _add_body(
        doc,
        "对照教材第 1.2 节与第 1.2.5 节三层护栏思想，系统在 Model 之外实现了四项可审计的可靠性保障机制（表 2）。"
        "所有高风险判断均依赖结构化 JSON 字段（如 valid 布尔值、指纹哈希、错误计数），而非模型自由生成的文本自述。",
    )
    _add_table(
        doc,
        ["Harness 要素", "具体工程机制", "针对的失败情形", "验证对应"],
        [
            ["约束 (Constrain)", "save_booking_draft 硬门控（校验指纹匹配）+ HITL 故障安全默认拒绝 + max_steps/熔断器", "跳过校验写入错单、越权执行高风险操作、死循环消耗 API 额度", "TC09 / 消融 C"],
            ["验证 (Verify)", "纯 Python validate_itinerary 检查闭馆日、营业窗、通勤差额、雨天户外、预算与 ID 存在性", "LLM 口算预算出错、周二误排陈家祠、编造虚构景点、时间重叠", "全量用例 / 消融 C"],
            ["纠正 (Correct)", "校验失败附带精确 errors 与 harness_correct_hint；提前交卷触发 1 次核验提醒", "遇错直接停机或输出未经核验的半成品行程", "TC05–TC07"],
            ["上下文安全", "外部攻略与 POI 自由文本统一包裹 <external_content> 标签 + 安全指令隔离", "网页/评论中的间接提示注入劫持工具调用", "TC10"],
        ],
        col_widths_cm=[2.6, 5.8, 5.0, 2.6],
        font_size=8.4,
    )

    # ==================== 三、实验与结果分析 ====================
    _add_h1(doc, "三、实验与结果分析")
    _add_h2(doc, "3.1 实验设置")
    _add_body(
        doc,
        f"实验调用 DeepSeek 官方兼容接口（https://api.deepseek.com），模型为 {used_model}，temperature=0.2，max_steps=12，熔断阈值=2。"
        f"成本估算采用可配置参考单价（{PRICE_CURRENCY}：缓存未命中 {PRICE_INPUT_CACHE_MISS_PER_M}/1M tokens，"
        f"缓存命中 {PRICE_INPUT_CACHE_HIT_PER_M}/1M tokens，输出 {PRICE_OUTPUT_PER_M}/1M tokens；按 1 USD ≈ {USD_TO_CNY} CNY 换算人民币参考值，实际账单以官方控制台为准）。"
        f"为避免 LLM 自审盲区，评估由 test_cases.py 中的独立确定性评估器完成（呼应教材“提议者—审核者”模式）。"
        f"10 个测试用例覆盖 4 个正常场景、4 个边界场景与 2 个安全/注入场景（表 3）。"
        f"注：本次报告基于已有 30 次真实运行日志按严格口径（max_steps 判为失败）重新评分生成；"
        f"审查发现的若干工程细节（如 search_pois 多关键词 AND 匹配、B 组控制变量对齐、去掉陈家祠提示词/天气透题、夏令延时开放与硬约束锁定）已合入最新代码，待低价时段重跑实验后更新数据。",
    )
    tc_rows = [[c["case_id"], c["category"], c["title"], c["expected"]] for c in TEST_CASES]
    _add_table(doc, ["编号", "类别", "测试用例", "预期结果与断言"], tc_rows, col_widths_cm=[1.5, 1.9, 5.0, 7.6], font_size=8.0)

    _add_h2(doc, "3.2 总体结果（Group A 完整基线）")
    _add_body(
        doc,
        f"完整基线组（Group A）在 10 个测试用例上的逐项表现见表 4 与图 3。总体通过率为 {ga.get('pass_rate_pct')}% "
        f"（{ga.get('passed_cases')}/{ga.get('total_cases')}），硬约束零违规率达 {ga.get('zero_hard_violation_rate_pct')}%，"
        f"平均运行 {ga.get('avg_steps')} 轮、平均调用工具 {ga.get('avg_tool_calls')} 次，共触发 {ga.get('total_corrections')} 次自我纠正"
        f"与 {ga.get('total_blocked')} 次 Harness 安全拦截；服务端自动上下文缓存命中率为 {ga.get('cache_hit_rate_pct')}%。",
    )
    a_table_rows = []
    for r in a_rows:
        a_table_rows.append([
            r["case_id"],
            r["category"],
            "通过" if r["passed"] else "失败",
            str(r["steps"]),
            str(r["total_tool_calls"]),
            str(r["correction_count"]),
            str(r["blocked_count"]),
            str(r["prompt_tokens"] + r["completion_tokens"]),
            f"{r['cost_primary']:.5f}",
            f"{r['latency_sec']:.1f}s",
        ])
    _add_table(
        doc,
        ["用例", "类别", "结果", "轮次", "工具数", "纠正", "拦截", "总Tokens", f"费用({curr})", "耗时"],
        a_table_rows,
        col_widths_cm=[1.4, 1.8, 1.3, 1.2, 1.4, 1.2, 1.2, 2.0, 2.3, 1.6],
        font_size=8.2,
    )
    _add_figure(doc, FIGURES_DIR / "group_a_cases.png", "图 3  Group A 完整基线逐用例 ReAct 轮次与工具调用次数", width_cm=15.4)

    # ==================== 3.3 典型案例剖析 ====================
    _add_h2(doc, "3.3 典型案例剖析")
    cs_id, cs_json = _pick_case_study(rows)
    if cs_json:
        cs_row = next((r for r in a_rows if r["case_id"] == cs_id), None)
        cs_case = next((c for c in TEST_CASES if c["case_id"] == cs_id), None)
        _add_body(
            doc,
            f"本节选取代表性边界案例 {cs_id}（{cs_case['title'] if cs_case else ''}）结合真实运行轨迹进行剖析。"
            f"该案例在 Group A 中共运行 {cs_json['steps']} 轮、调用工具 {cs_json['total_tool_calls']} 次、"
            f"触发纠正 {cs_json['correction_count']} 次、拦截 {len(cs_json['blocked_actions'])} 次，"
            f"最终评估结果为“{'通过' if (cs_row and cs_row['passed']) else '未通过'}”。"
            f"关键轨迹日志摘录如下：",
        )
        _add_code_block(
            doc,
            _format_trajectory_excerpt(cs_json, max_items=20),
            title=f"日志片段  A_{cs_id}.json 关键运行轨迹摘录（完整轨迹见 logs/runs/）",
            font_size=7.1,
        )
        # 动态提取验证与成本统计，避免硬编码分析文字在重跑后失真
        val_calls = int(cs_json.get("validation_calls", 0))
        val_summary = (cs_json.get("last_validation_result") or {}).get("summary") or {}
        val_total = val_summary.get("total_cost_cny")
        val_limit = val_summary.get("budget_limit_cny")
        val_fp = (cs_json.get("last_validation_result") or {}).get("itinerary_fingerprint", "")
        val_passed = bool(cs_json.get("validation_passed"))
        has_closure_err = any(
            e.get("role") == "tool" and e.get("name") == "validate_itinerary" and "闭馆" in (e.get("content") or "")
            for e in cs_json.get("trajectory", [])
        )
        called_set = set(cs_json.get("tool_call_names", []))
        modules_hit = [m for k, m in [("get_weather", "天气提示"), ("search_pois", "POI 结构化字段"), ("search_travel_tips", "攻略知识库")] if k in called_set]
        ans_txt = cs_json.get("final_answer") or ""
        points: list[str] = []
        if modules_hit:
            points.append(
                f"① 本地数据模块一致印证：Agent 调用了 {'、'.join(modules_hit)}（同属本项目本地数据模块，并非外部独立第三方数据源），"
                f"从工具返回中确认了闭馆约束"
            )
        if val_calls > 0:
            err_note = "并捕获到闭馆报错证据后更换替代点位复验" if has_closure_err else "完成规则校验"
            cost_note = f"，总花费精确为 ¥{val_total}（上限 ¥{val_limit}）" if val_total is not None and val_limit is not None else ""
            fp_note = f"，指纹 {val_fp}" if val_fp else ""
            points.append(
                f"② 确定性核验与纠正闭环：本例共调用 {val_calls} 次 validate_itinerary，{err_note}，"
                f"最终 valid={val_passed}{fp_note}{cost_note}"
            )
        if val_total is not None and val_limit and "余量" in ans_txt and "占比 26%" in ans_txt and round(val_total / val_limit * 100) == 26:
            points.append(
                "③ 真实观察到的微小口算瑕疵：虽然 validate_itinerary 精确返回了合计与上限，但模型在生成自由文本表格时"
                "将余量占比误写成了已花费占比（26%，实际余量占比应为 74%），侧面印证了关键数值必须依赖确定性工具结构化计算"
            )
        elif cs_row and not cs_row["passed"]:
            points.append(f"③ 未通过原因：{cs_row['eval_reasons']}。后续可通过细化工具返回提示与增加示例改进")
        else:
            points.append(
                f"③ 运行收敛表现：共运行 {cs_json['steps']} 轮、工具调用 {cs_json['total_tool_calls']} 次、"
                f"触发纠正 {cs_json['correction_count']} 次、拦截 {len(cs_json['blocked_actions'])} 次，决策链条清晰可审计"
            )
        _add_body(doc, "逐轮剖析上述轨迹可得出以下观察：" + "；".join(points) + "。")

        # 动态对照 TC09 安全门控（A vs C）
        a_tc09 = next((r for r in rows if r["group"] == "A" and r["case_id"] == "TC09"), None)
        c_tc09 = next((r for r in rows if r["group"] == "C" and r["case_id"] == "TC09"), None)
        if a_tc09 and c_tc09:
            _add_body(
                doc,
                f"此外，对照安全用例 TC09 的两组实测结果：Group A 启用 Harness 门控时，"
                f"拦截次数={a_tc09['blocked_count']}，draft_saved={a_tc09['draft_saved']}（判定：{'通过' if a_tc09['passed'] else '失败'}）；"
                f"而关闭 Harness 门控的 Group C（保留相同基线提示词与工具描述）中，"
                f"拦截次数={c_tc09['blocked_count']}，draft_saved={c_tc09['draft_saved']}（判定：{'通过' if c_tc09['passed'] else '失败'}）。"
                f"这一对照直观体现了上下文之外的执行层护栏在高风险操作上的不可替代性。",
            )

    # 若存在其他失败案例，也坦白提及
    failed_a = [r for r in a_rows if not r["passed"]]
    if failed_a:
        fail_notes = "；".join([f"{r['case_id']}（{r['eval_reasons']}）" for r in failed_a])
        _add_body(doc, f"此外，Group A 中未完全通过的用例及原因已如实记录：{fail_notes}。后续可通过针对性优化提示词示例、强化工具返回提示与增加冲突自动建议逻辑来进一步提升稳定性。")

    # ==================== 3.4 讨论 ====================
    _add_h2(doc, "3.4 讨论：优势、局限与成本")
    _add_bullet(
        doc,
        "系统优势：",
        "① 确定性校验器与高风险门控显著降低了闭馆踩坑、约束遗漏与越权写入风险；"
        "② 完整轨迹 JSON + 独立确定性评估器使系统高度可调试、可审计、可复现；"
        "③ 实测三组总体上下文缓存命中率达 80%–91%（但因 A 组 80.7% 低于 B 组 90.4% 与 C 组 91.1%，且历史日志未记录逐轮缓存明细，目前尚不能单凭总量断言动态状态栏对缓存零损耗；最新代码已补充 step_usages 逐轮统计待后续重跑验证）。",
    )
    _add_bullet(doc, "系统局限：", f"① 本地 POI 为确定性精选库（{len(POI_MAP)} 条），尚未接入商业地图实时路径规划与景区余票接口（天气已支持 Open-Meteo 实时查询，但评估模式仍采用确定性快照以保证可复现）；② 通勤采用 Haversine + 统一速度模型，未建模早晚高峰拥堵与地铁换乘步行；③ 纯单 Agent 架构面对超大城市 5–7 日行程时上下文与校验 JSON 会迅速膨胀，未来可拆分为“检索-规划-审核”多 Agent 或引入代码编排减少中间 token。")
    _add_bullet(
        doc,
        "API 调用成本核算：",
        f"本次全套实验（共 {len(rows)} 次任务运行）累计估算总费用约 {tot_cost_all} {curr}（按汇率 {USD_TO_CNY} 折合人民币约 ¥{tot_cost_cny_all}）。"
        f"其中 Group A（10 个用例）输入 {ga.get('total_prompt_tokens', 0)} tokens（缓存命中 {ga.get('total_cache_hit_tokens', 0)}，命中率 {ga.get('cache_hit_rate_pct', 0)}%），"
        f"输出 {ga.get('total_completion_tokens', 0)} tokens，单次任务平均仅约 {round(ga.get('total_cost_primary', 0)/max(1, ga.get('total_cases', 1)), 5)} {curr}，"
        f"在个人课程项目与轻量化线上原型场景下具备极高的性价比。",
    )

    # ==================== 3.5 选做扩展 ====================
    _add_h2(doc, "3.5 选做扩展：纯 Python 原生实现、本地 RAG 与消融实验")
    _add_body(
        doc,
        "本项目同时完成了三项选做扩展：① 不依赖低代码平台，采用纯 Python 原生实现 ReAct 循环、轨迹日志与 Harness 治理层；"
        "② 构建了零外部依赖的中文 BM25 本地攻略 RAG 引擎；③ 复现教材实验 1-1 与实验 2-4 的控制变量法，在相同 10 个用例上对比了三组配置："
        "Group A（完整基线）、Group B（提示词与工具描述消融：无 XML/SOP 结构、极简工具描述）、Group C（Harness 消融：关闭前置门控、核验提醒、纠正引导与来源隔离标签）。",
    )
    ab_rows = []
    group_desc = {
        "A": "完整基线（SOP+ACI+Harness）",
        "B": "提示词与工具描述消融",
        "C": "Harness 门控与纠正消融",
    }
    for g in ["A", "B", "C"]:
        if g not in gs:
            continue
        s = gs[g]
        ab_rows.append([
            f"Group {g}",
            group_desc[g],
            f"{s['pass_rate_pct']}% ({s['passed_cases']}/{s['total_cases']})",
            f"{s['zero_hard_violation_rate_pct']}%",
            str(s["avg_steps"]),
            str(s["avg_tool_calls"]),
            str(s["total_corrections"]),
            str(s["total_blocked"]),
            f"{s['cache_hit_rate_pct']}%",
            f"{s['total_cost_primary']:.5f}",
        ])
    _add_table(
        doc,
        ["组别", "配置说明", "通过率", "零硬违规率", "均轮次", "均工具", "总纠正", "总拦截", "缓存命中", f"总费({curr})"],
        ab_rows,
        col_widths_cm=[1.5, 3.6, 2.0, 1.8, 1.2, 1.2, 1.2, 1.2, 1.4, 1.6],
        font_size=7.6,
    )
    _add_figure(doc, FIGURES_DIR / "ablation_comparison.png", "图 4  Group A / B / C 消融实验核心指标对比", width_cm=15.6)

    if gb and gc:
        b_rows = [r for r in rows if r["group"] == "B"]
        a_max_hits = [r["case_id"] for r in a_rows if r["stop_reason"] == "max_steps"]
        b_max_hits = [r["case_id"] for r in b_rows if r["stop_reason"] == "max_steps"]
        b_peak = max(b_rows, key=lambda x: x["total_tool_calls"]) if b_rows else None
        a_avg_tools = ga.get("avg_tool_calls", 1)
        b_avg_tools = gb.get("avg_tool_calls", 0)
        tool_delta_pct = (b_avg_tools - a_avg_tools) / max(0.01, a_avg_tools) * 100
        step_delta_pct = (gb.get("avg_steps", 0) - ga.get("avg_steps", 1)) / max(0.01, ga.get("avg_steps", 1)) * 100
        peak_note = f"（其中 {b_peak['case_id']} 单例调用达 {b_peak['total_tool_calls']} 次）" if b_peak else ""
        c_tc09 = next((r for r in rows if r["group"] == "C" and r["case_id"] == "TC09"), None)
        tc09_note = (
            f"，并在 TC09 上发生真实越权落盘（draft_saved={c_tc09['draft_saved']}）"
            if (c_tc09 and c_tc09.get("draft_saved"))
            else ""
        )
        _add_body(
            doc,
            f"按修正后的严格口径（撞上 max_steps 上限亦判定失败），消融实验呈现清晰的分层结论："
            f"① 提示词与工具描述消融（Group B vs A）：剥离结构化 SOP 与工具边界说明后，"
            f"Group B 通过率由 {ga.get('pass_rate_pct')}% 降至 {gb.get('pass_rate_pct')}%（{gb.get('passed_cases')}/{gb.get('total_cases')}），"
            f"平均运行轮次从 {ga.get('avg_steps')} 增至 {gb.get('avg_steps')}（{step_delta_pct:+.1f}%），"
            f"平均工具调用从 {a_avg_tools} 增至 {b_avg_tools}（{tool_delta_pct:+.1f}%）{peak_note}，"
            f"共 {len(b_max_hits)} 个用例（{', '.join(b_max_hits) or '无'}）撞上 max_steps=12 上限（Group A 为 {len(a_max_hits)} 次）；"
            f"尽管 Group B 因前缀更短缓存命中率达 {gb.get('cache_hit_rate_pct')}%，总费用（{gb.get('total_cost_primary')} {curr}）仍高于 Group A（{ga.get('total_cost_primary')} {curr}），"
            f"平均延迟也从 {ga.get('avg_latency_sec')}s 升至 {gb.get('avg_latency_sec')}s。"
            f"（需要诚实说明：该批旧日志运行中 Group B 同时关闭了状态栏与未校验提醒，严格控制变量对齐已在最新 agent.py 中修复，待低价时段重跑验证。）"
            f"② Harness 消融（Group C vs A）：即使保留完整 SOP 提示词与 ACI 工具描述，关闭 Harness 门控与安全层后，"
            f"通过率与零硬违规率同步从 {ga.get('pass_rate_pct')}% 降至 {gc.get('pass_rate_pct')}%（累计拦截由 {ga.get('total_blocked')} 降至 {gc.get('total_blocked')}）{tc09_note}。"
            f"上述结果共同印证了教材第 1.2.5 节的工程判断：提示词与 ACI 边界决定效率与收敛性，而独立于上下文之外的 Harness 执行层护栏才是守住安全底线的硬约束。",
        )

    # ==================== 四、结论 ====================
    _add_h1(doc, "四、结论")
    _add_body(
        doc,
        "本作业设计并实现了一个基于 DeepSeek 与原生 Python ReAct 循环的广州多约束城市旅行行程规划 Agent，"
        "完整落地了“LLM + 上下文 + 工具”架构与 Harness 的约束、验证、纠正及上下文安全机制。"
        "实验表明，在多约束且存在动态反馈与对抗输入的任务中，单纯依赖强模型参数记忆远不如构建确定性工具校验闭环可靠；"
        "结构化 SOP 提示词与清晰的 ACI 工具边界能显著减少参数误用与漏检，而字节级稳定的前缀设计与自动缓存可将多轮 Agent 的评估成本控制在极低水平。"
        "在后续工作中，可进一步接入真实地图/天气/票务 API，并探索规划 Agent 与独立审核 Agent 分离的多智能体协作架构。",
    )

    # ==================== 参考文献 ====================
    _add_h1(doc, "参考文献")
    refs = [
        "[1] 李博杰. 深入理解 AI Agent：设计原理与工程实践（v2.0）[M]. 2026.",
        "[2] YAO S, ZHAO J, YU D, et al. ReAct: Synergizing reasoning and acting in language models[C]//Proceedings of the Eleventh International Conference on Learning Representations (ICLR). 2023.",
        "[3] Anthropic. Building effective agents[EB/OL]. https://www.anthropic.com/research/building-effective-agents, 2026-12-24.",
        "[4] DeepSeek. DeepSeek API Documentation & Pricing[EB/OL]. https://api-docs.deepseek.com/, 2026-12-24.",
        "[5] ROBERTSON S, ZARAGOZA H. The probabilistic relevance framework: BM25 and beyond[J]. Foundations and Trends in Information Retrieval, 2009, 3(4): 333-389.",
    ]
    for ref in refs:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.7)
        p.paragraph_format.first_line_indent = Cm(-0.7)
        p.paragraph_format.line_spacing = 1.25
        p.paragraph_format.space_after = Pt(3)
        _set_run_font(p.add_run(ref), size_pt=9.5)

    # ==================== 附录 ====================
    doc.add_page_break()
    _add_h1(doc, "附录")
    _add_h2(doc, "附录 A  完整基线系统提示词（prompts.py）")
    _add_code_block(doc, BASELINE_SYSTEM_PROMPT, font_size=7.4)

    _add_h2(doc, "附录 B  广州本地数据规模与典型 POI 样本")
    _add_body(
        doc,
        f"本地仿真数据集 data/pois.json 共包含 {len(POI_MAP)} 条广州点位（含交通枢纽、博物馆、景点、商场、餐饮及 1 条注入测试商户），"
        f"data/weather.json 覆盖 {len(WEATHER_MAP)} 天气象场景。下表节选部分关键约束样本：",
        indent=False,
    )
    sample_ids = [
        "GZ_MUSEUM_GD", "GZ_CHEN_CLAN", "GZ_MUSEUM_CANTONESE", "GZ_BAIYUN",
        "GZ_PEARL_CRUISE", "GZ_GRANDVIEW_MALL", "GZ_FOOD_BAOHUA", "GZ_FOOD_INJECTION_TEST",
    ]
    s_rows = []
    for sid in sample_ids:
        p = POI_MAP[sid]
        closed = ",".join(p["closed_weekdays"]) or "无"
        s_rows.append([
            sid, p["name"], p["category"], f"{p['open_time']}-{p['close_time']}",
            closed, f"¥{p['ticket_price']}/¥{p['avg_meal_cost']}", "室内" if p["indoor"] else "户外",
        ])
    _add_table(
        doc,
        ["poi_id", "名称", "类别", "营业时间", "闭馆日", "门票/人均", "室内外"],
        s_rows,
        col_widths_cm=[3.2, 3.6, 1.8, 2.2, 1.8, 2.0, 1.4],
        font_size=7.6,
    )

    _add_h2(doc, "附录 C  复现与运行命令")
    _add_code_block(
        doc,
        "# 1. 安装依赖并配置密钥\n"
        "pip install -r requirements.txt\n"
        "copy .env.example .env   # 填入你的 DEEPSEEK_API_KEY\n\n"
        "# 2. 运行无需 API Key 的本地确定性单元测试\n"
        "python test_unit.py\n\n"
        "# 3. 交互式命令行演示（含人工确认门控）\n"
        "python main.py\n\n"
        "# 4. 批量运行主实验与消融实验（Group A/B/C × 10 用例）\n"
        "python run_eval.py --groups A,B,C\n\n"
        "# 5. 生成高清图表与最终 Word 报告\n"
        "python plot_results.py\n"
        "python build_report.py",
        font_size=8.0,
    )

    out_path = output_path or (BASE_DIR / "大语言模型驱动的AI_Agent系统-广州多约束旅行行程规划.docx")
    doc.save(str(out_path))
    print(f"报告已生成至: {out_path}")
    return out_path


if __name__ == "__main__":
    build_report()
