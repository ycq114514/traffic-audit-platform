<script setup lang="ts">
/**
 * 日志检索：筛选条件写入 URL，排序与分页由后端执行，详情抽屉展示脱敏字段/批次/行号
 */
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { AccessLog, LogQuery, PageResult } from '@/types'
import { getLog, listLogs } from '@/api'
import { useSiteStore } from '@/stores/site'
import LogTable from '@/components/LogTable.vue'
import StateBlock from '@/components/StateBlock.vue'

const store = useSiteStore()
const route = useRoute()
const router = useRouter()

function siteLabel(siteId: string) {
  const site = store.sites.find((item) => item.id === siteId)
  return site ? `${site.name}（${site.domain}）` : siteId
}

const filters = ref({
  client_ip: (route.query.client_ip as string) ?? '',
  method: (route.query.method as string) ?? '',
  path: (route.query.path as string) ?? '',
  status_code: route.query.status_code ? Number(route.query.status_code) : undefined as number | undefined,
  start: (route.query.start as string) ?? '',
  end: (route.query.end as string) ?? ''
})
const pageNum = ref(Number(route.query.page) || 1)
const pageSize = ref(Number(route.query.page_size) || 20)
const sortOrder = ref<'desc' | 'asc'>((route.query.sort_order as 'asc' | 'desc') || 'desc')

const result = ref<PageResult<AccessLog> | null>(null)
const loading = ref(false)
const error = ref('')
const forbidden = ref(false)

function syncUrl() {
  router.replace({
    query: {
      ...(filters.value.client_ip ? { client_ip: filters.value.client_ip } : {}),
      ...(filters.value.method ? { method: filters.value.method } : {}),
      ...(filters.value.path ? { path: filters.value.path } : {}),
      ...(filters.value.status_code ? { status_code: String(filters.value.status_code) } : {}),
      ...(filters.value.start ? { start: filters.value.start } : {}),
      ...(filters.value.end ? { end: filters.value.end } : {}),
      page: String(pageNum.value),
      page_size: String(pageSize.value),
      sort_order: sortOrder.value
    }
  })
}

let loadSeq = 0 // 防止慢的旧请求覆盖新筛选结果
async function load() {
  if (!store.currentSiteId) return
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  forbidden.value = false
  const q: LogQuery = {
    page: pageNum.value,
    page_size: pageSize.value,
    sort_order: sortOrder.value,
    client_ip: filters.value.client_ip || undefined,
    method: filters.value.method || undefined,
    path: filters.value.path || undefined,
    status_code: filters.value.status_code,
    start: filters.value.start || store.timeRange.start,
    end: filters.value.end || store.timeRange.end
  }
  try {
    const res = await listLogs(store.currentSiteId, q)
    if (seq !== loadSeq) return
    result.value = res
  } catch (e) {
    if (seq !== loadSeq) return
    const err = e as { status?: number; message?: string }
    if (err.status === 403) forbidden.value = true
    else error.value = err.message ?? '日志查询失败'
    result.value = null
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

function search() {
  pageNum.value = 1
  syncUrl()
  load()
}

function resetFilters() {
  filters.value = { client_ip: '', method: '', path: '', status_code: undefined, start: '', end: '' }
  pageNum.value = 1
  syncUrl()
  load()
}

function onPageChange(p: number) {
  pageNum.value = p
  syncUrl()
  load()
}

// ---------- 详情抽屉 ----------
const drawer = ref(false)
const detail = ref<AccessLog | null>(null)
const detailLoading = ref(false)

async function openDetail(log: AccessLog) {
  drawer.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await getLog(log.id)
  } finally {
    detailLoading.value = false
  }
}

watch(() => [store.currentSiteId, store.timeRange], load)
// 图表跳转/外链带来的路由筛选变化也要同步到表单并重新查询
watch(() => route.query, (q) => {
  filters.value = {
    client_ip: (q.client_ip as string) ?? '',
    method: (q.method as string) ?? '',
    path: (q.path as string) ?? '',
    status_code: q.status_code ? Number(q.status_code) : undefined,
    start: (q.start as string) ?? '',
    end: (q.end as string) ?? ''
  }
  pageNum.value = Number(q.page) || 1
  pageSize.value = Number(q.page_size) || 20
  sortOrder.value = (q.sort_order as 'asc' | 'desc') || 'desc'
  load()
})
onMounted(load)
</script>

<template>
  <el-card shadow="never">
    <el-form inline @submit.prevent="search">
      <el-form-item label="来源 IP">
        <el-input v-model="filters.client_ip" placeholder="如 203.0.113" clearable style="width: 160px" @keyup.enter="search" />
      </el-form-item>
      <el-form-item label="方法">
        <el-select v-model="filters.method" clearable placeholder="全部" style="width: 110px">
          <el-option label="GET" value="GET" />
          <el-option label="POST" value="POST" />
          <el-option label="PUT" value="PUT" />
          <el-option label="DELETE" value="DELETE" />
        </el-select>
      </el-form-item>
      <el-form-item label="路径">
        <el-input v-model="filters.path" placeholder="如 /api/login" clearable style="width: 180px" @keyup.enter="search" />
      </el-form-item>
      <el-form-item label="状态码">
        <el-input-number v-model="filters.status_code" :min="100" :max="599" placeholder="全部" style="width: 110px" />
      </el-form-item>
      <el-form-item label="排序">
        <el-select v-model="sortOrder" style="width: 130px" @change="search">
          <el-option label="时间倒序" value="desc" />
          <el-option label="时间正序" value="asc" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" @click="search">查询</el-button>
        <el-button @click="resetFilters">重置</el-button>
      </el-form-item>
    </el-form>

    <StateBlock :loading="loading && !result" :error="error" :forbidden="forbidden" @retry="load">
      <LogTable :logs="result?.items ?? []" :site-label="siteLabel" :loading="loading" @row-click="openDetail" />
      <div style="display: flex; justify-content: flex-end; margin-top: 12px">
        <el-pagination
          background
          layout="total, sizes, prev, pager, next"
          :total="result?.total ?? 0"
          :page-size="pageSize"
          :current-page="pageNum"
          :page-sizes="[20, 50, 100]"
          @current-change="onPageChange"
          @size-change="(s: number) => { pageSize = s; search() }"
        />
      </div>
    </StateBlock>
  </el-card>

  <el-drawer v-model="drawer" title="日志详情（已脱敏）" size="480px">
    <div v-loading="detailLoading" style="min-height: 120px">
      <el-descriptions v-if="detail" :column="1" border size="small">
        <el-descriptions-item label="所属网站">{{ siteLabel(detail.site_id) }}</el-descriptions-item>
        <el-descriptions-item label="时间">{{ detail.timestamp }}</el-descriptions-item>
        <el-descriptions-item label="来源 IP">{{ detail.client_ip }}</el-descriptions-item>
        <el-descriptions-item label="方法">{{ detail.method }}</el-descriptions-item>
        <el-descriptions-item label="路径">{{ detail.path }}</el-descriptions-item>
        <el-descriptions-item label="状态码">{{ detail.status_code }}</el-descriptions-item>
        <el-descriptions-item label="响应字节">{{ detail.response_bytes ?? '—' }}</el-descriptions-item>
        <el-descriptions-item label="耗时">{{ detail.duration_ms === null ? '日志未包含耗时字段' : `${detail.duration_ms} ms` }}</el-descriptions-item>
        <el-descriptions-item label="User-Agent">{{ detail.user_agent ?? '—' }}</el-descriptions-item>
        <el-descriptions-item label="导入批次">{{ detail.batch_id }}</el-descriptions-item>
        <el-descriptions-item label="原文件行号">{{ detail.source_line }}</el-descriptions-item>
      </el-descriptions>
    </div>
  </el-drawer>
</template>
