/**
 * 模拟场景数据：同一批日志同时支撑概览图表、日志列表、异常事件、证据与审计报告。
 * 使用固定种子的伪随机数，保证每次加载数据一致。
 */
import type {
  AccessLog,
  AuditDetail,
  AuditReport,
  Evidence,
  ImportBatch,
  KnowledgeDocument,
  DocumentDetail,
  SecurityEventDetail,
  Site
} from '@/types'

// ---------- 确定性随机数 ----------
function mulberry32(seed: number) {
  let a = seed
  return () => {
    a |= 0
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}
const rand = mulberry32(20261111)

function pick<T>(arr: T[]): T {
  return arr[Math.floor(rand() * arr.length)]
}
function int(min: number, max: number) {
  return Math.floor(rand() * (max - min + 1)) + min
}

/** 相对当前时间的小时偏移转 ISO（+08:00） */
export function hoursAgoIso(hours: number): string {
  const d = new Date(Date.now() - hours * 3600_000)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}+08:00`
}

// ---------- 网站 ----------
export const sites: Site[] = [
  {
    id: 'site_001',
    name: '示例商城',
    domain: 'shop.example.cn',
    log_timezone: 'Asia/Shanghai',
    log_format: 'nginx_combined',
    created_at: hoursAgoIso(24 * 30)
  },
  {
    id: 'site_002',
    name: '企业门户',
    domain: 'portal.example.cn',
    log_timezone: 'Asia/Shanghai',
    log_format: 'nginx_combined',
    created_at: hoursAgoIso(24 * 20)
  }
]

// ---------- 日志生成 ----------
const NORMAL_PATHS = [
  '/', '/index.html', '/api/products', '/api/products/1001', '/api/products/1002',
  '/api/cart', '/api/orders', '/api/orders/list', '/api/user/profile',
  '/static/css/app.css', '/static/js/app.js', '/static/img/banner.jpg',
  '/search?q=手机', '/category/electronics', '/api/comments'
]
const NORMAL_IPS = [
  '112.10.21.5', '58.32.110.9', '123.6.44.201', '171.88.19.76',
  '36.110.203.15', '114.80.166.42', '223.104.68.11', '117.136.40.99'
]
const USER_AGENTS = [
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0',
  'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Safari/604.1',
  'Mozilla/5.0 (Linux; Android 15) Chrome/130.0',
  'python-requests/2.31.0'
]
const SCAN_PATHS = [
  '/admin', '/admin/login', '/wp-login.php', '/.env', '/phpmyadmin',
  '/manager/html', '/console', '/backup.zip', '/config.php', '/api/v1/users',
  '/.git/config', '/server-status', '/actuator/health', '/solr/admin',
  '/dede/login.php', '/thinkphp/public', '/web.config', '/idssvc/ipee'
]

let logSeq = 0
function makeLog(
  siteId: string,
  batchId: string,
  hoursAgo: number,
  ip: string,
  method: string,
  path: string,
  status: number,
  ua: string | null,
  duration: number | null
): AccessLog {
  logSeq += 1
  return {
    id: `log_${String(logSeq).padStart(6, '0')}`,
    site_id: siteId,
    batch_id: batchId,
    timestamp: hoursAgoIso(hoursAgo),
    client_ip: ip,
    method,
    path,
    status_code: status,
    response_bytes: status === 404 ? 153 : int(500, 60000),
    duration_ms: duration,
    user_agent: ua,
    source_line: logSeq
  }
}

function generateSite001Logs(): AccessLog[] {
  const logs: AccessLog[] = []
  // 正常流量：近 72 小时约 700 条，白天多夜间少
  for (let h = 72; h >= 0; h--) {
    const hourOfDay = new Date(Date.now() - h * 3600_000).getHours()
    const base = hourOfDay >= 9 && hourOfDay <= 22 ? int(8, 16) : int(1, 5)
    for (let i = 0; i < base; i++) {
      const path = pick(NORMAL_PATHS)
      const isApi = path.startsWith('/api/')
      const status = rand() < 0.92 ? 200 : rand() < 0.6 ? 404 : isApi ? 400 : 500
      logs.push(
        makeLog('site_001', 'batch_001', h + rand(), pick(NORMAL_IPS),
          rand() < 0.85 ? 'GET' : 'POST', path, status, pick(USER_AGENTS), int(8, 800))
      )
    }
  }
  // 事件一：路径扫描，event_001，约 26 小时前，10 分钟内 120 个不存在路径
  for (let i = 0; i < 120; i++) {
    logs.push(
      makeLog('site_001', 'batch_001', 26 + rand() * 0.17, '203.0.113.66',
        'GET', `${pick(SCAN_PATHS)}${rand() < 0.4 ? String(int(1, 999)) : ''}`, 404,
        'python-requests/2.31.0', int(3, 20))
    )
  }
  // 事件二：/api/login 高频访问，event_002，约 10 小时前，5 分钟 90 次 401
  for (let i = 0; i < 90; i++) {
    logs.push(
      makeLog('site_001', 'batch_001', 10 + rand() * 0.08, '198.51.100.23',
        'POST', '/api/login', 401, 'python-requests/2.31.0', int(15, 60))
    )
  }
  return logs.sort((a, b) => (a.timestamp < b.timestamp ? 1 : -1))
}

function generateSite002Logs(): AccessLog[] {
  const logs: AccessLog[] = []
  // 企业门户：少量流量，且日志不含耗时字段（用于演示"暂无该指标"）
  for (let h = 48; h >= 0; h--) {
    const n = int(0, 4)
    for (let i = 0; i < n; i++) {
      logs.push(
        makeLog('site_002', 'batch_101', h + rand(), pick(NORMAL_IPS),
          'GET', pick(['/', '/about', '/news', '/contact']), 200, pick(USER_AGENTS), null)
      )
    }
  }
  return logs.sort((a, b) => (a.timestamp < b.timestamp ? 1 : -1))
}

export const accessLogs: AccessLog[] = [...generateSite001Logs(), ...generateSite002Logs()]

const site001Logs = accessLogs.filter((l) => l.site_id === 'site_001')
const scanLogs = site001Logs.filter((l) => l.client_ip === '203.0.113.66')
const loginLogs = site001Logs.filter((l) => l.client_ip === '198.51.100.23')
const timeCov = (logs: AccessLog[]) => ({
  start: logs[logs.length - 1].timestamp,
  end: logs[0].timestamp
})

// ---------- 导入批次 ----------
export const importBatches: ImportBatch[] = [
  {
    id: 'batch_001',
    site_id: 'site_001',
    file_name: 'access.log.2026-11.gz',
    file_hash: 'sha256:9f2c1a7d4b',
    status: 'succeeded',
    progress: 100,
    total_lines: site001Logs.length,
    success_lines: site001Logs.length,
    failed_lines: 0,
    time_coverage: timeCov(site001Logs),
    error_samples: [],
    created_at: hoursAgoIso(80),
    updated_at: hoursAgoIso(78)
  },
  {
    id: 'batch_002',
    site_id: 'site_001',
    file_name: 'access.log.partial.log',
    file_hash: 'sha256:31ab77c0e2',
    status: 'partial',
    progress: 100,
    total_lines: 5200,
    success_lines: 4991,
    failed_lines: 209,
    time_coverage: { start: hoursAgoIso(30), end: hoursAgoIso(6) },
    error_samples: [
      { line_number: 231, raw_line_masked: '203.0.113.*** - - [***] "GET /admin', reason: '时间字段无法按站点时区解析' },
      { line_number: 987, raw_line_masked: '112.10.*** - - [***] "GET', reason: '请求行不完整，缺少协议版本' },
      { line_number: 3102, raw_line_masked: '- - - [***] "POST /api/login', reason: '来源 IP 字段缺失' }
    ],
    created_at: hoursAgoIso(50),
    updated_at: hoursAgoIso(49)
  },
  {
    id: 'batch_101',
    site_id: 'site_002',
    file_name: 'portal-access.log',
    file_hash: 'sha256:a01c55f98d',
    status: 'succeeded',
    progress: 100,
    total_lines: accessLogs.filter((l) => l.site_id === 'site_002').length,
    success_lines: accessLogs.filter((l) => l.site_id === 'site_002').length,
    failed_lines: 0,
    time_coverage: timeCov(accessLogs.filter((l) => l.site_id === 'site_002')),
    error_samples: [],
    created_at: hoursAgoIso(60),
    updated_at: hoursAgoIso(59)
  }
]

// ---------- 异常事件 ----------
export const securityEvents: SecurityEventDetail[] = [
  {
    id: 'event_001',
    site_id: 'site_001',
    event_type: 'path_scan',
    risk_level: 'high',
    review_status: 'pending',
    start_time: scanLogs[scanLogs.length - 1].timestamp,
    end_time: scanLogs[0].timestamp,
    summary: `来源 203.0.113.66 在约 10 分钟内请求了 ${new Set(scanLogs.map((l) => l.path)).size} 个不同路径，其中 ${scanLogs.filter((l) => l.status_code === 404).length} 次返回 404。`,
    related_ips: ['203.0.113.66'],
    related_paths: ['/admin', '/wp-login.php', '/.env', '/.git/config', '/phpmyadmin'],
    rule_name: '路径扫描检测',
    rule_version: 'v1.3',
    threshold: '10 分钟内不同路径数 > 100 且 404 比例 > 80%',
    actual_value: `不同路径数 ${new Set(scanLogs.map((l) => l.path)).size}，404 比例 ${Math.round((scanLogs.filter((l) => l.status_code === 404).length / scanLogs.length) * 100)}%`,
    evidence_ids: ['evidence_001', 'evidence_002'],
    review_note: null,
    reviewed_at: null
  },
  {
    id: 'event_002',
    site_id: 'site_001',
    event_type: 'high_frequency',
    risk_level: 'medium',
    review_status: 'pending',
    start_time: loginLogs[loginLogs.length - 1].timestamp,
    end_time: loginLogs[0].timestamp,
    summary: `来源 198.51.100.23 在约 5 分钟内对 /api/login 发起 ${loginLogs.length} 次请求，全部返回 401。`,
    related_ips: ['198.51.100.23'],
    related_paths: ['/api/login'],
    rule_name: '高频访问检测',
    rule_version: 'v1.1',
    threshold: '单 IP 单接口 5 分钟请求数 > 60',
    actual_value: `5 分钟内 ${loginLogs.length} 次请求，401 比例 100%`,
    evidence_ids: ['evidence_003'],
    review_note: null,
    reviewed_at: null
  },
  {
    id: 'event_003',
    site_id: 'site_001',
    event_type: 'traffic_anomaly',
    risk_level: 'low',
    review_status: 'false_positive',
    start_time: hoursAgoIso(50),
    end_time: hoursAgoIso(49),
    summary: '请求量较前一日同时段上升，经核实为授权的营销活动推送所致。',
    related_ips: [],
    related_paths: ['/api/products'],
    rule_name: '接口异常检测',
    rule_version: 'v0.9',
    threshold: '小时请求量超出 7 日基线 3 倍标准差',
    actual_value: '峰值超出基线 3.4 倍标准差',
    evidence_ids: ['evidence_004'],
    review_note: '确认为营销活动流量，属误报。',
    reviewed_at: hoursAgoIso(40)
  }
]

// ---------- 证据 ----------
export const evidenceItems: Evidence[] = [
  {
    id: 'evidence_001',
    evidence_type: 'aggregation',
    title: '来源 203.0.113.66 路径访问聚合',
    time_range: { start: scanLogs[scanLogs.length - 1].timestamp, end: scanLogs[0].timestamp },
    batch_ids: ['batch_001'],
    filters: { client_ip: '203.0.113.66' },
    generated_at: hoursAgoIso(25),
    truncated: false,
    dimension: 'path',
    rows: [
      { path: '/admin', count: 14, status_404: 14 },
      { path: '/wp-login.php', count: 12, status_404: 12 },
      { path: '/.env', count: 11, status_404: 11 },
      { path: '/phpmyadmin', count: 9, status_404: 9 },
      { path: '/.git/config', count: 8, status_404: 8 },
      { path: '其他路径（合并）', count: 66, status_404: 66 }
    ],
    methodology: '按来源 IP 与路径分组计数，统计窗口为事件起止时间，覆盖完整过滤范围。'
  },
  {
    id: 'evidence_002',
    evidence_type: 'log_sample',
    title: '路径扫描日志样本',
    time_range: { start: scanLogs[scanLogs.length - 1].timestamp, end: scanLogs[0].timestamp },
    batch_ids: ['batch_001'],
    filters: { client_ip: '203.0.113.66' },
    generated_at: hoursAgoIso(25),
    truncated: true,
    logs: scanLogs.slice(0, 10),
    matched_total: scanLogs.length
  },
  {
    id: 'evidence_003',
    evidence_type: 'log_sample',
    title: '/api/login 高频请求样本',
    time_range: { start: loginLogs[loginLogs.length - 1].timestamp, end: loginLogs[0].timestamp },
    batch_ids: ['batch_001'],
    filters: { client_ip: '198.51.100.23', path: '/api/login' },
    generated_at: hoursAgoIso(9),
    truncated: true,
    logs: loginLogs.slice(0, 10),
    matched_total: loginLogs.length
  },
  {
    id: 'evidence_004',
    evidence_type: 'aggregation',
    title: '/api/products 请求量基线对比',
    time_range: { start: hoursAgoIso(50), end: hoursAgoIso(49) },
    batch_ids: ['batch_001'],
    filters: { path: '/api/products' },
    generated_at: hoursAgoIso(48),
    truncated: false,
    dimension: 'hour',
    rows: [
      { window: '当前窗口', requests: 96 },
      { window: '7 日基线均值', requests: 28 }
    ],
    methodology: '当前小时请求量与过去 7 日同一小时均值对比。'
  },
  {
    id: 'evidence_005',
    evidence_type: 'knowledge_chunk',
    title: '接口说明：/api/login 登录接口',
    time_range: null,
    batch_ids: [],
    filters: null,
    generated_at: hoursAgoIso(9),
    truncated: false,
    document_id: 'doc_001',
    document_title: '商城核心接口说明',
    version: 2,
    chunk_id: 'chunk_001_02',
    content: 'POST /api/login 为用户登录接口，正常客户端一次会话调用 1-2 次。短时间高频调用且全部 401 通常表示凭据填充或暴力破解尝试，建议结合应用认证日志确认是否存在成功登录。',
    relevance: 0.91
  },
  {
    id: 'evidence_006',
    evidence_type: 'knowledge_chunk',
    title: '安全规则：路径扫描特征',
    time_range: null,
    batch_ids: [],
    filters: null,
    generated_at: hoursAgoIso(25),
    truncated: false,
    document_id: 'doc_002',
    document_title: 'Web 常见攻击特征手册',
    version: 1,
    chunk_id: 'chunk_002_03',
    content: '自动化路径扫描的典型特征：单一来源在数分钟内请求大量不同管理/配置类路径（如 /admin、/.env、/wp-login.php），绝大多数返回 404，User-Agent 常为脚本工具。需先排除授权安全测试。',
    relevance: 0.88
  }
]

// ---------- 知识库 ----------
export const documents: DocumentDetail[] = [
  {
    id: 'doc_001',
    site_id: 'site_001',
    name: '商城核心接口说明',
    category: 'api_doc',
    current_version: 2,
    updated_at: hoursAgoIso(24 * 5),
    index_status: 'indexed',
    versions: [
      { version: 1, created_at: hoursAgoIso(24 * 15), chunk_count: 8, index_status: 'indexed' },
      { version: 2, created_at: hoursAgoIso(24 * 5), chunk_count: 9, index_status: 'indexed' }
    ],
    chunks: [
      { id: 'chunk_001_01', version: 2, title: '商品接口', content: 'GET /api/products 返回商品列表，支持分页参数 page 与 page_size。', position: 1 },
      { id: 'chunk_001_02', version: 2, title: '登录接口', content: 'POST /api/login 为用户登录接口，正常客户端一次会话调用 1-2 次。短时间高频调用且全部 401 通常表示凭据填充或暴力破解尝试，建议结合应用认证日志确认是否存在成功登录。', position: 2 },
      { id: 'chunk_001_03', version: 2, title: '订单接口', content: 'GET /api/orders/list 返回当前用户订单，需登录态。', position: 3 }
    ],
    content: '# 商城核心接口说明\n\n## 商品接口\nGET /api/products 返回商品列表……\n\n## 登录接口\nPOST /api/login 为用户登录接口……\n\n## 订单接口\nGET /api/orders/list 返回当前用户订单……'
  },
  {
    id: 'doc_002',
    site_id: null,
    name: 'Web 常见攻击特征手册',
    category: 'security_rule',
    current_version: 1,
    updated_at: hoursAgoIso(24 * 10),
    index_status: 'indexed',
    versions: [{ version: 1, created_at: hoursAgoIso(24 * 10), chunk_count: 6, index_status: 'indexed' }],
    chunks: [
      { id: 'chunk_002_01', version: 1, title: 'SQL 注入特征', content: 'URL 参数中出现 union select、单引号闭合等特征……', position: 1 },
      { id: 'chunk_002_02', version: 1, title: '高频访问与凭据填充', content: '单一来源对认证接口的高频失败尝试需结合认证日志评估……', position: 2 },
      { id: 'chunk_002_03', version: 1, title: '路径扫描特征', content: '自动化路径扫描的典型特征：单一来源在数分钟内请求大量不同管理/配置类路径（如 /admin、/.env、/wp-login.php），绝大多数返回 404，User-Agent 常为脚本工具。需先排除授权安全测试。', position: 3 }
    ],
    content: '# Web 常见攻击特征手册\n\n## SQL 注入特征\n……\n\n## 高频访问与凭据填充\n……\n\n## 路径扫描特征\n……'
  },
  {
    id: 'doc_003',
    site_id: 'site_001',
    name: '历史案例：双 11 预热爱扫描误报',
    category: 'case',
    current_version: 1,
    updated_at: hoursAgoIso(24 * 3),
    index_status: 'indexing',
    versions: [{ version: 1, created_at: hoursAgoIso(24 * 3), chunk_count: 3, index_status: 'indexing' }],
    chunks: [
      { id: 'chunk_003_01', version: 1, title: '案例经过', content: '去年双 11 预热期间安全供应商授权扫描触发路径扫描告警，经核对授权书后标记误报。', position: 1 }
    ],
    content: '# 历史案例：双 11 预热爱扫描误报\n\n## 案例经过\n……'
  }
]

// ---------- 审计报告模板 ----------
export function buildReportForEvent001(auditId: string): AuditReport {
  return {
    audit_id: auditId,
    status: 'succeeded',
    summary: '来源 203.0.113.66 在约 10 分钟内集中探测了大量不存在的管理/配置类路径，行为与自动化路径扫描特征一致，风险等级评估为高。',
    risk_level: 'high',
    findings: [
      {
        id: 'finding_001',
        title: '疑似自动化路径扫描',
        facts: [
          `该来源在事件窗口内请求了 ${new Set(scanLogs.map((l) => l.path)).size} 个不同路径，共 ${scanLogs.length} 次请求。`,
          `${scanLogs.filter((l) => l.status_code === 404).length} 次请求返回 404，占比约 ${Math.round((scanLogs.filter((l) => l.status_code === 404).length / scanLogs.length) * 100)}%。`,
          '请求路径集中在 /admin、/.env、/wp-login.php、/.git/config 等敏感管理/配置路径。'
        ],
        assessment: '行为模式与自动化路径扫描工具特征相符，User-Agent 为脚本库（python-requests），需核实是否为授权安全测试。',
        evidence_ids: ['evidence_001', 'evidence_002', 'evidence_006']
      },
      {
        id: 'finding_002',
        title: '未发现扫描成功的直接迹象',
        facts: ['该来源在窗口内的请求全部返回 404，无 2xx 响应。'],
        assessment: '仅从访问日志看，扫描未命中有效资源；但无法排除其在其他时间窗口的活动。',
        evidence_ids: ['evidence_002']
      }
    ],
    limitations: [
      '尚未核实是否存在授权扫描任务，建议核对授权测试记录。',
      '仅基于访问日志，无法判断扫描是否利用应用层漏洞成功。',
      '知识库案例检索覆盖版本截至当前索引，可能存在未索引的相关资料。'
    ],
    recommendations: [
      '核对授权安全测试记录，确认该来源是否属于授权范围。',
      '若非授权，建议在边界设备封禁 203.0.113.66 并复盘暴露面。',
      '确认 /.git、/.env 等路径在服务器上真实不存在，避免信息泄露。'
    ],
    evidence_ids: ['evidence_001', 'evidence_002', 'evidence_006']
  }
}

export function buildReportForEvent002(auditId: string): AuditReport {
  return {
    audit_id: auditId,
    status: 'succeeded',
    summary: '来源 198.51.100.23 在约 5 分钟内对 /api/login 发起 90 次请求且全部返回 401，符合凭据填充/暴力破解尝试特征，风险等级评估为中。',
    risk_level: 'medium',
    findings: [
      {
        id: 'finding_001',
        title: '疑似凭据填充尝试',
        facts: [
          `该来源在事件窗口内对 /api/login 发起 ${loginLogs.length} 次 POST 请求。`,
          '全部请求返回 401，无一次成功。'
        ],
        assessment: '高频集中调用登录接口且全部失败，符合凭据填充或暴力破解特征；依据接口说明，正常客户端一次会话仅调用 1-2 次。',
        evidence_ids: ['evidence_003', 'evidence_005']
      }
    ],
    limitations: [
      '仅有访问日志，无法确认是否涉及多个账号或是否存在成功登录，需应用认证日志佐证。',
      '未核实该 IP 是否为内部压测或监控节点。'
    ],
    recommendations: [
      '核对内部压测/监控白名单，排除合法来源。',
      '对 /api/login 增加频率限制与验证码策略。',
      '补充应用认证日志后复核是否存在成功登录。'
    ],
    evidence_ids: ['evidence_003', 'evidence_005']
  }
}

export function buildGenericReport(auditId: string): AuditReport {
  return {
    audit_id: auditId,
    status: 'partial',
    summary: '已完成流量分布统计，但由于可用数据窗口较短，无法给出完整的趋势结论。',
    risk_level: 'unknown',
    findings: [
      {
        id: 'finding_001',
        title: '流量构成以正常业务接口为主',
        facts: ['统计窗口内绝大多数请求集中在商品、订单等业务接口，状态码以 200 为主。'],
        assessment: '未发现明显异常集中行为；由于基线数据不足，无法评估同比变化。',
        evidence_ids: ['evidence_004']
      }
    ],
    limitations: ['历史基线不足 7 日，无法计算可靠的同比/环比指标。', '工具调用预算耗尽，部分检索步骤未执行。'],
    recommendations: ['积累至少 7 日数据后重新发起审计。'],
    evidence_ids: ['evidence_004']
  }
}

/** 内存中的审计任务表（运行态由 handlers 驱动） */
export const auditRuns = new Map<string, AuditDetail>()
