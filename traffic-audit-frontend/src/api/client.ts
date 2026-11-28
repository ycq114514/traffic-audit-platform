/**
 * 真实后端 HTTP 客户端：/api/v1 前缀、统一错误格式解析。
 */
import type { ApiErrorBody } from '@/types'

const BASE = import.meta.env.VITE_API_BASE || '/api/v1'

/** 登录/会话恢复后写入，POST/PATCH/DELETE/上传自动携带 */
let csrfToken = ''
export function setCsrfToken(token: string) {
  csrfToken = token
}
export function getCsrfToken(): string {
  return csrfToken
}

/** 401 时的回调（清除会话并跳转登录页），由应用入口注册 */
let unauthorizedHandler: (() => void) | null = null
export function setUnauthorizedHandler(fn: () => void) {
  unauthorizedHandler = fn
}

export class ApiError extends Error {
  code: string
  status: number
  requestId: string
  constructor(status: number, code: string, message: string, requestId = '') {
    super(message)
    this.status = status
    this.code = code
    this.requestId = requestId
  }
}

type Query = Record<string, string | number | undefined | null>

function buildUrl(path: string, query?: Query): string {
  const url = new URL(`${BASE}${path}`, window.location.origin)
  if (query) {
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, String(v))
    }
  }
  return url.toString()
}

function handleUnauthorized(path: string, status: number) {
  // 登录/会话接口自身的 401 仅作为业务错误抛出（如密码错误），不触发全局跳转
  if (status === 401 && !path.startsWith('/auth/')) unauthorizedHandler?.()
}

async function request<T>(method: string, path: string, body?: unknown, query?: Query, headers?: Record<string, string>): Promise<T> {
  const res = await fetch(buildUrl(path, query), {
    method,
    credentials: 'same-origin', // HttpOnly 会话 Cookie，同源部署（经 Vite 代理）
    headers: {
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(method !== 'GET' && csrfToken ? { 'X-CSRF-Token': csrfToken } : {}),
      ...headers
    },
    body: body !== undefined ? JSON.stringify(body) : undefined
  })
  if (!res.ok) {
    handleUnauthorized(path, res.status)
    let err: ApiErrorBody | null = null
    try {
      err = (await res.json()) as ApiErrorBody
    } catch {
      /* 非 JSON 错误响应 */
    }
    throw new ApiError(res.status, err?.error.code ?? `HTTP_${res.status}`, err?.error.message ?? `请求失败（${res.status}）`, err?.error.request_id ?? '')
  }
  if (res.status === 204) return undefined as T
  const contentType = res.headers.get('content-type') ?? ''
  if (contentType.includes('text/markdown') || contentType.includes('text/plain')) {
    return (await res.text()) as T
  }
  return (await res.json()) as T
}

export const http = {
  get: <T>(path: string, query?: Query) => request<T>('GET', path, undefined, query),
  post: <T>(path: string, body?: unknown, headers?: Record<string, string>) => request<T>('POST', path, body, undefined, headers),
  patch: <T>(path: string, body?: unknown) => request<T>('PATCH', path, body)
}

/** multipart 上传（导入文件、知识文档），单独实现以避开 JSON 序列化 */
export async function httpUpload<T>(path: string, form: FormData): Promise<T> {
  const res = await fetch(buildUrl(path), {
    method: 'POST',
    credentials: 'same-origin',
    headers: csrfToken ? { 'X-CSRF-Token': csrfToken } : {},
    body: form
  })
  if (!res.ok) {
    handleUnauthorized(path, res.status)
    let err: ApiErrorBody | null = null
    try {
      err = (await res.json()) as ApiErrorBody
    } catch { /* ignore */ }
    throw new ApiError(res.status, err?.error.code ?? `HTTP_${res.status}`, err?.error.message ?? `请求失败（${res.status}）`, err?.error.request_id ?? '')
  }
  return (await res.json()) as T
}
