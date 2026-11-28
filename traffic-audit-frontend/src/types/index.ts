/**
 * 与后端一致的数据类型（字段 snake_case，详见开发方案第 6 节）
 */

// ---------- 通用 ----------
export interface TimeRange {
  /** 带时区偏移的 ISO 8601，start 包含 */
  start: string
  /** 带时区偏移的 ISO 8601，end 不包含 */
  end: string
}

export interface PageResult<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface PageQuery {
  page?: number
  page_size?: number
}

export interface ApiErrorBody {
  error: {
    code: string
    message: string
    request_id: string
  }
}

export type TaskStatus = 'queued' | 'running' | 'succeeded' | 'partial' | 'failed' | 'cancelled'
export type RiskLevel = 'unknown' | 'info' | 'low' | 'medium' | 'high' | 'critical'
export type ReviewStatus = 'pending' | 'confirmed' | 'false_positive'

// ---------- 网站 ----------
export interface Site {
  id: string
  name: string
  domain: string
  /** 日志时区，如 Asia/Shanghai */
  log_timezone: string
  log_format: string
  created_at: string
}

export interface SiteCreatePayload {
  name: string
  domain: string
  log_timezone: string
  log_format: string
}

// ---------- 数据接入 ----------
export interface ParseErrorSample {
  line_number: number
  raw_line_masked: string
  reason: string
}

export interface ImportPreview {
  batch_id: string
  file_name: string
  file_size: number
  total_lines: number
  parsed_lines: number
  error_lines: number
  fields: string[]
  sample_records: AccessLog[]
  error_samples: ParseErrorSample[]
  time_coverage: TimeRange | null
}

export type ImportStatus = 'pending_confirm' | 'queued' | 'running' | 'succeeded' | 'partial' | 'failed' | 'cancelled'

export interface ImportBatch {
  id: string
  site_id: string
  file_name: string
  file_hash: string
  status: ImportStatus
  progress: number // 0-100
  total_lines: number
  success_lines: number
  failed_lines: number
  time_coverage: TimeRange | null
  error_samples: ParseErrorSample[]
  created_at: string
  updated_at: string
}

// ---------- 日志 ----------
export interface AccessLog {
  id: string
  site_id: string
  batch_id: string
  timestamp: string
  client_ip: string
  method: string
  path: string
  status_code: number
  response_bytes: number | null
  duration_ms: number | null
  user_agent: string | null
  source_line: number
}

export interface LogQuery extends PageQuery {
  start?: string
  end?: string
  client_ip?: string
  method?: string
  path?: string
  status_code?: number
  sort_by?: 'timestamp'
  sort_order?: 'asc' | 'desc'
}

// ---------- 概览指标 ----------
export interface MetricPoint {
  timestamp: string
  value: number
}

export interface StatusCodeBucket {
  status_code: number
  count: number
}

export interface PathCount {
  path: string
  count: number
  error_count: number
}

export interface IpCount {
  client_ip: string
  count: number
  error_count: number
}

/** 某个指标缺失时的说明 */
export interface MetricUnavailable {
  available: false
  reason: string
}

export type MaybeMetric<T> = ({ available: true } & T) | MetricUnavailable

export interface MetricsResponse {
  time_range: TimeRange
  request_count: MaybeMetric<{ value: number }>
  unique_ip_count: MaybeMetric<{ value: number }>
  error_ratio: MaybeMetric<{ ratio_4xx: number; ratio_5xx: number }>
  /** 真实后端无 P95，为 null 时前端显示「—」 */
  duration: MaybeMetric<{ avg_ms: number; p95_ms: number | null }>
  request_trend: MetricPoint[]
  status_code_distribution: StatusCodeBucket[]
  top_paths: PathCount[]
  top_ips: IpCount[]
  recent_events: SecurityEventSummary[]
  /** 实际桶宽（秒），大范围查询后端会自动调大 */
  bucket_seconds?: number
  truncated?: boolean
}

// ---------- 异常事件 ----------
export interface SecurityEventSummary {
  id: string
  site_id: string
  /** 后端按字符串返回，前端做文案映射并回退原文 */
  event_type: string
  risk_level: RiskLevel
  review_status: ReviewStatus
  start_time: string
  end_time: string
  summary: string
  related_ips: string[]
  related_paths: string[]
}

export interface SecurityEventDetail extends SecurityEventSummary {
  rule_name: string
  rule_version: string
  threshold: string
  actual_value: string
  evidence_ids: string[]
  review_note: string | null
  reviewed_at: string | null
}

export interface EventQuery extends PageQuery {
  risk_level?: RiskLevel
  review_status?: ReviewStatus
  event_type?: string
  start?: string
  end?: string
}

export interface ReviewPayload {
  review_status: ReviewStatus
  note?: string
}

// ---------- 证据 ----------
export type EvidenceType = 'log_sample' | 'aggregation' | 'knowledge_chunk'

export interface EvidenceBase {
  id: string
  evidence_type: EvidenceType
  title: string
  time_range: TimeRange | null
  batch_ids: string[]
  filters: Record<string, string> | null
  generated_at: string
  truncated: boolean
}

export interface LogSampleEvidence extends EvidenceBase {
  evidence_type: 'log_sample'
  logs: AccessLog[]
  matched_total: number
}

export interface AggregationEvidence extends EvidenceBase {
  evidence_type: 'aggregation'
  dimension: string
  rows: Array<Record<string, string | number>>
  methodology: string
}

export interface KnowledgeChunkEvidence extends EvidenceBase {
  evidence_type: 'knowledge_chunk'
  document_id: string
  document_title: string
  version: number
  chunk_id: string
  content: string
  relevance: number
}

export type Evidence = LogSampleEvidence | AggregationEvidence | KnowledgeChunkEvidence

// ---------- 审计 ----------
export type AnalysisMode = 'rules' | 'react' | 'react_fallback'

export interface AuditRunSummary {
  id: string
  site_id: string
  event_id: string | null
  parent_audit_id: string | null
  question: string
  status: TaskStatus
  risk_level: RiskLevel | null
  time_range: TimeRange
  batch_ids: string[]
  created_at: string
  updated_at: string
  /** 分析模式：rules 规则流程 / react 模型驱动 / react_fallback 模型异常回退 */
  analysis_mode?: AnalysisMode | string
  progress?: number
}

export interface AuditStep {
  seq: number
  tool: string
  status: 'running' | 'done' | 'failed'
  message: string
  timestamp: string
  evidence_ids: string[]
}

export interface Finding {
  id: string
  title: string
  facts: string[]
  assessment: string
  evidence_ids: string[]
}

export interface AuditReport {
  audit_id: string
  status: TaskStatus
  summary: string
  risk_level: RiskLevel
  findings: Finding[]
  limitations: string[]
  recommendations: string[]
  evidence_ids: string[]
}

export interface AuditDetail extends AuditRunSummary {
  steps: AuditStep[]
  report: AuditReport | null
  /** 取消请求已发出但执行进程尚未确认 */
  cancel_requested: boolean
  error: { code: string; message: string } | null
}

export interface CreateAuditPayload {
  site_id: string
  event_id?: string | null
  parent_audit_id?: string | null
  question: string
  time_range: TimeRange
  batch_ids?: string[]
}

// ---------- SSE 事件 ----------
export interface AuditStreamEvent {
  /** 持久化递增事件序号，对应 SSE id / Last-Event-ID */
  id: number
  event: 'status' | 'step' | 'report_ready' | 'error'
  data: {
    audit_id: string
    timestamp: string
    status?: TaskStatus
    tool?: string
    message?: string
    /** 后端步骤事件使用 status=running/succeeded/failed；mock 兼容字段 step_status=running/done/failed */
    step_status?: 'running' | 'done' | 'failed'
    /** 步骤完成时关联的单条证据 ID */
    evidence_id?: string
    code?: string
  }
}

// ---------- 知识库 ----------
export interface KnowledgeDocument {
  id: string
  site_id: string | null // null 表示适用全部网站
  name: string
  category: 'api_doc' | 'security_rule' | 'case'
  current_version: number
  updated_at: string
  index_status: 'pending' | 'indexing' | 'indexed' | 'failed'
}

export interface DocumentChunk {
  id: string
  version: number
  title: string
  content: string
  position: number
}

export interface DocumentVersion {
  /** 版本 ID（真实后端重建索引用 version_id） */
  id?: string
  version: number
  created_at: string
  chunk_count: number
  index_status: 'pending' | 'indexing' | 'indexed' | 'failed'
  /** 索引进度 0-100（真实后端） */
  progress?: number
  error?: string | null
}

export interface DocumentDetail extends KnowledgeDocument {
  versions: DocumentVersion[]
  chunks: DocumentChunk[]
  content: string
}
