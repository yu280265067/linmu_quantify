<script setup>
const props = defineProps({
  mode: { type: String, required: true },
  status: { type: Object, required: true },
  error: { type: String, default: '' },
  tradeDate: { type: String, default: '' },
})
const emit = defineEmits(['start', 'stop', 'update:tradeDate', 'open-stock'])
</script>

<template>
  <section class="panel scanner-panel">
    <div class="panel-heading scanner-heading">
      <div><h2>中证500形态扫描</h2><p v-if="mode === 'live'">盘中实时扫描：反包、孕线、首日20日突破 · 昨日成交量不低于近30日70%分位 · 排除涨停 · 同股20分钟去重</p><p v-else>指定交易日回溯：判断当日收盘形态，可结合 K 线观察信号日之后的走势</p></div>
      <div class="scanner-actions">
        <button v-if="mode === 'live'" class="refresh scan-start" @click="emit('start')" :disabled="status.running">启动实时扫描</button>
        <template v-else><label class="backtest-control">指定交易日<input :value="tradeDate" type="date" :disabled="status.running" @input="emit('update:tradeDate', $event.target.value)"></label><button class="refresh scan-backtest" @click="emit('start')" :disabled="status.running || !tradeDate">开始回溯扫描</button></template>
        <button class="refresh scan-stop" @click="emit('stop')" :disabled="!status.running">停止</button>
      </div>
    </div>
    <div v-if="error" class="error-banner scan-error">{{ error }}</div>
    <div class="scan-status"><span class="scan-state" :class="`state-${status.phase}`"><i></i>{{ status.message }}</span><span>进度 {{ status.scanned || 0 }} / {{ status.total || '—' }}</span><span>失败 {{ status.failed || 0 }}</span><span v-if="mode === 'history'">无该日数据 {{ status.skipped || 0 }}</span><span v-if="status.last_duration_seconds != null">耗时 {{ status.last_duration_seconds }} 秒</span><span v-if="status.last_run">最近运行 {{ new Date(status.last_run).toLocaleTimeString('zh-CN', { hour12: false }) }}</span></div>
    <div class="scan-table-wrap"><table class="scan-table"><thead><tr><th>代码</th><th>名称</th><th>形态</th><th>收盘价</th><th>放量倍数</th><th>昨日成交量分位</th><th>前日跌幅</th><th>昨振幅</th><th>突破幅度</th><th>{{ mode === 'history' ? '信号日期' : '触发时间' }}</th></tr></thead><tbody><tr v-if="!status.daily_signals?.length"><td colspan="10" class="empty">{{ status.message || (status.running ? '扫描中，信号出现后会显示在这里…' : '尚无扫描结果') }}</td></tr><tr v-for="signal in status.daily_signals" :key="signal.code"><td><button class="stock-link" @click="emit('open-stock', signal)">{{ signal.code }}</button></td><td><button class="stock-link stock-name-link" @click="emit('open-stock', signal)">{{ signal.name }}</button></td><td><span class="pattern-tags">{{ signal.patterns.join(' + ') }}</span></td><td>{{ signal.close }}</td><td>{{ signal.volume_ratio ?? '—' }}</td><td>{{ signal.yesterday_volume_percentile }}%</td><td>{{ signal.previous_drop_pct }}%</td><td>{{ signal.previous_amplitude_pct }}%</td><td>{{ signal.breakout_pct ?? '—' }}%</td><td>{{ signal.last_seen }}</td></tr></tbody></table></div>
  </section>
</template>
