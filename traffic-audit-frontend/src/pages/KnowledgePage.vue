<script setup lang="ts">
/**
 * 知识库：文档列表、原文/版本/片段、上传新版本、重新索引
 */
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import type { DocumentDetail, KnowledgeDocument } from '@/types'
import { createDocumentVersion, getDocument, listDocuments, reindexDocument, uploadDocument } from '@/api'
import { useSiteStore } from '@/stores/site'
import StateBlock from '@/components/StateBlock.vue'

const store = useSiteStore()

const docs = ref<KnowledgeDocument[]>([])
const loading = ref(false)
const error = ref('')

const categoryLabel: Record<string, string> = { api_doc: '接口说明', security_rule: '安全规则', case: '历史案例' }
const indexLabel: Record<string, { label: string; type: 'info' | 'primary' | 'success' | 'danger' }> = {
  pending: { label: '待索引', type: 'info' },
  indexing: { label: '索引中', type: 'primary' },
  indexed: { label: '已索引', type: 'success' },
  failed: { label: '索引失败', type: 'danger' }
}

async function load(silent = false) {
  if (!silent) loading.value = true
  error.value = ''
  try {
    docs.value = await listDocuments(store.currentSiteId || undefined)
    syncPolling()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '文档列表加载失败'
  } finally {
    if (!silent) loading.value = false
  }
}

// 索引状态驱动轮询：有待索引/索引中的文档（或当前详情）时每 2.5 秒刷新，终态后停止
let pollTimer: ReturnType<typeof setInterval> | null = null
function syncPolling() {
  const active =
    docs.value.some((d) => d.index_status === 'indexing' || d.index_status === 'pending') ||
    (detail.value && ['indexing', 'pending'].includes(detail.value.index_status))
  if (active && !pollTimer) pollTimer = setInterval(pollTick, 2500)
  else if (!active && pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}
async function pollTick() {
  await load(true)
  if (detail.value && ['indexing', 'pending'].includes(detail.value.index_status)) {
    try {
      detail.value = await getDocument(detail.value.id)
    } catch { /* 下轮重试 */ }
  }
  syncPolling()
}
onBeforeUnmount(() => { if (pollTimer) clearInterval(pollTimer) })

// ---------- 详情抽屉 ----------
const drawer = ref(false)
const detail = ref<DocumentDetail | null>(null)
const detailLoading = ref(false)

async function openDetail(row: KnowledgeDocument) {
  drawer.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await getDocument(row.id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '文档详情加载失败')
  } finally {
    detailLoading.value = false
  }
}

async function doReindex() {
  if (!detail.value) return
  try {
    await reindexDocument(detail.value.id)
    ElMessage.success('已提交重新索引任务')
    detail.value.index_status = 'indexing'
    syncPolling() // 轮询直至版本到达终态
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '操作失败')
  }
}

// ---------- 上传新版本 ----------
const versionVisible = ref(false)
const versionContent = ref('')
const versionFile = ref<File | null>(null)
function onVersionFileChange(f: { raw?: File }) {
  versionFile.value = f.raw ?? null
}
function onUploadFileChange(f: { raw?: File }) {
  uploadFile.value = f.raw ?? null
}
const uploadingVersion = ref(false)

function openVersionDialog() {
  versionContent.value = ''
  versionFile.value = null
  versionVisible.value = true
}

async function submitVersion() {
  if (!detail.value) return
  if (!versionFile.value && !versionContent.value.trim()) {
    ElMessage.warning('请上传文件或粘贴内容')
    return
  }
  uploadingVersion.value = true
  try {
    await createDocumentVersion(detail.value.id, versionFile.value ?? undefined, versionContent.value || undefined)
    ElMessage.success('新版本已创建并开始索引，旧报告引用仍指向旧版本证据')
    versionVisible.value = false
    detail.value = await getDocument(detail.value.id)
    load()
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '上传失败')
  } finally {
    uploadingVersion.value = false
  }
}

// ---------- 上传新文档 ----------
const uploadVisible = ref(false)
const uploadForm = ref({ name: '', category: 'api_doc', content: '' })
const uploadFile = ref<File | null>(null)
const uploading = ref(false)

async function submitUpload() {
  if (!uploadForm.value.name.trim()) {
    ElMessage.warning('请填写文档名称')
    return
  }
  if (!uploadFile.value && !uploadForm.value.content.trim()) {
    ElMessage.warning('请上传文件或粘贴内容')
    return
  }
  uploading.value = true
  try {
    await uploadDocument(store.currentSiteId || null, uploadForm.value.name, uploadForm.value.category, uploadFile.value ?? undefined, uploadForm.value.content || undefined)
    ElMessage.success('文档已创建，索引任务已开始')
    uploadVisible.value = false
    uploadForm.value = { name: '', category: 'api_doc', content: '' }
    uploadFile.value = null
    load()
    syncPolling() // 索引进度由轮询跟踪，不再假定固定耗时
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '上传失败')
  } finally {
    uploading.value = false
  }
}

watch(() => store.currentSiteId, () => load())
onMounted(load)
</script>

<template>
  <el-card shadow="never">
    <template #header>
      <div style="display: flex; justify-content: space-between; align-items: center">
        <span>知识文档（第一版支持 TXT / Markdown）</span>
        <el-button type="primary" size="small" @click="uploadVisible = true">上传文档</el-button>
      </div>
    </template>
    <StateBlock :loading="loading && !docs.length" :error="error" :empty="!docs.length" empty-text="暂无知识文档" @retry="load">
      <el-table :data="docs" size="small" border stripe v-loading="loading" @row-click="openDetail" style="cursor: pointer">
        <el-table-column prop="name" label="文档名称" min-width="200" />
        <el-table-column label="类别" width="100">
          <template #default="{ row }">{{ categoryLabel[row.category] }}</template>
        </el-table-column>
        <el-table-column label="适用网站" width="140">
          <template #default="{ row }">
            {{ row.site_id ? (store.sites.find((s) => s.id === row.site_id)?.name ?? row.site_id) : '全部网站' }}
          </template>
        </el-table-column>
        <el-table-column label="当前版本" width="90">
          <template #default="{ row }">v{{ row.current_version }}</template>
        </el-table-column>
        <el-table-column prop="updated_at" label="更新时间" width="170" />
        <el-table-column label="索引状态" width="100">
          <template #default="{ row }">
            <el-tag :type="indexLabel[row.index_status].type" size="small" effect="plain">{{ indexLabel[row.index_status].label }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </StateBlock>
  </el-card>

  <el-drawer v-model="drawer" title="文档详情" size="620px">
    <div v-loading="detailLoading" style="min-height: 120px">
      <template v-if="detail">
        <div style="display: flex; justify-content: space-between; margin-bottom: 12px">
          <el-tag :type="indexLabel[detail.index_status].type" effect="plain">{{ indexLabel[detail.index_status].label }}</el-tag>
          <div>
            <el-button size="small" @click="openVersionDialog">上传新版本</el-button>
            <el-button size="small" type="warning" plain :disabled="detail.index_status === 'indexing'" @click="doReindex">重新索引</el-button>
          </div>
        </div>
        <el-collapse>
          <el-collapse-item title="版本历史" name="versions">
            <el-table :data="detail.versions" size="small" border>
              <el-table-column label="版本" width="70">
                <template #default="{ row }">v{{ row.version }}</template>
              </el-table-column>
              <el-table-column prop="created_at" label="创建时间" width="170" />
              <el-table-column prop="chunk_count" label="片段数" width="80" />
              <el-table-column label="索引状态">
                <template #default="{ row }">
                  <el-tag :type="indexLabel[row.index_status].type" size="small" effect="plain">{{ indexLabel[row.index_status].label }}</el-tag>
                </template>
              </el-table-column>
            </el-table>
          </el-collapse-item>
          <el-collapse-item :title="`检索片段（当前版本，共 ${detail.chunks.length} 个）`" name="chunks">
            <el-card v-for="c in detail.chunks" :key="c.id" shadow="never" style="margin-bottom: 8px">
              <div style="font-weight: 600; font-size: 13px">{{ c.title }} <span style="color: #909399; font-weight: 400">（v{{ c.version }} / {{ c.id }}）</span></div>
              <div style="font-size: 13px; color: #606266; margin-top: 4px; white-space: pre-wrap">{{ c.content }}</div>
            </el-card>
          </el-collapse-item>
          <el-collapse-item title="原文" name="content">
            <div style="white-space: pre-wrap; font-size: 13px; line-height: 1.7; color: #303133">{{ detail.content }}</div>
          </el-collapse-item>
        </el-collapse>
      </template>
    </div>
  </el-drawer>

  <el-dialog v-model="versionVisible" title="上传新版本" width="520px">
    <el-upload :auto-upload="false" :limit="1" accept=".txt,.md" :on-change="onVersionFileChange">
      <el-button>选择文件（TXT / Markdown）</el-button>
    </el-upload>
    <el-divider content-position="left">或直接粘贴内容</el-divider>
    <el-input v-model="versionContent" type="textarea" :rows="6" placeholder="粘贴 Markdown / TXT 内容" />
    <template #footer>
      <el-button @click="versionVisible = false">取消</el-button>
      <el-button type="primary" :loading="uploadingVersion" @click="submitVersion">提交</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="uploadVisible" title="上传知识文档" width="520px">
    <el-form label-width="90px">
      <el-form-item label="文档名称" required>
        <el-input v-model="uploadForm.name" placeholder="如：订单接口说明" />
      </el-form-item>
      <el-form-item label="类别">
        <el-select v-model="uploadForm.category" style="width: 100%">
          <el-option label="接口说明" value="api_doc" />
          <el-option label="安全规则" value="security_rule" />
          <el-option label="历史案例" value="case" />
        </el-select>
      </el-form-item>
      <el-form-item label="文档内容">
        <el-upload :auto-upload="false" :limit="1" accept=".txt,.md" :on-change="onUploadFileChange">
          <el-button>选择文件（TXT / Markdown）</el-button>
        </el-upload>
        <el-input v-model="uploadForm.content" type="textarea" :rows="5" placeholder="或直接粘贴内容" style="margin-top: 8px" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="uploadVisible = false">取消</el-button>
      <el-button type="primary" :loading="uploading" @click="submitUpload">上传并索引</el-button>
    </template>
  </el-dialog>
</template>
