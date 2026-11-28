<script setup lang="ts">
/**
 * 证据抽屉：按类型展示日志样本 / 统计聚合 / 知识片段，含定位信息与截断标记
 */
import { ref, watch } from 'vue'
import type { Evidence } from '@/types'
import { getEvidence } from '@/api'

const props = defineProps<{ modelValue: boolean; evidenceId: string | null }>()
const emit = defineEmits<{ 'update:modelValue': [boolean] }>()

const evidence = ref<Evidence | null>(null)
const loading = ref(false)
const error = ref('')

watch(
  () => [props.modelValue, props.evidenceId],
  async ([open, id]) => {
    if (!open || !id) return
    loading.value = true
    error.value = ''
    evidence.value = null
    try {
      evidence.value = await getEvidence(id as string)
    } catch (e) {
      error.value = e instanceof Error ? e.message : '证据加载失败'
    } finally {
      loading.value = false
    }
  },
  { immediate: true }
)

const typeLabel: Record<string, string> = {
  log_sample: '日志样本',
  aggregation: '统计聚合',
  knowledge_chunk: '知识片段'
}
</script>

<template>
  <el-drawer
    :model-value="modelValue"
    :title="evidence ? `证据：${evidence.title}` : '证据详情'"
    size="520px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading" style="min-height: 120px">
      <el-alert v-if="error" type="error" :title="error" show-icon :closable="false" />
      <template v-if="evidence">
        <el-descriptions :column="1" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="证据类型">{{ typeLabel[evidence.evidence_type] }}</el-descriptions-item>
          <el-descriptions-item label="时间范围">
            <span v-if="evidence.time_range" class="mono" style="font-size: 12px">
              {{ evidence.time_range.start }} 至 {{ evidence.time_range.end }}
            </span>
            <span v-else>不适用</span>
          </el-descriptions-item>
          <el-descriptions-item label="批次范围">{{ evidence.batch_ids.join('、') || '不适用' }}</el-descriptions-item>
          <el-descriptions-item label="筛选条件">
            <span v-if="evidence.filters" class="mono" style="font-size: 12px">
              <div v-for="(v, k) in evidence.filters" :key="k">{{ k }}: {{ v }}</div>
            </span>
            <span v-else>无</span>
          </el-descriptions-item>
          <el-descriptions-item label="生成时间">{{ evidence.generated_at }}</el-descriptions-item>
          <el-descriptions-item label="是否截断">
            <el-tag v-if="evidence.truncated" type="warning" size="small">已截断，仅展示部分样本</el-tag>
            <span v-else>否</span>
          </el-descriptions-item>
        </el-descriptions>

        <!-- 日志样本 -->
        <template v-if="evidence.evidence_type === 'log_sample'">
          <el-alert type="info" :closable="false" style="margin-bottom: 8px"
            :title="`匹配总量 ${evidence.matched_total} 条，以下为脱敏样本`" />
          <el-table :data="evidence.logs" size="small" border>
            <el-table-column prop="timestamp" label="时间" width="160" />
            <el-table-column prop="client_ip" label="来源 IP" width="120" />
            <el-table-column prop="method" label="方法" width="60" />
            <el-table-column prop="path" label="路径" show-overflow-tooltip />
            <el-table-column prop="status_code" label="状态" width="60" />
          </el-table>
        </template>

        <!-- 统计聚合 -->
        <template v-else-if="evidence.evidence_type === 'aggregation'">
          <el-alert type="info" :closable="false" style="margin-bottom: 8px" :title="`统计口径：${evidence.methodology}`" />
          <el-table :data="evidence.rows" size="small" border>
            <el-table-column v-for="key in Object.keys(evidence.rows[0] ?? {})" :key="key" :prop="key" :label="key" />
          </el-table>
        </template>

        <!-- 知识片段 -->
        <template v-else>
          <el-descriptions :column="1" border size="small" style="margin-bottom: 8px">
            <el-descriptions-item label="来源文档">{{ evidence.document_title }}（v{{ evidence.version }}）</el-descriptions-item>
            <el-descriptions-item label="片段定位">{{ evidence.chunk_id }}</el-descriptions-item>
            <el-descriptions-item label="相关度">{{ evidence.relevance }}</el-descriptions-item>
          </el-descriptions>
          <el-card shadow="never">
            <div style="white-space: pre-wrap; font-size: 13px; line-height: 1.7">{{ evidence.content }}</div>
          </el-card>
        </template>
      </template>
    </div>
  </el-drawer>
</template>
