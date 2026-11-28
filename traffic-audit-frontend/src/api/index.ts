/**
 * 统一 api 层入口：所有页面通过本模块取数。
 * mock / 真实接口通过 VITE_USE_MOCK 统一切换（默认 false，连真实后端）。
 *
 * 真实后端响应与页面使用的类型存在差异时，统一在本文件内归一化，
 * 页面与 mock 数据保持既有类型不变（见 FRONTEND_INTEGRATION.md）。
 */
import type {
  AccessLog, AuditDetail, AuditReport, AuditRunSummary, AuditStreamEvent, CreateAuditPayload,
  DocumentDetail, EventQuery, Evidence, Finding, ImportBatch, ImportPreview, KnowledgeDocument,
  LogQuery, MetricsResponse, PageQuery, PageResult, ParseErrorSample, ReviewPayload, RiskLevel,
  SecurityEventDetail, SecurityEventSummary, Site, SiteCreatePayload, TaskStatus, TimeRange
} from '@/types'
import { ApiError, getCsrfToken, http, httpUpload } from './client'
import { subscribeAuditStreamReal, type SseSubscription } from './sse'
import {
  MockApiError, mockCancelAudit, mockConfirmImport, mockCreateAudit, mockCreateDocumentVersion,
  mockCreateSite, mockGetAudit, mockGetAuditReportMarkdown, mockGetDocument, mockGetEvent,
  mockGetEvidence, mockGetImport, mockGetLog, mockGetMetrics, mockListAudits, mockListDocuments,
  mockListEvents, mockListImports, mockListLogs, mockListSites, mockPreviewImport,
  mockReindexDocument, mockRetryImport, mockReviewEvent, mockSubscribeAuditStream,
  mockUploadDocument
} from '@/mocks/handlers'

export const USE_MOCK = (import.meta.env.VITE_USE_MOCK ?? 'false') !== 'false'
export { ApiError, MockApiError }

// ============================================================
// 后端原始响应类型（按 openapi.json，仅声明用到的字段，宽松处理）
// ============================================================
interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

interface SiteOut {
  id: string
  name: string
  domain: string
  timezone?: string
  log_format?: string
  created_at?: string
}

interface BatchOut {
  id: string
  batch_id?: string
  site_id: string
  filename?: string
  sha256?: string
  timezone?: string
  log_format?: string
  confirmed?: boolean
  stage?: string
  status: string
  progress?: number
  total_lines?: number
  success_count?: number
  failed_count?: number
  errors?: Array<Record<string, unknown>>
  preview?: Array<Record<string, unknown>>
  fields?: string[]
  time_start?: string | null
  time_end?: string | null
  error?: string | null
  created_at?: string
}

interface MetricsOut {
  request_count: number
  unique_ip_count: number
  http_4xx_ratio: number | null
  http_5xx_ratio: number | null
  average_duration_ms: number | null
  duration_sample_count: number
  unavailable_metrics: string[]
  trend: Array<Record<string, unknown>>
  bucket_seconds: number
  status_distribution: Array<Record<string, unknown>>
  top_paths: Array<Record<string, unknown>>
  top_ips: Array<Record<string, unknown>>
  scope?: Record<string, unknown>
  truncated?: boolean
}

interface EventOut {
  id: string
  site_id: string
  batch_id?: string
  event_type: string
  title?: string
  risk_level: string
  time_start: string
  time_end: string
  client_ip?: string | null
  path?: string | null
  rule?: Record<string, unknown>
  evidence_ids?: string[]
  review_status: string
  review_note?: string | null
}

interface AuditOut {
  id: string
  audit_id?: string
  site_id: string
  event_id: string | null
  parent_audit_id: string | null
  question: string
  time_range?: { start?: string; end?: string }
  batch_ids?: string[]
  version_ids?: string[]
  status: string
  progress?: number
  cancel_requested?: boolean
  analysis_mode?: string
  report?: Record<string, unknown> | null
  error?: string | null
  last_event_id?: number
  created_at: string
}

interface EvidenceOut {
  id: string
  site_id?: string
  audit_id?: string | null
  kind: string
  payload?: Record<string, unknown>
  created_at?: string
}

interface VersionOut {
  id: string
  version: number
  status: string
  progress?: number
  error?: string | null
  retrieval_mode?: string
  embedding_model?: string | null
  created_at: string
}

interface DocumentOut {
  id: string
  site_id: string
  name: string
  category: string
  versions?: VersionOut[]
  created_at: string
  content?: string | null
  chunks?: Array<Record<string, unknown>> | null
}

// ============================================================
// 归一化：后端响应 → 页面既有类型
// ============================================================
const num = (v: unknown, fallback = 0): number => (typeof v === 'number' && Number.isFinite(v) ? v : fallback)
const str = (v: unknown, fallback = ''): string => (typeof v === 'string' ? v : fallback)

function normalizeSite(s: SiteOut): Site {
  return {
    id: s.id,
    name: s.name,
    domain: s.domain,
    log_timezone: s.timezone ?? 'Asia/Shanghai',
    log_format: s.log_format ?? 'nginx_combined',
    created_at: s.created_at ?? ''
  }
}

function normalizeErrorSample(e: Record<string, unknown>, i: number): ParseErrorSample {
  return {
    line_number: num(e.line_number ?? e.line ?? e.line_no, i + 1),
    raw_line_masked: str(e.raw_line_masked ?? e.raw ?? e.raw_line ?? e.content),
    reason: str(e.reason ?? e.message ?? e.error, '解析失败')
  }
}

function normalizeLogish(r: Record<string, unknown>, siteId = '', batchId = ''): AccessLog {
  return {
    id: str(r.id),
    site_id: str(r.site_id, siteId),
    batch_id: str(r.batch_id, batchId),
    timestamp: str(r.timestamp ?? r.time ?? r.original_time),
    client_ip: str(r.client_ip ?? r.ip ?? r.remote_addr),
    method: str(r.method),
    path: str(r.path ?? r.url ?? r.uri),
    status_code: num(r.status_code ?? r.status),
    response_bytes: typeof r.response_bytes === 'number' ? r.response_bytes : null,
    duration_ms: typeof r.duration_ms === 'number' ? r.duration_ms : null,
    user_agent: typeof r.user_agent === 'string' ? r.user_agent : null,
    source_line: num(r.source_line ?? r.line_number)
  }
}

function batchTimeCoverage(b: BatchOut): TimeRange | null {
  return b.time_start && b.time_end ? { start: b.time_start, end: b.time_end } : null
}

/** 预览阶段（stage=preview 且未确认）不显示为已入库，映射为待确认 */
function normalizeBatch(b: BatchOut): ImportBatch {
  const isPreview = b.confirmed === false || b.stage === 'preview'
  return {
    id: b.id,
    site_id: b.site_id,
    file_name: b.filename ?? '',
    file_hash: b.sha256 ?? '',
    status: (isPreview ? 'pending_confirm' : b.status) as ImportBatch['status'],
    progress: num(b.progress),
    total_lines: num(b.total_lines),
    success_lines: num(b.success_count),
    failed_lines: num(b.failed_count),
    time_coverage: batchTimeCoverage(b),
    error_samples: (b.errors ?? []).map(normalizeErrorSample),
    created_at: b.created_at ?? '',
    updated_at: b.created_at ?? ''
  }
}

function normalizePreview(b: BatchOut): ImportPreview {
  const coverage = batchTimeCoverage(b)
  return {
    batch_id: b.id,
    file_name: b.filename ?? '',
    file_size: 0, // BatchOut 不含文件大小，页面不强依赖
    total_lines: num(b.total_lines),
    parsed_lines: num(b.success_count),
    error_lines: num(b.failed_count),
    fields: b.fields ?? [],
    sample_records: (b.preview ?? []).map((r) => normalizeLogish(r, b.site_id, b.id)),
    error_samples: (b.errors ?? []).map(normalizeErrorSample),
    time_coverage: coverage
  }
}

const METRIC_UNAVAILABLE_REASON = '暂无该指标'

function normalizeMetrics(m: MetricsOut, range: TimeRange): MetricsResponse {
  const unavailable = (name: string) => (m.unavailable_metrics ?? []).includes(name)
  return {
    time_range: range,
    request_count: unavailable('request_count')
      ? { available: false, reason: METRIC_UNAVAILABLE_REASON }
      : { available: true, value: m.request_count },
    unique_ip_count: unavailable('unique_ip_count')
      ? { available: false, reason: METRIC_UNAVAILABLE_REASON }
      : { available: true, value: m.unique_ip_count },
    error_ratio:
      unavailable('http_4xx_ratio') || unavailable('http_5xx_ratio') || m.http_4xx_ratio === null || m.http_5xx_ratio === null
        ? { available: false, reason: METRIC_UNAVAILABLE_REASON }
        : { available: true, ratio_4xx: m.http_4xx_ratio, ratio_5xx: m.http_5xx_ratio },
    duration:
      unavailable('average_duration_ms') || m.average_duration_ms === null
        ? { available: false, reason: METRIC_UNAVAILABLE_REASON }
        : { available: true, avg_ms: Math.round(m.average_duration_ms * 10) / 10, p95_ms: null },
    request_trend: (m.trend ?? []).map((t) => ({
      timestamp: str(t.timestamp),
      value: num(t.request_count ?? t.value)
    })),
    status_code_distribution: (m.status_distribution ?? []).map((s) => ({
      status_code: num(s.value ?? s.status_code),
      count: num(s.request_count ?? s.count)
    })),
    top_paths: (m.top_paths ?? []).map((p) => ({
      path: str(p.value ?? p.path),
      count: num(p.request_count ?? p.count),
      error_count: num(p.error_count)
    })),
    top_ips: (m.top_ips ?? []).map((i) => ({
      client_ip: str(i.value ?? i.client_ip),
      count: num(i.request_count ?? i.count),
      error_count: num(i.error_count)
    })),
    recent_events: [], // MetricsOut 不含事件，概览页单独拉取事件列表
    bucket_seconds: m.bucket_seconds,
    truncated: m.truncated
  }
}

/** 规则阈值/实际值统一展示：支持字符串、数字、对象（键值对可读形式），不以默认 String 转换 */
function formatRuleValue(v: unknown): string {
  if (v === undefined || v === null) return '—'
  if (typeof v === 'number' || typeof v === 'string') return String(v)
  if (typeof v === 'object' && !Array.isArray(v)) {
    const entries = Object.entries(v as Record<string, unknown>).filter(([, x]) => x !== undefined && x !== null)
    if (!entries.length) return '—'
    return entries.map(([k, x]) => `${k}: ${formatRuleValue(x)}`).join('，')
  }
  return JSON.stringify(v)
}

function normalizeEvent(e: EventOut): SecurityEventDetail {
  const rule = e.rule ?? {}
  return {
    id: e.id,
    site_id: e.site_id,
    event_type: e.event_type,
    risk_level: (e.risk_level || 'unknown') as RiskLevel,
    review_status: (e.review_status || 'pending') as SecurityEventDetail['review_status'],
    start_time: e.time_start,
    end_time: e.time_end,
    summary: e.title ?? '',
    related_ips: e.client_ip ? [e.client_ip] : [],
    related_paths: e.path ? [e.path] : [],
    rule_name: str(rule.name ?? rule.rule_name, '—'),
    rule_version: str(rule.version ?? rule.rule_version, '—'),
    threshold: formatRuleValue(rule.threshold),
    actual_value: formatRuleValue(rule.actual ?? rule.actual_value ?? rule.value),
    evidence_ids: e.evidence_ids ?? [],
    review_note: e.review_note || null,
    reviewed_at: null // EventOut 不含复核时间
  }
}

function toEventSummary(e: SecurityEventDetail): SecurityEventSummary {
  const { rule_name, rule_version, threshold, actual_value, evidence_ids, review_note, reviewed_at, ...s } = e
  return s
}

function normalizeReport(raw: Record<string, unknown>, auditId: string, status: TaskStatus): AuditReport {
  const findingsRaw = Array.isArray(raw.findings) ? (raw.findings as Array<Record<string, unknown>>) : []
  const findings: Finding[] = findingsRaw.map((f, i) => ({
    id: str(f.id, `finding_${i + 1}`),
    title: str(f.title, '未命名发现'),
    facts: Array.isArray(f.facts) ? f.facts.map((x) => String(x)) : [],
    assessment: str(f.assessment),
    evidence_ids: Array.isArray(f.evidence_ids) ? f.evidence_ids.map((x) => String(x)) : []
  }))
  return {
    audit_id: auditId,
    status,
    summary: str(raw.summary),
    risk_level: (str(raw.risk_level, 'unknown') || 'unknown') as RiskLevel,
    findings,
    limitations: Array.isArray(raw.limitations) ? raw.limitations.map((x) => String(x)) : [],
    recommendations: Array.isArray(raw.recommendations) ? raw.recommendations.map((x) => String(x)) : [],
    evidence_ids: [...new Set(findings.flatMap((f) => f.evidence_ids))]
  }
}

function normalizeAudit(a: AuditOut): AuditDetail {
  const status = (a.status || 'queued') as TaskStatus
  return {
    id: a.id,
    site_id: a.site_id,
    event_id: a.event_id ?? null,
    parent_audit_id: a.parent_audit_id ?? null,
    question: a.question,
    status,
    risk_level: a.report?.risk_level ? (str(a.report.risk_level) as RiskLevel) : null,
    time_range: { start: a.time_range?.start ?? '', end: a.time_range?.end ?? '' },
    batch_ids: a.batch_ids ?? [],
    created_at: a.created_at,
    updated_at: a.created_at,
    analysis_mode: a.analysis_mode,
    progress: num(a.progress),
    steps: [], // AuditOut 不含步骤，进度由 SSE 事件累积
    report: a.report ? normalizeReport(a.report, a.id, status) : null,
    cancel_requested: Boolean(a.cancel_requested),
    error: a.error ? { code: 'TASK_ERROR', message: a.error } : null
  }
}

function toAuditSummary(d: AuditDetail): AuditRunSummary {
  const { steps, report, cancel_requested, error, ...s } = d
  return { ...s, risk_level: report?.risk_level ?? s.risk_level }
}

/** 证据归一化：kind=logs/statistics/knowledge；批次/时间/筛选条件主要在 payload.scope 中 */
function normalizeEvidence(out: EvidenceOut): Evidence {
  const p = out.payload ?? {}
  const scope = (p.scope && typeof p.scope === 'object' ? p.scope : {}) as Record<string, unknown>
  const timeRangeRaw = p.time_range ?? scope.time_range
  const timeRange =
    timeRangeRaw && typeof timeRangeRaw === 'object'
      ? (timeRangeRaw as TimeRange)
      : scope.start || p.time_start
        ? { start: str(scope.start ?? p.time_start), end: str(scope.end ?? p.time_end ?? scope.start ?? p.time_start) }
        : null
  const batchIdsRaw = p.batch_ids ?? scope.batch_ids ?? (p.batch_id ?? scope.batch_id ? [p.batch_id ?? scope.batch_id] : [])
  // 筛选条件：后端直接放在 scope（client_ip/path/method/status_code 等），非空键提取展示
  const FILTER_KEYS = ['client_ip', 'path', 'method', 'status_code', 'event_id', 'query']
  const scopeFilters = FILTER_KEYS.reduce<Record<string, string>>((acc, k) => {
    const v = (p as Record<string, unknown>)[k] ?? scope[k]
    if (v !== undefined && v !== null && v !== '') acc[k] = String(v)
    return acc
  }, {})
  const filters = Object.keys(scopeFilters).length
    ? scopeFilters
    : (((p.filters ?? scope.filters) as Record<string, string>) ?? null)
  const base = {
    id: out.id,
    title: str(p.title ?? p.name, out.kind === 'logs' ? '日志样本' : out.kind === 'statistics' ? '统计聚合' : '知识片段'),
    time_range: timeRange,
    batch_ids: Array.isArray(batchIdsRaw) ? batchIdsRaw.map(String) : [],
    filters,
    generated_at: out.created_at ?? '',
    truncated: Boolean(p.truncated)
  }
  if (out.kind === 'logs') {
    const logsRaw = (p.logs ?? p.items ?? p.records ?? []) as Array<Record<string, unknown>>
    const logs = Array.isArray(logsRaw) ? logsRaw.map((r) => normalizeLogish(r)) : []
    // matched_total 是完整匹配数量，日志样本条数不代表总量
    return { ...base, evidence_type: 'log_sample', logs, matched_total: num(p.matched_total ?? p.total, logs.length) }
  }
  if (out.kind === 'statistics') {
    const rowsRaw = (p.rows ?? p.items ?? p.data ?? []) as Array<Record<string, string | number>>
    let rows: Array<Record<string, string | number>> = Array.isArray(rowsRaw) ? rowsRaw : []
    // 后端统计证据直接内含 MetricsOut 结构：无 rows 时从分布/趋势构造表格
    if (!rows.length && Array.isArray(p.top_paths) && p.top_paths.length) {
      rows = (p.top_paths as Array<Record<string, unknown>>).map((r) => ({ 路径: str(r.value), 请求数: num(r.request_count) }))
    } else if (!rows.length && Array.isArray(p.status_distribution) && p.status_distribution.length) {
      rows = (p.status_distribution as Array<Record<string, unknown>>).map((r) => ({ 状态码: num(r.value), 请求数: num(r.request_count) }))
    } else if (!rows.length && Array.isArray(p.trend) && p.trend.length) {
      rows = (p.trend as Array<Record<string, unknown>>).map((r) => ({ 时间: str(r.timestamp), 请求数: num(r.request_count) }))
    }
    const methodology =
      str(p.methodology ?? p.description ?? p.note ?? (p.rule ? JSON.stringify(p.rule) : undefined)) ||
      (typeof p.request_count === 'number'
        ? `完整范围统计：请求 ${num(p.request_count)} 次，独立 IP ${num(p.unique_ip_count)} 个，桶宽 ${num(p.bucket_seconds)} 秒${p.truncated ? '（结果截断）' : ''}`
        : '统计聚合结果')
    return { ...base, evidence_type: 'aggregation', dimension: str(p.dimension ?? p.metric), rows, methodology }
  }
  // knowledge：payload.items 可能包含多个知识片段，合并展示并保留各自定位
  const items = Array.isArray(p.items) ? (p.items as Array<Record<string, unknown>>) : []
  const first = items[0] ?? {}
  const content = items.length
    ? items
        .map((c, i) => {
          const loc = [str(c.document_title ?? c.document_name ?? c.document), c.version ? `v${num(c.version)}` : '', str(c.chunk_id ?? c.id), c.line_start ? `行 ${num(c.line_start)}` : ''].filter(Boolean).join(' / ')
          return `【片段 ${i + 1}${loc ? `：${loc}` : ''}】\n${str(c.content ?? c.text ?? c.chunk_text)}`
        })
        .join('\n\n')
    : str(p.content ?? p.text ?? p.chunk_text)
  return {
    ...base,
    evidence_type: 'knowledge_chunk',
    document_id: str(first.document_id ?? p.document_id),
    document_title: str(first.document_title ?? first.document_name ?? p.document_title ?? p.document_name ?? p.document, '知识文档'),
    version: num(first.version ?? p.version),
    chunk_id: items.length > 1 ? `${items.length} 个片段` : str(first.chunk_id ?? first.id ?? p.chunk_id ?? p.chunk),
    content,
    relevance: num(first.relevance ?? first.score ?? p.relevance ?? p.score)
  }
}

const DOC_CATEGORY_TO_FRONT: Record<string, KnowledgeDocument['category']> = {
  rule: 'security_rule',
  interface: 'api_doc',
  case: 'case'
}
const DOC_CATEGORY_TO_BACK: Record<string, string> = {
  security_rule: 'rule',
  api_doc: 'interface',
  case: 'case'
}

function normalizeIndexStatus(status: string): KnowledgeDocument['index_status'] {
  if (['succeeded', 'indexed', 'ready', 'done'].includes(status)) return 'indexed'
  if (status === 'failed') return 'failed'
  if (['running', 'indexing'].includes(status)) return 'indexing'
  return 'pending'
}

function latestVersion(d: DocumentOut): VersionOut | null {
  const vs = d.versions ?? []
  if (!vs.length) return null
  return vs.reduce((a, b) => (b.version > a.version ? b : a))
}

function normalizeDocument(d: DocumentOut): KnowledgeDocument {
  const latest = latestVersion(d)
  return {
    id: d.id,
    site_id: d.site_id ?? null,
    name: d.name,
    category: DOC_CATEGORY_TO_FRONT[d.category] ?? 'security_rule',
    current_version: latest?.version ?? 0,
    updated_at: latest?.created_at ?? d.created_at,
    index_status: latest ? normalizeIndexStatus(latest.status) : 'pending'
  }
}

function normalizeDocumentDetail(d: DocumentOut): DocumentDetail {
  const doc = normalizeDocument(d)
  const chunks = Array.isArray(d.chunks) ? d.chunks : []
  return {
    ...doc,
    versions: (d.versions ?? []).map((v) => ({
      id: v.id,
      version: v.version,
      created_at: v.created_at,
      chunk_count: 0, // VersionOut 不含片段数
      index_status: normalizeIndexStatus(v.status),
      progress: num(v.progress),
      error: v.error ?? null
    })),
    chunks: chunks.map((c, i) => ({
      id: str(c.id ?? c.chunk_id, `chunk_${i}`),
      version: num(c.version, doc.current_version),
      title: str(c.title, `片段 ${i + 1}`),
      content: str(c.content ?? c.text),
      position: num(c.position, i)
    })),
    content: d.content ?? ''
  }
}

function emptyPage<T>(): PageResult<T> {
  return { items: [], total: 0, page: 1, page_size: 20 }
}

// ============================================================
// 业务接口
// ============================================================

// ---------- 网站 ----------
export async function listSites(): Promise<Site[]> {
  if (USE_MOCK) return mockListSites()
  // 显式处理分页：拉取全部站点，而非只取第一页
  const sites: Site[] = []
  let page = 1
  for (;;) {
    const res = await http.get<Page<SiteOut> | SiteOut[]>('/sites', { page, page_size: 100 })
    const items = Array.isArray(res) ? res : (res.items ?? [])
    sites.push(...items.map(normalizeSite))
    if (Array.isArray(res) || items.length < 100 || sites.length >= (res.total ?? 0)) break
    page += 1
  }
  return sites
}

export async function createSite(payload: SiteCreatePayload): Promise<Site> {
  if (USE_MOCK) return mockCreateSite(payload)
  // 后端字段为 timezone（201 创建）
  const out = await http.post<SiteOut>('/sites', {
    name: payload.name,
    domain: payload.domain,
    timezone: payload.log_timezone,
    log_format: payload.log_format
  })
  return normalizeSite(out)
}

// ---------- 数据接入 ----------
export function previewImport(siteId: string, file: File, format: string, timezone: string): Promise<ImportPreview> {
  if (USE_MOCK) return mockPreviewImport(siteId, file.name, file.size)
  const form = new FormData()
  form.append('file', file)
  if (timezone) form.append('timezone', timezone)
  if (format) form.append('log_format', format) // 后端字段名为 log_format
  return httpUpload<BatchOut>(`/sites/${siteId}/imports/preview`, form).then(normalizePreview)
}

/** 确认导入：mock 模式需要把预览信息带回以构造批次；真实后端返回 202 BatchOut */
export async function confirmImport(batchId: string, previewContext?: { site_id: string; file_name: string; total_lines: number; parsed_lines: number; error_lines: number; time_coverage: TimeRange | null }): Promise<{ batch_id: string }> {
  if (USE_MOCK) {
    if (!previewContext) return Promise.reject(new MockApiError(400, 'MISSING_CONTEXT', '缺少预览上下文'))
    return mockConfirmImport(batchId, previewContext)
  }
  const out = await http.post<BatchOut>(`/imports/${batchId}/confirm`)
  return { batch_id: out.id }
}

export async function listImports(siteId: string): Promise<ImportBatch[]> {
  if (USE_MOCK) return mockListImports(siteId)
  if (!siteId) return []
  const page = await http.get<Page<BatchOut>>(`/sites/${siteId}/imports`)
  return (page.items ?? []).map(normalizeBatch)
}

export function getImport(id: string): Promise<ImportBatch> {
  return USE_MOCK ? mockGetImport(id) : http.get<BatchOut>(`/imports/${id}`).then(normalizeBatch)
}

/** 重试：返回 202 BatchOut */
export async function retryImport(id: string): Promise<{ batch_id: string }> {
  if (USE_MOCK) return mockRetryImport(id)
  const out = await http.post<BatchOut>(`/imports/${id}/retry`)
  return { batch_id: out.id }
}

// ---------- 概览 ----------
export function getMetrics(siteId: string, range: TimeRange): Promise<MetricsResponse> {
  return USE_MOCK
    ? mockGetMetrics(siteId, range)
    : http.get<MetricsOut>(`/sites/${siteId}/metrics`, { start: range.start, end: range.end }).then((m) => normalizeMetrics(m, range))
}

// ---------- 日志 ----------
export function listLogs(siteId: string, q: LogQuery): Promise<PageResult<AccessLog>> {
  if (USE_MOCK) return mockListLogs(siteId, q)
  const { sort_by, sort_order, ...rest } = q
  // 后端排序参数为 sort，前缀 - 表示降序
  const sort = sort_order === 'asc' ? (sort_by ?? 'timestamp') : `-${sort_by ?? 'timestamp'}`
  return http.get<Page<AccessLog>>(`/sites/${siteId}/logs`, { ...rest, sort })
}
export function getLog(id: string): Promise<AccessLog> {
  return USE_MOCK ? mockGetLog(id) : http.get(`/logs/${id}`)
}

// ---------- 异常事件 ----------
export function listEvents(siteId: string, q: EventQuery): Promise<PageResult<SecurityEventSummary>> {
  if (USE_MOCK) return mockListEvents(siteId, q)
  if (!siteId) return Promise.resolve(emptyPage())
  return http.get<Page<EventOut>>(`/sites/${siteId}/events`, { ...q }).then((page) => ({
    ...page,
    items: (page.items ?? []).map((e) => toEventSummary(normalizeEvent(e)))
  }))
}
export function getEvent(id: string): Promise<SecurityEventDetail> {
  return USE_MOCK ? mockGetEvent(id) : http.get<EventOut>(`/events/${id}`).then(normalizeEvent)
}
export function reviewEvent(id: string, payload: ReviewPayload): Promise<SecurityEventDetail> {
  if (USE_MOCK) return mockReviewEvent(id, payload)
  // 后端复核字段为 status/note
  return http
    .patch<EventOut>(`/events/${id}/review`, { status: payload.review_status, note: payload.note ?? '' })
    .then(normalizeEvent)
}

// ---------- 审计 ----------
/** 创建审计：携带 Idempotency-Key，202 返回完整 AuditOut */
export async function createAudit(payload: CreateAuditPayload, idempotencyKey: string): Promise<{ audit_id: string }> {
  if (USE_MOCK) return mockCreateAudit(payload, idempotencyKey)
  const out = await http.post<AuditOut>('/audits', payload, { 'Idempotency-Key': idempotencyKey })
  return { audit_id: out.id }
}

export function listAudits(siteId?: string, q: PageQuery = {}): Promise<PageResult<AuditRunSummary>> {
  if (USE_MOCK) return mockListAudits(siteId, q)
  if (!siteId) return Promise.resolve(emptyPage()) // 后端 site_id 必填
  return http.get<Page<AuditOut>>('/audits', { site_id: siteId, ...q }).then((page) => ({
    ...page,
    items: (page.items ?? []).map((a) => toAuditSummary(normalizeAudit(a)))
  }))
}

export function getAudit(id: string): Promise<AuditDetail> {
  return USE_MOCK ? mockGetAudit(id) : http.get<AuditOut>(`/audits/${id}`).then(normalizeAudit)
}

/** 取消：202，返回 cancel_requested=true，前端先显示「正在取消」直到 SSE/轮询确认 cancelled */
export async function cancelAudit(id: string): Promise<{ audit_id: string }> {
  if (USE_MOCK) return mockCancelAudit(id)
  const out = await http.post<AuditOut>(`/audits/${id}/cancel`)
  return { audit_id: out.id }
}

export interface AuditReportFile {
  content: string
  filename: string
}

/** 下载 Markdown 报告：读取 Content-Disposition 文件名，失败回退 audit_{id}.md */
export async function getAuditReportMarkdown(id: string): Promise<AuditReportFile> {
  const fallbackName = `audit_${id}.md`
  if (USE_MOCK) {
    const content = await mockGetAuditReportMarkdown(id)
    return { content, filename: fallbackName }
  }
  const base = import.meta.env.VITE_API_BASE || '/api/v1'
  const res = await fetch(`${base}/audits/${id}/report?format=md`, { credentials: 'same-origin' })
  if (!res.ok) {
    let err: { error?: { code?: string; message?: string; request_id?: string } } | null = null
    try {
      err = await res.json()
    } catch { /* 非 JSON */ }
    throw new ApiError(res.status, err?.error?.code ?? `HTTP_${res.status}`, err?.error?.message ?? `报告下载失败（${res.status}）`, err?.error?.request_id ?? '')
  }
  const disposition = res.headers.get('content-disposition') ?? ''
  const star = disposition.match(/filename\*=(?:UTF-8'')?([^;]+)/i)
  const plain = disposition.match(/filename="?([^";]+)"?/i)
  const filename = star ? decodeURIComponent(star[1].trim()) : plain ? plain[1].trim() : fallbackName
  return { content: await res.text(), filename }
}

/**
 * 订阅审计进度 SSE。
 * @param after 已知最大事件序号（Last-Event-ID 语义），0 表示从头订阅
 * @returns 取消订阅函数
 */
export function subscribeAuditStream(
  auditId: string,
  after: number,
  onEvent: (ev: AuditStreamEvent) => void,
  onError?: (err: Error) => void
): (() => void) | SseSubscription {
  return USE_MOCK
    ? mockSubscribeAuditStream(auditId, after, onEvent)
    : subscribeAuditStreamReal(auditId, after, onEvent, onError)
}

// ---------- 证据 ----------
export function getEvidence(id: string): Promise<Evidence> {
  return USE_MOCK ? mockGetEvidence(id) : http.get<EvidenceOut>(`/evidence/${id}`).then(normalizeEvidence)
}

// ---------- 知识库 ----------
export async function listDocuments(siteId?: string): Promise<KnowledgeDocument[]> {
  if (USE_MOCK) return mockListDocuments(siteId)
  if (!siteId) return [] // 后端按站点隔离，无全量文档列表
  const page = await http.get<Page<DocumentOut>>(`/sites/${siteId}/documents`)
  return (page.items ?? []).map(normalizeDocument)
}

export function getDocument(id: string): Promise<DocumentDetail> {
  return USE_MOCK ? mockGetDocument(id) : http.get<DocumentOut>(`/documents/${id}`).then(normalizeDocumentDetail)
}

/**
 * 上传知识文档：后端仅支持 multipart file + category（rule/interface/case），无 name/content 字段。
 * 名称取自文件名；粘贴内容时包装成 .md 文件上传。
 */
export async function uploadDocument(siteId: string | null, name: string, category: string, file?: File, content?: string): Promise<{ document_id: string }> {
  if (USE_MOCK) return mockUploadDocument(siteId, name, category as KnowledgeDocument['category'], content ?? file?.name ?? '')
  if (!siteId) throw new ApiError(400, 'NO_SITE', '请先在顶部选择网站')
  const uploadFile = file ?? new File([content ?? ''], `${(name || '未命名文档').replace(/\.(md|txt)$/i, '')}.md`, { type: 'text/markdown' })
  const form = new FormData()
  form.append('file', uploadFile)
  form.append('category', DOC_CATEGORY_TO_BACK[category] ?? category)
  const out = await httpUpload<DocumentOut>(`/sites/${siteId}/documents`, form)
  return { document_id: out.id }
}

/** 上传新版本：仅 multipart file；粘贴内容包装成 .md */
export async function createDocumentVersion(id: string, file?: File, content?: string): Promise<{ document_id: string; version: number }> {
  if (USE_MOCK) return mockCreateDocumentVersion(id, content ?? file?.name ?? '')
  const uploadFile = file ?? new File([content ?? ''], 'version.md', { type: 'text/markdown' })
  const form = new FormData()
  form.append('file', uploadFile)
  const out = await httpUpload<DocumentOut>(`/documents/${id}/versions`, form)
  return { document_id: out.id, version: latestVersion(out)?.version ?? 0 }
}

/** 重建索引：version_id 走查询参数（省略则最新版），不用 JSON body */
export async function reindexDocument(id: string, versionId?: string): Promise<{ document_id: string }> {
  if (USE_MOCK) return mockReindexDocument(id)
  await http.post<unknown>(`/documents/${id}/reindex${versionId ? `?version_id=${encodeURIComponent(versionId)}` : ''}`)
  return { document_id: id }
}
