<template>
  <main class="dashboard te-page">
    <header class="te-toolbar">
      <div>
        <p class="te-eyebrow">题材数据 · 多级表格</p>
        <h1>新题材库</h1>
        <p class="te-subtitle">
          左侧是题材导航，右侧是股票；点击父题材会递归展示其全部下属题材和叶子股票。
        </p>
      </div>
      <div class="te-actions">
        <label class="te-search">
          <span>搜索</span>
          <input v-model="keyword" type="search" placeholder="题材 / 股票名称或代码" />
        </label>
        <button class="te-refresh" :disabled="loading" @click="load">
          <span :class="{ spinning: loading }">↻</span> 刷新
        </button>
      </div>
    </header>

    <div class="te-summary">
      <div class="te-summary-item"><span>题材节点</span><strong>{{ themes.length }}</strong></div>
      <div class="te-summary-item"><span>根题材</span><strong>{{ rootCount }}</strong></div>
      <div class="te-summary-item"><span>股票关系</span><strong>{{ stocks.length }}</strong></div>
      <div class="te-summary-item"><span>最大层级</span><strong>{{ maxDepth }}</strong></div>
    </div>

    <div v-if="error" class="te-error">{{ error }} <button @click="load">重试</button></div>

    <div class="te-content">
      <section class="te-panel te-table-panel">
        <div class="te-table-head">
          <div>
            <span class="te-table-title">题材导航</span>
            <span class="te-table-sub">{{ tableRows.length }} 行</span>
          </div>
          <div class="te-table-actions">
            <button @click="expandAll">全部展开</button>
            <button @click="collapseAll">全部收起</button>
          </div>
        </div>
        <div class="te-table-scroll">
          <table class="te-table">
            <thead>
              <tr>
                <th class="te-col-name">名称</th>
                <th class="te-col-type">类型</th>
                <th class="te-col-pct">涨跌幅</th>
                <th class="te-col-extra">成分 / 市值</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in tableRows"
                :key="row.key"
                class="te-row"
                :class="[row.kind, { root: row.kind === 'theme' && row.depth === 1, selected: row.kind === 'theme' && row.id === selectedId }]"
                @click="row.kind === 'theme' ? selectTheme(row.id) : null"
              >
                <td class="te-col-name" :style="{ paddingLeft: `${indent(row)}px` }">
                  <button
                    v-if="row.kind === 'theme' && row.child_count"
                    class="te-toggle"
                    :aria-label="expanded.has(row.id) ? '收起子题材' : '展开子题材'"
                    @click.stop="toggle(row.id)"
                  >
                    {{ expanded.has(row.id) ? '▾' : '▸' }}
                  </button>
                  <span v-else class="te-toggle-spacer"></span>
                  <template v-if="row.kind === 'theme'">
                    <span class="te-theme-name">{{ row.name }}</span>
                  </template>
                  <template v-else>
                    <span class="te-stock-code">{{ row.code }}</span>
                    <span class="te-stock-name">{{ row.name }}</span>
                  </template>
                </td>
                <td class="te-col-type">
                  <span class="te-type" :class="row.kind">{{ row.kind === 'theme' ? '题材' : '股票' }}</span>
                </td>
                <td class="te-col-pct" :class="pctClass(row.pct_chg)">{{ formatPct(row.pct_chg) }}</td>
                <td class="te-col-extra">
                  <template v-if="row.kind === 'theme'">{{ row.total_stocks }} 只</template>
                  <template v-else>{{ row.market_cap_text || '—' }}</template>
                </td>
              </tr>
              <tr v-if="!tableRows.length">
                <td colspan="4" class="te-empty">{{ keyword ? '没有匹配的题材或股票' : '暂无数据' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <aside class="te-panel te-detail-panel">
        <template v-if="selectedTheme">
          <header class="te-detail-head">
            <div class="te-detail-title">
              <h2>{{ selectedTheme.name }}</h2>
              <span class="te-depth">第 {{ selectedTheme.depth }} 层</span>
              <span
                v-if="selectedTheme.pct_chg != null"
                class="te-detail-pct"
                :class="pctClass(selectedTheme.pct_chg)"
              >{{ formatPct(selectedTheme.pct_chg) }}</span>
            </div>
            <span class="te-detail-count">{{ descendantStocks.length }} 只股票</span>
          </header>
          <p class="te-detail-path">{{ selectedTheme.path }}</p>

          <div class="te-detail-metrics">
            <div><span>涨停</span><strong>{{ selectedTheme.limit_up_count ?? '—' }}</strong></div>
            <div><span>上涨趋势</span><strong>{{ selectedTheme.up_trends ?? '—' }}</strong></div>
            <div><span>下跌趋势</span><strong>{{ selectedTheme.down_trends ?? '—' }}</strong></div>
            <div><span>动能</span><strong>{{ selectedTheme.momentum || '—' }}</strong></div>
          </div>

          <p v-if="selectedTheme.description" class="te-detail-desc">{{ selectedTheme.description }}</p>

          <section v-if="descendantThemes.length" class="te-detail-section">
            <h3>下属题材 <span>{{ descendantThemes.length }}</span></h3>
            <div class="te-descendant-list">
              <button
                v-for="node in descendantThemes"
                :key="node.external_id"
                class="te-descendant"
                @click="selectTheme(node.external_id)"
              >
                <span
                  class="te-descendant-name"
                  :style="{ paddingLeft: `${Math.max(0, node.depth - selectedTheme.depth - 1) * 14}px` }"
                >{{ node.name }}</span>
                <span class="te-descendant-count">{{ subtreeCount(node.external_id) }} 只</span>
                <span class="te-descendant-pct" :class="pctClass(node.pct_chg)">{{ formatPct(node.pct_chg) }}</span>
              </button>
            </div>
          </section>

          <section v-if="descendantStocks.length" class="te-detail-section">
            <h3>{{ selectedTheme.child_count ? '全部成分股' : '成分股' }} <span>{{ descendantStocks.length }}</span></h3>
            <div class="te-detail-table-wrap">
              <table class="te-detail-table">
                <thead>
                  <tr>
                    <th>所属题材</th>
                    <th>股票</th>
                    <th>涨跌幅</th>
                    <th>市值</th>
                    <th>关联原因</th>
                  </tr>
                </thead>
                <tbody>
                  <template v-for="group in stockGroups" :key="group.theme_external_id">
                    <tr
                      v-for="(stock, index) in group.stocks"
                      :key="`${stock.theme_external_id}:${stock.stock_code}`"
                      :class="{ 'te-group-end': index === group.stocks.length - 1 }"
                    >
                      <td
                        v-if="index === 0"
                        class="te-theme-col"
                        :rowspan="group.stocks.length"
                        :title="group.theme_path"
                      >{{ group.theme_name }}</td>
                      <td class="te-stock-cell">
                        <span class="te-stock-code">{{ stock.stock_code }}</span>
                        <span class="te-stock-name">{{ stock.stock_name }}</span>
                      </td>
                      <td class="te-pct-cell" :class="pctClass(stock.pct_chg)">{{ formatPct(stock.pct_chg) }}</td>
                      <td class="te-cap-cell">{{ stock.market_cap_text || '—' }}</td>
                      <td><span class="te-reason" :title="stock.reason || ''">{{ truncate(stock.reason) }}</span></td>
                    </tr>
                  </template>
                </tbody>
              </table>
            </div>
          </section>

          <div v-else class="te-empty">该题材暂无成分股</div>
        </template>
        <div v-else class="te-empty te-detail-empty">点击左侧题材行查看详情</div>
      </aside>
    </div>
  </main>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import axios from 'axios'

const themes = ref([])
const stocks = ref([])
const keyword = ref('')
const expanded = ref(new Set())
const selectedId = ref('')
const loading = ref(false)
const error = ref('')

const rootCount = computed(() => themes.value.filter(item => !item.parent_external_id).length)
const maxDepth = computed(() => themes.value.reduce((max, item) => Math.max(max, item.depth || 0), 0))

const pctClass = value => (value > 0 ? 'up' : value < 0 ? 'down' : '')
const formatPct = value => {
  if (value === null || value === undefined) return '—'
  const number = Number(value)
  return `${number > 0 ? '+' : ''}${number.toFixed(2)}%`
}
const truncate = (value, limit = 100) => {
  const text = (value || '').trim()
  if (!text) return '—'
  return text.length > limit ? `${text.slice(0, limit)}…` : text
}

const childrenMap = computed(() => {
  const map = new Map()
  for (const theme of themes.value) {
    if (!theme.parent_external_id) continue
    if (!map.has(theme.parent_external_id)) map.set(theme.parent_external_id, [])
    map.get(theme.parent_external_id).push(theme)
  }
  for (const list of map.values()) {
    list.sort((left, right) => (left.path || '').localeCompare(right.path || '', 'zh'))
  }
  return map
})

const stocksByTheme = computed(() => {
  const map = new Map()
  for (const stock of stocks.value) {
    if (!map.has(stock.theme_external_id)) map.set(stock.theme_external_id, [])
    map.get(stock.theme_external_id).push(stock)
  }
  for (const list of map.values()) {
    list.sort((left, right) => (right.market_cap_yi || 0) - (left.market_cap_yi || 0))
  }
  return map
})

const selectedTheme = computed(
  () => themes.value.find(item => item.external_id === selectedId.value) || null
)

const descendantThemes = computed(() => {
  if (!selectedTheme.value) return []
  const result = []
  const walk = node => {
    for (const child of childrenMap.value.get(node.external_id) || []) {
      result.push(child)
      walk(child)
    }
  }
  walk(selectedTheme.value)
  return result
})

const descendantStocks = computed(() => {
  if (!selectedTheme.value) return []
  const result = []
  const walk = node => {
    for (const stock of stocksByTheme.value.get(node.external_id) || []) {
      result.push({ ...stock, theme_name: node.name, theme_path: node.path })
    }
    for (const child of childrenMap.value.get(node.external_id) || []) walk(child)
  }
  walk(selectedTheme.value)
  return result
})

const stockGroups = computed(() => {
  const groups = []
  const byTheme = new Map()
  for (const stock of descendantStocks.value) {
    let group = byTheme.get(stock.theme_external_id)
    if (!group) {
      group = {
        theme_external_id: stock.theme_external_id,
        theme_name: stock.theme_name,
        theme_path: stock.theme_path,
        stocks: [],
      }
      byTheme.set(stock.theme_external_id, group)
      groups.push(group)
    }
    group.stocks.push(stock)
  }
  return groups
})

const subtreeCounts = computed(() => {  const counts = new Map()
  const count = node => {
    let total = (stocksByTheme.value.get(node.external_id) || []).length
    for (const child of childrenMap.value.get(node.external_id) || []) total += count(child)
    counts.set(node.external_id, total)
    return total
  }
  for (const theme of themes.value) {
    if (!theme.parent_external_id) count(theme)
  }
  return counts
})

const subtreeCount = id => subtreeCounts.value.get(id) || 0

const fullRows = computed(() => {
  const searching = Boolean(keyword.value.trim())
  const byId = new Map(
    themes.value.map(item => [item.external_id, { ...item, children: [], stocks: [], total_stocks: 0 }])
  )
  for (const stock of stocks.value) {
    const node = byId.get(stock.theme_external_id)
    if (node) node.stocks.push(stock)
  }
  const roots = []
  for (const node of byId.values()) {
    const parent = node.parent_external_id ? byId.get(node.parent_external_id) : null
    if (parent) parent.children.push(node)
    else roots.push(node)
  }
  const aggregate = node => {
    const childTotal = node.children.reduce((sum, child) => sum + aggregate(child), 0)
    node.total_stocks = node.stocks.length + childTotal
    return node.total_stocks
  }
  const rows = []
  const walk = node => {
    rows.push({
      key: `t:${node.external_id}`,
      kind: 'theme',
      id: node.external_id,
      depth: node.depth,
      name: node.name,
      path: node.path,
      parent_external_id: node.parent_external_id,
      pct_chg: node.pct_chg,
      child_count: node.child_count,
      total_stocks: node.total_stocks,
    })
    if (!searching && !expanded.value.has(node.external_id)) return
    node.children
      .sort((left, right) => (left.path || '').localeCompare(right.path || '', 'zh'))
      .forEach(walk)
    node.stocks
      .sort((left, right) => (right.market_cap_yi || 0) - (left.market_cap_yi || 0))
      .forEach(stock => {
        rows.push({
          key: `s:${node.external_id}:${stock.stock_code}`,
          kind: 'stock',
          id: stock.stock_code,
          depth: node.depth + 1,
          name: stock.stock_name,
          code: stock.stock_code,
          pct_chg: stock.pct_chg,
          market_cap_text: stock.market_cap_text,
          themeId: node.external_id,
        })
      })
  }
  roots
    .sort((left, right) => (left.path || '').localeCompare(right.path || '', 'zh'))
    .forEach(node => {
      aggregate(node)
      walk(node)
    })
  return rows
})

const tableRows = computed(() => {
  const query = keyword.value.trim().toLowerCase()
  if (!query) return fullRows.value
  const themeRows = new Map(
    fullRows.value.filter(row => row.kind === 'theme').map(row => [row.id, row])
  )
  const includeThemes = new Set()
  const matchedThemes = new Set()
  const matchedStocks = new Set()
  for (const row of fullRows.value) {
    if (row.kind === 'theme' && row.name.toLowerCase().includes(query)) {
      includeThemes.add(row.id)
      matchedThemes.add(row.id)
    }
    if (row.kind === 'stock'
      && (row.name.toLowerCase().includes(query) || row.code.toLowerCase().includes(query))) {
      includeThemes.add(row.themeId)
      matchedStocks.add(row.key)
    }
  }
  for (const id of [...includeThemes]) {
    let node = themeRows.get(id)
    while (node?.path) {
      const parent = themes.value.find(item => item.external_id === node.parent_external_id)
      if (!parent) break
      includeThemes.add(parent.external_id)
      node = themeRows.get(parent.external_id)
    }
  }
  return fullRows.value.filter(row => {
    if (row.kind === 'theme') return includeThemes.has(row.id)
    return matchedStocks.has(row.key) || matchedThemes.has(row.themeId)
  })
})

const indent = row => 8 + Math.max(0, (row.depth || 1) - 1) * 16 + (row.kind === 'stock' ? 16 : 0)

function toggle(id) {
  const next = new Set(expanded.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expanded.value = next
}

function expandAll() {
  expanded.value = new Set(themes.value.filter(item => item.child_count).map(item => item.external_id))
}

function collapseAll() {
  expanded.value = new Set()
}

function selectTheme(id) {
  selectedId.value = id
  const next = new Set(expanded.value)
  let node = themes.value.find(item => item.external_id === id)
  while (node) {
    if (node.child_count) next.add(node.external_id)
    node = node.parent_external_id
      ? themes.value.find(item => item.external_id === node.parent_external_id)
      : null
  }
  expanded.value = next
}

async function load() {
  loading.value = true
  error.value = ''
  try {
    const { data } = await axios.get('/api/theme-node/table')
    themes.value = (data.themes || []).map(item => ({
      ...item,
      external_id: item.id,
      parent_external_id: item.parent_id,
    }))
    stocks.value = (data.stocks || []).map(item => ({
      ...item,
      theme_external_id: item.theme_id,
      market_cap_text: item.market_cap_yi == null
        ? null
        : `${Number(item.market_cap_yi).toLocaleString('zh-CN', { maximumFractionDigits: 2 })}亿`,
    }))
    expanded.value = new Set(
      themes.value
        .filter(item => !item.parent_external_id && item.child_count)
        .map(item => item.external_id)
    )
    if (!themes.value.some(item => item.external_id === selectedId.value)) {
      const preferred = themes.value.find(item => !item.parent_external_id && item.child_count)
      selectedId.value = preferred?.external_id || themes.value[0]?.external_id || ''
    }
    selectTheme(selectedId.value)
  } catch (requestError) {
    error.value = requestError?.response?.data?.detail || requestError.message
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<style>
.te-page{display:flex;flex-direction:column;gap:16px;min-width:0}
.te-toolbar{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap}
.te-eyebrow{margin:0 0 4px;color:#2563eb;font-size:12px;font-weight:750;letter-spacing:.12em;text-transform:uppercase}
.te-toolbar h1{margin:0;color:#1f2a37;font-size:26px;letter-spacing:-.02em}
.te-subtitle{max-width:900px;margin:7px 0 0;color:#718096;font-size:13px;line-height:1.65}
.te-actions{display:flex;align-items:center;gap:10px}
.te-search{display:flex;align-items:center;gap:8px;color:#718096;font-size:12px;font-weight:650}
.te-search input{width:250px;padding:9px 11px;border:1px solid #dbe2ea;border-radius:8px;font-size:13px;outline:none}
.te-search input:focus{border-color:#93b4f5;box-shadow:0 0 0 3px rgba(37,99,235,.1)}
.te-refresh{padding:9px 15px;border:1px solid #dbe2ea;border-radius:8px;background:#fff;color:#334155;font-size:13px;font-weight:650;cursor:pointer}
.te-refresh:disabled{opacity:.55;cursor:wait}
.te-summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px}
.te-summary-item{display:flex;justify-content:space-between;align-items:baseline;padding:12px 16px;background:#fff;border:1px solid #e6ebf2;border-radius:12px}
.te-summary-item span{color:#718096;font-size:12px;font-weight:650}
.te-summary-item strong{color:#1f2a37;font-size:20px;font-variant-numeric:tabular-nums}
.te-content{display:grid;grid-template-columns:minmax(0,0.8fr) minmax(0,1.2fr);gap:16px;align-items:start}
.te-panel{background:#fff;border:1px solid #e6ebf2;border-radius:16px;box-shadow:0 10px 30px rgba(15,23,42,.05);overflow:hidden;min-width:0}
.te-table-head{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:13px 14px;border-bottom:1px solid #eef2f6;flex-wrap:wrap}
.te-table-title{color:#26364d;font-size:14px;font-weight:750}
.te-table-sub{margin-left:6px;color:#94a3b8;font-size:12px}
.te-table-actions{display:flex;gap:6px}
.te-table-actions button{padding:5px 9px;border:1px solid #dbe2ea;border-radius:7px;background:#fff;color:#475569;font-size:11px;font-weight:650;cursor:pointer}
.te-table-actions button:hover{border-color:#bcd3f7;color:#1d4ed8}
.te-table-scroll{overflow:auto;max-height:calc(100vh - 310px)}
.te-table{width:100%;border-collapse:collapse;min-width:460px;font-variant-numeric:tabular-nums}
.te-table th{position:sticky;top:0;z-index:2;padding:10px 8px;background:#f8fafc;border-bottom:1px solid #e9eef5;color:#8792a2;font-size:12px;font-weight:700;text-align:left;white-space:nowrap}
.te-col-name{width:auto}
.te-col-type{width:58px}
.te-col-pct{width:88px;text-align:right!important}
.te-col-extra{width:92px;text-align:right!important}
.te-row td{padding:9px 8px;border-bottom:1px solid #f1f4f8;color:#465368;font-size:15px;vertical-align:middle;line-height:1.5}
.te-row:last-child td{border-bottom:0}
.te-row.theme{cursor:pointer}
.te-row.theme td{background:#fbfcfe;font-weight:650}
.te-row.theme.root td{background:#f4f8ff}
.te-row.theme:hover td{background:#eef5ff}
.te-row.theme.selected td{background:#e8f1ff}
.te-row.theme.selected .te-theme-name{color:#1d4ed8}
.te-toggle,.te-toggle-spacer{width:18px;height:18px;flex:none;display:inline-flex;align-items:center;justify-content:center;vertical-align:middle}
.te-toggle{border:0;background:transparent;color:#64748b;cursor:pointer;font-size:11px;padding:0}
.te-theme-name{color:#26364d;font-weight:750;overflow:hidden;text-overflow:ellipsis}
.te-row.root .te-theme-name{color:#1d4ed8}
.te-stock-code{font-family:"SFMono-Regular",Consolas,monospace;color:#64748b;font-size:12px;margin-right:5px}
.te-stock-name{color:#334155;font-weight:650;font-size:14px}
.te-type{display:inline-block;padding:2px 7px;border-radius:999px;font-size:11px;font-weight:700;white-space:nowrap}
.te-type.theme{background:#eef5ff;color:#1d4ed8}
.te-type.stock{background:#f1f5f9;color:#64748b}
.te-col-pct{font-weight:750}
.te-col-extra{color:#64748b;font-size:13px}
.te-detail-panel{position:sticky;top:16px;max-height:calc(100vh - 100px);overflow:auto;padding:18px}
.te-detail-head{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap}
.te-detail-title{display:flex;align-items:center;gap:8px;flex-wrap:wrap;min-width:0}
.te-detail-title h2{margin:0;color:#1f2a37;font-size:23px;letter-spacing:-.02em;overflow-wrap:anywhere}
.te-depth{padding:3px 8px;border-radius:999px;background:#eef5ff;color:#1d4ed8;font-size:11px;font-weight:750;white-space:nowrap}
.te-detail-pct{font-size:20px;font-weight:800;font-variant-numeric:tabular-nums;white-space:nowrap}
.te-detail-count{color:#8792a2;font-size:12px;font-weight:650;white-space:nowrap}
.te-detail-path{margin:7px 0 0;color:#8792a2;font-size:12px;overflow-wrap:anywhere}
.te-detail-metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px;margin:13px 0}
.te-detail-metrics>div{display:flex;flex-direction:column;gap:2px;padding:8px 9px;background:#f8fafc;border-radius:8px}
.te-detail-metrics span{color:#8792a2;font-size:10px;font-weight:650}
.te-detail-metrics strong{color:#1f2a37;font-size:15px;font-variant-numeric:tabular-nums}
.te-detail-desc{margin:0 0 12px;padding:10px 12px;background:#fff9f0;border:1px solid #fde8c8;border-radius:9px;color:#7c4a03;font-size:13px;line-height:1.65}
.te-detail-section{margin-top:16px}
.te-detail-section h3{display:flex;align-items:baseline;gap:6px;margin:0 0 9px;color:#26364d;font-size:15px}
.te-detail-section h3 span{color:#94a3b8;font-size:12px;font-weight:600}
.te-descendant-list{display:flex;flex-direction:column;gap:5px}
.te-descendant{display:flex;align-items:center;gap:8px;width:100%;padding:7px 9px;border:1px solid #eef2f6;border-radius:7px;background:#fff;cursor:pointer;text-align:left}
.te-descendant:hover{border-color:#bcd3f7;background:#f7fbff}
.te-descendant-name{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#334155;font-size:13px;font-weight:650}
.te-descendant-count{color:#94a3b8;font-size:11px;white-space:nowrap}
.te-descendant-pct{width:58px;text-align:right;font-size:12px;font-weight:750;font-variant-numeric:tabular-nums}
.te-detail-table-wrap{overflow:auto;border:1px solid #eef2f6;border-radius:10px}
.te-detail-table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;min-width:720px}
.te-detail-table th{position:sticky;top:0;z-index:1;padding:8px 8px;background:#f8fafc;border-bottom:1px solid #eef2f6;color:#8792a2;font-size:16px;text-align:left;white-space:nowrap}
.te-detail-table td{padding:8px;border-bottom:1px solid #f1f4f8;color:#465368;font-size:16px;vertical-align:top;line-height:1.6}
.te-detail-table tbody tr:last-child td{border-bottom:0}
.te-stock-cell{white-space:nowrap}
.te-pct-cell{font-weight:750;white-space:nowrap}
.te-cap-cell{white-space:nowrap;color:#64748b}
.te-detail-table .te-stock-code{font-size:16px}
.te-detail-table .te-stock-name{font-size:16px}
.te-detail-table .te-reason{font-size:16px;font-weight:650}
.te-detail-table td.te-theme-col{width:120px;color:#c62828;font-weight:750;font-size:16px;line-height:1.55;vertical-align:middle;white-space:normal;background:#fff8f8;border-right:1px solid #f3dede;border-bottom:2px solid #e3bcbc;overflow-wrap:anywhere}
.te-detail-table tbody tr.te-group-end td{border-bottom:2px solid #e3bcbc}
.te-detail-table tbody tr.te-group-end:last-child td{border-bottom:0}
.te-detail-table tbody tr.te-group-end:last-child td.te-theme-col{border-bottom:0}
.te-reason{display:block;color:#5b6b80;font-size:12px;line-height:1.55;overflow-wrap:anywhere}.te-empty{padding:34px;text-align:center;color:#94a0b0;font-size:14px}
.te-detail-empty{padding:50px 10px}
.te-error{padding:12px 16px;border:1px solid #fecaca;border-radius:10px;background:#fef2f2;color:#b91c1c;font-size:13px}
.te-error button{margin-left:8px;border:0;background:transparent;color:#b91c1c;text-decoration:underline;cursor:pointer}
.up{color:#c62828}
.down{color:#16a34a}
.spinning{display:inline-block;animation:te-spin .8s linear infinite}
@keyframes te-spin{to{transform:rotate(360deg)}}
@media(max-width:1200px){.te-content{grid-template-columns:1fr}.te-detail-panel{position:static;max-height:none}.te-table-scroll{max-height:none}}
@media(max-width:980px){.te-summary{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){.te-actions{width:100%;flex-direction:column;align-items:stretch}.te-search input{width:100%}.te-detail-metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>
