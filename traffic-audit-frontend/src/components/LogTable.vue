<script setup lang="ts">
import type { AccessLog } from '@/types'

defineProps<{ logs: AccessLog[]; siteLabel: (siteId: string) => string; loading?: boolean }>()
const emit = defineEmits<{ rowClick: [log: AccessLog] }>()

function statusType(code: number) {
  if (code >= 500) return 'danger'
  if (code >= 400) return 'warning'
  return 'success'
}
</script>

<template>
  <el-table :data="logs" v-loading="loading" size="small" border stripe @row-click="(row: AccessLog) => emit('rowClick', row)" style="cursor: pointer">
    <el-table-column prop="timestamp" label="时间" width="170" />
    <el-table-column label="所属网站" min-width="180" show-overflow-tooltip>
      <template #default="{ row }">{{ siteLabel(row.site_id) }}</template>
    </el-table-column>
    <el-table-column prop="client_ip" label="来源 IP" width="130" />
    <el-table-column prop="method" label="方法" width="70" />
    <el-table-column prop="path" label="路径" min-width="220" show-overflow-tooltip />
    <el-table-column label="状态码" width="90">
      <template #default="{ row }">
        <el-tag :type="statusType(row.status_code)" size="small" effect="plain">{{ row.status_code }}</el-tag>
      </template>
    </el-table-column>
    <el-table-column label="耗时" width="90">
      <template #default="{ row }">
        {{ row.duration_ms === null ? '—' : `${row.duration_ms} ms` }}
      </template>
    </el-table-column>
    <template #empty>
      <el-empty description="没有符合条件的日志" :image-size="60" />
    </template>
  </el-table>
</template>
