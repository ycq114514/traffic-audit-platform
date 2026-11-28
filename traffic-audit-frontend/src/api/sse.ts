/**
 * 真实后端 SSE 订阅（GET /audits/{id}/stream）。
 * 使用 fetch + ReadableStream 以支持自定义 Last-Event-ID / after 参数；
 * 断线自动重连并携带最后收到的事件 id。
 */
import type { AuditStreamEvent } from '@/types'

const BASE = import.meta.env.VITE_API_BASE || '/api/v1'

export interface SseSubscription {
  close: () => void
}

export function subscribeAuditStreamReal(
  auditId: string,
  after: number,
  onEvent: (ev: AuditStreamEvent) => void,
  onError?: (err: Error) => void
): SseSubscription {
  let closed = false
  let lastId = after
  let retryMs = 1000
  let controller: AbortController | null = null

  async function connect() {
    if (closed) return
    controller = new AbortController()
    try {
      const url = new URL(`${BASE}/audits/${auditId}/stream`, window.location.origin)
      if (lastId > 0) url.searchParams.set('after', String(lastId))
      const res = await fetch(url.toString(), {
        credentials: 'same-origin',
        headers: lastId > 0 ? { 'Last-Event-ID': String(lastId) } : {},
        signal: controller.signal
      })
      if (!res.ok || !res.body) throw new Error(`SSE 连接失败（${res.status}）`)
      retryMs = 1000
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      while (!closed) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        // 按空行切分 SSE 事件块
        let idx: number
        while ((idx = buffer.indexOf('\n\n')) >= 0) {
          const rawEvent = buffer.slice(0, idx)
          buffer = buffer.slice(idx + 2)
          const parsed = parseEventBlock(rawEvent)
          if (parsed) {
            lastId = Math.max(lastId, parsed.id)
            onEvent(parsed)
          }
        }
      }
    } catch (e) {
      if (closed) return
      onError?.(e instanceof Error ? e : new Error(String(e)))
    }
    if (!closed) {
      // 指数退避重连，带 Last-Event-ID 语义
      setTimeout(connect, retryMs)
      retryMs = Math.min(retryMs * 2, 15000)
    }
  }

  connect()
  return {
    close() {
      closed = true
      controller?.abort()
    }
  }
}

function parseEventBlock(block: string): AuditStreamEvent | null {
  let id = 0
  let event = ''
  const dataLines: string[] = []
  for (const line of block.split('\n')) {
    if (line.startsWith('id:')) id = Number(line.slice(3).trim())
    else if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) dataLines.push(line.slice(5).trimStart())
  }
  if (!event || dataLines.length === 0) return null
  try {
    return { id, event: event as AuditStreamEvent['event'], data: JSON.parse(dataLines.join('\n')) }
  } catch {
    return null
  }
}
