<script setup lang="ts">
/**
 * 统一状态块：加载中 / 请求失败（可重试） / 无权限 / 无数据
 */
withDefaults(
  defineProps<{
    loading?: boolean
    error?: string
    forbidden?: boolean
    empty?: boolean
    emptyText?: string
  }>(),
  { emptyText: '暂无数据' }
)
const emit = defineEmits<{ retry: [] }>()
</script>

<template>
  <div v-if="loading" v-loading="true" style="min-height: 120px" />
  <el-result v-else-if="forbidden" icon="warning" title="无权限" sub-title="您没有权限查看该资源，请联系网站管理员">
    <template #extra>
      <slot name="extra" />
    </template>
  </el-result>
  <el-result v-else-if="error" icon="error" title="请求失败" :sub-title="error">
    <template #extra>
      <el-button type="primary" @click="emit('retry')">重试</el-button>
    </template>
  </el-result>
  <el-empty v-else-if="empty" :description="emptyText" />
  <slot v-else />
</template>
