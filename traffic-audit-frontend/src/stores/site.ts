import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import type { Site, TimeRange } from '@/types'
import { listSites } from '@/api'

function isoLocalOffset(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  const offMin = -d.getTimezoneOffset()
  const sign = offMin >= 0 ? '+' : '-'
  const oh = Math.floor(Math.abs(offMin) / 60)
  const om = Math.abs(offMin) % 60
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}${sign}${pad(oh)}:${pad(om)}`
}

export function makeRange(hours: number): TimeRange {
  const end = new Date()
  const start = new Date(end.getTime() - hours * 3600_000)
  return { start: isoLocalOffset(start), end: isoLocalOffset(end) }
}

export const useSiteStore = defineStore('site', () => {
  const sites = ref<Site[]>([])
  const currentSiteId = ref<string>('')
  const timeRange = ref<TimeRange>(makeRange(24))
  const loaded = ref(false)
  const loadError = ref('')

  const currentSite = computed(() => sites.value.find((s) => s.id === currentSiteId.value) ?? null)

  async function loadSites() {
    loadError.value = ''
    try {
      sites.value = await listSites()
      // 校验当前选择是否仍属于返回列表（换账号/站点被删除的场景），不属于则回退
      if (currentSiteId.value && !sites.value.some((s) => s.id === currentSiteId.value)) {
        currentSiteId.value = ''
      }
      if (!currentSiteId.value && sites.value.length) {
        currentSiteId.value = sites.value[0].id
      }
      loaded.value = true
    } catch (e) {
      loadError.value = e instanceof Error ? e.message : '网站列表加载失败'
    }
  }

  /** 退出登录或会话失效时调用：清空站点选择与时间范围缓存 */
  function reset() {
    sites.value = []
    currentSiteId.value = ''
    timeRange.value = makeRange(24)
    loaded.value = false
    loadError.value = ''
  }

  function setSite(id: string) {
    currentSiteId.value = id
  }

  function setTimeRange(range: TimeRange) {
    timeRange.value = range
  }

  return { sites, currentSiteId, currentSite, timeRange, loaded, loadError, loadSites, setSite, setTimeRange, reset }
})
