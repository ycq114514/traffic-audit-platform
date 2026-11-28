import { createRouter, createWebHistory } from 'vue-router'
import AppLayout from '@/layout/AppLayout.vue'
import { useAuthStore } from '@/stores/auth'

const USE_MOCK = (import.meta.env.VITE_USE_MOCK ?? 'false') !== 'false'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: () => import('@/pages/LoginPage.vue'), meta: { title: '登录' } },
    {
      path: '/',
      component: AppLayout,
      redirect: '/dashboard',
      children: [
        { path: 'imports', name: 'imports', component: () => import('@/pages/ImportsPage.vue'), meta: { title: '数据接入' } },
        { path: 'dashboard', name: 'dashboard', component: () => import('@/pages/DashboardPage.vue'), meta: { title: '流量概览' } },
        { path: 'logs', name: 'logs', component: () => import('@/pages/LogsPage.vue'), meta: { title: '日志检索' } },
        { path: 'events', name: 'events', component: () => import('@/pages/EventsPage.vue'), meta: { title: '异常事件' } },
        { path: 'audits', name: 'audits', component: () => import('@/pages/AuditsPage.vue'), meta: { title: '审计工作台' } },
        { path: 'audits/:id', name: 'audit-detail', component: () => import('@/pages/AuditsPage.vue'), meta: { title: '审计工作台' } },
        { path: 'knowledge', name: 'knowledge', component: () => import('@/pages/KnowledgePage.vue'), meta: { title: '知识库' } }
      ]
    },
    { path: '/:pathMatch(.*)*', redirect: '/dashboard' }
  ]
})

// 登录守卫：mock 模式直通；真实模式未登录跳转 /login（先尝试用 Cookie 恢复会话）
router.beforeEach(async (to) => {
  if (USE_MOCK) return true
  const auth = useAuthStore()
  if (to.path === '/login') {
    return auth.user ? { path: '/' } : true
  }
  if (!auth.user) {
    if (!auth.restored) await auth.fetchMe()
    if (!auth.user) {
      return { path: '/login', query: to.fullPath !== '/' ? { redirect: to.fullPath } : {} }
    }
  }
  return true
})
