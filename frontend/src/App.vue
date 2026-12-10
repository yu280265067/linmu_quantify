<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import * as echarts from 'echarts'
import MarketBreadthPanel from './components/MarketBreadthPanel.vue'
import ScannerPanel from './components/ScannerPanel.vue'
import VolatilityPage from './components/VolatilityPage.vue'
import EtfSharesPage from './components/EtfSharesPage.vue'
import DailyAnalysisPage from './components/DailyAnalysisPage.vue'
import ThemeLibraryPage from './components/ThemeLibraryPage.vue'
import ThemeExtPage from './components/ThemeExtPage.vue'

const rows = ref([])
const rows1000 = ref([])
const loading = ref(true)
const activeNav = ref('pcr')
const marketLiveData = ref(null)
const marketHistoryData = ref(null)
const marketTencentData = ref(null)
const marketLiveLoading = ref(false)
const marketHistoryLoading = ref(false)
const marketTencentLoading = ref(false)
const marketLiveError = ref('')
const marketHistoryError = ref('')
const marketTencentError = ref('')
const createScanStatus = mode => ({ running: false, phase: 'idle', message: '扫描尚未启动', total: 0, scanned: 0, failed: 0, skipped: 0, mode, selected_date: null, signals: [], daily_signals: [] })
const liveScanStatus = ref(createScanStatus('live'))
const historyScanStatus = ref(createScanStatus('history'))
const defaultHistoryDate = () => {
  const date = new Date()
  date.setDate(date.getDate() - 1)
  return [date.getFullYear(), String(date.getMonth() + 1).padStart(2, '0'), String(date.getDate()).padStart(2, '0')].join('-')
}
const historyScanDate = ref(defaultHistoryDate())
const liveScanError = ref('')
const historyScanError = ref('')
const scanNotice = ref(null)
const selectedStock = ref(null)
const stockBars = ref([])
const stockMarkerDate = ref(null)
const stockChartLoading = ref(false)
const stockChartError = ref('')
const error = ref('')
const page = ref(1)
const activeDataTab = ref('mo300')
const pageSize = 20
const chartEl = ref(null)
const chart1000El = ref(null)
const stockChartEl = ref(null)
const chartPanel = ref(null)
const chart1000Panel = ref(null)
const isChartFullscreen = ref(false)
const is1000Fullscreen = ref(false)
let chart300
let chart1000
let resizeObserver
let marketRefreshTimer
let marketTencentRefreshTimer
let scanStatusTimer
let scanNoticeTimer
let stockChart
let stockChartRequestId = 0

const activeRows = computed(() => activeDataTab.value === 'mo300' ? rows.value : rows1000.value)
const pageRows = computed(() => activeRows.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const totalPages = computed(() => Math.max(1, Math.ceil(activeRows.value.length / pageSize)))
const latest300 = computed(() => rows.value.at(-1))
const latest1000 = computed(() => rows1000.value.at(-1))
const number = (value, digits = 2) => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toFixed(digits)
const pcrDailyChange = (dataRows, field) => {
  if (dataRows.length < 2) return null
  const current = Number(dataRows.at(-1)?.[field])
  const previous = Number(dataRows.at(-2)?.[field])
  if (!Number.isFinite(current) || !Number.isFinite(previous) || previous === 0) return null
  return { delta: current - previous, percent: (current - previous) / Math.abs(previous) * 100 }
}
const change300Volume = computed(() => pcrDailyChange(rows.value, 'volume_pcr'))
const change300Oi = computed(() => pcrDailyChange(rows.value, 'oi_pcr'))
const change1000Volume = computed(() => pcrDailyChange(rows1000.value, 'volume_pcr'))
const change1000Oi = computed(() => pcrDailyChange(rows1000.value, 'oi_pcr'))
const signedNumber = (value, digits = 4) => `${value > 0 ? '+' : ''}${Number(value).toFixed(digits)}`
const signedPercent = value => `${value > 0 ? '+' : ''}${Number(value).toFixed(2)}%`
const changeTone = value => value > 0 ? 'metric-up' : value < 0 ? 'metric-down' : 'metric-flat'
const compactNumber = value => value == null ? '—' : new Intl.NumberFormat('zh-CN', { notation: 'compact', maximumFractionDigits: 2 }).format(value)
const shareOf = (value, total) => value == null || !total ? '—' : `${(value / total * 100).toFixed(1)}%`

async function loadMarketData(mode, force = false) {
  const isLive = mode === 'live'
  const loading = isLive ? marketLiveLoading : marketHistoryLoading
  const marketData = isLive ? marketLiveData : marketHistoryData
  const marketError = isLive ? marketLiveError : marketHistoryError
  const requestedDate = isLive ? '' : historyScanDate.value
  if (loading.value) return
  if (!force && marketData.value) {
    if (isLive) return
    if (marketData.value.requested_date === requestedDate) return
  }
  loading.value = true
  marketError.value = ''
  try {
    const endpoint = mode === 'history' ? '/api/market/breadth/history' : '/api/market/breadth'
    const { data } = await axios.get(endpoint, isLive ? undefined : { params: { date: requestedDate } })
    marketData.value = data
  } catch (err) {
    marketError.value = err.response?.data?.detail || '获取市场截面数据失败，请确认 FastAPI 服务和行情连接正常。'
    if (!isLive) marketData.value = null
  } finally {
    loading.value = false
  }
}

async function loadTencentMarketData(force = false) {
  if (marketTencentLoading.value || (marketTencentData.value && !force)) return
  marketTencentLoading.value = true
  marketTencentError.value = ''
  try {
    const { data } = await axios.get('/api/market/breadth/tencent')
    marketTencentData.value = data
  } catch (err) {
    marketTencentError.value = err.response?.data?.detail || '获取腾讯市场截面数据失败。'
  } finally {
    marketTencentLoading.value = false
  }
}

async function refreshScanStatus(mode) {
  const status = mode === 'history' ? historyScanStatus : liveScanStatus
  const scanError = mode === 'history' ? historyScanError : liveScanError
  try {
    const { data } = await axios.get('/api/scan/csi500/status', { params: { mode } })
    const previous = status.value
    status.value = data
    if (previous.running && !data.running) {
      if (data.phase === 'complete') showScanNotice('success', `回溯扫描完成：${data.selected_date}，找到 ${data.daily_signals?.length || 0} 只符合条件的股票。`)
      else if (data.phase === 'error') showScanNotice('error', data.message || '扫描执行失败。')
      else if (data.phase === 'stopped') showScanNotice('info', '扫描已停止。')
    }
  } catch (err) {
    scanError.value = err.response?.data?.detail || '无法获取扫描状态。'
  }
}

function showScanNotice(type, message, duration = 4500) {
  clearTimeout(scanNoticeTimer)
  scanNotice.value = { type, message }
  if (duration > 0) scanNoticeTimer = window.setTimeout(() => { scanNotice.value = null }, duration)
}

async function startScan() {
  liveScanError.value = ''
  showScanNotice('info', '已提交实时扫描请求，正在连接行情接口…', 0)
  try {
    const { data } = await axios.post('/api/scan/csi500/start')
    liveScanStatus.value = data
    showScanNotice('success', data.running ? '实时扫描已启动，后台正在处理；页面会自动更新进度。' : '实时扫描请求已处理。')
  } catch (err) {
    liveScanError.value = err.response?.data?.detail || '启动扫描失败。'
    showScanNotice('error', liveScanError.value)
  }
}

async function startBacktest() {
  historyScanError.value = ''
  showScanNotice('info', `已提交 ${historyScanDate.value} 回溯请求，正在准备历史数据…`, 0)
  try {
    const { data } = await axios.post('/api/scan/csi500/backtest', { trade_date: historyScanDate.value })
    historyScanStatus.value = data
    showScanNotice('success', data.running ? `${historyScanDate.value} 回溯扫描已启动，后台正在处理；页面会自动更新进度。` : '回溯扫描请求已处理。')
  } catch (err) {
    historyScanError.value = err.response?.data?.detail || '启动指定日期回溯失败。'
    showScanNotice('error', historyScanError.value)
  }
}

async function stopScan(mode) {
  const scanError = mode === 'history' ? historyScanError : liveScanError
  const status = mode === 'history' ? historyScanStatus : liveScanStatus
  scanError.value = ''
  try {
    const { data } = await axios.post('/api/scan/csi500/stop', null, { params: { mode } })
    status.value = data
  } catch (err) {
    scanError.value = err.response?.data?.detail || '停止扫描失败。'
  }
}

async function openStockChart(signal, mode = 'live') {
  const requestId = ++stockChartRequestId
  stockChart?.dispose()
  stockChart = undefined
  const signalDate = mode === 'history'
    ? (historyScanStatus.value.selected_date || signal.last_seen)
    : null
  selectedStock.value = { code: signal.code, name: signal.name, signalDate }
  stockBars.value = []
  stockMarkerDate.value = null
  stockChartError.value = ''
  stockChartLoading.value = true
  await nextTick()
  try {
    const { data } = await axios.get(`/api/stocks/${encodeURIComponent(signal.code)}/bars`, {
      params: { count: 240, trade_date: selectedStock.value.signalDate || undefined },
    })
    if (requestId !== stockChartRequestId) return
    stockBars.value = data.bars ?? []
    stockMarkerDate.value = data.marker_date ?? null
  } catch (err) {
    if (requestId === stockChartRequestId) {
      stockChartError.value = err.response?.data?.detail || '获取个股日 K 线失败，请稍后重试。'
    }
  } finally {
    if (requestId === stockChartRequestId) {
      stockChartLoading.value = false
      await nextTick()
      renderStockChart()
    }
  }
}

function renderStockChart() {
  if (!stockChartEl.value || !stockBars.value.length) return
  resizeObserver?.observe(stockChartEl.value)
  stockChart ??= echarts.init(stockChartEl.value)
  const bars = stockBars.value
  stockChart.setOption({
    animation: false,
    axisPointer: { link: [{ xAxisIndex: 'all' }], label: { backgroundColor: '#64748b' } },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      backgroundColor: '#172033',
      borderWidth: 0,
      textStyle: { color: '#fff' },
      formatter: params => {
        const index = params?.[0]?.dataIndex
        const bar = bars[index]
        if (!bar) return ''
        return `${bar.date}<br/>开盘：${number(bar.open)}<br/>收盘：${number(bar.close)}<br/>最低：${number(bar.low)}<br/>最高：${number(bar.high)}<br/>成交量：${compactNumber(bar.volume)} 手<br/>成交额：${compactNumber(bar.amount)} 元`
      },
    },
    grid: [{ left: 58, right: 34, top: 42, height: '58%' }, { left: 58, right: 34, top: '75%', height: '13%' }],
    xAxis: [
      { type: 'category', data: bars.map(bar => bar.date), boundaryGap: true, axisLine: { lineStyle: { color: '#dbe2ea' } }, axisLabel: { color: '#8995a5', formatter: value => value.slice(5) }, min: 'dataMin', max: 'dataMax' },
      { type: 'category', gridIndex: 1, data: bars.map(bar => bar.date), boundaryGap: true, axisLine: { lineStyle: { color: '#dbe2ea' } }, axisLabel: { show: false }, axisTick: { show: false }, min: 'dataMin', max: 'dataMax' },
    ],
    yAxis: [
      { scale: true, splitLine: { lineStyle: { color: '#f1f5f9' } }, axisLabel: { color: '#8995a5' } },
      { gridIndex: 1, scale: true, splitNumber: 2, splitLine: { show: false }, axisLabel: { color: '#8995a5', formatter: value => compactNumber(value) } },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1], start: Math.max(0, 100 - 60 / bars.length * 100), end: 100 },
      { type: 'slider', xAxisIndex: [0, 1], height: 18, bottom: 5, borderColor: 'transparent', backgroundColor: '#f1f5f9', fillerColor: '#dbeafe', handleStyle: { color: '#2563eb' } },
    ],
    series: [
      { name: '日 K', type: 'candlestick', xAxisIndex: 0, yAxisIndex: 0, data: bars.map(bar => [bar.open, bar.close, bar.low, bar.high]), itemStyle: { color: '#ef4444', color0: '#16a34a', borderColor: '#ef4444', borderColor0: '#16a34a' }, ...(stockMarkerDate.value ? { markPoint: { symbol: 'pin', symbolSize: 58, data: [{ name: '回溯信号日', coord: [stockMarkerDate.value, bars.find(bar => bar.date === stockMarkerDate.value)?.high], value: '回溯日' }], itemStyle: { color: '#f59e0b' }, label: { color: '#fff', fontSize: 10, fontWeight: 700, formatter: '回溯日' } }, markLine: { symbol: ['none', 'none'], lineStyle: { color: '#f59e0b', width: 2, type: 'dashed' }, label: { show: true, formatter: '回溯日', color: '#b45309', position: 'insideEndTop' }, data: [{ xAxis: stockMarkerDate.value }] } } : {}) },
      { name: '成交量（手）', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: bars.map(bar => ({ value: bar.volume, itemStyle: { color: bar.close >= bar.open ? '#ef4444' : '#16a34a' } })) },
    ],
  }, true)
  requestAnimationFrame(() => stockChart?.resize())
}

function closeStockChart() {
  stockChartRequestId += 1
  if (stockChartEl.value) resizeObserver?.unobserve(stockChartEl.value)
  selectedStock.value = null
  stockChartError.value = ''
}

async function loadData() {
  loading.value = true
  error.value = ''
  try {
    const [data300, data1000] = await Promise.all([
      axios.get('/api/pcr/mo300'),
      axios.get('/api/pcr/mo1000'),
    ])
    rows.value = data300.data.data ?? []
    rows1000.value = data1000.data.data ?? []
    page.value = 1
    await nextTick()
    renderChart(chart300, chartEl.value, rows.value)
    renderChart(chart1000, chart1000El.value, rows1000.value)
  } catch (err) {
    error.value = err.response?.data?.detail || '无法连接数据服务，请确认 FastAPI 已启动。'
  } finally {
    loading.value = false
  }
}

function renderChart(instance, element, dataRows) {
  if (!element || !dataRows.length) return
  instance ??= echarts.init(element)
  if (element === chartEl.value) chart300 = instance
  else chart1000 = instance
  instance.setOption({
    animationDuration: 500,
    color: ['#2563eb', '#f59e0b', '#10b981'],
    tooltip: { trigger: 'axis', backgroundColor: '#172033', borderWidth: 0, textStyle: { color: '#fff' } },
    legend: { top: 0, right: 8, textStyle: { color: '#64748b' } },
    grid: { left: 52, right: 20, top: 42, bottom: 36 },
    xAxis: { type: 'category', boundaryGap: false, data: dataRows.map(row => row.date), axisLine: { lineStyle: { color: '#e2e8f0' } }, axisLabel: { color: '#94a3b8', formatter: value => value.slice(5) } },
    yAxis: [
      { type: 'value', name: '收盘价', scale: true, splitLine: { lineStyle: { color: '#f1f5f9' } }, axisLabel: { color: '#94a3b8' } },
      { type: 'value', name: 'PCR', min: 0, max: 1.2, splitLine: { show: false }, axisLabel: { color: '#94a3b8' } },
    ],
    dataZoom: [{ type: 'inside', start: Math.max(0, 100 - 1800 / dataRows.length * 100), end: 100 }, { type: 'slider', height: 16, bottom: 2, borderColor: 'transparent', backgroundColor: '#f1f5f9', fillerColor: '#dbeafe', handleStyle: { color: '#2563eb' } }],
    series: [
      { name: '收盘价', type: 'line', showSymbol: false, smooth: true, lineStyle: { width: 2.5 }, areaStyle: { opacity: 0.06 }, data: dataRows.map(row => row.close) },
      { name: '成交量 PCR', type: 'line', yAxisIndex: 1, showSymbol: false, smooth: true, lineStyle: { width: 2 }, data: dataRows.map(row => row.volume_pcr) },
      { name: '持仓量 PCR', type: 'line', yAxisIndex: 1, showSymbol: false, smooth: true, lineStyle: { width: 2 }, data: dataRows.map(row => row.oi_pcr) },
    ],
  }, true)
}

async function toggleChartFullscreen(panel, index1000 = false) {
  if (!panel) return
  try {
    if (document.fullscreenElement === panel) await document.exitFullscreen()
    else await panel.requestFullscreen()
  } catch {
    error.value = '当前浏览器无法进入全屏模式。'
  }
}

function syncFullscreen() {
  isChartFullscreen.value = document.fullscreenElement === chartPanel.value
  is1000Fullscreen.value = document.fullscreenElement === chart1000Panel.value
  requestAnimationFrame(() => { chart300?.resize(); chart1000?.resize() })
}

watch(page, () => window.scrollTo({ top: 0, behavior: 'smooth' }))
watch(activeDataTab, () => { page.value = 1 })
watch(activeNav, value => {
  clearInterval(scanStatusTimer)
  scanStatusTimer = undefined
  const mode = value === 'market-history' ? 'history' : value === 'market-live' ? 'live' : null
  if (mode) {
    loadMarketData(mode)
    refreshScanStatus(mode)
    scanStatusTimer = window.setInterval(() => refreshScanStatus(mode), 5000)
  }
})
watch(activeNav, nav => {
  clearInterval(marketRefreshTimer)
  marketRefreshTimer = undefined
  if (nav === 'market-live') {
    marketRefreshTimer = window.setInterval(() => loadMarketData('live', true), 60_000)
  }
})
watch(activeNav, nav => {
  clearInterval(marketTencentRefreshTimer)
  marketTencentRefreshTimer = undefined
  if (nav === 'market-tencent') {
    loadTencentMarketData(true)
    marketTencentRefreshTimer = window.setInterval(() => loadTencentMarketData(true), 60_000)
  }
})
watch(historyScanDate, () => {
  if (activeNav.value === 'market-history') loadMarketData('history', true)
})
onMounted(() => {
  loadData()
  document.addEventListener('fullscreenchange', syncFullscreen)
  resizeObserver = new ResizeObserver(() => { chart300?.resize(); chart1000?.resize(); stockChart?.resize() })
  if (chartEl.value) resizeObserver.observe(chartEl.value)
  if (chart1000El.value) resizeObserver.observe(chart1000El.value)
})
onBeforeUnmount(() => { clearInterval(marketRefreshTimer); clearInterval(marketTencentRefreshTimer); clearInterval(scanStatusTimer); clearTimeout(scanNoticeTimer); resizeObserver?.disconnect(); document.removeEventListener('fullscreenchange', syncFullscreen); chart300?.dispose(); chart1000?.dispose(); stockChart?.dispose() })
</script>

<template>
  <div class="app-shell">
    <div v-if="scanNotice" class="scan-toast" :class="`toast-${scanNotice.type}`" role="status" aria-live="polite"><span class="toast-icon">{{ scanNotice.type === 'error' ? '!' : scanNotice.type === 'success' ? '✓' : '…' }}</span><span>{{ scanNotice.message }}</span><button aria-label="关闭提示" @click="scanNotice = null">×</button></div>
    <aside class="sidebar">
      <a class="brand sidebar-brand" href="#"><span class="brand-mark">P</span><span>Market<span class="brand-light">Lens</span></span></a>
      <p class="nav-caption">工作区</p>
      <nav class="side-nav" aria-label="主导航">
        <button :class="{ active: activeNav === 'daily-analysis' }" @click="activeNav = 'daily-analysis'"><span class="nav-icon">▦</span>当日分析</button>
        <button :class="{ active: activeNav === 'pcr' }" @click="activeNav = 'pcr'"><span class="nav-icon">⌁</span>期权PCR</button>
        <button :class="{ active: activeNav === 'volatility' }" @click="activeNav = 'volatility'"><span class="nav-icon">∿</span>期权波动率</button>
        <button :class="{ active: activeNav === 'market-live' }" @click="activeNav = 'market-live'"><span class="nav-icon">◉</span>盘中实时</button>
        <button :class="{ active: activeNav === 'market-tencent' }" @click="activeNav = 'market-tencent'"><span class="nav-icon">◉</span>腾讯盘中</button>
        <button :class="{ active: activeNav === 'market-history' }" @click="activeNav = 'market-history'"><span class="nav-icon">◷</span>历史回溯</button>
        <button :class="{ active: activeNav === 'theme-library' }" @click="activeNav = 'theme-library'"><span class="nav-icon">✦</span>题材库</button>
        <button :class="{ active: activeNav === 'theme-ext' }" @click="activeNav = 'theme-ext'"><span class="nav-icon">◈</span>新题材库</button>
        <button :class="{ active: activeNav === 'etf-shares' }" @click="activeNav = 'etf-shares'"><span class="nav-icon">▤</span>ETF份额</button>
      </nav>
      <div class="sidebar-bottom">MarketLens <span>·</span> 数据看板</div>
    </aside>
  <main v-show="activeNav === 'pcr'" class="dashboard">
    <header class="topbar"><a class="brand" href="#"><span class="brand-mark">P</span><span>Market<span class="brand-light">Lens</span></span></a><span class="live"><i></i>数据已连接</span></header>
    <section class="intro"><div><p class="eyebrow">市场数据 · PCR 分析</p><h1>期权市场概览</h1><p class="subtitle">追踪收盘价与看跌看涨比率，观察市场情绪变化。</p></div><button class="refresh" @click="loadData" :disabled="loading"><span :class="{ spinning: loading }">↻</span> 刷新数据</button></section>
    <div v-if="error" class="error-banner">{{ error }} <button @click="loadData">重试</button></div>
    <section class="index-metrics">
      <div class="index-metric-group index-300"><div class="index-metric-heading"><span class="index-dot"></span><h2>沪深300股指期权 PCR</h2><small>{{ latest300?.date || '等待数据' }}</small></div><div class="metrics">
        <article class="metric-card"><div class="metric-label"><span class="metric-icon blue">↗</span>最新收盘价</div><strong>{{ number(latest300?.close) }}</strong><small>沪深300指数</small></article>
        <article class="metric-card"><div class="metric-label"><span class="metric-icon amber">◷</span>成交量 PCR</div><strong>{{ number(latest300?.volume_pcr, 4) }}</strong><small v-if="change300Volume" class="metric-change" :class="changeTone(change300Volume.delta)">较上一交易日 <b>{{ signedPercent(change300Volume.percent) }}</b><span>（Δ {{ signedNumber(change300Volume.delta) }}）</span></small><small v-else class="metric-change">暂无上一交易日对比</small><small>Put / Call 成交量</small></article>
        <article class="metric-card"><div class="metric-label"><span class="metric-icon green">▤</span>持仓量 PCR</div><strong>{{ number(latest300?.oi_pcr, 4) }}</strong><small v-if="change300Oi" class="metric-change" :class="changeTone(change300Oi.delta)">较上一交易日 <b>{{ signedPercent(change300Oi.percent) }}</b><span>（Δ {{ signedNumber(change300Oi.delta) }}）</span></small><small v-else class="metric-change">暂无上一交易日对比</small><small>Put / Call 持仓量</small></article>
        <article class="metric-card"><div class="metric-label"><span class="metric-icon violet">▦</span>记录总数</div><strong>{{ rows.length.toLocaleString() }}</strong><small>个交易日</small></article>
      </div></div>
      <div class="index-metric-group index-1000"><div class="index-metric-heading"><span class="index-dot"></span><h2>中证1000股指期权 PCR</h2><small>{{ latest1000?.date || '等待数据' }}</small></div><div class="metrics">
        <article class="metric-card"><div class="metric-label"><span class="metric-icon blue">↗</span>最新收盘价</div><strong>{{ number(latest1000?.close) }}</strong><small>中证1000指数</small></article>
        <article class="metric-card"><div class="metric-label"><span class="metric-icon amber">◷</span>成交量 PCR</div><strong>{{ number(latest1000?.volume_pcr, 4) }}</strong><small v-if="change1000Volume" class="metric-change" :class="changeTone(change1000Volume.delta)">较上一交易日 <b>{{ signedPercent(change1000Volume.percent) }}</b><span>（Δ {{ signedNumber(change1000Volume.delta) }}）</span></small><small v-else class="metric-change">暂无上一交易日对比</small><small>Put / Call 成交量</small></article>
        <article class="metric-card"><div class="metric-label"><span class="metric-icon green">▤</span>持仓量 PCR</div><strong>{{ number(latest1000?.oi_pcr, 4) }}</strong><small v-if="change1000Oi" class="metric-change" :class="changeTone(change1000Oi.delta)">较上一交易日 <b>{{ signedPercent(change1000Oi.percent) }}</b><span>（Δ {{ signedNumber(change1000Oi.delta) }}）</span></small><small v-else class="metric-change">暂无上一交易日对比</small><small>Put / Call 持仓量</small></article>
        <article class="metric-card"><div class="metric-label"><span class="metric-icon violet">▦</span>记录总数</div><strong>{{ rows1000.length.toLocaleString() }}</strong><small>个交易日</small></article>
      </div></div>
    </section>
    <section ref="chartPanel" class="panel chart-panel"><div class="panel-heading"><div><h2>沪深300股指期权 PCR(全合约口径)</h2><p>收盘价、成交量 PCR 与持仓量 PCR · 双击图表进入或退出全屏</p></div><button class="range-tag fullscreen-button" @click="toggleChartFullscreen(chartPanel)">{{ isChartFullscreen ? '退出全屏' : '⛶ 全屏查看' }}</button></div><div ref="chartEl" class="chart" @dblclick="toggleChartFullscreen(chartPanel)"></div></section>
    <section ref="chart1000Panel" class="panel chart-panel"><div class="panel-heading"><div><h2>中证1000股指期权 PCR(全合约口径)</h2><p>收盘价、成交量 PCR 与持仓量 PCR · 双击图表进入或退出全屏</p></div><button class="range-tag fullscreen-button" @click="toggleChartFullscreen(chart1000Panel)">{{ is1000Fullscreen ? '退出全屏' : '⛶ 全屏查看' }}</button></div><div ref="chart1000El" class="chart" @dblclick="toggleChartFullscreen(chart1000Panel)"></div></section>
    <section class="panel table-panel"><div class="panel-heading"><div><h2>历史数据</h2><p>按交易日期升序排列</p></div><span class="count-tag">共 {{ activeRows.length.toLocaleString() }} 条</span></div>
      <div class="data-tabs" role="tablist"><button role="tab" :aria-selected="activeDataTab === 'mo300'" :class="{ active: activeDataTab === 'mo300' }" @click="activeDataTab = 'mo300'">沪深300</button><button role="tab" :aria-selected="activeDataTab === 'mo1000'" :class="{ active: activeDataTab === 'mo1000' }" @click="activeDataTab = 'mo1000'">中证1000</button></div>
      <div class="table-scroll"><table><thead><tr><th>交易日期</th><th>收盘价</th><th>成交量 PCR</th><th>持仓量 PCR</th></tr></thead><tbody><tr v-if="loading"><td colspan="4" class="empty">正在加载数据…</td></tr><tr v-else-if="!pageRows.length"><td colspan="4" class="empty">暂无数据</td></tr><tr v-for="row in pageRows" :key="row.date"><td class="date-cell">{{ row.date }}</td><td>{{ number(row.close) }}</td><td><span class="pcr-badge" :class="Number(row.volume_pcr) >= 1 ? 'high' : 'normal'">{{ number(row.volume_pcr, 4) }}</span></td><td><span class="pcr-badge" :class="Number(row.oi_pcr) >= 1 ? 'high' : 'normal'">{{ number(row.oi_pcr, 4) }}</span></td></tr></tbody></table></div>
      <footer class="table-footer"><span>显示 {{ activeRows.length ? (page - 1) * pageSize + 1 : 0 }}–{{ Math.min(page * pageSize, activeRows.length) }} 条，共 {{ activeRows.length.toLocaleString() }} 条</span><div class="pagination"><button :disabled="page <= 1" @click="page--">‹</button><span>{{ page }} / {{ totalPages }}</span><button :disabled="page >= totalPages" @click="page++">›</button></div></footer>
    </section>
    <footer class="page-footer"><span>MarketLens <b>·</b> PCR 市场数据看板</span><span>数据来源：本地 CSV</span></footer>
  </main>
  <main v-if="activeNav === 'market-live'" class="dashboard market-placeholder">
    <MarketBreadthPanel mode="live" :data="marketLiveData" :loading="marketLiveLoading" :error="marketLiveError" @refresh="loadMarketData('live', true)" />
    <ScannerPanel mode="live" :status="liveScanStatus" :error="liveScanError" @start="startScan" @stop="stopScan('live')" @open-stock="openStockChart($event, 'live')" />
  </main>
  <main v-if="activeNav === 'market-history'" class="dashboard market-placeholder">
    <MarketBreadthPanel mode="history" :data="marketHistoryData" :loading="marketHistoryLoading" :error="marketHistoryError" :trade-date="historyScanDate" @refresh="loadMarketData('history', true)" />
    <ScannerPanel mode="history" :status="historyScanStatus" :error="historyScanError" :trade-date="historyScanDate" @update:trade-date="historyScanDate = $event" @start="startBacktest" @stop="stopScan('history')" @open-stock="openStockChart($event, 'history')" />
  </main>
  <main v-if="activeNav === 'market-tencent'" class="dashboard market-placeholder">
    <MarketBreadthPanel mode="tencent" :data="marketTencentData" :loading="marketTencentLoading" :error="marketTencentError" @refresh="loadTencentMarketData(true)" />
  </main>
  <VolatilityPage v-if="activeNav === 'volatility'" />
  <EtfSharesPage v-if="activeNav === 'etf-shares'" />
  <DailyAnalysisPage v-if="activeNav === 'daily-analysis'" />
  <ThemeLibraryPage v-if="activeNav === 'theme-library'" />
  <ThemeExtPage v-if="activeNav === 'theme-ext'" />
  </div>
  <div v-if="selectedStock" class="stock-chart-overlay" @click.self="closeStockChart" @keydown.esc="closeStockChart" tabindex="-1">
    <section class="stock-chart-dialog" role="dialog" aria-modal="true" :aria-label="`${selectedStock.name} 日K线`">
      <header class="stock-chart-header"><div><h2>{{ selectedStock.name }} <span>{{ selectedStock.code }}</span></h2><p>截至最新交易日的 {{ stockBars.length || 120 }} 根日 K · 前复权 · 成交量（手）<strong v-if="stockMarkerDate" class="stock-marker-label">回溯信号日：{{ stockMarkerDate }}</strong><strong v-else-if="selectedStock.signalDate && !stockChartLoading" class="stock-marker-missing">回溯日 {{ selectedStock.signalDate }} 不在当前显示的 K 线范围内</strong></p></div><button class="stock-chart-close" aria-label="关闭图表" @click="closeStockChart">×</button></header>
      <div v-if="stockChartLoading" class="stock-chart-message">正在通过 eltdx 获取日 K 线…</div>
      <div v-else-if="stockChartError" class="stock-chart-message stock-chart-error">{{ stockChartError }} <button class="refresh" @click="openStockChart({ ...selectedStock })">重试</button></div>
      <div v-else-if="!stockBars.length" class="stock-chart-message">该股票暂无可用日 K 数据。</div>
      <div v-else ref="stockChartEl" class="stock-chart-canvas"></div>
    </section>
  </div>
</template>
