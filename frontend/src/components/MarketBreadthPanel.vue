<script setup>
import { computed } from 'vue'

const props = defineProps({
  data: { type: Object, default: null },
  loading: { type: Boolean, default: false },
  error: { type: String, default: '' },
  mode: { type: String, required: true },
  tradeDate: { type: String, default: '' },
})
const emit = defineEmits(['refresh'])
const displayDate = computed(() => props.tradeDate || props.data?.trade_date || props.data?.as_of || '')

const compactNumber = value => value == null ? '—' : new Intl.NumberFormat('zh-CN', { notation: 'compact', maximumFractionDigits: 1 }).format(value)
const shareOf = (value, total) => value == null || !total ? '—' : `${(value / total * 100).toFixed(1)}%`
const armsValue = value => value == null ? '—' : Number(value).toFixed(4)
const signedPercent = value => `${value > 0 ? '+' : ''}${Number(value).toFixed(2)}%`
const volumeChangeLabel = value => value > 0 ? `放量 ${signedPercent(value)}` : value < 0 ? `缩量 ${signedPercent(value)}` : '成交量持平'
const absoluteChangeLabel = (current, previous, unit, deltaOverride = null) => {
  if (current == null || previous == null) return ''
  const difference = deltaOverride == null ? Number(current) - Number(previous) : Number(deltaOverride)
  if (!difference) return '（与上一交易日持平）'
  return `（${difference < 0 ? '减少' : '增加'} ${compactNumber(Math.abs(difference))}${unit}）`
}
</script>

<template>
    <header class="topbar"><span class="section-name">{{ mode === 'live' ? '盘中实时行情' : mode === 'tencent' ? '腾讯盘中行情' : '最近交易日行情' }}</span><span v-if="data" class="live"><i></i>{{ mode === 'history' ? '历史数据' : '实时数据' }}</span></header>
    <section class="intro">
      <div><p class="eyebrow">{{ mode === 'tencent' ? 'AKSHARE · 腾讯行情' : 'ELTDX · A 股市场截面' }}</p><h1>{{ mode === 'history' ? '所选交易日涨跌概览' : '盘中市场涨跌概览' }}</h1><p class="subtitle">全市场涨跌家数、成交量与成交额分布{{ mode === 'history' ? ` · ${displayDate}` : ' · 每分钟自动更新' }}</p></div>
      <button class="refresh" @click="emit('refresh')" :disabled="loading">{{ loading ? '更新中…' : mode === 'history' ? '刷新该交易日' : '刷新实时数据' }}</button>
    </section>
    <div v-if="error" class="error-banner">{{ error }} <button @click="emit('refresh')">重试</button></div>
    <div v-if="data && data.fallback" class="error-banner market-fallback">所选交易日 {{ data.requested_date }} 无数据（非交易日或尚未回填），已显示最近交易日 {{ data.trade_date }}</div>
    <div v-if="loading && !data" class="panel market-loading">正在从{{ mode === 'tencent' ? '腾讯' : 'eltdx' }}获取全市场行情快照…</div>
    <template v-if="data">
      <section class="breadth-cards">
        <article class="breadth-card up-card"><span class="breadth-label">上涨家数</span><strong>{{ data.up_count.toLocaleString() }}</strong><small>涨停 {{ data.limit_up_count == null ? '—' : data.limit_up_count.toLocaleString() }} 家</small></article>
        <article class="breadth-card down-card"><span class="breadth-label">下跌家数</span><strong>{{ data.down_count.toLocaleString() }}</strong><small>跌停 {{ data.limit_down_count == null ? '—' : data.limit_down_count.toLocaleString() }} 家</small></article>
        <article class="breadth-card flat-card"><span class="breadth-label">平盘家数</span><strong>{{ data.flat_count.toLocaleString() }}</strong><small>停牌/未统计 {{ data.suspended_count.toLocaleString() }} 家</small></article>
        <article class="breadth-card total-card"><span class="breadth-label">全市场成交额</span><strong>{{ compactNumber(data.total_amount) }}</strong><small>总成交量 {{ compactNumber(data.total_volume_hand) }} 手</small><div v-if="data.volume_change_pct != null || data.amount_change_pct != null" class="turnover-comparison"><span v-if="data.volume_change_pct != null" :class="Number(data.volume_change_pct) >= 0 ? 'turnover-up' : 'turnover-down'">{{ volumeChangeLabel(Number(data.volume_change_pct)) }} {{ absoluteChangeLabel(data.total_volume_hand, data.previous_total_volume_hand, '手', data.volume_change_delta_hand) }}</span><span v-if="data.amount_change_pct != null" :class="Number(data.amount_change_pct) >= 0 ? 'turnover-up' : 'turnover-down'">成交额 {{ signedPercent(Number(data.amount_change_pct)) }} {{ absoluteChangeLabel(data.total_amount, data.previous_total_amount, '元') }}</span><small>较上一交易日</small></div></article>
      </section>
      <section class="panel flow-panel"><div class="panel-heading"><div><h2>涨跌成交分布</h2><p v-if="mode === 'history'">按指定交易日个股日 K 收盘价方向聚合；成交量单位为手，成交额单位为元</p><p v-else>按实时涨跌额分组；成交量单位为手，成交额单位为元</p></div><span v-if="data.quote_count != null" class="count-tag">覆盖 {{ data.quote_count.toLocaleString() }} 只<span v-if="data.failed_count"> · 请求失败 {{ data.failed_count }} 只</span></span></div>
        <div class="flow-grid"><div class="flow-table"><div class="flow-head"><span>方向</span><span>家数</span><span>成交量（手）</span><span>成交额（元）</span><span>家数占比</span><span>成交量占比</span><span>成交额占比</span></div>
          <div class="flow-row"><span class="direction up-text">上涨</span><strong>{{ data.directional.up.count.toLocaleString() }}</strong><span>{{ compactNumber(data.directional.up.volume) }}</span><span>{{ compactNumber(data.directional.up.amount) }}</span><span>{{ shareOf(data.directional.up.count, data.total_count) }}</span><span>{{ shareOf(data.directional.up.volume, data.total_volume_hand) }}</span><span>{{ shareOf(data.directional.up.amount, data.total_amount) }}</span></div>
          <div class="flow-row"><span class="direction down-text">下跌</span><strong>{{ data.directional.down.count.toLocaleString() }}</strong><span>{{ compactNumber(data.directional.down.volume) }}</span><span>{{ compactNumber(data.directional.down.amount) }}</span><span>{{ shareOf(data.directional.down.count, data.total_count) }}</span><span>{{ shareOf(data.directional.down.volume, data.total_volume_hand) }}</span><span>{{ shareOf(data.directional.down.amount, data.total_amount) }}</span></div>
          <div class="flow-row"><span class="direction flat-text">平盘</span><strong>{{ data.directional.flat.count.toLocaleString() }}</strong><span>{{ compactNumber(data.directional.flat.volume) }}</span><span>{{ compactNumber(data.directional.flat.amount) }}</span><span>{{ shareOf(data.directional.flat.count, data.total_count) }}</span><span>{{ shareOf(data.directional.flat.volume, data.total_volume_hand) }}</span><span>{{ shareOf(data.directional.flat.amount, data.total_amount) }}</span></div></div>
          <div class="arms-metrics"><div class="arms-metric"><span>成交量阿姆氏指标</span><strong>{{ armsValue(data.arms_index?.volume) }}</strong></div><div class="arms-metric"><span>成交额阿姆氏指标</span><strong>{{ armsValue(data.arms_index?.amount) }}</strong></div></div>
        </div>
      </section>
      <p class="market-asof">{{ mode === 'history' ? '所选交易日' : '实时快照时间' }}：{{ mode === 'history' ? data.trade_date : new Date(data.as_of).toLocaleString('zh-CN', { hour12: false }) }} · 统计总家数 {{ data.total_count.toLocaleString() }} · 查询耗时 {{ data.elapsed_seconds }} 秒</p>
    </template>
</template>
