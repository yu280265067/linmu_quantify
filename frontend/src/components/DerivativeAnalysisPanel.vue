<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import axios from 'axios'

const STORAGE_KEY = 'market-lens-derivative-analysis-editorial-v1'
const todayLabel = () => {
  const date = new Date()
  return `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日`
}
const defaults = () => ({
  title: 'A股复盘 · 衍生品维度深度观察', reportDate: todayLabel(), headline: '', summary: '', coreJudgement: '',
  basis1000: '', basis300: '', ifBrokerNet: '', ifCiticNet: '', institutionAction: '',
  analysis: '', futureOutlook: '', conclusion: '', riskNote: '',
})
function readEditorial() {
  try { return { ...defaults(), ...(JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null') ?? {}) } }
  catch { return defaults() }
}

const editorial = ref(readEditorial())
const loading = ref(false)
const errors = ref([])
const dataByIndex = ref({ io300: { pcr: [], volatility: [] }, io1000: { pcr: [], volatility: [] } })
const savedLabel = ref('自动保存到本地浏览器')
const fmt = (value, digits = 2) => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toFixed(digits)
const signed = (value, digits = 2) => `${Number(value) > 0 ? '+' : ''}${Number(value).toFixed(digits)}`
const latest = rows => rows.at(-1) ?? null
function dailyChange(rows, field, multiplier = 1) {
  if (rows.length < 2) return null
  const current = Number(rows.at(-1)?.[field]) * multiplier
  const previous = Number(rows.at(-2)?.[field]) * multiplier
  if (!Number.isFinite(current) || !Number.isFinite(previous) || previous === 0) return null
  const delta = current - previous
  return { delta, percent: delta / Math.abs(previous) * 100 }
}
const changeText = (rows, field, multiplier = 1) => {
  const result = dailyChange(rows, field, multiplier)
  return result ? `${signed(result.delta, 2)}（${signed(result.percent, 2)}%）` : '暂无日变化'
}
const indexCards = computed(() => [
  { key: 'io1000', name: '中证1000（IM）', tone: 'im', basis: editorial.value.basis1000 },
  { key: 'io300', name: '沪深300（IF）', tone: 'if', basis: editorial.value.basis300 },
].map(index => {
  const data = dataByIndex.value[index.key]
  const pcr = latest(data.pcr)
  const vol = latest(data.volatility)
  const rows = [
    { key: 'underlying', label: '标的收盘', value: pcr ? fmt(pcr.close) : '—', change: pcr?.date ? `交易日 ${pcr.date}` : '暂无数据' },
    { key: 'vix', label: '隐含波动率（VIX）', value: vol ? fmt(vol.vix) : '—', change: changeText(data.volatility, 'vix') },
    { key: 'skew', label: 'Skew 偏度指数（×100）', value: vol ? fmt(Number(vol.rr_25) * 100) : '—', change: changeText(data.volatility, 'rr_25', 100) },
    { key: 'basis', label: '期现基差', value: index.basis || '点击填写', change: '手动录入' },
    { key: 'volume-pcr', label: '成交量 PCR', value: pcr ? fmt(pcr.volume_pcr, 2) : '—', change: changeText(data.pcr, 'volume_pcr') },
    { key: 'oi-pcr', label: '持仓量 PCR', value: pcr ? fmt(pcr.oi_pcr, 2) : '—', change: changeText(data.pcr, 'oi_pcr') },
  ]
  return { ...index, rows }
}))

let saveTimer
function saveEditorial() {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(editorial.value))
    savedLabel.value = '已保存到本地浏览器'
    clearTimeout(saveTimer)
    saveTimer = window.setTimeout(() => { savedLabel.value = '自动保存到本地浏览器' }, 1800)
  } catch { savedLabel.value = '本地保存失败' }
}
watch(editorial, saveEditorial, { deep: true })

async function loadData() {
  if (loading.value) return
  loading.value = true
  errors.value = []
  const requests = [
    ['io300 PCR', '/api/pcr/mo300', 'io300', 'pcr'], ['io300 波动率', '/api/volatility/io300', 'io300', 'volatility'],
    ['io1000 PCR', '/api/pcr/mo1000', 'io1000', 'pcr'], ['io1000 波动率', '/api/volatility/io1000', 'io1000', 'volatility'],
  ]
  const results = await Promise.allSettled(requests.map(([, url]) => axios.get(url)))
  results.forEach((result, index) => {
    const [name, , key, type] = requests[index]
    if (result.status === 'fulfilled') dataByIndex.value[key][type] = result.value.data.data ?? []
    else errors.value.push(`${name}：${result.reason.response?.data?.detail || result.reason.message || '读取失败'}`)
  })
  loading.value = false
}

onMounted(loadData)
</script>

<template>
  <section class="derivative-analysis-view">
    <section class="daily-editorial-heading">
      <div class="daily-title-line">
        <input v-model="editorial.title" class="daily-title-input" aria-label="衍生品看板标题" placeholder="填写看板标题">
        <label class="daily-date-editor"><span>数据日报 ·</span><input v-model="editorial.reportDate" aria-label="报告日期" placeholder="填写日期"></label>
      </div>
      <div class="daily-headline-row">
        <div class="daily-headline-copy"><textarea v-model="editorial.headline" class="daily-headline-input" rows="1" placeholder="填写醒目的衍生品市场判断"></textarea><textarea v-model="editorial.summary" class="daily-summary-input" rows="2" placeholder="填写衍生品市场摘要"></textarea></div>
        <label class="daily-judgement-box"><span>衍生品核心判断</span><textarea v-model="editorial.coreJudgement" rows="2" placeholder="填写核心判断"></textarea></label>
      </div>
      <p class="daily-save-status">{{ savedLabel }}</p>
    </section>

    <div v-if="errors.length" class="error-banner">部分衍生品数据读取失败：{{ errors.join('；') }}</div>
    <section class="derivative-index-grid">
      <article v-for="index in indexCards" :key="index.key" class="panel derivative-index-card" :class="`derivative-${index.tone}`">
        <header><strong>{{ index.name }}</strong><span>{{ latest(dataByIndex[index.key].pcr)?.date || latest(dataByIndex[index.key].volatility)?.date || (loading ? '读取中…' : '暂无数据') }}</span></header>
        <div class="derivative-metric-list">
          <div v-for="row in index.rows" :key="row.key" class="derivative-metric-row">
            <span>{{ row.label }}</span>
            <template v-if="row.key === 'basis'"><input v-model="editorial[index.key === 'io1000' ? 'basis1000' : 'basis300']" class="derivative-basis-input" placeholder="手动填写"></template>
            <strong v-else>{{ row.value }}</strong>
            <small v-if="row.key !== 'basis'">{{ row.change }}</small>
          </div>
        </div>
      </article>
    </section>

    <section class="derivative-position-strip">
      <label><span>IF 期货净空单（券商累计）</span><input v-model="editorial.ifBrokerNet" placeholder="手动填写"></label>
      <label><span>IF 净空单（中信期货）</span><input v-model="editorial.ifCiticNet" placeholder="手动填写"></label>
      <label><span>机构资金动作</span><input v-model="editorial.institutionAction" placeholder="手动填写"></label>
    </section>

    <section class="panel daily-conclusion-panel derivative-deep-dive">
      <div class="panel-heading"><div><h2>衍生品深度推演</h2><p>观点、推演与结论由你填写，并自动保存到本地浏览器。</p></div><button class="refresh" @click="loadData" :disabled="loading"><span :class="{ spinning: loading }">↻</span>{{ loading ? '读取中…' : '刷新指标' }}</button></div>
      <textarea v-model="editorial.analysis" class="daily-conclusion-lead" rows="8" placeholder="结合中证1000与沪深300的 VIX、基差、PCR 及持仓变化，填写衍生品维度分析"></textarea>
      <label class="daily-analysis-text-block derivative-outlook"><strong>未来核心观察点</strong><textarea v-model="editorial.futureOutlook" rows="4" placeholder="填写未来事件、期权波动率、基差和资金仓位的跟踪要点"></textarea></label>
      <label class="daily-analysis-text-block"><strong>总结论</strong><textarea v-model="editorial.conclusion" rows="4" placeholder="填写衍生品维度的总结结论"></textarea></label>
      <label class="daily-analysis-text-block daily-risk-block"><strong>风险提示</strong><textarea v-model="editorial.riskNote" rows="2" placeholder="填写风险提示与免责声明"></textarea></label>
    </section>
    <footer class="page-footer"><span>MarketLens <b>·</b> 当日分析 · 衍生品维度</span><span>VIX / PCR 来自现有接口 · 基差与仓位数据手动填写</span></footer>
  </section>
</template>
