<script setup>
import { computed, reactive } from 'vue'
import axios from 'axios'
import VolatilityChart from './VolatilityChart.vue'

const indexes = [
  { key: 'io300', name: '沪深300', endpoint: '/api/volatility/io300', exportUrl: '/api/volatility/io300/vix.csv' },
  { key: 'io1000', name: '中证1000', endpoint: '/api/volatility/io1000', exportUrl: '/api/volatility/io1000/vix.csv' },
]
const dataByIndex = reactive(Object.fromEntries(indexes.map(index => [index.key, {
  rows: [],
  loading: false,
  error: '',
  vixDisplayMultiplier: 1,
}])))
const loading = computed(() => indexes.some(index => dataByIndex[index.key].loading))

const number = (value, digits) => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toFixed(digits)
const asPercent = (value, multiplier) => value == null ? null : Number(value) * multiplier
const latest = key => dataByIndex[key].rows.at(-1)
const dailyChange = (key, field, multiplier = 1) => {
  const rows = dataByIndex[key].rows
  if (rows.length < 2) return null
  const currentValue = rows.at(-1)?.[field]
  const previousValue = rows.at(-2)?.[field]
  if (currentValue == null || previousValue == null) return null
  const current = Number(currentValue) * multiplier
  const previous = Number(previousValue) * multiplier
  if (!Number.isFinite(current) || !Number.isFinite(previous) || previous === 0) return null
  const delta = current - previous
  return { delta, percent: delta / Math.abs(previous) * 100 }
}
const signedNumber = (value, digits) => `${value > 0 ? '+' : ''}${Number(value).toFixed(digits)}`
const changeTone = value => value > 0 ? 'metric-up' : value < 0 ? 'metric-down' : 'metric-flat'

async function loadIndex(index) {
  const state = dataByIndex[index.key]
  state.loading = true
  state.error = ''
  try {
    const { data } = await axios.get(index.endpoint)
    state.rows = data.data ?? []
    state.vixDisplayMultiplier = Number(data.vix_display_multiplier) || 1
  } catch (err) {
    state.error = err.response?.data?.detail || `读取${index.name}波动率数据失败。`
  } finally {
    state.loading = false
  }
}

async function loadData() {
  await Promise.all(indexes.map(loadIndex))
}

loadData()
</script>

<template>
  <main class="dashboard volatility-page">
    <header class="topbar"><span class="section-name">期权波动率</span><span class="live"><i></i>沪深300 · 中证1000</span></header>
    <section class="intro">
      <div>
        <p class="eyebrow">期权市场 · 波动率分析</p>
        <h1>股指期权波动率</h1>
        <p class="subtitle">对比沪深300与中证1000的 25 Delta 风险逆转偏度和隐含波动率。</p>
      </div>
      <div class="volatility-actions">
        <a v-for="index in indexes" :key="index.key" class="refresh export-button" :href="index.exportUrl">↓ 导出{{ index.name }} VIX</a>
        <button class="refresh" @click="loadData" :disabled="loading"><span :class="{ spinning: loading }">↻</span> 刷新数据</button>
      </div>
    </section>

    <section class="volatility-index-metrics">
      <article v-for="index in indexes" :key="index.key" class="volatility-index-group" :class="`volatility-${index.key}`">
        <div class="volatility-index-heading"><span class="index-dot"></span><h2>{{ index.name }}</h2><small>{{ latest(index.key)?.date || (dataByIndex[index.key].loading ? '读取中' : '暂无数据') }}</small></div>
        <div class="volatility-index-cards">
          <article class="metric-card skew-metric">
            <div class="metric-label"><span class="metric-icon blue">∿</span>Skew 偏度指数（RR_25 ×100）</div>
            <strong>{{ number(asPercent(latest(index.key)?.rr_25, 100), 2) }}</strong>
            <small v-if="dailyChange(index.key, 'rr_25')" class="volatility-change" :class="changeTone(dailyChange(index.key, 'rr_25').delta)">较上一交易日 {{ signedNumber(dailyChange(index.key, 'rr_25').percent, 2) }}% <span>（Δ {{ signedNumber(dailyChange(index.key, 'rr_25').delta * 100, 2) }}）</span></small>
            <small v-else class="volatility-change">暂无上一交易日对比</small>
          </article>
          <article class="metric-card vix-metric">
            <div class="metric-label"><span class="metric-icon violet">％</span>隐含波动率（VIX，%）</div>
            <strong>{{ number(asPercent(latest(index.key)?.vix, dataByIndex[index.key].vixDisplayMultiplier), 2) }}</strong>
            <small v-if="dailyChange(index.key, 'vix', dataByIndex[index.key].vixDisplayMultiplier)" class="volatility-change" :class="changeTone(dailyChange(index.key, 'vix', dataByIndex[index.key].vixDisplayMultiplier).delta)">较上一交易日 {{ signedNumber(dailyChange(index.key, 'vix', dataByIndex[index.key].vixDisplayMultiplier).percent, 2) }}% <span>（Δ {{ signedNumber(dailyChange(index.key, 'vix', dataByIndex[index.key].vixDisplayMultiplier).delta, 2) }}）</span></small>
            <small v-else class="volatility-change">暂无上一交易日对比</small>
          </article>
        </div>
        <div v-if="dataByIndex[index.key].error" class="error-banner">{{ dataByIndex[index.key].error }} <button @click="loadIndex(index)">重试</button></div>
      </article>
    </section>

    <VolatilityChart
      v-for="index in indexes"
      :key="index.key"
      :index-name="index.name"
      :rows="dataByIndex[index.key].rows"
      :loading="dataByIndex[index.key].loading"
      :vix-display-multiplier="dataByIndex[index.key].vixDisplayMultiplier"
    />

    <footer class="page-footer">
      <span>MarketLens <b>·</b> 期权波动率</span>
      <span>数据来源：io300_skew_vix.csv / io1000_skew_vix.csv（均包含 date、S、rr_25、vix）</span>
    </footer>
  </main>
</template>
