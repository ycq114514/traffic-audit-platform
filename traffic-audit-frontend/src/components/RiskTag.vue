<script setup lang="ts">
import { computed } from 'vue'
import type { RiskLevel } from '@/types'

const props = defineProps<{ level: RiskLevel | null }>()

const map: Record<RiskLevel, { label: string; color: string }> = {
  unknown: { label: '未知', color: '#909399' },
  info: { label: '提示', color: '#409eff' },
  low: { label: '低', color: '#67c23a' },
  medium: { label: '中', color: '#e6a23c' },
  high: { label: '高', color: '#f56c6c' },
  critical: { label: '严重', color: '#8b0000' }
}

const item = computed(() => (props.level ? map[props.level] : map.unknown))
</script>

<template>
  <el-tag :color="item.color" effect="dark" style="border: none; color: #fff">{{ item.label }}风险</el-tag>
</template>
