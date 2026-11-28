<script setup lang="ts">
/**
 * 审计进度时间线：展示工具执行步骤与可公开操作摘要（不展示模型内部思维过程）
 */
import type { AuditStep } from '@/types'

defineProps<{ steps: AuditStep[] }>()

const toolName: Record<string, string> = {
  query_logs: '查询日志',
  aggregate_traffic: '流量聚合',
  compare_baseline: '基线对比',
  get_event_evidence: '事件证据',
  search_knowledge: '知识检索'
}
</script>

<template>
  <el-timeline v-if="steps.length">
    <el-timeline-item
      v-for="s in steps"
      :key="s.seq"
      :timestamp="s.timestamp"
      :type="s.status === 'failed' ? 'danger' : s.status === 'done' ? 'success' : 'primary'"
      :hollow="s.status === 'running'"
    >
      <span style="font-weight: 600">{{ toolName[s.tool] ?? s.tool }}</span>
      <el-tag v-if="s.status === 'running'" type="primary" size="small" effect="plain" style="margin-left: 8px">执行中</el-tag>
      <div style="color: #606266; font-size: 13px; margin-top: 4px">{{ s.message }}</div>
    </el-timeline-item>
  </el-timeline>
  <el-empty v-else description="暂无执行记录" :image-size="60" />
</template>
