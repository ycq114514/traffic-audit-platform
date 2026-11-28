# 网站流量审计平台前端

基于 Vue 3 + TypeScript + Vite + Vue Router + Pinia + Element Plus + ECharts。
接口以真实后端 `openapi.json` 与 `FRONTEND_INTEGRATION.md` 为准；真实响应在 `src/api/index.ts` 集中归一化为页面视图模型，页面与 mock 不直接依赖后端 DTO。

## 启动说明

```bash
npm install
npm run dev      # 开发服务，默认 http://localhost:5173
npm run build    # 生产构建（含 vue-tsc 类型检查）
npm run preview  # 预览构建产物
```

要求 Node.js ≥ 18（开发环境为 Node 22 / npm 10）。

页面入口：

| 路由 | 页面 |
| --- | --- |
| /imports | 数据接入（上传、解析预览、确认导入、批次进度与重试） |
| /dashboard | 流量概览（指标卡、趋势/状态码/路径/IP 图表，点击跳日志页） |
| /logs | 日志检索（筛选写入 URL、后端分页、详情抽屉） |
| /events | 异常事件（风险等级与复核状态分列、智能审计入口） |
| /audits、/audits/:id | 审计工作台（任务列表、进度时间线、报告、证据面板） |
| /knowledge | 知识库（文档、版本、片段、重新索引） |

## mock / 真实接口切换

统一入口为环境变量 `VITE_USE_MOCK`（`.env` 文件）：

```dotenv
VITE_USE_MOCK=false   # 默认：真实接口（请求 VITE_API_BASE，默认 /api/v1）
VITE_USE_MOCK=true    # 内置模拟数据，无需后端
```

- 切换后需重启 `npm run dev`。
- mock 模式下界面右上角常驻橙色「模拟数据模式」标记；真实模式不显示。
- 真实模式默认通过 Vite 代理把 `/api` 转发到 `http://127.0.0.1:8000`（见 `vite.config.ts` 的 `server.proxy`）。请统一使用同一主机名访问，避免 localhost 与 127.0.0.1 混用导致 Cookie 站点问题。
- 真实模式使用同源部署 + HttpOnly 会话 Cookie（`credentials: 'same-origin'`），不把凭据放在 SSE 订阅 URL 中。

## 登录与演示数据（真实模式）

- 未登录访问任意页面会跳转 `/login`；登录页完成 POST `/auth/login`，刷新时通过 GET `/auth/me` 恢复会话并取回 `csrf_token`。
- 所有 POST/PATCH 与 multipart 上传自动携带 `X-CSRF-Token`；业务请求 401 统一清除会话并回登录页。
- 开发账号：`admin` / `local-dev-only`（仅本地联调使用，不要提交到生产环境）。
- 内置演示站点数据在固定历史时段：请将全局时间范围设为 **2026-11-10 00:00—00:02（UTC）**，再查看概览、日志与事件；批次 `time_end` 是最后一条记录时间，作为查询条件时请把 end 设得更晚。
- 审计的 `analysis_mode`：rules（规则流程）/ react（模型驱动）/ react_fallback（模型异常回退，任务为 partial）。succeeded 仅表示任务执行完成，不代表网站安全。

## 模拟数据说明

- `src/mocks/data.ts` 用固定种子生成同一批日志，同时支撑概览图表、日志列表、异常事件（event_001 路径扫描、event_002 登录高频、event_003 已复核误报）、证据（evidence_001~006）与审计报告，数值互相一致。
- mock 审计流程用定时器模拟多步工具调用（query_logs / aggregate_traffic / get_event_evidence / search_knowledge / compare_baseline），产出带 `evidence_ids` 引用的结构化报告；SSE 事件带递增 `id`，支持 Last-Event-ID 断线恢复。
- 演示失败流程：创建审计时问题中包含「失败演示」四个字，任务会在基线对比步骤失败，可体验失败重试。
- 网站「企业门户」的日志不含耗时字段，用于演示概览页「暂无该指标」的降级展示。

## 已对接接口清单（前缀 /api/v1，字段 snake_case）

统一约定：

- 列表请求 `page`/`page_size`（page 从 1 开始，page_size ≤ 100），响应 `items`/`total`/`page`/`page_size`；**网站、批次、文档列表同样为分页对象**，前端取 `items`（站点选择器会拉取全部分页）。
- 错误格式 `{"error": {"code", "message", "request_id"}}`；时间范围为带偏移 ISO 8601，start 包含、end 不包含。
- 任务状态：queued / running / succeeded / partial / failed / cancelled；取消后前端先显示「正在取消」，待执行进程确认。

| 方法与路径 | 用途 | 实际对接约定 |
| --- | --- | --- |
| POST /auth/login | 登录 | body：username/password；返回 user 与 csrf_token |
| GET /auth/me | 恢复会话 | 返回 user 与 csrf_token；401 表示未登录 |
| POST /auth/logout | 退出 | 204 无正文；前端清空缓存与任务订阅 |
| GET /sites | 网站列表 | 分页对象；前端循环拉取全部站点 |
| POST /sites | 创建网站 | 201；body：name/domain/**timezone**/log_format（nginx_combined 或 jsonl） |
| POST /sites/{id}/imports/preview | 上传并预览 | multipart（file/timezone/**log_format**）；返回 BatchOut：confirmed/stage/total_lines/success_count/failed_count/errors(line,message)/preview/time_start/time_end；stage=preview 且 confirmed=false 时不轮询、不视为已入库 |
| POST /imports/{id}/confirm | 确认导入 | 202；预览与正式入库使用同一套解析逻辑 |
| GET /sites/{id}/imports | 批次列表 | 分页对象，取 items |
| GET /imports/{id} | 批次状态/进度/数据质量 | 前端在 running/queued 时轮询该接口 |
| POST /imports/{id}/retry | 重试失败/部分完成批次 | 202；复用原批次，不重复计数；仅 failed/partial 可调（409 拒绝其他状态） |
| GET /sites/{id}/metrics | 指标与图表序列 | query：start/end；直接数值或 null：request_count/unique_ip_count/http_4xx_ratio/http_5xx_ratio/average_duration_ms（0—1 比率前端格式化百分比，无 P95）；trend[{timestamp,request_count}]+bucket_seconds；status_distribution/top_paths/top_ips 为 {value,request_count}；unavailable_metrics 中的指标显示「暂无该指标」；0 请求是真实计数而非不可用 |
| GET /sites/{id}/logs | 日志筛选/排序/分页 | query：start/end/client_ip/method/path/status_code/**sort**（timestamp 或 -timestamp）/page/page_size；path 精确匹配且不含查询参数 |
| GET /logs/{id} | 单条脱敏日志 | 含 batch_id 与 source_line；不提供原文件下载 |
| GET /sites/{id}/events | 异常事件列表 | query：risk_level/review_status/event_type/start/end + 分页；事件类型含 high_frequency/path_scan/interface_errors |
| GET /events/{id} | 事件详情 | 字段：title/time_start/time_end/client_ip/path/rule(object)/evidence_ids/review_status/review_note |
| PATCH /events/{id}/review | 人工复核 | body：**status**（pending/confirmed/false_positive）、note |
| POST /audits | 创建审计 | 202 返回完整 AuditOut；请求头携带 `Idempotency-Key`；body：site_id/event_id/parent_audit_id/question/time_range/batch_ids（**省略 batch_ids 由后端固定已完成批次**，追问继承父任务批次与知识版本）；事件审计的时间范围必须包含整个事件窗口 |
| GET /audits?site_id=... | 审计任务列表 | 统一分页格式；切换站点后重新拉取 |
| GET /audits/{id} | 审计详情 | AuditOut：status/progress/cancel_requested/analysis_mode/report/error(字符串或 null)/last_event_id；**不含 steps**，时间线由 SSE 事件重建；报告证据从 findings[].evidence_ids 合并去重 |
| GET /audits/{id}/stream | SSE 进度订阅 | 事件：status/step/report_ready/error；step 用 data.status=running/succeeded/failed 与单个 evidence_id；每条事件有递增 id，按 id 去重；断线重连用 Last-Event-ID 或 after 参数；已完成任务用 after=0 重放历史；收到终态后重新 GET 详情并关闭流 |
| POST /audits/{id}/cancel | 请求取消 | 202 返回 cancel_requested=true；已结束任务返回 409 |
| GET /audits/{id}/report?format=md | 下载 Markdown 报告 | 读取 Content-Disposition 文件名，前端触发浏览器下载 |
| GET /evidence/{id} | 证据内容与定位 | {id,site_id,audit_id,kind,payload,created_at}；kind=logs/statistics/knowledge；logs：payload.items+matched_total+truncated（样本数≠匹配总量）；statistics：payload 内含指标/分布/趋势，无固定 rows；knowledge：payload.items 可为多个片段（含文档/版本/行号）；批次/时间/筛选在 payload.scope |
| GET /sites/{id}/documents | 知识文档列表 | 分页对象；每项含 versions[]；索引状态取最新版本 versions[].status |
| POST /sites/{id}/documents | 上传文档 | multipart 仅 **file+category（rule/interface/case）**，无 name/content 字段，名称取文件名；粘贴内容前端包装为 .md 文件上传；TXT/MD、UTF-8、≤1MB |
| GET /documents/{id} | 文档详情 | 含最新版本 content 与 chunks；索引进度轮询本接口直至版本终态 |
| POST /documents/{id}/versions | 上传新版本 | multipart（file）；旧报告引用仍指向旧版本 |
| POST /documents/{id}/reindex | 重新索引 | 查询参数 **?version_id=**（省略则最新版），不用 JSON body |

已知差异与限制：

- 无全局 /documents 列表或上传接口，知识文档按站点管理。
- 事件不含 reviewed_at；批次不含文件大小；版本不含片段数——对应 UI 显示为占位或省略。
- 不提供 .gz 解压上传；日志文件限 .log/.txt/.jsonl。
- 演示环境默认 rules 模式；react 模式需后端配置模型凭据。

## 目录结构

```text
src/
  pages/         六大页面
  components/    指标卡、日志表格、风险标签、证据抽屉、进度时间线、状态块
  api/           HTTP 客户端、SSE 客户端、统一业务接口（mock/真实切换）
  types/         与后端一致的数据类型
  mocks/         模拟场景数据与接口处理器
  stores/        当前网站、全局时间范围
  composables/   审计订阅恢复、ECharts 容器
  router/        路由
  layout/        左侧导航 + 顶部网站选择器与时间范围
```
