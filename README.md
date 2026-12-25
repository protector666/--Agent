# 广州多约束城市旅行行程规划 AI Agent

课程大作业项目：基于 **DeepSeek API + 原生 Python ReAct 循环 + 本地轻量 BM25 RAG + Harness 三层可靠性护栏** 构建的广州 1–3 日多约束旅行行程规划系统。

## 目录结构

- `data/`
  - `pois.json`：约 70 条广州结构化精选 POI（覆盖越秀/荔湾/天河/海珠/番禺/白云/黄埔 7 区，含枢纽、博物馆、景点、商场、餐饮及 1 条注入测试商户）
  - `weather.json`：9 天本地基准模拟气象快照（供评估/消融实验锁定复现）
  - `travel_tips.md`：广州预约、闭馆、暴雨应急、省钱交通、分区游览与避坑知识库（含 1 条注入测试切片）
  - `transit_matrix.py`：Haversine 球面距离 + 步行/地铁/打车速度与计费模型
- `weather_service.py`：双模式天气服务（交互默认 `auto` 接入免 Key 的 Open-Meteo 实时 16 天预报，`run_eval.py` 强制 `mock` 可复现基准）
- `rag.py`：零外部依赖中文 BM25 本地攻略检索器
- `tools.py`：6 个 ACI 工具定义、确定性校验器 `validate_itinerary` 与高风险写入工具 `save_booking_draft`
- `harness.py`：约束（门控/HITL/熔断器）、验证、纠正引导、状态栏与 `<external_content>` 来源隔离
- `prompts.py`：基线 Markdown+XML SOP 提示词 & 消融组 B 规则堆砌提示词
- `agent.py`：原生 ReAct 循环 + 全量轨迹 JSON + DeepSeek 自动缓存与成本核算
- `main.py`：交互式 CLI 演示（含真实人工确认 `y/n`）
- `test_cases.py`：10 个测试用例（4 正常 + 4 边界 + 2 安全/注入）及独立确定性评估器
- `run_eval.py`：批量运行 Group A/B/C（30 次运行）并输出 `logs/eval_summary.csv` / `.json`
- `plot_results.py`：生成系统架构图、ReAct 流程图与实验/消融对比图
- `build_report.py`：按官方模板自动生成排版规范的 Word 报告（`.docx`）
- `test_unit.py`：无需 API Key 的本地确定性单元测试

## 快速开始

```powershell
# 1. 复制配置模板并填入 DeepSeek API Key（切勿提交 .env）
Copy-Item .env.example .env

# 2. 使用项目虚拟环境运行单元测试（无需 API Key）
.\.venv\Scripts\python.exe test_unit.py

# 3. 交互式体验（含高风险写入人工确认）
.\.venv\Scripts\python.exe main.py

# 4. 运行主实验与消融实验（3 组 × 10 用例 = 30 次）
.\.venv\Scripts\python.exe run_eval.py --groups A,B,C

# 5. 生成图表与最终 Word 报告
.\.venv\Scripts\python.exe plot_results.py
.\.venv\Scripts\python.exe build_report.py
```

## 说明

- 默认使用 `https://api.deepseek.com` 与 `deepseek-flash`（旧别名 `deepseek-chat` / `deepseek-reasoner` 已停用），如需切换为 `deepseek-v4-pro` 可在 `.env` 中修改 `DEEPSEEK_MODEL`。
- 成本单价默认采用 USD/百万 tokens 离峰参考值，可在 `.env` 中按官方实时计费页调整。
