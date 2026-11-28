<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { ImportBatch, ImportPreview } from '@/types'
import { confirmImport, getImport, listImports, previewImport, retryImport } from '@/api'
import { useSiteStore } from '@/stores/site'
import StatusTag from '@/components/StatusTag.vue'
import StateBlock from '@/components/StateBlock.vue'

const store = useSiteStore()

// ---------- 上传与预览 ----------
const file = ref<File | null>(null)
const format = ref('nginx_combined')
const timezone = ref('Asia/Shanghai')
const previewing = ref(false)
const confirming = ref(false)
const preview = ref<ImportPreview | null>(null)

function onFileChange(f: { raw?: File } | File) {
  file.value = 'raw' in f && f.raw ? f.raw : (f as File)
  preview.value = null
}

async function doPreview() {
  if (!file.value) {
    ElMessage.warning('请先选择日志文件')
    return
  }
  if (!store.currentSiteId) {
    ElMessage.warning('请先选择网站')
    return
  }
  previewing.value = true
  try {
    preview.value = await previewImport(store.currentSiteId, file.value, format.value, timezone.value)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '解析预览失败')
  } finally {
    previewing.value = false
  }
}

async function doConfirm() {
  if (!preview.value) return
  confirming.value = true
  try {
    await confirmImport(preview.value.batch_id, {
      site_id: store.currentSiteId,
      file_name: preview.value.file_name,
      total_lines: preview.value.total_lines,
      parsed_lines: preview.value.parsed_lines,
      error_lines: preview.value.error_lines,
      time_coverage: preview.value.time_coverage
    })
    ElMessage.success('已提交导入，批次开始处理')
    preview.value = null
    file.value = null
    await loadBatches()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '确认导入失败')
  } finally {
    confirming.value = false
  }
}

// ---------- 批次列表 ----------
const batches = ref<ImportBatch[]>([])
const listLoading = ref(false)
const listError = ref('')
let pollTimer: ReturnType<typeof setInterval> | null = null

async function loadBatches() {
  if (!store.currentSiteId) return
  listLoading.value = true
  listError.value = ''
  try {
    batches.value = await listImports(store.currentSiteId)
    syncPolling()
  } catch (e) {
    listError.value = e instanceof Error ? e.message : '批次列表加载失败'
  } finally {
    listLoading.value = false
  }
}

function syncPolling() {
  const hasRunning = batches.value.some((b) => b.status === 'queued' || b.status === 'running')
  if (hasRunning && !pollTimer) {
    pollTimer = setInterval(refreshRunning, 1500)
  } else if (!hasRunning && pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

async function refreshRunning() {
  const running = batches.value.filter((b) => b.status === 'queued' || b.status === 'running')
  for (const b of running) {
    try {
      const fresh = await getImport(b.id)
      Object.assign(b, fresh)
    } catch { /* 单次刷新失败忽略，下轮重试 */ }
  }
  syncPolling()
}

async function doRetry(b: ImportBatch) {
  try {
    await ElMessageBox.confirm(`重试将复用批次 ${b.id} 重新处理失败部分，不会重复计数。是否继续？`, '重试批次', { type: 'warning' })
  } catch { return }
  try {
    await retryImport(b.id)
    ElMessage.success('已提交重试')
    await loadBatches()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '重试失败')
  }
}

const errorDrawer = ref(false)
const errorSamples = ref<ImportBatch['error_samples']>([])
function showErrors(b: ImportBatch) {
  errorSamples.value = b.error_samples
  errorDrawer.value = true
}

watch(() => store.currentSiteId, loadBatches)
onMounted(loadBatches)
onBeforeUnmount(() => { if (pollTimer) clearInterval(pollTimer) })
</script>

<template>
  <div>
    <el-card shadow="never" style="margin-bottom: 16px">
      <template #header>上传日志（第一版支持 Nginx access log / combined 格式）</template>
      <el-form inline label-width="80px">
        <el-form-item label="日志格式">
          <el-select v-model="format" style="width: 200px">
            <el-option label="Nginx Combined" value="nginx_combined" />
            <el-option label="JSONL 应用日志" value="jsonl" />
          </el-select>
        </el-form-item>
        <el-form-item label="日志时区">
          <el-select v-model="timezone" style="width: 200px">
            <el-option label="Asia/Shanghai（UTC+8）" value="Asia/Shanghai" />
            <el-option label="UTC" value="UTC" />
          </el-select>
        </el-form-item>
        <el-form-item label="日志文件">
          <el-upload :auto-upload="false" :limit="1" :show-file-list="true" accept=".log,.txt,.jsonl" :on-change="onFileChange">
            <el-button>选择文件</el-button>
          </el-upload>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="previewing" :disabled="!file" @click="doPreview">解析预览</el-button>
        </el-form-item>
      </el-form>

      <template v-if="preview">
        <el-divider />
        <el-alert type="info" :closable="false" style="margin-bottom: 12px"
          :title="`共 ${preview.total_lines} 行：可解析 ${preview.parsed_lines} 行，错误 ${preview.error_lines} 行。预览不会入库，确认后才正式导入。`" />
        <el-descriptions :column="3" border size="small" style="margin-bottom: 12px">
          <el-descriptions-item label="识别字段">{{ preview.fields.join('、') }}</el-descriptions-item>
          <el-descriptions-item label="时间覆盖">
            {{ preview.time_coverage ? `${preview.time_coverage.start} ~ ${preview.time_coverage.end}` : '无' }}
          </el-descriptions-item>
          <el-descriptions-item label="批次号">{{ preview.batch_id }}</el-descriptions-item>
        </el-descriptions>
        <el-row :gutter="16">
          <el-col :span="14">
            <div style="margin-bottom: 6px; font-weight: 600">样例记录</div>
            <el-table :data="preview.sample_records" size="small" border max-height="240">
              <el-table-column prop="timestamp" label="时间" width="160" />
              <el-table-column prop="client_ip" label="IP" width="110" />
              <el-table-column prop="method" label="方法" width="60" />
              <el-table-column prop="path" label="路径" show-overflow-tooltip />
              <el-table-column prop="status_code" label="状态" width="60" />
            </el-table>
          </el-col>
          <el-col :span="10">
            <div style="margin-bottom: 6px; font-weight: 600">错误样例</div>
            <el-table :data="preview.error_samples" size="small" border max-height="240">
              <el-table-column prop="line_number" label="行号" width="60" />
              <el-table-column prop="raw_line_masked" label="原始内容（脱敏）" show-overflow-tooltip />
              <el-table-column prop="reason" label="原因" width="160" show-overflow-tooltip />
            </el-table>
          </el-col>
        </el-row>
        <div style="margin-top: 12px; text-align: right">
          <el-button @click="preview = null">放弃</el-button>
          <el-button type="success" :loading="confirming" @click="doConfirm">确认导入</el-button>
        </div>
      </template>
    </el-card>

    <el-card shadow="never">
      <template #header>
        <div style="display: flex; justify-content: space-between; align-items: center">
          <span>导入批次</span>
          <el-button size="small" @click="loadBatches">刷新</el-button>
        </div>
      </template>
      <StateBlock :loading="listLoading && !batches.length" :error="listError" :empty="!batches.length" empty-text="暂无导入批次" @retry="loadBatches">
        <el-table :data="batches" size="small" border v-loading="listLoading">
          <el-table-column prop="file_name" label="文件名" min-width="180" show-overflow-tooltip />
          <el-table-column label="状态" width="110">
            <template #default="{ row }"><StatusTag :status="row.status" /></template>
          </el-table-column>
          <el-table-column label="进度" width="160">
            <template #default="{ row }">
              <el-progress :percentage="row.progress" :status="row.status === 'failed' ? 'exception' : row.status === 'succeeded' ? 'success' : undefined" :stroke-width="10" />
            </template>
          </el-table-column>
          <el-table-column label="成功/失败" width="110">
            <template #default="{ row }">{{ row.success_lines }} / {{ row.failed_lines }}</template>
          </el-table-column>
          <el-table-column label="时间覆盖" min-width="240">
            <template #default="{ row }">
              <span v-if="row.time_coverage" class="mono" style="font-size: 12px">
                {{ row.time_coverage.start.slice(0, 19) }} ~ {{ row.time_coverage.end.slice(0, 19) }}
              </span>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="160" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.failed_lines > 0" link type="warning" size="small" @click="showErrors(row)">错误原因</el-button>
              <el-button v-if="row.status === 'failed' || row.status === 'partial'" link type="primary" size="small" @click="doRetry(row)">重试</el-button>
            </template>
          </el-table-column>
        </el-table>
      </StateBlock>
    </el-card>

    <el-drawer v-model="errorDrawer" title="解析错误样例（已脱敏）" size="480px">
      <el-table :data="errorSamples" size="small" border>
        <el-table-column prop="line_number" label="行号" width="70" />
        <el-table-column prop="raw_line_masked" label="原始内容" show-overflow-tooltip />
        <el-table-column prop="reason" label="原因" width="170" show-overflow-tooltip />
      </el-table>
      <el-empty v-if="!errorSamples.length" description="无错误样例" />
    </el-drawer>
  </div>
</template>
