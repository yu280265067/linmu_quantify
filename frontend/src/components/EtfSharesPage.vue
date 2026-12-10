<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import * as echarts from 'echarts'

const catalog = ref([])
const selectedCode = ref('510300')
const selectedCodes = ref([])
const rows = ref([])
const loading = ref(false)
const syncing = ref(false)
const error = ref('')
const notice = ref('')
const syncStatus = ref(null)
const syncIssues = ref([])
const loadingIssues = ref(false)
const deletingIssueKey = ref('')
const chartRows = ref({})
const chartsLoading = ref(false)
const startDate = ref(defaultStartDate())
const endDate = ref(today())
const chartElements = new Map()
const charts = new Map()
let resizeObserver
let statusTimer

function today() {
  const date = new Date()
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
}

function defaultStartDate() {
  return '2024-01-01'
}

const selectedEtf = computed(() => catalog.value.find(item => item.fund_code === selectedCode.value))
const selectedEtfs = computed(() => catalog.value.filter(item => selectedCodes.value.includes(item.fund_code)))
const latest = computed(() => rows.value.at(-1))
const previous = computed(() => rows.value.at(-2))
const dailyDelta = computed(() => latest.value && previous.value ? Number(latest.value.shares) - Number(previous.value.shares) : null)
const dailyPercent = computed(() => dailyDelta.value == null || !Number(previous.value.shares) ? null : dailyDelta.value / Number(previous.value.shares) * 100)
const displayRows = computed(() => [...rows.value].reverse())
const formatShares = value => value == null ? '—' : new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(Number(value))
const formatYi = value => value == null ? '—' : `${(Number(value) / 1e8).toFixed(2)} 亿份`
const signed = (value, digits = 2) => `${value > 0 ? '+' : ''}${Number(value).toFixed(digits)}`

async function loadCatalog() {
  try {
    const { data } = await axios.get('/api/etf/shares/catalog')
    catalog.value = data.items ?? []
    selectedCodes.value = catalog.value.map(item => item.fund_code)
    if (!catalog.value.some(item => item.fund_code === selectedCode.value) && catalog.value.length) {
      selectedCode.value = catalog.value[0].fund_code
    }
  } catch (err) {
    error.value = err.response?.data?.detail || '读取 ETF 清单失败。'
  }
}

async function loadHistory() {
  if (!selectedCode.value) return
  loading.value = true
  error.value = ''
  try {
    const { data } = await axios.get('/api/etf/shares/history', {
      params: {
        fund_code: selectedCode.value,
        start_date: startDate.value || undefined,
        end_date: endDate.value || undefined,
      },
    })
    rows.value = data.data ?? []
  } catch (err) {
    error.value = err.response?.data?.detail || '读取 ETF 份额历史失败。'
  } finally {
    loading.value = false
  }
}

async function loadChartHistories() {
  if (!selectedCodes.value.length) {
    chartRows.value = {}
    disposeUnusedCharts([])
    return
  }
  error.value = ''
  chartsLoading.value = true
  try {
    const params = new URLSearchParams()
    selectedCodes.value.forEach(code => params.append('fund_codes', code))
    if (startDate.value) params.append('start_date', startDate.value)
    if (endDate.value) params.append('end_date', endDate.value)
    const { data } = await axios.get('/api/etf/shares/history/batch', { params })
    chartRows.value = data.data ?? {}
    await nextTick()
    renderCharts()
  } catch (err) {
    error.value = err.response?.data?.detail || '读取 ETF 份额图表数据失败。'
  } finally {
    chartsLoading.value = false
  }
}

async function refreshData() {
  await Promise.all([loadHistory(), loadChartHistories()])
}

function setChartElement(code, element) {
  if (element) {
    chartElements.set(code, element)
    resizeObserver?.observe(element)
  } else {
    chartElements.delete(code)
    charts.get(code)?.dispose()
    charts.delete(code)
  }
}

function disposeUnusedCharts(activeCodes) {
  for (const [code, instance] of charts) {
    if (!activeCodes.includes(code)) {
      instance.dispose()
      charts.delete(code)
    }
  }
}

async function loadSyncIssues() {
  loadingIssues.value = true
  try {
    const { data } = await axios.get('/api/etf/shares/sync/issues', { params: { status: 'pending' } })
    syncIssues.value = data.items ?? []
  } catch (err) {
    error.value = err.response?.data?.detail || '读取同步失败清单失败。'
  } finally {
    loadingIssues.value = false
  }
}

async function deleteIssue(issue) {
  const key = `${issue.trade_date}-${issue.exchange}-${issue.fund_code}`
  if (!window.confirm(`删除 ${issue.trade_date} ${issue.fund_code} 的待补记录？这不会删除已入库的份额数据。`)) return
  deletingIssueKey.value = key
  try {
    await axios.delete('/api/etf/shares/sync/issues', {
      params: { trade_date: issue.trade_date, exchange: issue.exchange, fund_code: issue.fund_code },
    })
    syncIssues.value = syncIssues.value.filter(item => `${item.trade_date}-${item.exchange}-${item.fund_code}` !== key)
    notice.value = `已删除 ${issue.trade_date} ${issue.fund_code} 的待补记录。`
  } catch (err) {
    error.value = err.response?.data?.detail || '删除待补数据记录失败。'
  } finally {
    deletingIssueKey.value = ''
  }
}

async function retryIssue(issue) {
  selectedCode.value = issue.fund_code
  selectedCodes.value = [issue.fund_code]
  startDate.value = issue.trade_date
  endDate.value = issue.trade_date
  await nextTick()
  await syncHistory()
}

async function pollSyncStatus() {
  try {
    const { data } = await axios.get('/api/etf/shares/sync/status')
    syncStatus.value = data
    syncing.value = data.running
    if (!data.running) {
      clearInterval(statusTimer)
      statusTimer = undefined
      if (data.phase === 'complete' || data.phase === 'partial') {
        notice.value = data.message
        await loadSyncIssues()
        await Promise.all([loadHistory(), loadChartHistories()])
      } else if (data.phase === 'error') {
        error.value = data.message
      }
    }
  } catch (err) {
    error.value = err.response?.data?.detail || '读取同步进度失败。'
  }
}

async function syncHistory() {
  if (!selectedCodes.value.length) {
    error.value = '请至少勾选一个 ETF。'
    return
  }
  if (startDate.value > endDate.value) {
    error.value = '开始日期不能晚于结束日期。'
    return
  }
  error.value = ''
  notice.value = ''
  syncing.value = true
  syncStatus.value = { running: true, phase: 'queued', message: '正在提交同步任务…', completed: 0, total: 0 }
  try {
    await axios.post('/api/etf/shares/sync', {
      start_date: startDate.value,
      end_date: endDate.value,
      fund_codes: selectedCodes.value,
    })
    await pollSyncStatus()
    if (syncing.value) statusTimer = window.setInterval(pollSyncStatus, 1500)
  } catch (err) {
    syncing.value = false
    error.value = err.response?.data?.detail || '提交 ETF 份额同步失败。'
  }
}

function toggleCode(code) {
  selectedCodes.value = selectedCodes.value.includes(code)
    ? selectedCodes.value.filter(item => item !== code)
    : [...selectedCodes.value, code]
}

function renderCharts() {
  const activeCodes = selectedCodes.value
  disposeUnusedCharts(activeCodes)
  for (const code of activeCodes) {
    const element = chartElements.get(code)
    const rows = chartRows.value[code] ?? []
    if (!element || !rows.length) {
      charts.get(code)?.clear()
      continue
    }
    let chart = charts.get(code)
    if (!chart) {
      chart = echarts.init(element)
      charts.set(code, chart)
    }
    chart.setOption({
    animationDuration: 350,
    color: ['#2563eb'],
    tooltip: {
      trigger: 'axis',
      backgroundColor: '#172033',
      borderWidth: 0,
      textStyle: { color: '#fff' },
      formatter: params => {
        const row = rows[params?.[0]?.dataIndex]
        return row ? `${row.trade_date}<br/>基金份额：${formatShares(row.shares)} 份` : ''
      },
    },
    grid: { left: 74, right: 32, top: 42, bottom: 58 },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: rows.map(row => row.trade_date),
      axisLine: { lineStyle: { color: '#dbe2ea' } },
      axisLabel: { color: '#8995a5', formatter: value => value.slice(5) },
    },
    yAxis: {
      type: 'value',
      scale: true,
      name: '亿份',
      nameTextStyle: { color: '#64748b' },
      axisLabel: { color: '#8995a5', formatter: value => (Number(value) / 1e8).toFixed(0) },
      splitLine: { lineStyle: { color: '#f1f5f9' } },
    },
    dataZoom: [
      { type: 'inside', start: 0, end: 100 },
      { type: 'slider', start: 0, end: 100, height: 16, bottom: 5, borderColor: 'transparent', backgroundColor: '#f1f5f9', fillerColor: '#dbeafe', handleStyle: { color: '#2563eb' } },
    ],
    series: [{
      name: 'ETF 份额',
      type: 'line',
      showSymbol: false,
      smooth: false,
      lineStyle: { width: 2.5 },
      areaStyle: { opacity: 0.08 },
      data: rows.map(row => row.shares),
    }],
    }, true)
    requestAnimationFrame(() => chart.resize())
  }
}

watch([selectedCode, startDate, endDate], loadHistory)
watch([selectedCodes, startDate, endDate], loadChartHistories, { deep: true })

onMounted(async () => {
  resizeObserver = new ResizeObserver(() => charts.forEach(chart => chart.resize()))
  await loadCatalog()
  await loadSyncIssues()
  await loadHistory()
  await pollSyncStatus()
  if (syncing.value) statusTimer = window.setInterval(pollSyncStatus, 1500)
})

onBeforeUnmount(() => {
  clearInterval(statusTimer)
  resizeObserver?.disconnect()
  charts.forEach(chart => chart.dispose())
  charts.clear()
})
</script>

<template>
  <main class="dashboard etf-page">
    <header class="topbar"><span class="section-name">ETF份额</span><span class="live"><i></i>上交所 / 深交所</span></header>
    <section class="intro">
      <div><p class="eyebrow">基金数据 · 份额变化</p><h1>宽基 ETF 份额</h1><p class="subtitle">查看 ETF 每日基金份额变化，数据按交易所口径统一为“份”。</p></div>
      <button class="refresh" @click="refreshData" :disabled="loading || chartsLoading"><span :class="{ spinning: loading || chartsLoading }">↻</span> 刷新图表</button>
    </section>

    <div v-if="error" class="error-banner">{{ error }} <button @click="error = ''; loadHistory()">重试</button></div>
    <div v-if="notice" class="etf-notice" role="status">{{ notice }}</div>
    <section class="panel etf-controls">
      <div class="panel-heading"><div><h2>同步与筛选</h2><p>上交所按日期逐日获取；深交所按不超过 6 个月的区间批量获取。</p></div><span class="count-tag">AkShare {{ syncStatus?.running ? '同步中' : '数据接口' }}</span></div>
      <div class="etf-filter-row">
        <label>详细数据 ETF
          <select v-model="selectedCode">
            <option v-for="item in catalog" :key="item.fund_code" :value="item.fund_code">{{ item.fund_code }} · {{ item.fund_name }}</option>
          </select>
        </label>
        <label>开始日期<input v-model="startDate" type="date"></label>
        <label>结束日期<input v-model="endDate" type="date"></label>
        <button class="refresh etf-sync-button" @click="syncHistory" :disabled="syncing || !selectedCodes.length">{{ syncing ? '同步中…' : '同步所选 ETF' }}</button>
      </div>
      <div class="etf-code-picker"><span>同步清单</span><button v-for="item in catalog" :key="item.fund_code" type="button" :class="{ selected: selectedCodes.includes(item.fund_code) }" @click="toggleCode(item.fund_code)">{{ item.fund_code }}</button></div>
      <div v-if="syncStatus" class="etf-sync-status" :class="{ 'is-running': syncing }">
        <div class="etf-progress-track"><span :style="{ width: syncStatus.total ? `${Math.min(100, syncStatus.completed / syncStatus.total * 100)}%` : syncing ? '6%' : '0%' }"></span></div>
        <span>{{ syncStatus.message }}</span>
        <small v-if="syncing && syncStatus.total">{{ syncStatus.completed }} / {{ syncStatus.total }} 请求</small>
      </div>
    </section>

    <section class="panel etf-issues-panel">
      <div class="panel-heading"><div><h2>待补数据清单</h2><p>接口请求异常会按交易日、交易所和 ETF 代码记录；成功补入份额后自动标记解决。</p></div><span class="count-tag">{{ loadingIssues ? '读取中…' : `${syncIssues.length} 条待处理` }}</span></div>
      <div class="table-scroll"><table><thead><tr><th>交易日期</th><th>ETF</th><th>交易所</th><th>错误类型</th><th>尝试次数</th><th>最近尝试</th><th>错误信息</th><th>操作</th></tr></thead><tbody>
        <tr v-if="loadingIssues"><td colspan="8" class="empty">正在读取失败清单…</td></tr>
        <tr v-else-if="!syncIssues.length"><td colspan="8" class="empty">当前没有待补数据。请求失败时会自动记录在这里。</td></tr>
        <tr v-for="issue in syncIssues" :key="`${issue.trade_date}-${issue.exchange}-${issue.fund_code}`"><td class="date-cell">{{ issue.trade_date }}</td><td>{{ issue.fund_code }} · {{ issue.fund_name || '' }}</td><td>{{ issue.exchange }}</td><td>{{ issue.failure_type }}</td><td>{{ issue.attempt_count }}</td><td>{{ issue.last_attempt_at }}</td><td class="etf-issue-error" :title="issue.error_message">{{ issue.error_message }}</td><td><div class="etf-issue-actions"><button class="etf-issue-retry" :disabled="syncing" @click="retryIssue(issue)">定位并补数</button><button class="etf-issue-delete" :disabled="syncing || deletingIssueKey === `${issue.trade_date}-${issue.exchange}-${issue.fund_code}`" @click="deleteIssue(issue)">{{ deletingIssueKey === `${issue.trade_date}-${issue.exchange}-${issue.fund_code}` ? '删除中…' : '删除' }}</button></div></td></tr>
      </tbody></table></div>
    </section>

    <section class="etf-metrics">
      <article class="metric-card"><div class="metric-label"><span class="metric-icon blue">▤</span>最新基金份额</div><strong>{{ formatYi(latest?.shares) }}</strong><small>{{ selectedEtf?.fund_name || selectedCode }} · {{ latest?.trade_date || '尚无已入库记录' }}</small></article>
      <article class="metric-card"><div class="metric-label"><span class="metric-icon amber">↕</span>较上一交易日变化</div><strong :class="dailyDelta > 0 ? 'etf-positive' : dailyDelta < 0 ? 'etf-negative' : ''">{{ dailyDelta == null ? '—' : `${signed(dailyDelta / 1e8)} 亿份` }}</strong><small>{{ dailyPercent == null ? '至少同步两个交易日后显示' : `份额变化 ${signed(dailyPercent)}%` }}</small></article>
      <article class="metric-card"><div class="metric-label"><span class="metric-icon violet">◷</span>当前区间记录</div><strong>{{ rows.length.toLocaleString() }}</strong><small>{{ startDate || '起始日期不限' }} 至 {{ endDate || '最新' }}</small></article>
    </section>

    <section class="etf-chart-gallery">
      <article v-for="item in selectedEtfs" :key="item.fund_code" class="panel etf-chart-card">
        <div class="panel-heading"><div><h2>{{ item.fund_name }} 份额走势</h2><p>{{ item.fund_code }} · 纵轴以亿份展示 · 悬停查看精确份额</p></div><span class="range-tag">{{ (chartRows[item.fund_code] || []).length }} 个交易日</span></div>
        <div v-if="chartsLoading && !chartRows[item.fund_code]?.length" class="etf-chart-empty">正在读取份额数据…</div>
        <div v-else-if="!chartRows[item.fund_code]?.length" class="etf-chart-empty">所选日期区间暂无记录</div>
        <div v-else :ref="element => setChartElement(item.fund_code, element)" class="etf-share-chart"></div>
      </article>
      <div v-if="!selectedEtfs.length" class="panel etf-chart-empty">请在上方“同步清单”中至少选择一只 ETF，折线图会在这里按每行两张展示。</div>
    </section>

    <section class="panel etf-table-panel">
      <div class="panel-heading"><div><h2>份额明细</h2><p>显示所选 ETF 在当前日期区间内的记录</p></div><span class="count-tag">共 {{ rows.length }} 条</span></div>
      <div class="table-scroll"><table><thead><tr><th>交易日期</th><th>基金代码</th><th>基金名称</th><th>交易所</th><th>基金份额</th><th>来源</th><th>创建时间</th><th>更新时间</th></tr></thead><tbody>
        <tr v-if="loading"><td colspan="8" class="empty">正在读取数据…</td></tr>
        <tr v-else-if="!displayRows.length"><td colspan="8" class="empty">暂无数据，请先同步 ETF 份额。</td></tr>
        <tr v-for="row in displayRows" :key="`${row.trade_date}-${row.fund_code}`"><td class="date-cell">{{ row.trade_date }}</td><td>{{ row.fund_code }}</td><td>{{ row.fund_name }}</td><td>{{ row.exchange }}</td><td>{{ formatShares(row.shares) }}</td><td>{{ row.data_source }}</td><td>{{ row.create_at }}</td><td>{{ row.update_at }}</td></tr>
      </tbody></table></div>
    </section>
    <footer class="page-footer"><span>MarketLens <b>·</b> ETF份额</span><span>份额单位：份 · 数据源：AkShare / 上交所 / 深交所</span></footer>
  </main>
</template>
