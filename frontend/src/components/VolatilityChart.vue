<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'

const props = defineProps({
  indexName: { type: String, required: true },
  rows: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  vixDisplayMultiplier: { type: Number, default: 1 },
})

const chartElement = ref(null)
const chartPanel = ref(null)
const isFullscreen = ref(false)
let chart
let resizeObserver

const number = (value, digits) => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toFixed(digits)
const asPercent = value => value == null ? null : Number(value) * props.vixDisplayMultiplier
const asScaledSkew = value => value == null ? null : Number(value) * 100

function renderChart() {
  if (!chartElement.value || !props.rows.length) return
  chart ??= echarts.init(chartElement.value)
  resizeObserver?.observe(chartElement.value)
  chart.setOption({
    animationDuration: 450,
    color: ['#f59e0b', '#10b981', '#2563eb'],
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#172033',
      borderWidth: 0,
      textStyle: { color: '#fff' },
      formatter: params => {
        const row = props.rows[params?.[0]?.dataIndex]
        if (!row) return ''
        return `${row.date}<br/>Skew 偏度（RR_25 ×100）：${number(asScaledSkew(row.rr_25), 2)}<br/>隐含波动率（VIX，%）：${number(asPercent(row.vix), 2)}<br/>${props.indexName}标的价格（S）：${number(row.S, 2)}`
      },
    },
    legend: { top: 2, right: 12, textStyle: { color: '#64748b' } },
    grid: { left: 72, right: 92, top: 48, bottom: 54 },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: props.rows.map(row => row.date),
      axisLine: { lineStyle: { color: '#dbe2ea' } },
      axisLabel: { color: '#8995a5', formatter: value => value.slice(5) },
    },
    yAxis: [
      { type: 'value', name: 'Skew ×100', scale: true, splitLine: { lineStyle: { color: '#f1f5f9' } }, axisLabel: { color: '#f59e0b', formatter: value => Number(value).toFixed(2) }, nameTextStyle: { color: '#f59e0b' } },
      { type: 'value', name: 'VIX (%)', position: 'right', scale: true, splitLine: { show: false }, axisLabel: { color: '#10b981', formatter: value => Number(value).toFixed(1) }, nameTextStyle: { color: '#10b981' } },
      { type: 'value', name: '标的价格', position: 'right', offset: 58, scale: true, splitLine: { show: false }, axisLabel: { color: '#2563eb', formatter: value => Number(value).toFixed(0) }, nameTextStyle: { color: '#2563eb' } },
    ],
    dataZoom: [
      { type: 'inside', start: Math.max(0, 100 - 1800 / props.rows.length * 100), end: 100 },
      { type: 'slider', height: 16, bottom: 6, borderColor: 'transparent', backgroundColor: '#f1f5f9', fillerColor: '#dbeafe', handleStyle: { color: '#2563eb' } },
    ],
    series: [
      { name: 'Skew 偏度指数（RR_25 ×100）', type: 'line', yAxisIndex: 0, showSymbol: false, smooth: true, lineStyle: { width: 2.5 }, data: props.rows.map(row => asScaledSkew(row.rr_25)) },
      { name: '隐含波动率（VIX，%）', type: 'line', yAxisIndex: 1, showSymbol: false, smooth: true, lineStyle: { width: 2.5 }, data: props.rows.map(row => asPercent(row.vix)) },
      { name: `${props.indexName}标的价格（S）`, type: 'line', yAxisIndex: 2, showSymbol: false, smooth: true, lineStyle: { width: 2.5 }, data: props.rows.map(row => row.S) },
    ],
  }, true)
  requestAnimationFrame(() => chart?.resize())
}

async function toggleFullscreen() {
  if (!chartPanel.value) return
  try {
    if (document.fullscreenElement === chartPanel.value) await document.exitFullscreen()
    else await chartPanel.value.requestFullscreen()
  } catch {
    // Fullscreen is a convenience; keep the inline chart usable if unsupported.
  }
}

function syncFullscreen() {
  isFullscreen.value = document.fullscreenElement === chartPanel.value
  requestAnimationFrame(() => chart?.resize())
}

watch(() => props.rows, async () => {
  await nextTick()
  renderChart()
}, { deep: true })

onMounted(() => {
  resizeObserver = new ResizeObserver(() => chart?.resize())
  document.addEventListener('fullscreenchange', syncFullscreen)
  renderChart()
})
onBeforeUnmount(() => {
  resizeObserver?.disconnect()
  document.removeEventListener('fullscreenchange', syncFullscreen)
  chart?.dispose()
})
</script>

<template>
  <section ref="chartPanel" class="panel chart-panel volatility-chart-panel">
    <div class="panel-heading">
      <div>
        <h2 style="font-size: 16px">{{ indexName }} Skew、VIX 与标的价格走势</h2>
        <p style="font-size: 16px">RR_25 按 ×100 展示；Skew、VIX、标的价格分别使用独立纵轴 · 双击图表进入或退出全屏</p>
      </div>
      <button class="range-tag fullscreen-button" @click="toggleFullscreen">{{ isFullscreen ? '退出全屏' : '⛶ 全屏查看' }}</button>
    </div>
    <div v-if="loading && !rows.length" class="volatility-empty">正在读取{{ indexName }}波动率数据…</div>
    <div v-else-if="!rows.length" class="volatility-empty">暂无{{ indexName }}波动率数据</div>
    <div v-else ref="chartElement" class="chart volatility-chart" @dblclick="toggleFullscreen"></div>
  </section>
</template>
