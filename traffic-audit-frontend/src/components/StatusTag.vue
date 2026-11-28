<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ status: string; cancelRequested?: boolean }>()

const map: Record<string, { label: string; type: 'info' | 'primary' | 'success' | 'warning' | 'danger' }> = {
  queued: { label: '排队中', type: 'info' },
  running: { label: '运行中', type: 'primary' },
  succeeded: { label: '已完成', type: 'success' },
  partial: { label: '部分完成', type: 'warning' },
  failed: { label: '失败', type: 'danger' },
  cancelled: { label: '已取消', type: 'info' },
  pending_confirm: { label: '待确认', type: 'warning' }
}

const item = computed(() => map[props.status] ?? { label: props.status, type: 'info' as const })
</script>

<template>
  <el-tag v-if="cancelRequested" type="warning" effect="plain">正在取消</el-tag>
  <el-tag v-else :type="item.type" effect="plain">{{ item.label }}</el-tag>
</template>
