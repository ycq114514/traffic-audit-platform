<script setup lang="ts">
/**
 * 审计工作台：/audits 与 /audits/:id 共用。
 * 左侧任务列表；中间问题/进度/报告；右侧可折叠证据详情。
 * 支持取消、失败重试、追问（parent_audit_id）、幂等键防重复提交、刷新恢复。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { AuditRunSummary, CreateAuditPayload, PageResult, TimeRange } from '@/types'
import { cancelAudit, createAudit, getAuditReportMarkdown, listAudits } from '@/api'
import { useSiteStore, makeRange } from '@/stores/site'
import { useAuditStream } from '@/composables/useAuditStream'
import StatusTag from '@/components/StatusTag.vue'
import RiskTag from '@/components/RiskTag.vue'
import ProgressTimeline from '@/components/ProgressTimeline.vue'
import EvidenceDrawer from '@/components/EvidenceDrawer.vue'
import StateBlock from '@/components/StateBlock.vue'

const store = useSiteStore()
const route = useRoute()
const router = useRouter()

// ---------- 左侧任务列表 ----------
const list = ref<PageResult<AuditRunSummary> | null>(null)
const listLoading = ref(false)
const listError = ref('')
const listPage = ref(1)

async function loadList() {
  listLoading.value = true
  listError.value = ''
  try {
    list.value = await listAudits(store.currentSiteId || undefined, { page: listPage.value, page_size: 20 })
  } catch (e) {
    listError.value = e instanceof Error ? e.message : '任务列表加载失败'
  } finally {
    listLoading.value = false
  }
}

// ---------- 当前任务详情（含 SSE 恢复） ----------
const stream = useAuditStream()
const activeId = computed(() => (route.params.id as string) || '')

watch(activeId, async (id) => {
  if (!id) {
    stream.close()
    return
  }
  const d = await stream.load(id)
  // 深链接/刷新恢复：任务所属站点与当前不一致时，同步站点选择器到任务所属站点
  if (d && d.site_id && d.site_id !== store.currentSiteId) store.setSite(d.site_id)
}, { immediate: true })

// 切换网站后刷新任务列表；仅在当前任务确实不属于新站点时才离开详情页
// （初始化加载站点、深链接恢复站点都不是用户主动切站点，不触发跳转）
watch(() => store.currentSiteId, (newId) => {
  loadList()
  const d = stream.detail.value
  if (activeId.value && d && d.site_id !== newId) {
    router.push('/audits')
  }
})

// ---------- 创建任务 ----------
const createVisible = ref(false)
const createForm = ref({
  question: '',
  event_id: null as string | null,
  parent_audit_id: null as string | null,
  range: null as [Date, Date] | null
})
const creating = ref(false)
let idempotencyKey = ''

function openCreate(prefill?: { event_id?: string; question?: string; start?: string; end: string; parent_audit_id?: string }) {
  // 幂等键随每次打开表单重新生成，提交期间保持不变，防止重复点击产生重复任务
  idempotencyKey = `idem_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`
  createForm.value = {
    question: prefill?.question ?? '',
    event_id: prefill?.event_id ?? null,
    parent_audit_id: prefill?.parent_audit_id ?? null,
    range: prefill ? [new Date(prefill.start as string), new Date(prefill.end)] : null
  }
  createVisible.value = true
}

function isoWithOffset(d: Date): string {
  return d.toISOString() // UTC + Z，合法的带偏移 ISO 8601，不硬编码浏览器时区
}

const formTimeRange = computed<TimeRange | null>(() => {
  if (createForm.value.range) {
    return { start: isoWithOffset(createForm.value.range[0]), end: isoWithOffset(createForm.value.range[1]) }
  }
  return null
})

// 批次由后端在提交时固定该站点已完成的批次；追问默认继承父任务的批次与知识版本
const batchHint = computed(() => (createForm.value.parent_audit_id ? '继承父任务的批次与知识版本' : '由后端自动固定已完成批次'))

async function submitCreate() {
  if (!store.currentSiteId) {
    ElMessage.warning('请先在顶部选择网站')
    return
  }
  if (!createForm.value.question.trim()) {
    ElMessage.warning('请输入调查问题')
    return
  }
  const range = formTimeRange.value ?? store.timeRange
  const payload: CreateAuditPayload = {
    site_id: store.currentSiteId,
    event_id: createForm.value.event_id,
    parent_audit_id: createForm.value.parent_audit_id,
    question: createForm.value.question.trim(),
    time_range: range
    // 不传 batch_ids：真实批次 ID 由后端确定，禁止使用模拟 ID
  }
  creating.value = true
  try {
    const { audit_id } = await createAudit(payload, idempotencyKey)
    ElMessage.success('审计任务已创建（返回 202，后台执行）')
    createVisible.value = false
    await loadList()
    router.push(`/audits/${audit_id}`)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '创建失败')
  } finally {
    creating.value = false
  }
}

// ---------- 操作：取消 / 重试 / 追问 / 下载报告 ----------
async function doCancel() {
  const d = stream.detail.value
  if (!d) return
  try {
    await ElMessageBox.confirm('取消需由执行进程确认，期间将显示"正在取消"。是否继续？', '取消任务', { type: 'warning' })
  } catch { return }
  try {
    await cancelAudit(d.id)
    stream.markCancelling()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '取消请求失败')
  }
}

function doRetry() {
  const d = stream.detail.value
  if (!d) return
  openCreate({
    event_id: d.event_id ?? undefined,
    question: d.question,
    start: d.time_range.start,
    end: d.time_range.end
  })
}

function doFollowUp() {
  const d = stream.detail.value
  if (!d) return
  openCreate({
    question: '',
    start: d.time_range.start,
    end: d.time_range.end,
    parent_audit_id: d.id
  })
}

async function downloadReport() {
  const d = stream.detail.value
  if (!d) return
  try {
    const md = await getAuditReportMarkdown(d.id)
    const blob = new Blob([md.content], { type: 'text/markdown;charset=utf-8' })
    const a = document.createElement('a')
    a.href = URL.createObjectURL(blob)
    a.download = md.filename
    a.click()
    URL.revokeObjectURL(a.href)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '报告下载失败')
  }
}

// ---------- 右侧证据面板 ----------
const rightCollapsed = ref(false)
const evidenceDrawer = ref(false)
const currentEvidenceId = ref<string | null>(null)

function openEvidence(id: string) {
  currentEvidenceId.value = id
  evidenceDrawer.value = true
}

// 事件入口：从 /events 跳转携带参数自动打开创建表单
onMounted(() => {
  loadList()
  if (route.query.event_id) {
    openCreate({
      event_id: route.query.event_id as string,
      question: (route.query.question as string) ?? '',
      start: (route.query.start as string) ?? makeRange(24).start,
      end: (route.query.end as string) ?? makeRange(24).end
    })
  } else {
    // activeId 的 immediate watch 已负责加载详情（含刷新恢复）
  }
})

const statusHint: Record<string, string> = {
  queued: '任务已排队，等待执行进程调度',
  running: '任务正在执行，以下为已完成的工具步骤',
  partial: '任务部分完成：有可用结果，但必要步骤失败或预算耗尽，请阅读限制说明',
  failed: '任务执行失败，可点击"重试"发起相同调查',
  cancelled: '任务已取消'
}
const analysisModeLabel: Record<string, string> = {
  rules: '规则分析（未启用大模型）',
  react: 'ReAct 模型驱动调查',
  react_fallback: '模型异常，已回退为规则流程'
}
</script>

<template>
  <div class="workbench">
    <!-- 左侧：任务列表 -->
    <div class="left-panel">
      <el-card shadow="never" class="panel-card">
        <template #header>
          <div style="display: flex; justify-content: space-between; align-items: center">
            <span>审计任务</span>
            <el-button type="primary" size="small" @click="openCreate()">新建任务</el-button>
          </div>
        </template>
        <StateBlock :loading="listLoading && !list" :error="listError" :empty="!list?.items.length" empty-text="暂无审计任务" @retry="loadList">
          <div
            v-for="a in list?.items ?? []"
            :key="a.id"
            class="task-item"
            :class="{ active: a.id === activeId }"
            @click="router.push(`/audits/${a.id}`)"
          >
            <div class="task-question">{{ a.question }}</div>
            <div class="task-meta">
              <StatusTag :status="a.status" />
              <span class="task-time">{{ a.created_at.slice(5, 16).replace('T', ' ') }}</span>
            </div>
          </div>
        </StateBlock>
      </el-card>
    </div>

    <!-- 中间：详情 -->
    <div class="center-panel">
      <el-card shadow="never" class="panel-card">
        <StateBlock :loading="stream.loading.value" :error="stream.error.value" :empty="!activeId" empty-text="请选择左侧任务，或新建审计任务" @retry="activeId && stream.load(activeId)">
          <template v-if="stream.detail.value">
            <div class="detail-header">
              <div>
                <div class="question">{{ stream.detail.value.question }}</div>
                <div class="meta">
                  <StatusTag :status="stream.detail.value.status" :cancel-requested="stream.detail.value.cancel_requested" />
                  <el-tag v-if="stream.detail.value.event_id" size="small" effect="plain" style="margin-left: 6px">关联事件 {{ stream.detail.value.event_id }}</el-tag>
                  <el-tag v-if="stream.detail.value.parent_audit_id" size="small" effect="plain" type="info" style="margin-left: 6px">追问自 {{ stream.detail.value.parent_audit_id }}</el-tag>
                  <el-tag v-if="stream.detail.value.analysis_mode" size="small" effect="plain" type="warning" style="margin-left: 6px">{{ analysisModeLabel[stream.detail.value.analysis_mode] ?? stream.detail.value.analysis_mode }}</el-tag>
                  <el-tag v-if="stream.connected.value" size="small" type="success" effect="plain" style="margin-left: 6px">实时订阅中</el-tag>
                </div>
              </div>
              <div>
                <el-button v-if="['queued', 'running'].includes(stream.detail.value.status) && !stream.detail.value.cancel_requested" type="danger" plain size="small" @click="doCancel">取消任务</el-button>
                <el-button v-if="stream.detail.value.cancel_requested" size="small" loading disabled>正在取消</el-button>
                <el-button v-if="stream.detail.value.status === 'failed'" type="primary" size="small" @click="doRetry">失败重试</el-button>
                <el-button v-if="['succeeded', 'partial'].includes(stream.detail.value.status)" size="small" @click="doFollowUp">追问</el-button>
                <el-button v-if="stream.detail.value.report" size="small" @click="downloadReport">下载 Markdown 报告</el-button>
              </div>
            </div>

            <el-descriptions :column="2" border size="small" style="margin: 12px 0">
              <el-descriptions-item label="调查网站">{{ store.sites.find((s) => s.id === stream.detail.value!.site_id)?.name ?? stream.detail.value.site_id }}</el-descriptions-item>
              <el-descriptions-item label="数据批次">{{ stream.detail.value.batch_ids.join('、') }}</el-descriptions-item>
              <el-descriptions-item label="时间范围" :span="2">
                <span class="mono" style="font-size: 12px">{{ stream.detail.value.time_range.start }} 至 {{ stream.detail.value.time_range.end }}</span>
              </el-descriptions-item>
            </el-descriptions>

            <el-alert v-if="statusHint[stream.detail.value.status]" :type="stream.detail.value.status === 'failed' ? 'error' : stream.detail.value.status === 'partial' ? 'warning' : 'info'"
              :title="statusHint[stream.detail.value.status]" :closable="false" style="margin-bottom: 12px" />
            <el-alert v-if="stream.detail.value.error" type="error" :closable="false" style="margin-bottom: 12px"
              :title="`错误码 ${stream.detail.value.error.code}`" :description="stream.detail.value.error.message" />

            <el-collapse style="margin-bottom: 12px">
              <el-collapse-item title="执行进度（工具调用摘要）" name="steps">
                <ProgressTimeline :steps="stream.detail.value.steps" />
              </el-collapse-item>
            </el-collapse>

            <template v-if="stream.detail.value.report">
              <el-divider content-position="left">调查结论</el-divider>
              <div style="display: flex; align-items: center; gap: 8px; margin-bottom: 8px">
                <RiskTag :level="stream.detail.value.report.risk_level" />
              </div>
              <p style="line-height: 1.8">{{ stream.detail.value.report.summary }}</p>

              <el-divider content-position="left">发现</el-divider>
              <el-card v-for="f in stream.detail.value.report.findings" :key="f.id" shadow="never" style="margin-bottom: 10px">
                <div style="font-weight: 600; margin-bottom: 6px">{{ f.title }}</div>
                <div style="font-size: 13px; color: #606266">
                  <div style="margin-bottom: 4px"><b>事实：</b></div>
                  <ul style="margin: 0 0 6px 18px; padding: 0">
                    <li v-for="(fact, i) in f.facts" :key="i" style="line-height: 1.7">{{ fact }}</li>
                  </ul>
                  <div><b>评估：</b>{{ f.assessment }}</div>
                  <div style="margin-top: 6px">
                    <b>证据：</b>
                    <el-link v-for="eid in f.evidence_ids" :key="eid" type="primary" style="margin-right: 8px" @click="openEvidence(eid)">{{ eid }}</el-link>
                  </div>
                </div>
              </el-card>

              <el-divider content-position="left">限制说明</el-divider>
              <ul style="margin: 0 0 0 18px; padding: 0; color: #e6a23c; font-size: 13px">
                <li v-for="(l, i) in stream.detail.value.report.limitations" :key="i" style="line-height: 1.8">{{ l }}</li>
              </ul>

              <el-divider content-position="left">处置建议</el-divider>
              <ul style="margin: 0 0 0 18px; padding: 0; color: #606266; font-size: 13px">
                <li v-for="(r, i) in stream.detail.value.report.recommendations" :key="i" style="line-height: 1.8">{{ r }}</li>
              </ul>
            </template>
          </template>
        </StateBlock>
      </el-card>
    </div>

    <!-- 右侧：证据面板（可折叠） -->
    <div class="right-panel" :class="{ collapsed: rightCollapsed }">
      <div class="collapse-btn" @click="rightCollapsed = !rightCollapsed">
        {{ rightCollapsed ? '展开证据' : '收起证据' }}
      </div>
      <el-card v-show="!rightCollapsed" shadow="never" class="panel-card">
        <template #header>证据引用</template>
        <template v-if="stream.detail.value?.report?.evidence_ids.length">
          <div v-for="eid in stream.detail.value.report.evidence_ids" :key="eid" class="evidence-item" @click="openEvidence(eid)">
            <span class="mono">{{ eid }}</span>
            <el-link type="primary" size="small">查看</el-link>
          </div>
        </template>
        <el-empty v-else description="任务完成后展示证据引用" :image-size="60" />
      </el-card>
    </div>

    <!-- 创建任务对话框 -->
    <el-dialog v-model="createVisible" :title="createForm.parent_audit_id ? '追问（创建关联任务）' : '新建审计任务'" width="560px">
      <el-alert type="info" :closable="false" style="margin-bottom: 12px"
        :title="`网站：${store.currentSite?.name ?? '未选择'}；数据批次：${batchHint}`" />
      <el-form label-width="90px">
        <el-form-item label="调查问题" required>
          <el-input v-model="createForm.question" type="textarea" :rows="3" placeholder="如：这个接口的访问异常是什么原因？" />
        </el-form-item>
        <el-form-item label="关联事件">
          <el-input :model-value="createForm.event_id ?? '无（自由调查）'" disabled />
        </el-form-item>
        <el-form-item v-if="createForm.parent_audit_id" label="父任务">
          <el-input :model-value="createForm.parent_audit_id" disabled />
        </el-form-item>
        <el-form-item label="时间范围">
          <el-date-picker v-model="createForm.range" type="datetimerange" range-separator="至" start-placeholder="开始" end-placeholder="结束" style="width: 100%" />
          <div style="font-size: 12px; color: #909399; margin-top: 4px">留空则使用顶部全局时间范围</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="creating" :disabled="creating" @click="submitCreate">提交调查</el-button>
      </template>
    </el-dialog>

    <EvidenceDrawer v-model="evidenceDrawer" :evidence-id="currentEvidenceId" />
  </div>
</template>

<style scoped>
.workbench {
  display: flex;
  gap: 12px;
  align-items: flex-start;
}
.left-panel {
  width: 260px;
  flex-shrink: 0;
}
.center-panel {
  flex: 1;
  min-width: 0;
}
.right-panel {
  width: 240px;
  flex-shrink: 0;
  position: relative;
}
.right-panel.collapsed {
  width: auto;
}
.collapse-btn {
  font-size: 12px;
  color: #909399;
  cursor: pointer;
  text-align: right;
  margin-bottom: 6px;
}
.collapse-btn:hover {
  color: #d4380d;
}
.panel-card {
  min-height: 300px;
}
.task-item {
  padding: 8px;
  border-radius: 4px;
  cursor: pointer;
  border: 1px solid transparent;
  margin-bottom: 6px;
}
.task-item:hover {
  background: #fafafa;
}
.task-item.active {
  border-color: #d4380d;
  background: #fff2e8;
}
.task-question {
  font-size: 13px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  margin-bottom: 6px;
}
.task-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.task-time {
  font-size: 12px;
  color: #909399;
}
.detail-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.question {
  font-size: 16px;
  font-weight: 600;
  margin-bottom: 8px;
}
.meta {
  display: flex;
  align-items: center;
}
.evidence-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 6px 4px;
  border-bottom: 1px solid #f0f0f0;
  cursor: pointer;
  font-size: 13px;
}
.evidence-item:hover {
  background: #fafafa;
}
</style>
