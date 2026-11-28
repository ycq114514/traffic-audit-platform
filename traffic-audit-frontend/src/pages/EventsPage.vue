<script setup lang="ts">
/**
 * 异常事件：风险等级与人工复核状态分列；详情抽屉；智能审计跳转携带 event_id/site_id/时间范围
 */
import { onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import type { EventQuery, PageResult, ReviewStatus, SecurityEventDetail, SecurityEventSummary } from '@/types'
import { getEvent, listEvents, reviewEvent } from '@/api'
import { useSiteStore } from '@/stores/site'
import RiskTag from '@/components/RiskTag.vue'
import StateBlock from '@/components/StateBlock.vue'

const store = useSiteStore()
const router = useRouter()

const filters = ref<{ risk_level: string; review_status: string; event_type: string }>({ risk_level: '', review_status: '', event_type: '' })
const pageNum = ref(1)
const pageSize = ref(20)
const result = ref<PageResult<SecurityEventSummary> | null>(null)
const loading = ref(false)
const error = ref('')

const typeLabel: Record<string, string> = { high_frequency: '高频访问', path_scan: '路径扫描', traffic_anomaly: '流量异常', interface_errors: '接口异常' }
const reviewLabel: Record<ReviewStatus, { label: string; type: 'info' | 'success' | 'warning' }> = {
  pending: { label: '待复核', type: 'info' },
  confirmed: { label: '确认异常', type: 'warning' },
  false_positive: { label: '误报', type: 'success' }
}

async function load() {
  if (!store.currentSiteId) return
  loading.value = true
  error.value = ''
  const q: EventQuery = {
    page: pageNum.value,
    page_size: pageSize.value,
    risk_level: (filters.value.risk_level || undefined) as EventQuery['risk_level'],
    review_status: (filters.value.review_status || undefined) as EventQuery['review_status'],
    event_type: filters.value.event_type || undefined
  }
  try {
    result.value = await listEvents(store.currentSiteId, q)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '事件列表加载失败'
  } finally {
    loading.value = false
  }
}

function search() {
  pageNum.value = 1
  load()
}

// ---------- 详情 ----------
const drawer = ref(false)
const detail = ref<SecurityEventDetail | null>(null)
const detailLoading = ref(false)
const reviewing = ref(false)
const reviewForm = ref<{ review_status: ReviewStatus; note: string }>({ review_status: 'confirmed', note: '' })

async function openDetail(row: SecurityEventSummary) {
  drawer.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await getEvent(row.id)
    reviewForm.value = { review_status: 'confirmed', note: '' }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '事件详情加载失败')
  } finally {
    detailLoading.value = false
  }
}

function goAudit() {
  if (!detail.value) return
  router.push({
    path: '/audits',
    query: {
      event_id: detail.value.id,
      site_id: detail.value.site_id,
      start: detail.value.start_time,
      end: detail.value.end_time,
      question: `请调查事件：${detail.value.summary}`
    }
  })
}

async function submitReview() {
  if (!detail.value) return
  reviewing.value = true
  try {
    detail.value = await reviewEvent(detail.value.id, { review_status: reviewForm.value.review_status, note: reviewForm.value.note || undefined })
    ElMessage.success('复核结果已保存')
    load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '复核提交失败')
  } finally {
    reviewing.value = false
  }
}

watch(() => store.currentSiteId, load)
onMounted(load)
</script>

<template>
  <el-card shadow="never">
    <el-form inline>
      <el-form-item label="事件类型">
        <el-select v-model="filters.event_type" clearable placeholder="全部" style="width: 140px" @change="search">
          <el-option label="高频访问" value="high_frequency" />
          <el-option label="路径扫描" value="path_scan" />
          <el-option label="接口异常" value="interface_errors" />
        </el-select>
      </el-form-item>
      <el-form-item label="风险等级">
        <el-select v-model="filters.risk_level" clearable placeholder="全部" style="width: 120px" @change="search">
          <el-option label="严重" value="critical" />
          <el-option label="高" value="high" />
          <el-option label="中" value="medium" />
          <el-option label="低" value="low" />
          <el-option label="提示" value="info" />
          <el-option label="未知" value="unknown" />
        </el-select>
      </el-form-item>
      <el-form-item label="复核状态">
        <el-select v-model="filters.review_status" clearable placeholder="全部" style="width: 120px" @change="search">
          <el-option label="待复核" value="pending" />
          <el-option label="确认异常" value="confirmed" />
          <el-option label="误报" value="false_positive" />
        </el-select>
      </el-form-item>
    </el-form>

    <StateBlock :loading="loading && !result" :error="error" @retry="load">
      <el-table :data="result?.items ?? []" v-loading="loading" size="small" border stripe @row-click="openDetail" style="cursor: pointer">
        <el-table-column label="事件类型" width="110">
          <template #default="{ row }">{{ typeLabel[row.event_type] ?? row.event_type }}</template>
        </el-table-column>
        <el-table-column label="风险等级" width="100">
          <template #default="{ row }"><RiskTag :level="row.risk_level" /></template>
        </el-table-column>
        <el-table-column label="起止时间" min-width="230">
          <template #default="{ row }">
            <span class="mono" style="font-size: 12px">{{ row.start_time.slice(0, 19) }} ~ {{ row.end_time.slice(0, 19) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="summary" label="触发原因" min-width="280" show-overflow-tooltip />
        <el-table-column label="复核状态" width="100">
          <template #default="{ row }">
            <el-tag :type="reviewLabel[row.review_status as ReviewStatus].type" size="small" effect="plain">
              {{ reviewLabel[row.review_status as ReviewStatus].label }}
            </el-tag>
          </template>
        </el-table-column>
        <template #empty><el-empty description="暂无异常事件" :image-size="60" /></template>
      </el-table>
      <div style="display: flex; justify-content: flex-end; margin-top: 12px">
        <el-pagination background layout="total, prev, pager, next" :total="result?.total ?? 0" :page-size="pageSize" :current-page="pageNum" @current-change="(p: number) => { pageNum = p; load() }" />
      </div>
    </StateBlock>
  </el-card>

  <el-drawer v-model="drawer" title="事件详情" size="560px">
    <div v-loading="detailLoading" style="min-height: 120px">
      <template v-if="detail">
        <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 12px">
          <div style="display: flex; gap: 8px">
            <RiskTag :level="detail.risk_level" />
            <el-tag :type="reviewLabel[detail.review_status].type" effect="plain">
              {{ reviewLabel[detail.review_status].label }}
            </el-tag>
          </div>
          <el-button type="primary" size="small" @click="goAudit">智能审计</el-button>
        </div>
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item label="事件类型">{{ typeLabel[detail.event_type] ?? detail.event_type }}</el-descriptions-item>
          <el-descriptions-item label="起止时间">{{ detail.start_time }} 至 {{ detail.end_time }}</el-descriptions-item>
          <el-descriptions-item label="触发原因">{{ detail.summary }}</el-descriptions-item>
          <el-descriptions-item label="检测规则">{{ detail.rule_name }}（{{ detail.rule_version }}）</el-descriptions-item>
          <el-descriptions-item label="阈值">{{ detail.threshold }}</el-descriptions-item>
          <el-descriptions-item label="实际值">{{ detail.actual_value }}</el-descriptions-item>
          <el-descriptions-item label="相关 IP">{{ detail.related_ips.join('、') || '—' }}</el-descriptions-item>
          <el-descriptions-item label="相关路径">{{ detail.related_paths.join('、') || '—' }}</el-descriptions-item>
          <el-descriptions-item label="证据引用">{{ detail.evidence_ids.join('、') }}</el-descriptions-item>
        </el-descriptions>

        <el-divider content-position="left">人工复核</el-divider>
        <template v-if="detail.review_status !== 'pending'">
          <el-alert :closable="false" type="info" :title="`已复核：${reviewLabel[detail.review_status].label}（${detail.reviewed_at}）`" :description="detail.review_note ?? ''" />
        </template>
        <el-form v-else label-width="80px" size="small">
          <el-form-item label="复核结论">
            <el-radio-group v-model="reviewForm.review_status">
              <el-radio value="confirmed">确认异常</el-radio>
              <el-radio value="false_positive">误报</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="备注">
            <el-input v-model="reviewForm.note" type="textarea" :rows="2" placeholder="可选" />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :loading="reviewing" @click="submitReview">提交复核</el-button>
          </el-form-item>
        </el-form>
      </template>
    </div>
  </el-drawer>
</template>
