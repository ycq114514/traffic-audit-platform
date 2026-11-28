# 前端联调说明

本文补充原开发方案，以本后端实际接口和 `openapi.json` 为准。此前约定的业务路径均已实现；新增认证与成员接口。

后端 0.2.0 增加 Transcend Chat Completions 模型适配。前端接口保持兼容：API 驱动审计仍显示 analysis_mode=react，调用失败则为 react_fallback/partial；密钥只在后端本地配置，不能通过 VITE_ 变量打包进前端。

## 1. 建议通过 Vite 同源代理

```ts
// vite.config.ts 中的 server 配置
server: {
  proxy: {
    '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true }
  }
}
```

前端请求 `/api/v1/...`，不要在多个页面中硬编码后端地址。使用相同的访问主机名，避免混用 localhost 与 127.0.0.1 引起 Cookie 站点问题。

## 2. 登录和 CSRF

```ts
let csrfToken = ''

async function login(username: string, password: string) {
  const response = await fetch('/api/v1/auth/login', {
    method: 'POST', credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password })
  })
  const data = await response.json()
  if (!response.ok) throw new Error(data.error?.message || '登录失败')
  csrfToken = data.csrf_token
  return data.user
}
```

- GET `/auth/me` 恢复登录状态并获得 csrf_token。
- POST/PATCH（含上传和退出）带 `X-CSRF-Token` 和 Cookie。
- POST `/auth/logout` 成功返回 204，无 JSON 正文。
- Cookie 是 HttpOnly，不从 JavaScript 读取或保存会话令牌。
- 401 跳转登录，404 也可能表示无网站访问权限。

## 3. 公共约定

- 时间：ISO 8601，必须有 `Z` 或 `+08:00` 等偏移；区间为 `[start,end)`。
- 列表：`{ items, total, page, page_size }`，page 从 1 开始，page_size 最大 100。
- 错误：`{ error: { code, message, request_id } }`。
- ID 是字符串，不依赖其内部格式。
- 可选缺失值为 null，不能一律转成 0。

## 4. 日志导入

创建站点：POST `/sites`，JSON 字段 `name,domain,timezone,log_format`。

`log_format` 为 `nginx_combined` 或 `jsonl`。预览接口 POST `/sites/{id}/imports/preview` 使用 multipart：

```ts
const form = new FormData()
form.append('file', file)
// 可选覆盖站点配置
form.append('timezone', 'Asia/Hong_Kong')
form.append('log_format', 'nginx_combined')
const response = await fetch(`/api/v1/sites/${siteId}/imports/preview`, {
  method: 'POST', credentials: 'include',
  headers: { 'X-CSRF-Token': csrfToken }, body: form
})
```

FormData 不手动设置 Content-Type，让浏览器生成 boundary。

响应包含 `id/batch_id,confirmed,stage,status,progress,total_lines,success_count,failed_count,errors,preview,fields,time_start,time_end`。预览期 `stage=preview,confirmed=false`，此时 status=queued 仅表示尚未执行；不要显示为已经开始入库。

POST `/imports/{id}/confirm` 正式受理；轮询 GET `/imports/{id}` 查看结果。failed 或 partial 可 POST `/imports/{id}/retry`。同文件再次上传返回原批次；解析配置冲突返回 409。

批次 time_end 是最后一条记录的实际时间，不是查询的排他结束时间。用批次范围发起查询时应将 end 设为一个更晚时间；事件 time_end 则已经是排他的窗口结束时间。

## 5. 概览、日志与事件

- GET `/sites/{id}/metrics?start=...&end=...`：可附 `client_ip,path,bucket_seconds`。
- 指标为 `request_count,unique_ip_count,http_4xx_ratio,http_5xx_ratio,average_duration_ms,duration_sample_count`；比率范围 0—1，前端自行格式化百分比。
- `trend` 项为 `{timestamp,request_count}`，返回 `bucket_seconds` 是实际桶宽，大范围查询会自动调大桶宽。仅有观测到请求的桶，不能把缺失数据直接解读为采集完整但零请求。
- `status_distribution,top_paths,top_ips` 项为 `{value,request_count}`。
- GET `/sites/{id}/logs`：可选 `start,end,client_ip,path,method,status_code,page,page_size,sort`；start/end 同时出现。sort 可为 timestamp/status_code/duration_ms，前缀 `-` 为降序。
- path 为精确匹配，标准化记录不保留 URL 查询参数。
- GET `/logs/{id}`：日志详情，含批次和 source_line；不提供原文件下载。
- GET `/sites/{id}/events`：可附时间、event_type、risk_level、review_status。
- PATCH `/events/{id}/review`：`{status:'pending'|'confirmed'|'false_positive',note:string}`。
- GET `/evidence/{id}`：`{id,site_id,audit_id,kind,payload,created_at}`。kind 为 logs/statistics/knowledge，按类型渲染 payload。

## 6. 创建审计

POST `/audits` 使用原方案中的 JSON：

```json
{
  "site_id": "站点 ID",
  "event_id": null,
  "parent_audit_id": null,
  "question": "分析当前流量异常",
  "time_range": {
    "start": "2026-11-10T00:00:00Z",
    "end": "2026-11-10T00:02:00Z"
  }
}
```

每次用户主动发起的新调查生成新的 `Idempotency-Key`，网络重试复用同一个键。同一键配不同请求返回 409。

响应 202，包含 `id/audit_id,status,progress,batch_ids,version_ids,last_event_id,analysis_mode,report` 等。GET `/audits/{id}` 返回同结构，report 初始为 null，生成后包含 summary、risk_level、findings、limitations、recommendations、scope。

每项 findings 包含 `id,title,facts,assessment,evidence_ids`。facts 是数组；点击证据 ID 再请求证据详情。

事件审计时，提交的时间范围必须包含整个事件窗口。追问设置 parent_audit_id，默认继承父任务的日志批次和知识版本。失败后可创建关联原任务的新任务，并使用新的幂等键。

## 7. SSE

```ts
const stream = new EventSource(`/api/v1/audits/${auditId}/stream?after=${lastEventId}`, {
  withCredentials: true
})
for (const type of ['status', 'step', 'report_ready', 'error']) {
  stream.addEventListener(type, (event) => {
    const message = event as MessageEvent
    if (!message.data) return
    const payload = JSON.parse(message.data)
    // message.lastEventId 用于去重/恢复；更新对应页面状态。
    // 收到终态后 GET /audits/{id} 获取最终结果，再关闭 stream。
  })
}
```

EventSource 自带的网络 error 与服务端有 data 的命名 error 事件要区分。网络断开只显示重连提示，不创建新任务。

刷新后先 GET 审计详情：已完成则显示报告；运行中再订阅。恢复本地显示过的时间线时，从保存的事件序号续接；需要完整重放时 after=0。服务端支持 Last-Event-ID 自动续接。

任务状态：queued/running/succeeded/partial/failed/cancelled。取消 POST `/audits/{id}/cancel` 返回 cancel_requested=true 后先展示“正在取消”，直到收到 cancelled。终态关闭事件流。

analysis_mode：

- rules：规则与工具流程，未启用大模型。
- react：模型驱动调查。
- react_fallback：模型异常，已显式回退；任务返回 partial。

不能把 succeeded 解释为网站安全；它只表示任务执行完成。风险另看 risk_level，判断边界另看 limitations。

## 8. 知识库和报告

- POST `/sites/{id}/documents`：multipart 字段 file，category 可选 rule/interface/case；TXT/Markdown，UTF-8，最大 1 MB。
- GET `/sites/{id}/documents`：分页列表，每项包含 versions。
- GET `/documents/{id}`：另含最新版本的 content 和 chunks。
- POST `/documents/{id}/versions`：multipart file，生成新版本。
- POST `/documents/{id}/reindex?version_id=...`：重建指定版本；省略则最新版本。
- 索引进度通过 GET 文档详情轮询版本状态。
- GET `/audits/{id}/report?format=md`：下载正文，读取 Content-Disposition。

日志与文档按文本展示；渲染模型生成的 Markdown 时清理 HTML，避免执行外部输入中的脚本或标签。

## 9. 联调顺序

登录 → 创建网站 → 日志预览/确认/轮询 → 概览和日志 → 异常事件 → 上传知识并等待索引 → 创建审计 → SSE → 证据详情 → 复核 → 下载报告。

初次联调可先运行 seed-demo，直接使用演示站点和 2026-11-10 00:00—00:02 UTC 时段。先用默认 rules 模式跑通界面，再接真实模型。
