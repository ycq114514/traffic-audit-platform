<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import type { EChartsOption, ECElementEvent } from 'echarts'
import type { MetricsResponse, SecurityEventSummary } from '@/types'
import { getMetrics, listEvents } from '@/api'
import { useSiteStore } from '@/stores/site'
import { useChart } from '@/composables/useChart'
import MetricCard from '@/components/MetricCard.vue'
import RiskTag from '@/components/RiskTag.vue'
import StateBlock from '@/components/StateBlock.vue'

const store = useSiteStore()
const router = useRouter()

const metrics = ref<MetricsResponse | null>(null)
const recentEvents = ref<SecurityEventSummary[]>([])
const loading = ref(false)
const error = ref('')
let loadSeq = 0 // 请求序号，防止慢的旧请求覆盖新筛选结果

const trendChart = useChart()
const statusChart = useChart()
const pathChart = useChart()
const ipChart = useChart()

async function load() {
  if (!store.currentSiteId) return
  const seq = ++loadSeq
  loading.value = true
  error.value = ''
  try {
    // 指标与异常事件是两个独立接口，同一时间范围并行拉取
    const [m, ev] = await Promise.all([
      getMetrics(store.currentSiteId, store.timeRange),
      listEvents(store.currentSiteId, { start: store.timeRange.start, end: store.timeRange.end, page: 1, page_size: 5 }).catch(() => null)
    ])
    if (seq !== loadSeq) return
    metrics.value = m
    recentEvents.value = ev?.items ?? []
    // 图表 DOM 位于条件渲染内容中，必须等 Vue 完成本轮 DOM 更新后再初始化
    await nextTick()
    if (seq === loadSeq) renderCharts()
  } catch (e) {
    if (seq !== loadSeq) return
    metrics.value = null
    error.value = e instanceof Error ? e.message : '指标加载失败'
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

function renderCharts() {
  const m = metrics.value
  if (!m) return
  // 请求趋势
  trendChart.render({
    tooltip: { trigger: 'axis' },
    grid: { left: 50, right: 20, top: 30, bottom: 30 },
    xAxis: { type: 'category', data: m.request_trend.map((p) => p.timestamp.slice(5, 16).replace('T', ' ')), axisLabel: { fontSize: 11 } },
    yAxis: { type: 'value', minInterval: 1 },
    series: [{ name: '请求数', type: 'line', smooth: true, areaStyle: { opacity: 0.15 }, color: '#d4380d', data: m.request_trend.map((p) => p.value) }]
  })
  trendChart.onClick((p: ECElementEvent) => {
    const point = m.request_trend[p.dataIndex]
    if (!point) return
    // 桶宽由后端返回（bucket_seconds），end 为排他边界 = 桶起点 + 桶宽
    const start = point.timestamp
    const bucketMs = (m.bucket_seconds ?? 3600) * 1000
    const end = new Date(new Date(start).getTime() + bucketMs).toISOString()
    router.push({ path: '/logs', query: { start, end } })
  })
  // 状态码分布
  statusChart.render({
    tooltip: { trigger: 'item' },
    legend: { bottom: 0, textStyle: { fontSize: 11 } },
    series: [{
      type: 'pie', radius: ['35%', '65%'], center: ['50%', '45%'],
      label: { fontSize: 11 },
      data: m.status_code_distribution.map((s) => ({
        name: String(s.status_code), value: s.count,
        itemStyle: { color: s.status_code >= 500 ? '#f56c6c' : s.status_code >= 400 ? '#e6a23c' : s.status_code >= 300 ? '#409eff' : '#67c23a' }
      }))
    }]
  })
  statusChart.onClick((p: ECElementEvent) => {
    router.push({ path: '/logs', query: { status_code: String((p.data as { name: string }).name) } })
  })
  // 热门路径
  pathChart.render({
    tooltip: {},
    grid: { left: 8, right: 30, top: 10, bottom: 10, containLabel: true },
    xAxis: { type: 'value', minInterval: 1 },
    yAxis: { type: 'category', inverse: true, data: m.top_paths.map((p) => p.path), axisLabel: { fontSize: 11, width: 150, overflow: 'truncate' } },
    series: [{ type: 'bar', color: '#c41d7f', data: m.top_paths.map((p) => p.count) }]
  })
  pathChart.onClick((p: ECElementEvent) => {
    router.push({ path: '/logs', query: { path: String(p.name) } })
  })
  // 来源 IP 排行
  ipChart.render({
    tooltip: {},
    grid: { left: 8, right: 30, top: 10, bottom: 10, containLabel: true },
    xAxis: { type: 'value', minInterval: 1 },
    yAxis: { type: 'category', inverse: true, data: m.top_ips.map((i) => i.client_ip), axisLabel: { fontSize: 11 } },
    series: [{ type: 'bar', color: '#d46b08', data: m.top_ips.map((i) => i.count) }]
  })
  ipChart.onClick((p: ECElementEvent) => {
    router.push({ path: '/logs', query: { client_ip: String(p.name) } })
  })
}

const eventTypeLabel: Record<string, string> = {
  high_frequency: '高频访问',
  path_scan: '路径扫描',
  traffic_anomaly: '流量异常',
  interface_errors: '接口异常'
}

watch(() => [store.currentSiteId, store.timeRange], load)
onMounted(load)
</script>

<template>
  <StateBlock :loading="loading && !metrics" :error="error" @retry="load">
    <template v-if="metrics">
      <el-row :gutter="12" style="margin-bottom: 12px">
        <el-col :span="6">
          <MetricCard title="请求数"
            :unavailable="!metrics.request_count.available"
            :reason="!metrics.request_count.available ? metrics.request_count.reason : ''"
            :value="metrics.request_count.available ? metrics.request_count.value : undefined" />
        </el-col>
        <el-col :span="6">
          <MetricCard title="独立 IP 数"
            :unavailable="!metrics.unique_ip_count.available"
            :reason="!metrics.unique_ip_count.available ? metrics.unique_ip_count.reason : ''"
            :value="metrics.unique_ip_count.available ? metrics.unique_ip_count.value : undefined" />
        </el-col>
        <el-col :span="6">
          <MetricCard title="错误比例（4xx / 5xx）"
            :unavailable="!metrics.error_ratio.available"
            :reason="!metrics.error_ratio.available ? metrics.error_ratio.reason : ''"
            :value="metrics.error_ratio.available ? `${(metrics.error_ratio.ratio_4xx * 100).toFixed(1)}% / ${(metrics.error_ratio.ratio_5xx * 100).toFixed(1)}%` : undefined" />
        </el-col>
        <el-col :span="6">
          <MetricCard title="平均耗时"
            :unavailable="!metrics.duration.available"
            :reason="!metrics.duration.available ? metrics.duration.reason : ''"
            :value="metrics.duration.available ? `${metrics.duration.avg_ms} ms` : undefined" />
        </el-col>
      </el-row>

      <el-row :gutter="12" style="margin-bottom: 12px">
        <el-col :span="14">
          <el-card shadow="never">
            <template #header>请求趋势（点击数据点查看该时段日志）</template>
            <div :ref="trendChart.el" style="height: 260px" v-loading="loading" />
          </el-card>
        </el-col>
        <el-col :span="10">
          <el-card shadow="never">
            <template #header>状态码分布（点击跳转日志）</template>
            <div :ref="statusChart.el" style="height: 260px" v-loading="loading" />
          </el-card>
        </el-col>
      </el-row>

      <el-row :gutter="12">
        <el-col :span="9">
          <el-card shadow="never">
            <template #header>热门路径 Top 10（点击跳转日志）</template>
            <div :ref="pathChart.el" style="height: 300px" v-loading="loading" />
          </el-card>
        </el-col>
        <el-col :span="8">
          <el-card shadow="never">
            <template #header>来源 IP 排行 Top 10（点击跳转日志）</template>
            <div :ref="ipChart.el" style="height: 300px" v-loading="loading" />
          </el-card>
        </el-col>
        <el-col :span="7">
          <el-card shadow="never">
            <template #header>异常事件摘要</template>
            <div v-if="recentEvents.length" style="max-height: 300px; overflow: auto">
              <div v-for="e in recentEvents" :key="e.id" class="event-item" @click="router.push('/events')">
                <div style="display: flex; gap: 6px; align-items: center; margin-bottom: 4px">
                  <RiskTag :level="e.risk_level" />
                  <el-tag size="small" effect="plain">{{ eventTypeLabel[e.event_type] ?? e.event_type }}</el-tag>
                </div>
                <div class="event-summary">{{ e.summary }}</div>
              </div>
            </div>
            <el-empty v-else description="时间范围内无异常事件" :image-size="60" />
          </el-card>
        </el-col>
      </el-row>
    </template>
  </StateBlock>
</template>

<style scoped>
.event-item {
  padding: 8px;
  border-bottom: 1px solid #f0f0f0;
  cursor: pointer;
}
.event-item:hover {
  background: #fafafa;
}
.event-summary {
  font-size: 12px;
  color: #606266;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
</style>
