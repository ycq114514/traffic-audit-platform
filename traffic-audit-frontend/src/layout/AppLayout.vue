<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useSiteStore, makeRange } from '@/stores/site'
import { useAuthStore } from '@/stores/auth'
import { USE_MOCK } from '@/api'
import { createSite } from '@/api'
import { ElMessage } from 'element-plus'

const store = useSiteStore()
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()

async function doLogout() {
  await auth.logout()
  store.reset() // 清空旧账号的站点选择与缓存，避免带到下一账号
  router.push('/login')
}

const quickRanges = [
  { label: '最近 1 小时', hours: 1 },
  { label: '最近 24 小时', hours: 24 },
  { label: '最近 3 天', hours: 72 }
]
const activeQuick = ref(24)

function pickQuick(hours: number) {
  activeQuick.value = hours
  store.setTimeRange(makeRange(hours))
}

const customRange = ref<[Date, Date] | null>(null)
watch(customRange, (v) => {
  if (v) {
    activeQuick.value = 0
    // 使用 UTC ISO（带 Z），不硬编码浏览器时区偏移
    store.setTimeRange({ start: v[0].toISOString(), end: v[1].toISOString() })
  }
})

// 创建网站对话框
const createVisible = ref(false)
const createForm = ref({ name: '', domain: '', log_timezone: 'Asia/Shanghai', log_format: 'nginx_combined' })
const creating = ref(false)
async function submitCreate() {
  if (!createForm.value.name || !createForm.value.domain) {
    ElMessage.warning('请填写网站名称与域名')
    return
  }
  creating.value = true
  try {
    const site = await createSite({ ...createForm.value })
    ElMessage.success('网站创建成功')
    createVisible.value = false
    await store.loadSites()
    store.setSite(site.id)
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '创建失败')
  } finally {
    creating.value = false
  }
}

onMounted(() => store.loadSites())
</script>

<template>
  <el-container class="layout">
    <el-aside width="210px" class="aside">
      <div class="logo">流量审计平台</div>
      <el-menu :default-active="route.path" router class="menu">
        <el-menu-item index="/imports">数据接入</el-menu-item>
        <el-menu-item index="/dashboard">流量概览</el-menu-item>
        <el-menu-item index="/logs">日志检索</el-menu-item>
        <el-menu-item index="/events">异常事件</el-menu-item>
        <el-menu-item index="/audits">审计工作台</el-menu-item>
        <el-menu-item index="/knowledge">知识库</el-menu-item>
      </el-menu>
    </el-aside>
    <el-container>
      <el-header class="header" height="56px">
        <div class="header-left">
          <el-select
            :model-value="store.currentSiteId"
            placeholder="选择网站"
            style="width: 220px"
            :loading="!store.loaded"
            @update:model-value="(v: string | number) => store.setSite(String(v))"
          >
            <el-option v-for="s in store.sites" :key="s.id" :label="`${s.name}（${s.domain}）`" :value="s.id" />
            <template #footer>
              <el-button text size="small" style="width: 100%" @click="createVisible = true">+ 新建网站</el-button>
            </template>
          </el-select>
          <el-radio-group :model-value="activeQuick" size="small" style="margin-left: 16px">
            <el-radio-button v-for="r in quickRanges" :key="r.hours" :value="r.hours" @click="pickQuick(r.hours)">
              {{ r.label }}
            </el-radio-button>
          </el-radio-group>
          <el-date-picker
            v-model="customRange"
            type="datetimerange"
            size="small"
            range-separator="至"
            start-placeholder="开始时间"
            end-placeholder="结束时间"
            style="margin-left: 12px; width: 320px"
          />
        </div>
        <div class="header-right">
          <el-tag v-if="USE_MOCK" type="warning" effect="dark" size="small">模拟数据模式</el-tag>
          <span v-if="auth.user" class="username">{{ auth.user.username }}</span>
          <el-button v-if="!USE_MOCK" size="small" text @click="doLogout">退出登录</el-button>
        </div>
      </el-header>
      <el-main class="main">
        <el-alert v-if="store.loadError" type="error" :title="store.loadError" show-icon :closable="false" style="margin-bottom: 12px" />
        <router-view />
      </el-main>
    </el-container>
  </el-container>

  <el-dialog v-model="createVisible" title="新建网站" width="460px">
    <el-form label-width="90px">
      <el-form-item label="网站名称" required>
        <el-input v-model="createForm.name" placeholder="如：示例商城" />
      </el-form-item>
      <el-form-item label="域名" required>
        <el-input v-model="createForm.domain" placeholder="如：shop.example.cn" />
      </el-form-item>
      <el-form-item label="日志时区">
        <el-select v-model="createForm.log_timezone" style="width: 100%">
          <el-option label="Asia/Shanghai（UTC+8）" value="Asia/Shanghai" />
          <el-option label="UTC" value="UTC" />
        </el-select>
      </el-form-item>
      <el-form-item label="日志格式">
        <el-select v-model="createForm.log_format" style="width: 100%">
          <el-option label="Nginx Combined" value="nginx_combined" />
          <el-option label="JSONL 应用日志" value="jsonl" />
        </el-select>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="createVisible = false">取消</el-button>
      <el-button type="primary" :loading="creating" @click="submitCreate">创建</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.layout {
  height: 100%;
}
.aside {
  background: #001529;
}
.logo {
  color: #fff;
  font-size: 16px;
  font-weight: 600;
  line-height: 56px;
  text-align: center;
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
}
.menu {
  border-right: none;
  background: transparent;
}
.menu :deep(.el-menu-item) {
  color: rgba(255, 255, 255, 0.75);
}
.menu :deep(.el-menu-item.is-active) {
  color: #fff;
  background: #d4380d;
}
.menu :deep(.el-menu-item:hover) {
  background: rgba(255, 255, 255, 0.08);
}
.header {
  background: #fff;
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid #e8e8e8;
}
.header-left {
  display: flex;
  align-items: center;
}
.header-right {
  display: flex;
  align-items: center;
  gap: 10px;
}
.username {
  font-size: 13px;
  color: #303133;
}
.main {
  padding: 16px;
  overflow: auto;
}
</style>
