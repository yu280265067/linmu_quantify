<script setup>
import { computed, onMounted, ref } from 'vue'
import axios from 'axios'

const themes = ref([])
const loading = ref(false)
const error = ref('')
const keyword = ref('')
const sortKey = ref('stocks')
const selected = ref(null)
const detailLoading = ref(false)
const detailError = ref('')
const stockInput = ref('')
const stockCode = ref('')
const stockThemes = ref([])
const stockLoading = ref(false)
const stockError = ref('')

const filteredThemes = computed(() => {
  const query = keyword.value.trim().toLowerCase()
  const list = query
    ? themes.value.filter(item => (item.name || '').toLowerCase().includes(query))
    : [...themes.value]
  const time = value => value ? Date.parse(value) || 0 : 0
  return list.sort((left, right) => {
    if (sortKey.value === 'recent') {
      return time(right.stock_synced_at) - time(left.stock_synced_at)
        || (right.stock_count || 0) - (left.stock_count || 0)
    }
    if (sortKey.value === 'pct') {
      return (right.pct_chg ?? -999) - (left.pct_chg ?? -999)
    }
    return (right.stock_count || 0) - (left.stock_count || 0)
  })
})

const formatPct = value => value == null || !Number.isFinite(Number(value)) ? '—' : `${Number(value) > 0 ? '+' : ''}${Number(value).toFixed(2)}%`
const pctTone = value => value == null ? '' : Number(value) > 0 ? 'is-up' : Number(value) < 0 ? 'is-down' : ''
const formatNumber = value => value == null ? '—' : Number(value).toLocaleString('zh-CN')
const formatRatio = value => value == null ? '—' : Number(value).toFixed(2)
const formatTime = value => {
  if (!value) return '—'
  return String(value).replace('T', ' ').slice(0, 16)
}
const formatSyncTime = value => value ? formatTime(value) : '未同步'
const truncateReason = (value, limit = 100) => {
  const text = (value || '').trim()
  if (!text) return '—'
  return text.length > limit ? `${text.slice(0, limit)}…` : text
}

function normalizeCode(input) {
  const text = (input || '').trim().toLowerCase()
  if (/^(sh|sz|bj)\d{6}$/.test(text)) return text
  if (/^\d{6}$/.test(text)) {
    if (text.startsWith('6') || text.startsWith('9')) return `sh${text}`
    if (text.startsWith('4') || text.startsWith('8')) return `bj${text}`
    return `sz${text}`
  }
  return text
}

async function loadThemes() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const { data } = await axios.get('/api/themes', { params: { limit: 1000 } })
    themes.value = data.items || []
    if (!selected.value && themes.value.length) openTheme(themes.value[0])
  } catch (err) {
    error.value = err.response?.data?.detail || '读取题材库失败，请确认后端已启动'
  } finally {
    loading.value = false
  }
}

async function openTheme(theme) {
  if (!theme) return
  detailLoading.value = true
  detailError.value = ''
  selected.value = { ...theme, stocks: [] }
  try {
    const { data } = await axios.get(`/api/themes/${theme.theme_id}`)
    selected.value = { ...(data.theme || theme), stocks: data.stocks || [] }
  } catch (err) {
    detailError.value = err.response?.data?.detail || '读取题材详情失败'
  } finally {
    detailLoading.value = false
  }
}

async function lookupStock() {
  const code = normalizeCode(stockInput.value)
  if (!code) return
  stockCode.value = code
  stockLoading.value = true
  stockError.value = ''
  stockThemes.value = []
  try {
    const { data } = await axios.get(`/api/stocks/${code}/themes`)
    stockThemes.value = data.themes || []
  } catch (err) {
    stockError.value = err.response?.data?.detail || '查询失败'
  } finally {
    stockLoading.value = false
  }
}

onMounted(loadThemes)
</script>

<template>
  <main class="dashboard theme-library-page">
    <header class="topbar">
      <span class="section-name">题材库</span>
      <span class="live"><i></i>数据来源：淘股吧题材淘金</span>
    </header>

    <section class="intro">
      <div>
        <p class="eyebrow">题材 · 关联个股</p>
        <h1>题材库</h1>
        <p class="subtitle">按题材查看关联个股与入选原因，或输入股票代码反查所属题材。</p>
      </div>
      <button class="refresh" @click="loadThemes" :disabled="loading"><span :class="{ spinning: loading }">↻</span> {{ loading ? '加载中…' : '刷新题材' }}</button>
    </section>

    <div v-if="error" class="error-banner">{{ error }} <button @click="loadThemes">重试</button></div>

    <section class="panel theme-toolbar">
      <label class="theme-search">
        <span>搜索题材</span>
        <input v-model="keyword" type="search" placeholder="例如：昇腾 / 机器人 / 电力" aria-label="搜索题材">
      </label>
      <label class="theme-sort">
        <span>排序</span>
        <select v-model="sortKey" aria-label="题材排序">
          <option value="stocks">成分股数量</option>
          <option value="recent">最近同步</option>
          <option value="pct">涨跌幅</option>
        </select>
      </label>
      <span class="theme-count">共 {{ filteredThemes.length }} 个题材</span>
      <div class="theme-stock-lookup">
        <input v-model="stockInput" type="text" placeholder="股票代码，如 sz002139 或 002139" aria-label="股票代码" @keyup.enter="lookupStock">
        <button class="range-tag" @click="lookupStock" :disabled="stockLoading">{{ stockLoading ? '查询中…' : '反查题材' }}</button>
      </div>
    </section>

    <div v-if="stockError" class="error-banner">{{ stockError }}</div>
    <section v-if="stockCode" class="panel theme-stock-result">
      <div class="panel-heading"><div><h2>{{ stockCode }} 所属题材</h2><p>共 {{ stockThemes.length }} 个题材</p></div></div>
      <div v-if="stockThemes.length" class="theme-chip-list">
        <button v-for="item in stockThemes" :key="item.theme_id" class="theme-chip" @click="openTheme(item)">{{ item.name }}</button>
      </div>
      <p v-else class="theme-empty">没有查到该股票的题材（可能不在题材库中）。</p>
    </section>

    <section class="theme-layout">
      <div class="panel theme-list-panel">
        <div class="panel-heading"><div><h2>题材列表</h2><p>按成分股数量排序</p></div></div>
        <div class="theme-list-scroll">
          <table class="theme-list-table">
            <thead><tr><th>题材</th><th>涨跌幅</th><th>涨/跌</th><th>涨停</th><th>成分</th></tr></thead>
            <tbody>
              <tr v-if="!filteredThemes.length"><td colspan="5" class="theme-empty">没有匹配的题材</td></tr>
              <tr v-for="theme in filteredThemes" :key="theme.theme_id" :class="{ active: selected?.theme_id === theme.theme_id }" @click="openTheme(theme)">
                <td class="theme-name-cell">{{ theme.name }}<span v-if="theme.stock_synced_at" class="theme-synced-dot" title="近期已同步成分">●</span></td>
                <td :class="pctTone(theme.pct_chg)">{{ formatPct(theme.pct_chg) }}</td>
                <td>{{ formatNumber(theme.up_count) }}/{{ formatNumber(theme.down_count) }}</td>
                <td>{{ formatNumber(theme.limit_up_count) }}</td>
                <td>{{ formatNumber(theme.stock_count) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="panel theme-detail-panel">
        <div v-if="!selected" class="theme-empty">左侧选择一个题材查看详情</div>
        <template v-else>
          <div class="panel-heading">
            <div><h2>{{ selected.name }}</h2><p>题材编号 {{ selected.theme_id }} · 成分同步 {{ formatSyncTime(selected.stock_synced_at) }} · 快照 {{ formatTime(selected.updated_at) }}</p></div>
            <span class="range-tag" :class="pctTone(selected.pct_chg)">{{ formatPct(selected.pct_chg) }}</span>
          </div>

          <div class="theme-stats">
            <div class="theme-stat"><span>涨/跌家数</span><strong>{{ formatNumber(selected.up_count) }} / {{ formatNumber(selected.down_count) }}</strong></div>
            <div class="theme-stat"><span>涨停数</span><strong>{{ formatNumber(selected.limit_up_count) }}</strong></div>
            <div class="theme-stat"><span>实时量比</span><strong>{{ formatRatio(selected.amount_ratio) }}</strong></div>
            <div class="theme-stat"><span>成分股</span><strong>{{ formatNumber(selected.stock_count) }}</strong></div>
          </div>

          <div v-if="selected.ferment_title || selected.ferment_text" class="theme-ferment">
            <div class="theme-ferment-head"><strong>{{ selected.ferment_level || '题材发酵' }}</strong><span>{{ selected.ferment_date || '' }}</span></div>
            <p class="theme-ferment-title">{{ selected.ferment_title }}</p>
            <p class="theme-ferment-text">{{ selected.ferment_text }}</p>
          </div>

          <div v-if="detailError" class="error-banner">{{ detailError }}</div>
          <div v-if="detailLoading" class="theme-empty">加载成分股…</div>
          <div v-else class="theme-stock-scroll">
            <table class="theme-stock-table">
              <thead><tr><th>代码</th><th>名称</th><th>涨跌幅</th><th>现价</th><th>市值</th><th>关联原因</th></tr></thead>
              <tbody>
                <tr v-if="!selected.stocks?.length"><td colspan="6" class="theme-empty">暂无成分股</td></tr>
                <tr v-for="stock in selected.stocks" :key="stock.stock_code">
                  <td>{{ stock.stock_code }}</td>
                  <td>{{ stock.stock_name }}</td>
                  <td :class="pctTone(stock.pct_chg)">{{ formatPct(stock.pct_chg) }}</td>
                  <td>{{ stock.price == null ? '—' : Number(stock.price).toFixed(2) }}</td>
                  <td>{{ stock.market_cap || '—' }}</td>
                  <td><span class="theme-reason" :title="stock.reason || ''">{{ truncateReason(stock.reason) }}</span></td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </div>
    </section>

    <footer class="page-footer"><span>MarketLens <b>·</b> 题材库 · 淘股吧题材淘金</span><span>成分为同步时点快照，不构成投资建议</span></footer>
  </main>
</template>

<style>
.theme-library-page .theme-toolbar{display:flex;align-items:center;gap:14px;flex-wrap:wrap;padding:14px 18px;margin-bottom:14px}
.theme-search{display:flex;align-items:center;gap:8px;font-size:12px;color:#718096;font-weight:600}
.theme-search input{width:240px;padding:8px 10px;border:1px solid #dbe2ea;border-radius:7px;font-size:13px;outline:none}
.theme-search input:focus{border-color:#2563eb}
.theme-count{color:#8792a2;font-size:12px}
.theme-sort{display:flex;align-items:center;gap:6px;font-size:12px;color:#718096;font-weight:600}
.theme-sort select{padding:8px 10px;border:1px solid #dbe2ea;border-radius:7px;font-size:13px;color:#26364d;background:#fff}
.theme-synced-dot{margin-left:6px;color:#2563eb;font-size:8px;vertical-align:middle}
.theme-stock-lookup{margin-left:auto;display:flex;gap:8px;align-items:center}
.theme-stock-lookup input{width:220px;padding:8px 10px;border:1px solid #dbe2ea;border-radius:7px;font-size:13px;outline:none}
.theme-chip-list{display:flex;flex-wrap:wrap;gap:8px;padding:0 18px 16px}
.theme-chip{padding:6px 12px;border:1px solid #dbe6f6;border-radius:999px;background:#f4f8ff;color:#1d4ed8;font-size:12px;cursor:pointer}
.theme-chip:hover{background:#e6f0ff}
.theme-layout{display:grid;grid-template-columns:minmax(420px,520px) minmax(0,1fr);gap:14px;align-items:start}
.theme-list-panel,.theme-detail-panel{min-width:0}
.theme-list-scroll{max-height:calc(100vh - 320px);overflow:auto;padding:0 8px 10px}
.theme-list-table{width:100%;border-collapse:collapse;font-size:18px;font-variant-numeric:tabular-nums}
.theme-list-table th{position:sticky;top:0;background:#f8fafc;color:#8792a2;font-size:14px;text-align:left;padding:10px 8px;border-bottom:1px solid #eef2f6;z-index:1}
.theme-list-table td{padding:10px 8px;border-bottom:1px solid #f3f5f8;color:#465368;white-space:nowrap;font-size:18px}
.theme-list-table tbody tr{cursor:pointer}
.theme-list-table tbody tr:hover{background:#f8fbff}
.theme-list-table tbody tr.active{background:#eef5ff}
.theme-name-cell{font-weight:700;color:#26364d;max-width:240px;overflow:hidden;text-overflow:ellipsis}
.theme-detail-panel .panel-heading{align-items:center}
.theme-stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;padding:0 18px 14px}
.theme-stat{display:flex;flex-direction:column;gap:4px;padding:10px 12px;border:1px solid #edf0f4;border-radius:8px;background:#f8fafc}
.theme-stat span{color:#8792a2;font-size:10px;font-weight:600}
.theme-stat strong{color:#26364d;font-size:18px}
.theme-ferment{margin:0 18px 14px;padding:12px 14px;border-left:3px solid #2563eb;background:#f4f8ff;border-radius:8px}
.theme-ferment-head{display:flex;gap:8px;align-items:center;color:#1d4ed8;font-size:11px}
.theme-ferment-head span{color:#8792a2}
.theme-ferment-title{margin:6px 0 4px;color:#26364d;font-weight:700;font-size:13px}
.theme-ferment-text{margin:0;color:#465368;font-size:12px;line-height:1.7}
.theme-stock-scroll{max-height:calc(100vh - 560px);min-height:160px;overflow:auto;padding:0 8px 12px}
.theme-stock-table{width:100%;border-collapse:collapse;font-size:16px;font-variant-numeric:tabular-nums}
.theme-stock-table th{position:sticky;top:0;background:#f8fafc;color:#8792a2;font-size:14px;text-align:left;padding:9px 8px;border-bottom:1px solid #eef2f6}
.theme-stock-table td{padding:9px 8px;border-bottom:1px solid #f3f5f8;color:#465368;vertical-align:top;line-height:1.6;font-size:16px}
.theme-reason{display:block;color:#465368;line-height:1.65;white-space:normal;overflow-wrap:anywhere}
.theme-empty{padding:22px;color:#94a0b0;text-align:center;font-size:16px}
.is-up{color:#dc2626}
.is-down{color:#16a34a}
.theme-stock-result .panel-heading{padding-bottom:10px}
@media(max-width:980px){.theme-layout{grid-template-columns:1fr}.theme-list-scroll,.theme-stock-scroll{max-height:none}.theme-stats{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){.theme-search input,.theme-stock-lookup input{width:100%}.theme-stock-lookup{margin-left:0;width:100%}}
</style>
