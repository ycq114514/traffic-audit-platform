/**
 * 模拟接口处理器：与 api/index.ts 的函数签名一一对应。
 * 所有响应经 delay() 模拟网络延迟；任务进度用定时器推进。
 */
import type {
  AccessLog, AuditDetail, AuditReport, AuditRunSummary, AuditStep, AuditStreamEvent,
  CreateAuditPayload, DocumentDetail, EventQuery, Evidence, ImportBatch, ImportPreview,
  KnowledgeDocument, LogQuery, MetricsResponse, MetricPoint, PageQuery, PageResult,
  ReviewPayload, SecurityEventDetail, SecurityEventSummary, Site, SiteCreatePayload,
  StatusCodeBucket, TimeRange, AuditStep as Step
} from '@/types'
import {
  accessLogs, auditRuns, buildGenericReport, buildReportForEvent001, buildReportForEvent002,
  documents, evidenceItems, hoursAgoIso, importBatches, securityEvents, sites
} from './data'

export class MockApiError extends Error {
  code: string
  status: number
  constructor(status: number, code: string, message: string) {
    super(message)
    this.code = code
    this.status = status
  }
}

const delay = (ms = 200 + Math.random() * 250) => new Promise((r) => setTimeout(r, ms))

function page<T>(items: T[], q: PageQuery): PageResult<T> {
  const pageNum = q.page ?? 1
  const pageSize = Math.min(q.page_size ?? 20, 100)
  const start = (pageNum - 1) * pageSize
  return { items: items.slice(start, start + pageSize), total: items.length, page: pageNum, page_size: pageSize }
}

let seq = 100
const nextId = (prefix: string) => `${prefix}_${String(++seq).padStart(3, '0')}`

// ---------- 网站 ----------
export async function mockListSites(): Promise<Site[]> {
  await delay()
  return [...sites]
}

export async function mockCreateSite(payload: SiteCreatePayload): Promise<Site> {
  await delay()
  const site: Site = { id: nextId('site'), ...payload, created_at: hoursAgoIso(0) }
  sites.push(site)
  return site
}

// ---------- 数据接入 ----------
export async function mockPreviewImport(siteId: string, fileName: string, fileSize: number): Promise<ImportPreview> {
  await delay(500)
  const siteLogs = accessLogs.filter((l) => l.site_id === siteId)
  const sample = siteLogs.slice(0, 5)
  return {
    batch_id: nextId('batch'),
    file_name: fileName,
    file_size: fileSize,
    total_lines: siteLogs.length + 3,
    parsed_lines: siteLogs.length,
    error_lines: 3,
    fields: ['timestamp', 'client_ip', 'method', 'path', 'status_code', 'response_bytes', 'duration_ms', 'user_agent'],
    sample_records: sample,
    error_samples: [
      { line_number: 12, raw_line_masked: '198.51.*** - - [***] "GET /api', reason: '请求行不完整' },
      { line_number: 340, raw_line_masked: '- - - [***] "POST', reason: '来源 IP 字段缺失' },
      { line_number: 2087, raw_line_masked: '112.10.*** - - [***] "GET /', reason: '状态码不是数字' }
    ],
    time_coverage: siteLogs.length
      ? { start: siteLogs[siteLogs.length - 1].timestamp, end: siteLogs[0].timestamp }
      : null
  }
}

const runningImports = new Map<string, ReturnType<typeof setInterval>>()

export async function mockConfirmImport(batchId: string, preview: { site_id: string; file_name: string; total_lines: number; parsed_lines: number; error_lines: number; time_coverage: TimeRange | null }): Promise<{ batch_id: string }> {
  await delay()
  const batch: ImportBatch = {
    id: batchId,
    site_id: preview.site_id,
    file_name: preview.file_name,
    file_hash: `sha256:${Math.random().toString(16).slice(2, 12)}`,
    status: 'queued',
    progress: 0,
    total_lines: preview.total_lines,
    success_lines: 0,
    failed_lines: 0,
    time_coverage: preview.time_coverage,
    error_samples: [],
    created_at: hoursAgoIso(0),
    updated_at: hoursAgoIso(0)
  }
  importBatches.unshift(batch)
  startImportProgress(batch.id)
  return { batch_id: batch.id }
}

function startImportProgress(batchId: string) {
  if (runningImports.has(batchId)) return
  const timer = setInterval(() => {
    const b = importBatches.find((x) => x.id === batchId)
    if (!b) return clearInterval(timer)
    if (b.status === 'queued') b.status = 'running'
    b.progress = Math.min(100, b.progress + 12 + Math.floor(Math.random() * 10))
    b.success_lines = Math.floor((b.total_lines * b.progress) / 100)
    b.updated_at = hoursAgoIso(0)
    if (b.progress >= 100) {
      b.status = 'succeeded'
      b.success_lines = b.total_lines
      b.updated_at = hoursAgoIso(0)
      clearInterval(timer)
      runningImports.delete(batchId)
    }
  }, 900)
  runningImports.set(batchId, timer)
}

export async function mockListImports(siteId: string): Promise<ImportBatch[]> {
  await delay()
  return importBatches.filter((b) => b.site_id === siteId)
}

export async function mockGetImport(id: string): Promise<ImportBatch> {
  await delay(100)
  const b = importBatches.find((x) => x.id === id)
  if (!b) throw new MockApiError(404, 'NOT_FOUND', '导入批次不存在')
  return { ...b }
}

export async function mockRetryImport(id: string): Promise<{ batch_id: string }> {
  await delay()
  const b = importBatches.find((x) => x.id === id)
  if (!b) throw new MockApiError(404, 'NOT_FOUND', '导入批次不存在')
  if (b.status !== 'failed' && b.status !== 'partial') {
    throw new MockApiError(409, 'INVALID_STATE', '仅失败或部分完成的批次可重试')
  }
  b.status = 'queued'
  b.progress = 0
  b.updated_at = hoursAgoIso(0)
  startImportProgress(id)
  return { batch_id: id }
}

// ---------- 概览指标 ----------
export async function mockGetMetrics(siteId: string, range: TimeRange): Promise<MetricsResponse> {
  await delay(300)
  const logs = accessLogs.filter(
    (l) => l.site_id === siteId && l.timestamp >= range.start && l.timestamp < range.end
  )
  const hasDuration = logs.some((l) => l.duration_ms !== null)
  const errors4 = logs.filter((l) => l.status_code >= 400 && l.status_code < 500).length
  const errors5 = logs.filter((l) => l.status_code >= 500).length

  // 请求趋势：按小时分桶
  const buckets = new Map<string, number>()
  for (const l of logs) {
    const key = l.timestamp.slice(0, 13) + ':00:00+08:00'
    buckets.set(key, (buckets.get(key) ?? 0) + 1)
  }
  const request_trend: MetricPoint[] = [...buckets.entries()]
    .sort((a, b) => (a[0] < b[0] ? -1 : 1))
    .map(([timestamp, value]) => ({ timestamp, value }))

  const statusMap = new Map<number, number>()
  const pathMap = new Map<string, { count: number; error_count: number }>()
  const ipMap = new Map<string, { count: number; error_count: number }>()
  for (const l of logs) {
    statusMap.set(l.status_code, (statusMap.get(l.status_code) ?? 0) + 1)
    const p = pathMap.get(l.path) ?? { count: 0, error_count: 0 }
    p.count += 1
    if (l.status_code >= 400) p.error_count += 1
    pathMap.set(l.path, p)
    const ip = ipMap.get(l.client_ip) ?? { count: 0, error_count: 0 }
    ip.count += 1
    if (l.status_code >= 400) ip.error_count += 1
    ipMap.set(l.client_ip, ip)
  }
  const status_code_distribution: StatusCodeBucket[] = [...statusMap.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([status_code, count]) => ({ status_code, count }))

  const durations = logs.filter((l) => l.duration_ms !== null).map((l) => l.duration_ms as number).sort((a, b) => a - b)

  const events: SecurityEventSummary[] = securityEvents
    .filter((e) => e.site_id === siteId && e.end_time >= range.start && e.start_time < range.end)
    .map(({ rule_name, rule_version, threshold, actual_value, evidence_ids, review_note, reviewed_at, ...s }) => s)

  return {
    time_range: range,
    request_count: { available: true, value: logs.length },
    unique_ip_count: { available: true, value: ipMap.size },
    error_ratio: logs.length
      ? { available: true, ratio_4xx: errors4 / logs.length, ratio_5xx: errors5 / logs.length }
      : { available: false, reason: '所选时间范围内没有日志数据' },
    duration: hasDuration
      ? {
          available: true,
          avg_ms: Math.round(durations.reduce((s, v) => s + v, 0) / durations.length),
          p95_ms: durations[Math.floor(durations.length * 0.95)] ?? 0
        }
      : { available: false, reason: '当前日志格式不包含请求耗时字段' },
    request_trend,
    status_code_distribution,
    top_paths: [...pathMap.entries()].map(([path, v]) => ({ path, ...v })).sort((a, b) => b.count - a.count).slice(0, 10),
    top_ips: [...ipMap.entries()].map(([client_ip, v]) => ({ client_ip, ...v })).sort((a, b) => b.count - a.count).slice(0, 10),
    recent_events: events
  }
}

// ---------- 日志 ----------
export async function mockListLogs(siteId: string, q: LogQuery): Promise<PageResult<AccessLog>> {
  await delay(250)
  let logs = accessLogs.filter((l) => l.site_id === siteId)
  if (q.start) logs = logs.filter((l) => l.timestamp >= q.start!)
  if (q.end) logs = logs.filter((l) => l.timestamp < q.end!)
  if (q.client_ip) logs = logs.filter((l) => l.client_ip.includes(q.client_ip!))
  if (q.method) logs = logs.filter((l) => l.method === q.method)
  if (q.path) logs = logs.filter((l) => l.path.includes(q.path!))
  if (q.status_code) logs = logs.filter((l) => l.status_code === q.status_code)
  logs = [...logs].sort((a, b) => (q.sort_order === 'asc' ? (a.timestamp < b.timestamp ? -1 : 1) : a.timestamp < b.timestamp ? 1 : -1))
  return page(logs, q)
}

export async function mockGetLog(id: string): Promise<AccessLog> {
  await delay(120)
  const l = accessLogs.find((x) => x.id === id)
  if (!l) throw new MockApiError(404, 'NOT_FOUND', '日志不存在')
  return { ...l }
}

// ---------- 异常事件 ----------
export async function mockListEvents(siteId: string, q: EventQuery): Promise<PageResult<SecurityEventSummary>> {
  await delay()
  let items = securityEvents.filter((e) => e.site_id === siteId)
  if (q.risk_level) items = items.filter((e) => e.risk_level === q.risk_level)
  if (q.review_status) items = items.filter((e) => e.review_status === q.review_status)
  if (q.event_type) items = items.filter((e) => e.event_type === q.event_type)
  if (q.start) items = items.filter((e) => e.end_time >= q.start!)
  if (q.end) items = items.filter((e) => e.start_time < q.end!)
  const summaries: SecurityEventSummary[] = items.map(
    ({ rule_name, rule_version, threshold, actual_value, evidence_ids, review_note, reviewed_at, ...s }) => s
  )
  return page(summaries, q)
}

export async function mockGetEvent(id: string): Promise<SecurityEventDetail> {
  await delay()
  const e = securityEvents.find((x) => x.id === id)
  if (!e) throw new MockApiError(404, 'NOT_FOUND', '事件不存在')
  return { ...e }
}

export async function mockReviewEvent(id: string, payload: ReviewPayload): Promise<SecurityEventDetail> {
  await delay()
  const e = securityEvents.find((x) => x.id === id)
  if (!e) throw new MockApiError(404, 'NOT_FOUND', '事件不存在')
  e.review_status = payload.review_status
  e.review_note = payload.note ?? null
  e.reviewed_at = hoursAgoIso(0)
  return { ...e }
}

// ---------- 审计 ----------
const idempotencyMap = new Map<string, string>()
const auditTimers = new Map<string, ReturnType<typeof setTimeout>[]>()

interface StreamListener {
  after: number
  onEvent: (ev: AuditStreamEvent) => void
}
const streamListeners = new Map<string, StreamListener[]>()
const auditEventLog = new Map<string, AuditStreamEvent[]>()

function emitAuditEvent(auditId: string, ev: Omit<AuditStreamEvent, 'id'>) {
  const log = auditEventLog.get(auditId) ?? []
  const id = (log[log.length - 1]?.id ?? 0) + 1
  const full: AuditStreamEvent = { ...ev, id }
  log.push(full)
  auditEventLog.set(auditId, log)
  for (const l of streamListeners.get(auditId) ?? []) {
    if (full.id > l.after) l.onEvent(full)
  }
}

function buildStepsForEvent001(): Array<Omit<AuditStreamEvent, 'id'>> {
  const ts = () => hoursAgoIso(0)
  return [
    { event: 'status', data: { audit_id: '', timestamp: ts(), status: 'running', message: '任务已开始执行' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'get_event_evidence', step_status: 'running', message: '正在读取事件规则与触发依据' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'get_event_evidence', step_status: 'done', message: '已获取规则版本与阈值' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'query_logs', step_status: 'running', message: '正在提取来源 203.0.113.66 的日志样本' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'query_logs', step_status: 'done', message: '已保存日志样本证据（evidence_002）' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'aggregate_traffic', step_status: 'running', message: '正在统计来源分布与路径聚合' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'aggregate_traffic', step_status: 'done', message: '已生成路径聚合证据（evidence_001）' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'search_knowledge', step_status: 'running', message: '正在检索路径扫描相关知识' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'search_knowledge', step_status: 'done', message: '命中《Web 常见攻击特征手册》片段（evidence_006）' } },
    { event: 'report_ready', data: { audit_id: '', timestamp: ts(), message: '报告已生成，引用校验通过' } },
    { event: 'status', data: { audit_id: '', timestamp: ts(), status: 'succeeded', message: '审计完成' } }
  ]
}

function buildStepsForEvent002(): Array<Omit<AuditStreamEvent, 'id'>> {
  const ts = () => hoursAgoIso(0)
  return [
    { event: 'status', data: { audit_id: '', timestamp: ts(), status: 'running', message: '任务已开始执行' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'query_logs', step_status: 'running', message: '正在提取 /api/login 高频请求样本' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'query_logs', step_status: 'done', message: '已保存日志样本证据（evidence_003）' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'aggregate_traffic', step_status: 'running', message: '正在统计登录接口调用分布' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'aggregate_traffic', step_status: 'done', message: '聚合完成' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'search_knowledge', step_status: 'running', message: '正在检索登录接口说明' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'search_knowledge', step_status: 'done', message: '命中《商城核心接口说明》片段（evidence_005）' } },
    { event: 'report_ready', data: { audit_id: '', timestamp: ts(), message: '报告已生成，引用校验通过' } },
    { event: 'status', data: { audit_id: '', timestamp: ts(), status: 'succeeded', message: '审计完成' } }
  ]
}

function buildStepsGeneric(failAtStep?: number): Array<Omit<AuditStreamEvent, 'id'>> {
  const ts = () => hoursAgoIso(0)
  const seq: Array<Omit<AuditStreamEvent, 'id'>> = [
    { event: 'status', data: { audit_id: '', timestamp: ts(), status: 'running', message: '任务已开始执行' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'aggregate_traffic', step_status: 'running', message: '正在统计时间范围内流量分布' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'aggregate_traffic', step_status: 'done', message: '已生成流量聚合证据（evidence_004）' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'compare_baseline', step_status: 'running', message: '正在对比历史基线' } },
    { event: 'step', data: { audit_id: '', timestamp: ts(), tool: 'compare_baseline', step_status: 'done', message: '基线数据不足，已记录限制说明' } },
    { event: 'report_ready', data: { audit_id: '', timestamp: ts(), message: '报告已生成（部分完成，含限制说明）' } },
    { event: 'status', data: { audit_id: '', timestamp: ts(), status: 'partial', message: '审计部分完成：基线数据不足' } }
  ]
  if (failAtStep !== undefined && failAtStep < seq.length) {
    return [
      ...seq.slice(0, failAtStep),
      { event: 'error', data: { audit_id: '', timestamp: ts(), code: 'TOOL_TIMEOUT', message: '工具执行超时，任务失败' } },
      { event: 'status', data: { audit_id: '', timestamp: ts(), status: 'failed', message: '任务失败' } }
    ]
  }
  return seq
}

function runAuditScript(auditId: string, script: Array<Omit<AuditStreamEvent, 'id'>>, report: AuditReport | null) {
  const timers: ReturnType<typeof setTimeout>[] = []
  script.forEach((ev, i) => {
    const t = setTimeout(() => {
      const run = auditRuns.get(auditId)
      if (!run || run.status === 'cancelled') return
      if (run.cancel_requested) return // 取消确认流程会自行发事件
      const fixed: Omit<AuditStreamEvent, 'id'> = { ...ev, data: { ...ev.data, audit_id: auditId } }
      emitAuditEvent(auditId, fixed)
      // 同步落库状态与步骤
      if (fixed.event === 'status' && fixed.data.status) {
        run.status = fixed.data.status
        run.updated_at = hoursAgoIso(0)
      }
      if (fixed.event === 'step') {
        const existing = run.steps.find((s) => s.tool === fixed.data.tool && s.status === 'running')
        if (fixed.data.step_status === 'running' && !existing) {
          run.steps.push({ seq: run.steps.length + 1, tool: fixed.data.tool!, status: 'running', message: fixed.data.message ?? '', timestamp: fixed.data.timestamp, evidence_ids: [] })
        } else if (existing && fixed.data.step_status !== 'running') {
          existing.status = fixed.data.step_status as Step['status']
          existing.message = fixed.data.message ?? existing.message
        }
      }
      if (fixed.event === 'report_ready' && report) {
        run.report = report
        run.risk_level = report.risk_level
      }
      if (fixed.event === 'error') {
        run.status = 'failed'
        run.error = { code: fixed.data.code ?? 'UNKNOWN', message: fixed.data.message ?? '' }
        run.updated_at = hoursAgoIso(0)
      }
    }, 1200 * (i + 1))
    timers.push(t)
  })
  auditTimers.set(auditId, timers)
}

export async function mockCreateAudit(payload: CreateAuditPayload, idempotencyKey?: string): Promise<{ audit_id: string }> {
  await delay()
  if (idempotencyKey && idempotencyMap.has(idempotencyKey)) {
    return { audit_id: idempotencyMap.get(idempotencyKey)! }
  }
  if (payload.time_range.end <= payload.time_range.start) {
    throw new MockApiError(400, 'INVALID_TIME_RANGE', '结束时间必须晚于开始时间')
  }
  const id = nextId('audit')
  const run: AuditDetail = {
    id,
    site_id: payload.site_id,
    event_id: payload.event_id ?? null,
    parent_audit_id: payload.parent_audit_id ?? null,
    question: payload.question,
    status: 'queued',
    risk_level: null,
    time_range: payload.time_range,
    batch_ids: payload.batch_ids?.length ? payload.batch_ids : ['batch_001'],
    created_at: hoursAgoIso(0),
    updated_at: hoursAgoIso(0),
    steps: [],
    report: null,
    cancel_requested: false,
    error: null
  }
  auditRuns.set(id, run)
  auditEventLog.set(id, [{ id: 1, event: 'status', data: { audit_id: id, timestamp: hoursAgoIso(0), status: 'queued', message: '任务已排队' } }])
  if (idempotencyKey) idempotencyMap.set(idempotencyKey, id)

  let script: Array<Omit<AuditStreamEvent, 'id'>>
  let report: AuditReport | null
  if (payload.event_id === 'event_001') {
    script = buildStepsForEvent001()
    report = buildReportForEvent001(id)
  } else if (payload.event_id === 'event_002') {
    script = buildStepsForEvent002()
    report = buildReportForEvent002(id)
  } else if (payload.question.includes('失败演示')) {
    script = buildStepsGeneric(2)
    report = null
  } else {
    script = buildStepsGeneric()
    report = buildGenericReport(id)
  }
  runAuditScript(id, script, report)
  return { audit_id: id }
}

export async function mockListAudits(siteId?: string, q: PageQuery = {}): Promise<PageResult<AuditRunSummary>> {
  await delay()
  let items = [...auditRuns.values()]
  if (siteId) items = items.filter((a) => a.site_id === siteId)
  items.sort((a, b) => (a.created_at < b.created_at ? 1 : -1))
  const summaries: AuditRunSummary[] = items.map(({ steps, report, cancel_requested, error, ...s }) => s)
  return page(summaries, q)
}

export async function mockGetAudit(id: string): Promise<AuditDetail> {
  await delay(100)
  const run = auditRuns.get(id)
  if (!run) throw new MockApiError(404, 'NOT_FOUND', '审计任务不存在')
  return JSON.parse(JSON.stringify(run)) as AuditDetail
}

export async function mockCancelAudit(id: string): Promise<{ audit_id: string }> {
  await delay()
  const run = auditRuns.get(id)
  if (!run) throw new MockApiError(404, 'NOT_FOUND', '审计任务不存在')
  if (run.status !== 'queued' && run.status !== 'running') {
    throw new MockApiError(409, 'INVALID_STATE', '任务已结束，无法取消')
  }
  run.cancel_requested = true
  // 执行进程确认取消（模拟延迟确认）
  const t = setTimeout(() => {
    for (const timer of auditTimers.get(id) ?? []) clearTimeout(timer)
    run.status = 'cancelled'
    run.cancel_requested = false
    run.updated_at = hoursAgoIso(0)
    emitAuditEvent(id, { event: 'status', data: { audit_id: id, timestamp: hoursAgoIso(0), status: 'cancelled', message: '任务已由执行进程确认取消' } })
  }, 1500)
  auditTimers.set(id, [t])
  return { audit_id: id }
}

export function mockSubscribeAuditStream(auditId: string, after: number, onEvent: (ev: AuditStreamEvent) => void): () => void {
  const listener: StreamListener = { after, onEvent }
  const list = streamListeners.get(auditId) ?? []
  list.push(listener)
  streamListeners.set(auditId, list)
  // 补发 after 之后已持久化的事件（断线重连/刷新恢复语义）
  for (const ev of auditEventLog.get(auditId) ?? []) {
    if (ev.id > after) onEvent(ev)
  }
  return () => {
    const arr = streamListeners.get(auditId) ?? []
    const idx = arr.indexOf(listener)
    if (idx >= 0) arr.splice(idx, 1)
  }
}

export async function mockGetAuditReportMarkdown(id: string): Promise<string> {
  await delay()
  const run = auditRuns.get(id)
  if (!run?.report) throw new MockApiError(404, 'NOT_FOUND', '报告不存在或任务未完成')
  const r: AuditReport = run.report
  const lines = [
    `# 审计报告 ${r.audit_id}`,
    '',
    `- 状态：${r.status}`,
    `- 风险等级：${r.risk_level}`,
    '',
    `## 概述`,
    r.summary,
    '',
    '## 发现'
  ]
  for (const f of r.findings) {
    lines.push(`### ${f.title}`, '', '**事实**')
    for (const fact of f.facts) lines.push(`- ${fact}`)
    lines.push('', `**评估**：${f.assessment}`, '', `**证据**：${f.evidence_ids.join(', ')}`, '')
  }
  lines.push('## 限制说明')
  for (const l of r.limitations) lines.push(`- ${l}`)
  lines.push('', '## 处置建议')
  for (const rec of r.recommendations) lines.push(`- ${rec}`)
  return lines.join('\n')
}

// ---------- 证据 ----------
export async function mockGetEvidence(id: string): Promise<Evidence> {
  await delay(150)
  const e = evidenceItems.find((x) => x.id === id)
  if (!e) throw new MockApiError(404, 'NOT_FOUND', '证据不存在')
  return JSON.parse(JSON.stringify(e)) as Evidence
}

// ---------- 知识库 ----------
export async function mockListDocuments(siteId?: string): Promise<KnowledgeDocument[]> {
  await delay()
  return documents
    .filter((d) => !siteId || d.site_id === null || d.site_id === siteId)
    .map(({ versions, chunks, content, ...d }) => d)
}

export async function mockGetDocument(id: string): Promise<DocumentDetail> {
  await delay()
  const d = documents.find((x) => x.id === id)
  if (!d) throw new MockApiError(404, 'NOT_FOUND', '文档不存在')
  return JSON.parse(JSON.stringify(d)) as DocumentDetail
}

export async function mockUploadDocument(siteId: string | null, name: string, category: KnowledgeDocument['category'], content: string): Promise<{ document_id: string }> {
  await delay(400)
  const id = nextId('doc')
  documents.unshift({
    id, site_id: siteId, name, category,
    current_version: 1, updated_at: hoursAgoIso(0), index_status: 'indexing',
    versions: [{ version: 1, created_at: hoursAgoIso(0), chunk_count: 1, index_status: 'indexing' }],
    chunks: [{ id: `${id}_chunk_01`, version: 1, title: name, content: content.slice(0, 200), position: 1 }],
    content
  })
  // 模拟索引完成
  setTimeout(() => {
    const d = documents.find((x) => x.id === id)
    if (d) {
      d.index_status = 'indexed'
      d.versions[0].index_status = 'indexed'
    }
  }, 4000)
  return { document_id: id }
}

export async function mockCreateDocumentVersion(id: string, content: string): Promise<{ document_id: string; version: number }> {
  await delay(400)
  const d = documents.find((x) => x.id === id)
  if (!d) throw new MockApiError(404, 'NOT_FOUND', '文档不存在')
  const version = d.current_version + 1
  d.current_version = version
  d.updated_at = hoursAgoIso(0)
  d.content = content
  d.index_status = 'indexing'
  d.versions.push({ version, created_at: hoursAgoIso(0), chunk_count: 1, index_status: 'indexing' })
  setTimeout(() => {
    d.index_status = 'indexed'
    const v = d.versions.find((x) => x.version === version)
    if (v) v.index_status = 'indexed'
  }, 4000)
  return { document_id: id, version }
}

export async function mockReindexDocument(id: string, version?: number): Promise<{ document_id: string }> {
  await delay()
  const d = documents.find((x) => x.id === id)
  if (!d) throw new MockApiError(404, 'NOT_FOUND', '文档不存在')
  d.index_status = 'indexing'
  const v = d.versions.find((x) => x.version === (version ?? d.current_version))
  if (v) v.index_status = 'indexing'
  setTimeout(() => {
    d.index_status = 'indexed'
    if (v) v.index_status = 'indexed'
  }, 4000)
  return { document_id: id }
}
