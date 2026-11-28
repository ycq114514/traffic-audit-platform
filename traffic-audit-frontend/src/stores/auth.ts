/**
 * 会话状态：当前用户 + CSRF Token。
 * 会话凭据是后端下发的 HttpOnly Cookie，前端只保存用户名与 CSRF Token（内存，不落盘）。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import { http, setCsrfToken } from '@/api/client'

const USE_MOCK = (import.meta.env.VITE_USE_MOCK ?? 'false') !== 'false'

export interface CurrentUser {
  id?: string
  username: string
  [key: string]: unknown
}

interface AuthResponse {
  csrf_token?: string
  user?: CurrentUser
}

export const useAuthStore = defineStore('auth', () => {
  // mock 模式无需登录，直接进入演示账号
  const user = ref<CurrentUser | null>(USE_MOCK ? { username: '本地演示' } : null)
  const csrfToken = ref('')
  const restored = ref(USE_MOCK)

  function applyAuth(data: AuthResponse & CurrentUser) {
    const u = data.user ?? (data.username ? (data as CurrentUser) : null)
    if (data.csrf_token) {
      csrfToken.value = data.csrf_token
      setCsrfToken(data.csrf_token)
    }
    user.value = u
    restored.value = true
    return u
  }

  async function login(username: string, password: string): Promise<CurrentUser | null> {
    const data = await http.post<AuthResponse & CurrentUser>('/auth/login', { username, password })
    return applyAuth(data)
  }

  /** 恢复会话：刷新页面后调用，成功则同时拿到新的 csrf_token */
  async function fetchMe(): Promise<CurrentUser | null> {
    try {
      const data = await http.get<AuthResponse & CurrentUser>('/auth/me')
      return applyAuth(data)
    } catch {
      user.value = null
      restored.value = true
      return null
    }
  }

  async function logout(): Promise<void> {
    try {
      await http.post('/auth/logout') // 204，无正文
    } finally {
      clear()
    }
  }

  function clear() {
    user.value = null
    csrfToken.value = ''
    setCsrfToken('')
  }

  return { user, csrfToken, restored, login, fetchMe, logout, clear }
})
