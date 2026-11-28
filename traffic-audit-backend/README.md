# 网站流量审计后端

基于此前的《RAG + ReAct 网站流量审计平台开发方案》实现。接口前缀 `/api/v1`，交互文档 `/docs`，机器可读文档 `/openapi.json`。

## 当前本机目录

前后端位于同一项目目录。当前目录为 `traffic-audit-backend`，前端位于相邻的 `traffic-audit-frontend`。双击本目录 `start-backend.cmd` 启动后端，在上一级目录双击 `start-frontend.cmd` 启动前端。

已有运行环境为本目录 `.venv/`，数据为 `data/`；本地 `.env` 已保留 API 配置，并使用相对数据路径。现有数据库、日志、知识库、证据和历史审计已随项目迁移。不要将本地 `.env` 或 `data/` 公开分享。

## 已实现

- 会话 Cookie 登录、CSRF、网站成员权限。
- Nginx combined / JSONL 日志预览、确认导入、重试、去重、脱敏、质量统计。
- 时间/IP/路径/方法/状态码筛选、分页、排序、流量聚合。
- 高频访问、路径扫描、接口 5xx 比例异常三类规则和人工复核。
- TXT/Markdown 知识库、文档版本、中文双字词与英文关键词检索。
- 配置 Ollama 向量模型后，启用向量检索与 RRF 融合；PostgreSQL 使用 pgvector，SQLite 使用受限候选集内的精确余弦比较。
- LangGraph 有限工具循环、持久化检查点、证据快照、任务取消、幂等创建、SSE 事件重放和 Markdown 报告。
- 本地数据库 worker，以及 PostgreSQL + Redis + Celery 的 Docker Compose 配置。

## Transcend API 接入（本次配置）

版本 0.2.0 增加 Chat Completions 兼容适配。本项目使用用户提供的服务商接口及模型标识：

- Base URL：`https://transcendapi.xyz/v1`
- 请求路径：`/chat/completions`
- 完整模型 ID：`gpt-5.6-sol`（以用户控制台截图为准，不能替换成不带横线的写法）

在本目录双击 `configure-api.cmd`，在本地终端粘贴密钥并按回车；密钥不会回显或进入命令行参数。配置写入已被排除出源码管理的 `.env`，已有数据库设置会保留；当前工作目录的演示数据库存在时也会继续使用它。该配置步骤不发送模型请求。

也可在已准备好 Python 环境的终端运行：

```powershell
.\.venv\Scripts\python.exe -m scripts.configure_transcend
```

密钥填写后重启后端。需要单次连接检查时，显式运行下面的命令；它会发送一条小请求，可能产生服务商费用：

```powershell
.\.venv\Scripts\python.exe -m scripts.check_model
```

手动配置示例在 `.env.transcend.example`。默认 `prompt` 模式仅使用基础 Chat Completions 参数，在提示中提供 JSON Schema，并由后端校验返回结果。`json_object`、`json_schema` 和输出 token 参数仅在服务商确认支持后开启；不根据模型名称猜测支持情况。

请求错误会用 MODEL_AUTH_FAILED、MODEL_RATE_LIMIT、MODEL_TIMEOUT 等安全错误码反馈；不会自动重试付费请求，不会将密钥、请求头或上游错误正文放进报告。密钥仅用于服务器请求的 Authorization 头。

2026-11-11 已完成真实 API 验收：185 条演示请求的审计以 `succeeded / react` 完成，模型调用知识检索、事件与日志工具，5 份报告证据可访问，SSE 重放与报告下载通过。详情见 `VALIDATION.md`。当前未指定向量 API，知识库继续使用关键词检索；本次结果不代表已验证向量语义检索、全部审计场景或生产性能。

## 本地启动

需要 Python 3.12+。Windows 可在本目录执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\start-local.ps1
```

脚本首次创建独立环境并安装锁定依赖，初始化数据库，然后仅监听本机 `127.0.0.1:8000`。如果已有独立环境，可使用 `-VirtualEnvPath` 指向它；已有环境缺少依赖时增加 `-Install`。

也可手动启动：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m audit_backend.manage init-db
.\.venv\Scripts\python.exe -m uvicorn audit_backend.main:app_factory --factory --host 127.0.0.1 --port 8000
```

默认开发账号：`admin`，密码 `local-dev-only`。通过 `.env` 中 `AUDIT_ADMIN_PASSWORD` 配置首次初始化密码。已有用户密码不会在重启时被覆盖。

- Swagger：`http://127.0.0.1:8000/docs`
- 健康检查：`http://127.0.0.1:8000/health`
- 本地数据默认保存在 `data/`，包含数据库、原始上传文件和检查点。
- `AUDIT_TASK_MODE=local` 时，任务由独立本地线程轮询数据库处理，页面关闭不影响任务。运行一个 API 实例即可；需要多进程部署时使用 Celery 模式。
- Swagger 登录后 Cookie 自动保存，但写操作仍需 `X-CSRF-Token`；建议通过下面的脚本或前端客户端联调。

## 导入演示数据

```powershell
.\.venv\Scripts\python.exe -m audit_backend.manage seed-demo
```

生成一个演示网站、185 条有效请求、一条坏行，以及知识文档。重复执行不重复创建网站。演示时段为 `2026-11-10T00:00:00Z` 到 `2026-11-10T00:02:00Z`，即香港时间 08:00—08:02。三类规则都会产生可复核事件。

也可创建 Nginx 格式网站，上传 `examples/access.log`；它是正常的小型混合样本，不保证触发默认异常阈值。可上传 `examples/scan-rules.md` 测试知识索引。

## PowerShell 联调示例

```powershell
$base = 'http://127.0.0.1:8000/api/v1'
$loginBody = @{ username = 'admin'; password = 'local-dev-only' } | ConvertTo-Json
$login = Invoke-RestMethod "$base/auth/login" -Method Post -ContentType 'application/json' -Body $loginBody -SessionVariable auditSession
$headers = @{ 'X-CSRF-Token' = $login.csrf_token }
$sites = Invoke-RestMethod "$base/sites" -WebSession $auditSession
$sites.items
```

POST/PATCH 请求同时携带 `$headers` 和 `$auditSession`。上传使用 `multipart/form-data`；详见 `FRONTEND_INTEGRATION.md`。

## 启用模型

默认 `AUDIT_MODEL_PROVIDER=disabled`：运行真实日志统计、规则与知识检索，报告明确标记 `analysis_mode=rules`，不会声称完成大模型分析。

需要已有 Ollama 服务和已安装的模型；本项目不会自动下载模型。

```dotenv
AUDIT_MODEL_PROVIDER=ollama
AUDIT_OLLAMA_URL=http://127.0.0.1:11434
AUDIT_CHAT_MODEL=填写你已安装且支持结构化输出的模型名
AUDIT_EMBEDDING_MODEL=填写你已安装的向量模型名
AUDIT_EMBEDDING_DIMENSIONS=填写该向量模型输出维度
```

重启后上传或重新索引知识文档。向量模型和维度变更后需要重新索引。没有配置向量模型时仍使用关键词检索，报告与接口会说明这一点。

模型通过 Ollama `/api/chat` 的结构化输出选择工具并生成报告。模型返回无效结构、重复工具调用、超时或虚构引用时，任务进入显式规则回退，返回 `partial` 和原因。已保存的证据仍可查看。

## Docker Compose

```powershell
Copy-Item .env.docker.example .env
# 编辑 .env，设置自己的管理员密码和数据库密码。
docker compose up --build -d
docker compose exec api python -m audit_backend.manage seed-demo
```

数据库密码用于连接 URL，示例配置应使用字母、数字、下划线和短横线等 URL 安全字符。容器访问宿主机 Ollama 使用 `http://host.docker.internal:11434`。

服务包含 API、worker、scheduler、PostgreSQL/pgvector、Redis。API 初始化迁移后启动；scheduler 每 5 秒从数据库任务表派发任务。任务表是持久化调度依据，消息队列短暂中断不会丢失已受理任务。

配置 `AUDIT_ENVIRONMENT=production` 时要求：独立的至少 16 字符管理员密码、PostgreSQL、Celery 和 `AUDIT_COOKIE_SECURE=true`。应由同源 HTTPS 入口代理 `/api`，按实际域名配置允许来源。示例 Compose 绑定本机端口，不包含公网域名、TLS 或生产资源配额设置。

## 数据与任务约定

- 时间范围 `[start,end)`，API 时间必须包含时区；统一存储 UTC。
- Nginx 格式为标准 combined，尾部可选 `rt=0.123` 或 `0.123`，单位秒。英文月份解析不依赖系统语言。
- JSONL 必填 `timestamp,client_ip,method,path,status_code`；可选 `duration_ms,response_bytes,user_agent`。额外请求头、Cookie 和请求体不会被保存到标准化表。
- JSONL 无偏移时间使用网站配置时区；夏令时切换附近必须显式提供偏移。
- 来源 IP 使用日志中的 client_ip/remote_addr；代理后的真实 IP 应由采集端按可信代理配置写入，后端不会直接信任外部 X-Forwarded-For。
- URL 查询参数从标准化记录移除，常见令牌字段再次脱敏。原始文件保存在受控服务端目录，API 不提供原文件下载。
- 同站点文件哈希去重；同批次行号保证重试幂等；内容相同的不同请求行保留。
- 尚未完成导入的批次不进入普通日志列表和概览。
- 审计固定已完成批次和知识版本，后续导入不会自动改变旧任务范围。
- 报告引用的是证据快照；更新知识文档不会覆盖旧证据。
- 单次审计默认最多 8 个工具调用、180 秒预算，单次模型请求默认 30 秒。模型请求可能在预算检查间占用至所配置的请求超时；取消在安全检查点生效。
- 本地与 Celery worker 通过数据库租约和令牌防止重复认领及过期执行覆盖结果。检查点和工具缓存支持中断恢复。

## 第一版边界

- 规则目前按每个导入批次内的 UTC 分钟窗口运行，尚未跨文件联合检测。
- 历史比较展示前 7 天同 UTC 时段的观测请求数。离线日志无法证明历史窗口采集完整性，因此不会自动给出可信增长率或声称实现完整的季节性基线模型。
- 无耗时字段返回 null，无日志时错误率返回 null；IP 数不等于用户数。
- 访问日志不能独立确认登录成功/失败、账号数量或攻击是否成功。
- 关键词与本地向量候选集各有 5000 条限制，命中上限会显式返回 truncated。当前 pgvector 使用精确检索；大规模索引需按固定向量维度增加索引并实测。
- 登录限流为 API 进程内的基础限制；集群登录防护需在共享存储或入口层实现。
- 当前未包含 PDF 导出、实时采集、自动封禁、文档删除、完整账号管理 UI。
- 支持 Ollama 和 Chat Completions 兼容 API。服务商的模型授权、接口参数支持和效果仍需使用本地配置完成实际验收。

## 测试与接口导出

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check audit_backend tests migrations
.\.venv\Scripts\python.exe -m audit_backend.manage export-openapi --output openapi.json
```

测试覆盖：真实 API 流程、去重、坏行、时间边界、分页、缺失指标、三类规则、版本快照、引用校验、CSRF、网站隔离、SSE 重放、队列与执行中取消、租约恢复、检查点恢复及模型/向量适配分支。

模型与向量分支的自动化测试使用明确的模拟响应，不等于已连接真实模型完成效果评估。Docker/PostgreSQL/Redis 与真实 Ollama 的现场验证状态以 `VALIDATION.md` 为准。

## 代码目录

```text
audit_backend/
  main.py           HTTP、鉴权、上传、SSE、报告接口
  models.py         数据模型
  schemas.py        请求及模型结构校验
  responses.py      OpenAPI 响应类型
  parsing.py        日志解析与脱敏
  analytics.py      统计、规则、历史观测
  knowledge.py      文档切分与检索
  agent.py          ReAct、工具、检查点、证据与报告
  jobs.py           本地 worker、租约、重试、处理函数
  celery_app.py     消息队列派发与执行
  manage.py         初始化、演示数据、独立 worker、接口导出
migrations/         初始数据库迁移
tests/              自动化测试
```

初始迁移已经冻结，与应用模型独立；后续结构变更必须创建独立的显式 Alembic 迁移，不能依靠开发模式 create_all 修改已有列。
