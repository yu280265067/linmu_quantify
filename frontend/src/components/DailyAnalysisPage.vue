<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import DerivativeAnalysisPanel from './DerivativeAnalysisPanel.vue'

const STORAGE_KEY = 'market-lens-daily-analysis-editorial-v1'
const activeView = ref('spot')
const todayLabel = () => {
  const today = new Date()
  return `${today.getFullYear()}年${today.getMonth() + 1}月${today.getDate()}日`
}
const createEditorial = () => ({
  title: 'A股复盘 · 现货维度观察', reportDate: todayLabel(), headline: '', summary: '', coreJudgement: '',
  metrics: [
    { label: '整体成交额', value: '', note: '' }, { label: '较前日', value: '', note: '' },
    { label: '涨停 / 跌停', value: '', note: '' }, { label: '上涨家数占比', value: '', note: '' },
  ],
  conclusion: '', structureAnalysis: '', rhythmAnalysis: '', riskNote: '', morningValues: {},
})
function readEditorial() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null')
    if (!saved || typeof saved !== 'object') return createEditorial()
    const initial = createEditorial()
    return { ...initial, ...saved, metrics: initial.metrics.map((item, index) => ({ ...item, ...(saved.metrics?.[index] ?? {}) })), morningValues: saved.morningValues ?? {} }
  } catch {
    return createEditorial()
  }
}

const editorial = ref(readEditorial())
const loading = ref(false)
const errors = ref([])
const marketData = ref(null)
const savedLabel = ref('自动保存到本地浏览器')
let refreshTimer
let saveLabelTimer

const fmt = (value, digits = 2) => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toFixed(digits)
const compact = value => value == null || !Number.isFinite(Number(value)) ? '—' : new Intl.NumberFormat('zh-CN', { notation: 'compact', maximumFractionDigits: 3 }).format(Number(value))
const signed = (value, digits = 2) => value == null ? '—' : `${value > 0 ? '+' : ''}${Number(value).toFixed(digits)}`
const compactInteger = value => value == null || !Number.isFinite(Number(value)) ? '—' : new Intl.NumberFormat('zh-CN', { notation: 'compact', maximumFractionDigits: 0 }).format(Number(value))
const signedCompact = value => value == null ? '—' : `${Number(value) > 0 ? '+' : ''}${compactInteger(value)}`
const share = (value, total) => value == null || !total ? '—' : `${(Number(value) / Number(total) * 100).toFixed(2)}%`
const pair = (first, second) => `${compact(first)} / ${compact(second)}`

const closeRows = computed(() => {
  const data = marketData.value
  if (!data) return []
  const up = data.directional?.up ?? {}
  const down = data.directional?.down ?? {}
  const flat = data.directional?.flat ?? {}
  return [
    { key: 'limit-pair', metric: '涨停 / 跌停', close: pair(data.limit_up_count, data.limit_down_count), note: '家' },
    { key: 'up-down-count', metric: '上涨 / 下跌家数', close: pair(data.up_count, data.down_count), closeParts: [{ value: compact(data.up_count), tone: 'market-up-text' }, { value: ' / ' }, { value: compact(data.down_count), tone: 'market-down-text' }], note: `平盘 ${compact(data.flat_count)} 家` },
    { key: 'up-count-ratio', metric: '上涨家数占比', close: share(up.count, data.total_count), note: `全市场统计 ${compact(data.total_count)} 家` },
    { key: 'up-volume-ratio', metric: '上涨成交量占比', close: share(up.volume, data.total_volume_hand), note: `上涨 ${compact(up.volume)} 手 / 下跌 ${compact(down.volume)} 手` },
    { key: 'up-amount-ratio', metric: '上涨成交额占比', close: share(up.amount, data.total_amount), note: `上涨 ${compact(up.amount)} 元 / 下跌 ${compact(down.amount)} 元` },
    { key: 'arms-volume', metric: '成交量 TRIN', close: fmt(data.arms_index?.volume, 4), note: '基于上涨/下跌成交量与家数' },
    { key: 'arms-amount', metric: '成交额 TRIN', close: fmt(data.arms_index?.amount, 4), note: '基于上涨/下跌成交额与家数' },
    { key: 'total-amount', metric: '整体成交额', close: `${compact(data.total_amount)} 元`, note: '全市场成交额' },
    { key: 'amount-change', metric: '成交额较前日变化', close: data.amount_change_pct == null ? '—' : `${signed(data.amount_change_pct)}%（${signedCompact(Number(data.total_amount) - Number(data.previous_total_amount))} 元）`, trendTone: Number(data.amount_change_pct) > 0 ? 'market-up-text' : Number(data.amount_change_pct) < 0 ? 'market-down-text' : '', note: '正值表示放量，负值表示缩量' },
    { key: 'total-volume', metric: '整体成交量', close: `${compact(data.total_volume_hand)} 手`, note: '全市场成交量（单位：手）' },
    { key: 'volume-change', metric: '成交量较前日变化', close: data.volume_change_pct == null ? '—' : `${signed(data.volume_change_pct)}%（${signedCompact(data.volume_change_delta_hand)} 手）`, trendTone: Number(data.volume_change_pct) > 0 ? 'market-up-text' : Number(data.volume_change_pct) < 0 ? 'market-down-text' : '', note: '按 sh880005 日 K 计算，百手已换算为手（×100）' },
    { key: 'flat-count', metric: '平盘 / 停牌未统计', close: pair(flat.count, data.suspended_count), note: '家' },
  ]
})

function saveEditorial() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(editorial.value))
    savedLabel.value = '已保存到本地浏览器'
    clearTimeout(saveLabelTimer)
    saveLabelTimer = window.setTimeout(() => { savedLabel.value = '自动保存到本地浏览器' }, 1800)
  } catch {
    savedLabel.value = '本地保存失败'
  }
}
watch(editorial, saveEditorial, { deep: true })

async function loadData() {
  if (loading.value) return
  loading.value = true
  errors.value = []
  try {
    const { data } = await axios.get('/api/market/breadth')
    marketData.value = data
  } catch (error) {
    errors.value = [error.response?.data?.detail || error.message || '读取盘中实时行情失败']
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  loadData()
  refreshTimer = window.setInterval(loadData, 60_000)
})
onBeforeUnmount(() => {
  clearInterval(refreshTimer)
  clearTimeout(saveLabelTimer)
})
</script>

<template>
  <main class="dashboard daily-analysis-page">
    <header class="topbar">
      <div class="daily-analysis-nav">
        <span class="section-name">当日分析</span>
        <div class="daily-analysis-tabs" role="tablist" aria-label="分析维度">
          <button role="tab" :aria-selected="activeView === 'spot'" :class="{ active: activeView === 'spot' }" @click="activeView = 'spot'">现货维度</button>
          <button role="tab" :aria-selected="activeView === 'derivative'" :class="{ active: activeView === 'derivative' }" @click="activeView = 'derivative'">衍生品维度</button>
        </div>
      </div>
      <span class="live"><i></i>行情复盘看板</span>
    </header>

    <template v-if="activeView === 'spot'">
      <section class="daily-editorial-heading">
        <div class="daily-title-line">
          <input v-model="editorial.title" class="daily-title-input" aria-label="看板标题" placeholder="填写看板标题">
          <label class="daily-date-editor"><span>数据日报 ·</span><input v-model="editorial.reportDate" aria-label="报告日期" placeholder="填写日期"></label>
        </div>
        <div class="daily-headline-row">
          <div class="daily-headline-copy">
            <textarea v-model="editorial.headline" class="daily-headline-input" rows="1" aria-label="核心标题" placeholder="填写醒目的市场判断标题"></textarea>
            <textarea v-model="editorial.summary" class="daily-summary-input" rows="2" aria-label="市场摘要" placeholder="填写简短的市场摘要与关键数字"></textarea>
          </div>
          <label class="daily-judgement-box"><span>核心判断</span><textarea v-model="editorial.coreJudgement" rows="2" aria-label="核心判断内容" placeholder="填写核心判断"></textarea></label>
        </div>
        <p class="daily-save-status">{{ savedLabel }}</p>
      </section>

      <section class="daily-editorial-metrics" aria-label="重点数据指标">
        <label v-for="(metric, index) in editorial.metrics" :key="index" class="daily-editorial-metric">
          <input v-model="metric.label" aria-label="指标名称" placeholder="指标名称">
          <input v-model="metric.value" class="daily-editorial-metric-value" aria-label="指标数据" placeholder="点击填写数据">
          <input v-model="metric.note" class="daily-editorial-metric-note" aria-label="指标说明" placeholder="补充说明（可选）">
        </label>
      </section>

      <section class="panel daily-analysis-panel daily-close-panel">
        <div class="panel-heading"><div><h2>数据对比：收盘 vs 上午收盘</h2><p>收盘列使用盘中实时页面相同的 eltdx 行情接口；上午收盘列可手动填写并自动保存。</p></div><button class="refresh" @click="loadData" :disabled="loading"><span :class="{ spinning: loading }">↻</span> {{ loading ? '更新中…' : '刷新行情' }}</button></div>
        <div v-if="errors.length" class="error-banner daily-analysis-error">部分数据读取失败：{{ errors.join('；') }}</div>
        <div class="daily-analysis-table-wrap">
          <table class="daily-analysis-table daily-comparison-table">
            <thead><tr><th>核心指标</th><th>收盘数据</th><th>上午收盘</th></tr></thead>
            <tbody>
              <tr v-if="loading && !marketData"><td colspan="3" class="daily-analysis-empty">正在加载 eltdx 盘中实时数据…</td></tr>
              <tr v-else-if="!closeRows.length"><td colspan="3" class="daily-analysis-empty">暂无盘中实时数据</td></tr>
              <tr v-for="row in closeRows" :key="row.key">
                <td><strong>{{ row.metric }}</strong></td>
                <td class="daily-close-value" :class="{ 'daily-value-highlight': ['up-count-ratio', 'up-volume-ratio', 'up-amount-ratio'].includes(row.key), [row.trendTone]: Boolean(row.trendTone) }" :title="row.note">
                  <template v-if="row.closeParts"><span v-for="(part, partIndex) in row.closeParts" :key="partIndex" :class="part.tone">{{ part.value }}</span></template>
                  <span v-else>{{ row.close }}</span>
                </td>
                <td><input v-model="editorial.morningValues[row.key]" class="daily-morning-input" :aria-label="`${row.metric}上午收盘`" placeholder="手动填写"></td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="daily-table-asof" v-if="marketData">eltdx 行情快照：{{ new Date(marketData.as_of).toLocaleString('zh-CN', { hour12: false }) }} · 接口耗时 {{ fmt(marketData.elapsed_seconds, 3) }} 秒</p>
      </section>

      <section class="panel daily-conclusion-panel">
        <div class="panel-heading"><div><h2>核心结论</h2><p>以下内容由你手动编辑，自动保存在当前浏览器。</p></div></div>
        <textarea v-model="editorial.conclusion" class="daily-conclusion-lead" rows="3" placeholder="填写当日市场核心结论"></textarea>
        <label class="daily-analysis-text-block"><strong>从市场广度与资金结构来看</strong><textarea v-model="editorial.structureAnalysis" rows="3" placeholder="填写上涨家数、成交额占比、大小盘表现等分析"></textarea></label>
        <label class="daily-analysis-text-block"><strong>盘面节奏变化</strong><textarea v-model="editorial.rhythmAnalysis" rows="3" placeholder="填写上午与收盘的对比、资金节奏及情绪变化"></textarea></label>
        <label class="daily-analysis-text-block daily-risk-block"><strong>风险提示</strong><textarea v-model="editorial.riskNote" rows="2" placeholder="填写风险提示与免责声明"></textarea></label>
      </section>
      <footer class="page-footer"><span>MarketLens <b>·</b> 当日分析 · 现货维度</span><span>手动编辑内容保存在当前浏览器 · 行情数据每分钟刷新</span></footer>
    </template>
    <DerivativeAnalysisPanel v-else />
  </main>
</template>
