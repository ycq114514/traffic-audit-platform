<script setup lang="ts">
defineProps<{
  title: string
  value?: string | number
  unavailable?: boolean
  reason?: string
  extra?: string
}>()
</script>

<template>
  <el-card shadow="hover" class="metric-card">
    <div class="title">{{ title }}</div>
    <template v-if="unavailable">
      <div class="none">暂无该指标</div>
      <el-tooltip v-if="reason" :content="reason" placement="bottom">
        <div class="reason">{{ reason }}</div>
      </el-tooltip>
    </template>
    <template v-else>
      <div class="value">{{ value ?? '-' }}</div>
      <div v-if="extra" class="extra">{{ extra }}</div>
    </template>
  </el-card>
</template>

<style scoped>
.metric-card {
  min-width: 0;
}
.title {
  color: #909399;
  font-size: 13px;
}
.value {
  font-size: 26px;
  font-weight: 600;
  color: #303133;
  margin-top: 6px;
}
.none {
  font-size: 18px;
  color: #c0c4cc;
  margin-top: 10px;
}
.reason {
  font-size: 12px;
  color: #c0c4cc;
  margin-top: 4px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.extra {
  font-size: 12px;
  color: #909399;
  margin-top: 4px;
}
</style>
