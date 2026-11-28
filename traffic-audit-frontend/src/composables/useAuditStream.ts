import { onBeforeUnmount, ref } from 'vue'
import type { AuditDetail, AuditStep, AuditStreamEvent } from '@/types'
import { getAudit, subscribeAuditStream } from '@/api'

const TERMINAL: Array<AuditDetail['status']> = ['succeeded', 'partial', 'failed', 'cancelled']

/**
 * 审计任务订阅复用逻辑：
 * 1. 先 GET 详情恢复任务（含刷新页面场景）；
 * 2. 运行中与已完成任务均订阅 SSE：运行中续接（after=lastEventId），已完成从头重放（after=0）重建步骤时间线；
 * 3. 步骤事件按事件 ID 去重，status=running/succeeded/failed 映射为 UI 的 running/done/failed；
 * 4. 收到终态后重新 GET 最终结果并关闭事件流；异步收尾校验 audit_id，防止覆盖新任务。
 */
export function useAuditStream() {
  const detail = ref<AuditDetail | null>(null)
  const loading = ref(false)
  const error = ref('')
  const connected = ref(false)
  const cancelling = ref(false)
  let lastEventId = 0
  let loadSeq = 0
  const seenIds = new Set<number>()
  let closeStream: (() => void) | null = null
  let currentId = ''

  function applyEvent(ev: AuditStreamEvent) {
    // 按持久化事件 ID 去重（重放/重连场景），不按工具名合并——同一工具可被合法调用多次
    if (ev.id > 0 && seenIds.has(ev.id)) return
    if (ev.id > 0) seenIds.add(ev.id)
    lastEventId = Math.max(lastEventId, ev.id)
    const run = detail.value
    if (!run) return
    if (ev.event === 'status' && ev.data.status) {
      run.status = ev.data.status
      if (ev.data.status === 'cancelled') {
        run.cancel_requested = false
        cancelling.value = false
      }
    } else if (ev.event === 'step') {
      // 后端步骤状态：running/succeeded/failed；succeeded 映射为 done
      const raw = ev.data.step_status ?? (ev.data.status as string | undefined) ?? 'running'
      const status: AuditStep['status'] = raw === 'succeeded' ? 'done' : (raw as AuditStep['status'])
      const tool = ev.data.tool ?? 'unknown'
      const running = [...run.steps].reverse().find((s) => s.tool === tool && s.status === 'running')
      if (status === 'running') {
        run.steps.push({
          seq: run.steps.length + 1,
          tool,
          status: 'running',
          message: ev.data.message ?? '',
          timestamp: ev.data.timestamp,
          evidence_ids: []
        })
      } else if (running) {
        running.status = status
        running.message = ev.data.message ?? running.message
        if (ev.data.evidence_id) running.evidence_ids.push(ev.data.evidence_id)
      } else {
        // 重放时仅有完成事件（如中途刷新错过了 running），直接补一条已完成步骤
        run.steps.push({
          seq: run.steps.length + 1,
          tool,
          status,
          message: ev.data.message ?? '',
          timestamp: ev.data.timestamp,
          evidence_ids: ev.data.evidence_id ? [ev.data.evidence_id] : []
        })
      }
    } else if (ev.event === 'error') {
      run.error = { code: ev.data.code ?? 'UNKNOWN', message: ev.data.message ?? '' }
    }
  }

  async function finalize() {
    const id = currentId
    const seq = loadSeq
    closeStream?.()
    closeStream = null
    connected.value = false
    try {
      const fresh = await getAudit(id)
      if (seq !== loadSeq || currentId !== id) return // 任务已切换，丢弃旧结果（含 A→B→A）
      // 保留 SSE 累积的步骤时间线（AuditOut 不含 steps）
      fresh.steps = detail.value?.steps ?? []
      fresh.cancel_requested = false
      detail.value = fresh
      cancelling.value = false
    } catch { /* 终态已收到，结果拉取失败不阻断界面 */ }
  }

  async function load(auditId: string): Promise<AuditDetail | null> {
    if (currentId === auditId && detail.value) return detail.value
    close()
    currentId = auditId
    const seq = ++loadSeq // 请求代号：成功、失败、收尾统一校验，A→B→A 场景同样安全
    detail.value = null
    error.value = ''
    loading.value = true
    try {
      const d = await getAudit(auditId)
      if (seq !== loadSeq || currentId !== auditId) return null
      detail.value = d
      // 已完成任务也订阅一次（after=0 全量重放），重建执行时间线；收到终态事件后自动关闭
      subscribe(auditId, TERMINAL.includes(d.status) ? 0 : lastEventId, seq)
      return d
    } catch (e) {
      if (seq !== loadSeq || currentId !== auditId) return null
      error.value = e instanceof Error ? e.message : '加载审计任务失败'
      return null
    } finally {
      if (seq === loadSeq) loading.value = false
    }
  }

  function subscribe(auditId: string, after: number, seq: number) {
    connected.value = true
    const sub = subscribeAuditStream(auditId, after, (ev) => {
      if (seq !== loadSeq || currentId !== auditId) return
      applyEvent(ev)
      if (ev.event === 'status' && ev.data.status && TERMINAL.includes(ev.data.status)) {
        void finalize()
      }
    }, () => {
      if (seq === loadSeq) connected.value = false
    })
    closeStream = typeof sub === 'function' ? sub : sub.close.bind(sub)
  }

  function markCancelling() {
    cancelling.value = true
    if (detail.value) detail.value.cancel_requested = true
  }

  function close() {
    closeStream?.()
    closeStream = null
    connected.value = false
    lastEventId = 0
    seenIds.clear()
    currentId = ''
    cancelling.value = false
  }

  onBeforeUnmount(close)

  return { detail, loading, error, connected, cancelling, load, close, markCancelling }
}
