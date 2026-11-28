# RAG + ReAct 网站流量审计平台

前端使用 Vue 3 + TypeScript + Vite；后端使用 FastAPI、SQLite、LangGraph 和有证据引用的知识检索与 ReAct 调查。包含日志导入、流量统计、异常事件、知识库、审计进度、证据面板与 Markdown 报告。

本仓库包含前后端源代码、测试、示例日志和跨平台启动入口。真实 API 密钥、用户数据库、原始上传日志、Windows 虚拟环境及 node_modules 不上传 GitHub。

## 在 Mac 上运行

先安装 Python 3.12 或更高版本，以及 Node.js 22 或更高版本。下载仓库 ZIP 并解压，或在获得仓库地址后通过 git clone 克隆。

用 VS Code 的“文件 → 打开文件夹”打开整个项目。

打开终端，输入 `cd `（末尾带空格），把解压后的项目文件夹拖进终端，再回车。运行后端：

```bash
bash start-backend.command
```

首次启动会创建本机 Python 环境、安装锁定依赖并创建演示数据库。保留这个终端。

再开一个终端，进入同一项目目录，运行前端：

```bash
bash start-frontend.command
```

浏览器打开 <http://127.0.0.1:5173>。接口文档：<http://127.0.0.1:8000/docs>。

默认开发账号为 `admin` / `local-dev-only`，仅用于本机演示。内置演示数据范围为 **2026-11-10 08:00—08:02（北京时间）**，对应 UTC 00:00—00:02，结束时间不包含。

首次使用规则模式即可运行，不要求配置模型、Redis 或 PostgreSQL。

需要新建模型审计时，在后端终端按 Ctrl+C 停止服务，然后从项目根目录运行：

```bash
bash configure-api.command
bash start-backend.command
```

配置脚本会在本机隐藏输入 API Key，默认模型为服务商的 `gpt-5.6-sol`。密钥保存在后端 `.env`，不要提交到 Git。配置步骤不发送模型请求；新建模型审计会向服务商发送审计上下文并产生服务商计费。

## 在 Windows 上运行

在 `traffic-audit-backend` 双击 `start-backend.cmd` 启动后端，在项目根目录双击 `start-frontend.cmd` 启动前端；前端首次需要先在其目录运行 `npm ci`。两个服务分别监听本机 8000 和 5173 端口。

## 目录

| 路径 | 内容 |
| --- | --- |
| traffic-audit-frontend/ | Vue 前端和页面交互 |
| traffic-audit-backend/ | API、规则、Agent、检索、证据、测试与迁移 |
| docs/ | 开发方案和前端联调资料 |
| start-backend.command | Mac 后端启动入口 |
| start-frontend.command | Mac 前端启动入口 |
| configure-api.command | Mac 本地密钥配置入口 |

后端详细说明和历史验收记录见后端 README.md、FRONTEND_INTEGRATION.md 与 VALIDATION.md。GitHub 保存代码版本；历史数据库需要另行私下迁移，不能通过克隆仓库获得。

## 验证范围

仓库整理时在 Windows 上核对了源码一致性、密钥和数据排除规则，并使用 Git Bash 检查三个 Mac 脚本的 Bash 语法。当前没有实际 Mac 设备，尚未在 macOS 上验证依赖安装和端到端启动。历史 Windows 验证记录不能当作 Mac 实测。
