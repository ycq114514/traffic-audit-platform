import { onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import * as echarts from 'echarts'

/** ECharts 容器复用逻辑 */
export function useChart() {
  const el = ref<HTMLElement | null>(null)
  const chart = shallowRef<echarts.ECharts | null>(null)

  function render(option: echarts.EChartsOption) {
    if (!el.value) return
    if (!chart.value) chart.value = echarts.init(el.value)
    chart.value.setOption(option, true)
  }

  function onClick(handler: (params: echarts.ECElementEvent) => void) {
    chart.value?.off('click')
    chart.value?.on('click', handler)
  }

  const resize = () => chart.value?.resize()
  onMounted(() => window.addEventListener('resize', resize))
  onBeforeUnmount(() => {
    window.removeEventListener('resize', resize)
    chart.value?.dispose()
  })

  return { el, render, onClick }
}
