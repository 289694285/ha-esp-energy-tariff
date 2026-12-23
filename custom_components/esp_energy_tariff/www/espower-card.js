// espower-card.js — 用电看板（重庆居民阶梯电价 + 实时电表）
// 数据来自 IoTrix 采集器 (ddsu666)，历史柱状图走 HA history WebSocket

const ESPOWER_DEFAULT = {
  title: '用电看板',
  meter_name: 'ESP 电表 · 重庆居民阶梯电价',
  year: 2026,
  // 实时电气参数
  e_voltage: 'sensor.cai_ji_qi_dian_ya',
  e_current: 'sensor.cai_ji_qi_dian_liu',
  e_power: 'sensor.cai_ji_qi_gong_lu',
  e_apparent: 'sensor.cai_ji_qi_shi_zai_gong_lu',
  e_pf: 'sensor.cai_ji_qi_gong_lu_yin_shu',
  e_freq: 'sensor.cai_ji_qi_jiao_liu_dian_pin_lu',
  // 电量 / 电费
  e_today_kwh: 'sensor.cai_ji_qi_jin_ri_yong_dian_liang',
  e_total_kwh: 'sensor.cai_ji_qi_zong_yong_dian_liang',
  e_yesterday_kwh: 'sensor.zhu_cheng_cai_ji_qi_zuo_ri_yong_dian_liang',
  e_today_fee: 'sensor.zhu_cheng_cai_ji_qi_jin_ri_dian_fei',
  e_total_fee: 'sensor.zhu_cheng_cai_ji_qi_zong_dian_fei',
  // 天气（可在卡片配置里用 weather_entity 覆盖）
  weather_entity: 'weather.jiang_bei',
  // 徽章文字与点击跳转的设备页（均可在卡片配置里覆盖）
  badge_text: 'ESP 电表',
  meter_device: '782d18e83e67c2ba46f76308464c52cc',
  // 重庆居民"一户一表"年阶梯电价（不满1千伏，渝价〔2015〕268号，2026年仍执行）
  // 第一档 0-2400度 ¥0.52 / 第二档 2401-4800度 ¥0.57 / 第三档 4801度以上 ¥0.82
  tier1_max: 2400, tier2_max: 4800,
  tier1_price: 0.52,
  tier2_price: 0.57,
  tier3_price: 0.82,
};

class ESPowerCard extends HTMLElement {
  setConfig(config) {
    this.cfg = { ...ESPOWER_DEFAULT, ...(config || {}), year: new Date().getFullYear() };
    this._dash = null;
    this._loaded = false;
    if (!this._timer) {
      this._timer = setInterval(() => this._loadHistory(), 300000); // 5 min
    }
    this.render();
  }

  set hass(hass) {
    this._hass = hass;
    if (hass && !this._loaded) {
      this._loaded = true;
      this._loadHistory();
    }
    this.render();
  }

  connectedCallback() {
    if (!this._timer && this.cfg) {
      this._timer = setInterval(() => this._loadHistory(), 300000);
    }
    if (!this._clickBound) {
      this._clickBound = true;
      this.addEventListener('click', (e) => {
        const a = e.target && e.target.closest && e.target.closest('[data-meter-link]');
        if (!a) return;
        const href = a.getAttribute('href');
        if (!href) return;
        e.preventDefault();
        e.stopPropagation();
        window.location.assign(href);
      });
    }
  }
  disconnectedCallback() {
    if (this._timer) { clearInterval(this._timer); this._timer = null; }
  }

  _num(eid) {
    if (!this._hass) return null;
    const st = this._hass.states[eid];
    if (!st) return null;
    const v = parseFloat(st.state);
    return isNaN(v) || !isFinite(v) ? null : v;
  }
  _fmt(v, digits = 2) {
    if (v === null || v === undefined) return '--';
    return Number(v).toFixed(digits);
  }
  async _loadHistory() {
    if (!this._hass) return;
    try {
      // 看板全部统计统一取自「ESP电表换算（重庆阶梯电价）」集成
      const d = await this._hass.callWS({ type: 'esp_energy_tariff/dashboard' });
      this._dash = d && d.source === 'esp_energy_tariff' ? d : null;
      this.render();
    } catch (e) {
      // 集成尚未加载时保留空值，不落到旧的 history 估算口径
      this._dash = null;
    }
  }

  // 24 小时用电：优先对功率历史积分 (W -> kWh)，无结果则回退日累计电量增量
  _hourly() {
    const byPower = this._hourlyFromPower();
    if (byPower.some(v => v > 0)) return byPower;
    return this._hourlyFromCumulative();
  }

  _hourlyFromPower() {
    const out = Array(24).fill(0);
    const h = this._hist && this._hist[this.cfg.e_power];
    if (!h || h.length < 2) return out;
    const today = new Date().toDateString();
    const pts = [];
    for (const p of h) {
      const t = new Date(p.last_changed || p.t || p.last_updated);
      if (t.toDateString() !== today) continue;
      const v = parseFloat(p.state);
      if (isNaN(v) || !isFinite(v)) continue;
      pts.push({ t: t.getTime(), v: Math.abs(v) });
    }
    pts.sort((a, b) => a.t - b.t);
    for (let i = 1; i < pts.length; i++) {
      const dtH = (pts[i].t - pts[i - 1].t) / 3600000;
      if (dtH <= 0 || dtH > 2) continue; // 跳过异常大间隔
      const hr = new Date(pts[i].t).getHours();
      out[hr] += ((pts[i].v + pts[i - 1].v) / 2) * dtH / 1000; // kWh
    }
    return out.map(x => Math.round(x * 1000) / 1000);
  }

  _hourlyFromCumulative() {
    const out = Array(24).fill(0);
    const h = this._hist && this._hist[this.cfg.e_today_kwh];
    if (!h || h.length < 2) return out;
    const today = new Date().toDateString();
    const pts = [];
    for (const p of h) {
      const t = new Date(p.last_changed || p.t || p.last_updated);
      if (t.toDateString() !== today) continue;
      const v = parseFloat(p.state);
      if (isNaN(v) || !isFinite(v)) continue;
      pts.push({ t: t.getTime(), v });
    }
    pts.sort((a, b) => a.t - b.t);
    for (let i = 1; i < pts.length; i++) {
      const d = pts[i].v - pts[i - 1].v;
      if (d <= 0 || d > 50) continue; // 跳过归零/异常跳变
      out[new Date(pts[i].t).getHours()] += d;
    }
    return out.map(x => Math.round(x * 1000) / 1000);
  }

  // 近 10 天用电/电费：每日累计值取当天最大
  _last10(eid) {
    const out = Array(10).fill(null);
    const h = this._hist && this._hist[eid];
    if (!h || !h.length) return out;
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const days = [];
    for (let i = 9; i >= 0; i--) {
      const d = new Date(today.getTime() - i * 86400000);
      days.push(d.toDateString());
    }
    const idx = {};
    days.forEach((d, i) => idx[d] = i);
    for (const p of h) {
      const t = new Date(p.last_changed || p.t || p.last_updated);
      const i = idx[t.toDateString()];
      if (i === undefined) continue;
      const v = parseFloat(p.state);
      if (isNaN(v) || !isFinite(v)) continue;
      out[i] = out[i] === null ? v : Math.max(out[i], v);
    }
    return out.map(v => v === null ? 0 : Math.round(v * 100) / 100);
  }

  // 近 12 个月每月用电：日累计实体每天归零，取每日最大值再按月求和
  _monthly(eid) {
    const h = this._hist && this._hist[eid];
    const now = new Date();
    const idx = {};
    for (let i = 11; i >= 0; i--) {
      const d = new Date(now.getFullYear(), now.getMonth() - i, 1);
      idx[`${d.getFullYear()}-${d.getMonth()}`] = 11 - i;
    }
    const daily = {};
    if (h && h.length) {
      for (const p of h) {
        const t = new Date(p.last_changed || p.t || p.last_updated);
        if (t > now) continue;
        const mi = idx[`${t.getFullYear()}-${t.getMonth()}`];
        if (mi === undefined) continue;
        const v = parseFloat(p.state);
        if (isNaN(v) || !isFinite(v)) continue;
        const dk = t.toDateString();
        daily[dk] = Math.max(daily[dk] === undefined ? 0 : daily[dk], v);
      }
    }
    const sums = Array(12).fill(0);
    for (const dk of Object.keys(daily)) {
      const d = new Date(dk);
      const mi = idx[`${d.getFullYear()}-${d.getMonth()}`];
      if (mi !== undefined) sums[mi] += daily[dk];
    }
    return sums.map(v => Math.round(v * 100) / 100);
  }

  // 当月累计：日累计实体每天归零，取每日最大值再累加
  _monthSum(eid) {
    const h = this._hist && this._hist[eid];
    if (!h || !h.length) return null;
    const now = new Date();
    const monthStart = new Date(now.getFullYear(), now.getMonth(), 1);
    const daily = {};
    for (const p of h) {
      const t = new Date(p.last_changed || p.t || p.last_updated);
      if (t < monthStart || t > now) continue;
      const v = parseFloat(p.state);
      if (isNaN(v) || !isFinite(v)) continue;
      const k = t.toDateString();
      daily[k] = Math.max(daily[k] === undefined ? 0 : daily[k], v);
    }
    const vals = Object.values(daily);
    if (!vals.length) return null;
    return Math.round(vals.reduce((a, b) => a + b, 0) * 100) / 100;
  }

  _tier() {
    if (this._dash && this._dash.tier) return this._dash.tier;
    const total = this._num(this.cfg.e_total_kwh) || 0;
    const c = this.cfg;
    if (total <= c.tier1_max) return 1;
    if (total <= c.tier2_max) return 2;
    return 3;
  }

  _barChart(values, labels, color, suffix) {
    const n = values.length;
    const W = 620, H = n >= 12 ? 180 : 158, pad = 22, gap = n >= 12 ? 4 : 6;
    const plotBottom = H - 32, plotH = H - 56;
    const max = Math.max(...values, 0.0001);
    const isEmpty = !values.some(v => v > 0);
    const bw = (W - pad * 2 - gap * (n - 1)) / n;
    let bars = '';
    for (let i = 0; i < n; i++) {
      const v = values[i] || 0;
      const h = isEmpty ? 2 : Math.max(1, (v / max) * plotH);
      const x = pad + i * (bw + gap);
      const y = plotBottom - h;
      const lbl = labels && labels[i] !== undefined ? labels[i] : '';
      bars += `<g><rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${h.toFixed(1)}" rx="2" fill="${color}" opacity="${isEmpty ? 0.18 : (v > 0 ? 0.92 : 0.25)}"/>` +
        (v > 0 ? `<text x="${(x + bw / 2).toFixed(1)}" y="${(y - 4).toFixed(1)}" text-anchor="middle" class="esp-bl">${v}</text>` : '') +
        `<text x="${(x + bw / 2).toFixed(1)}" y="${H - 11}" text-anchor="middle" class="esp-xl">${lbl}</text></g>`;
    }
    let grid = '';
    for (let g = 1; g <= 3; g++) {
      const gy = (plotBottom - plotH * g / 4).toFixed(1);
      grid += `<line x1="${pad}" y1="${gy}" x2="${W - pad}" y2="${gy}" stroke="rgba(0,0,0,.07)"/>`;
    }
    const emptyTx = isEmpty
      ? `<text x="${W / 2}" y="${(plotBottom) / 2}" text-anchor="middle" class="esp-empty">暂无用电数据</text>` : '';
    const useGrad = color === 'grad';
    const fill = useGrad ? 'url(#espBarGrad)' : color;
    return `<svg viewBox="0 0 ${W} ${H}" class="esp-svg" style="aspect-ratio:${W}/${H}">` +
      `<defs><linearGradient id="espBarGrad" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#f59e0b"/><stop offset="1" stop-color="#d97706"/></linearGradient></defs>` +
      grid +
      `<line x1="${pad}" y1="${plotBottom}" x2="${W - pad}" y2="${plotBottom}" stroke="rgba(0,0,0,.18)"/>` +
      bars.replace(/fill="[^"]*"/g, `fill="${fill}"`) + emptyTx + `</svg>`;
  }

  render() {
    if (!this.cfg || !this._hass) return;
    const c = this.cfg;
    const dash = this._dash || {};
    if (dash.source === 'esp_energy_tariff') {
      c.tier1_max = dash.tier1_max;
      c.tier2_max = dash.tier2_max;
      c.tier1_price = dash.tier1_price;
      c.tier2_price = dash.tier2_price;
      c.tier3_price = dash.tier3_price;
    }
    const n = (e, d) => this._fmt(this._num(e), d);

    const voltage = this._num(c.e_voltage);
    const current = this._num(c.e_current);
    const pf = this._num(c.e_pf);
    const freq = this._num(c.e_freq);
    const todayKwh = dash.today_kwh ?? this._num(c.e_today_kwh);
    const totalKwh = dash.year_kwh ?? this._num(c.e_total_kwh);
    const yestKwh = dash.yesterday_kwh ?? this._num(c.e_yesterday_kwh);
    const todayFee = dash.today_fee ?? this._num(c.e_today_fee);
    const totalFee = dash.year_fee ?? this._num(c.e_total_fee);

    // 天气块（红圈位置）
    const wst = this._hass.states[c.weather_entity] || {};
    const wa = wst.attributes || {};
    const WCOND = {
      'clear-night': ['晴夜', 'mdi:weather-night'],
      cloudy: ['阴', 'mdi:weather-cloudy'],
      fog: ['雾', 'mdi:weather-fog'],
      hail: ['冰雹', 'mdi:weather-hail'],
      lightning: ['闪电', 'mdi:weather-lightning'],
      'lightning-rainy': ['雷阵雨', 'mdi:weather-lightning-rainy'],
      partlycloudy: ['多云', 'mdi:weather-partly-cloudy'],
      pouring: ['大雨', 'mdi:weather-pouring'],
      rainy: ['雨', 'mdi:weather-rainy'],
      snowy: ['雪', 'mdi:weather-snowy'],
      'snowy-rainy': ['雨夹雪', 'mdi:weather-snowy-rainy'],
      sunny: ['晴', 'mdi:weather-sunny'],
      windy: ['大风', 'mdi:weather-windy'],
      'windy-variant': ['大风', 'mdi:weather-windy-variant'],
      exceptional: ['恶劣天气', 'mdi:weather-cloudy-alert'],
    };
    const [condTx, condIcon] = WCOND[wst.state] || ['--', 'mdi:weather-cloudy'];
    const wFmt = (v, d = 0) => (v === undefined || v === null || v === '' || isNaN(Number(v))) ? '--' : Number(v).toFixed(d);
    const weatherHtml = `
      <div class="esp-weather">
        <div class="esp-w-ico"><ha-icon icon="${condIcon}"></ha-icon></div>
        <div class="esp-w-main">
          <div class="esp-w-top">
            <span class="esp-w-temp">${wFmt(wa.temperature)}<small>°C</small></span>
            <span class="esp-w-city">${wa.friendly_name || '天气'} · ${condTx}</span>
          </div>
          <div class="esp-w-meta">体感 ${wFmt(wa.apparent_temperature)}° · 湿度 ${wFmt(wa.humidity)}% · 风速 ${wFmt(wa.wind_speed)} km/h</div>
        </div>
      </div>`;

    const tier = this._tier();
    const curPrice = tier === 1 ? c.tier1_price : tier === 2 ? c.tier2_price : c.tier3_price;
    const tierName = ['', '第一阶梯', '第二阶梯', '第三阶梯'][tier];
    const monthKwh = dash.month_kwh ?? 0;
    const monthFee = dash.month_fee ?? 0;
    const remain = tier === 3 ? null : Math.max(0, (tier === 1 ? c.tier1_max : c.tier2_max) - (totalKwh || 0));
    const remainText = remain === null
      ? '已超 ' + this._fmt((totalKwh || 0) - c.tier2_max, 1) + ' 度'
      : this._fmt(remain, 1) + ' 度';

    // 阶梯进度
    const t1p = Math.min(100, (totalKwh || 0) / c.tier1_max * 100);
    const t2p = Math.min(100, Math.max(0, ((totalKwh || 0) - c.tier1_max) / (c.tier2_max - c.tier1_max) * 100));
    const t3p = Math.min(100, Math.max(0, ((totalKwh || 0) - c.tier2_max) / (c.tier2_max - c.tier1_max) * 100));
    // 三档等刻度，总进度 = 三档各自百分比的均值；极小值留最小可见宽度
    const overall = (t1p + t2p + t3p) / 3;
    const fillPct = Math.max(0.4, overall);

    // 图表数据
    const hourly = dash.hourly || Array(24).fill(0);
    const hourlyTotal = hourly.reduce((a, b) => a + b, 0);
    const dayLabels = [];
    const td = new Date(); td.setHours(0, 0, 0, 0);
    for (let i = 9; i >= 0; i--) {
      const d = new Date(td.getTime() - i * 86400000);
      dayLabels.push((d.getMonth() + 1) + '/' + d.getDate());
    }
    const monthlyKwh = dash.monthly_kwh || Array(12).fill(0);
    const fee10 = dash.fee10 || Array(10).fill(0);
    const hourLabels = Array.from({ length: 24 }, (_, i) => i);
    const monthLabels = Array.from({ length: 12 }, (_, i) => {
      const d = new Date(td.getFullYear(), td.getMonth() - 11 + i, 1);
      return (d.getMonth() + 1) + '月';
    });

    const tierCards = [
      { name: '第一阶梯', cls: 'esp-tier-1', range: `0-${c.tier1_max}度`, price: c.tier1_price, pct: t1p, active: tier === 1, used: Math.min(totalKwh || 0, c.tier1_max) },
      { name: '第二阶梯', cls: 'esp-tier-2', range: `${c.tier1_max + 1}-${c.tier2_max}度`, price: c.tier2_price, pct: t2p, active: tier === 2, used: Math.max(0, Math.min(totalKwh || 0, c.tier2_max) - c.tier1_max) },
      { name: '第三阶梯', cls: 'esp-tier-3', range: `${c.tier2_max + 1}度以上`, price: c.tier3_price, pct: t3p, active: tier === 3, used: Math.max(0, (totalKwh || 0) - c.tier2_max) },
    ];

    let tiersHtml = tierCards.map(t => `
      <div class="esp-tier ${t.cls} ${t.active ? 'esp-tier-active' : ''}">
        <div class="esp-tier-head"><b>${t.name}</b><span>${t.range}</span>${t.active ? '<em>当前</em>' : ''}</div>
        <div class="esp-tier-price"><span>电价 <b>¥${t.price.toFixed(4)}</b>/度</span></div>
        <div class="esp-tier-bar"><i style="width:${t.pct.toFixed(1)}%"></i></div>
        <div class="esp-tier-foot">已用 ${t.used.toFixed(1)} 度 · ${t.pct.toFixed(0)}%</div>
      </div>`).join('');

    this.innerHTML = `
<style>
espower-card{display:block;width:100%;}
.esp-wrap{--esp-bg:transparent;--esp-card:rgba(255,255,255,.30);--esp-line:rgba(255,255,255,.55);--esp-o:#d97706;--esp-y:#d97706;--esp-blue:#1d73d2;--esp-tx:#1f2937;--esp-dim:#5b6678;
  background:transparent;backdrop-filter:none;-webkit-backdrop-filter:none;border:none;border-radius:0;padding:0;color:var(--esp-tx);font-family:system-ui,-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;font-size:13px;box-sizing:border-box;width:100%;max-width:1200px;margin:0 auto;}
.esp-wrap *{box-sizing:border-box;}
.esp-hero{background:transparent;border:none;border-bottom:1px solid rgba(0,0,0,.10);border-radius:0;padding:6px 2px 14px;}
.esp-hero-top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;}
.esp-meter-row{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;}
.esp-meter{font-weight:700;font-size:17px;color:var(--esp-tx);display:flex;align-items:center;gap:6px;}
.esp-meter .esp-bolt{color:var(--esp-y);}
.esp-year{font-size:12px;color:var(--esp-dim);}
.esp-badges{display:flex;gap:8px;flex-wrap:wrap;}
.esp-badge{border:1px solid rgba(0,0,0,.10);background:rgba(255,255,255,.45);color:#374151;border-radius:20px;padding:5px 13px;font-size:11px;white-space:nowrap;}
.esp-badge.on{background:var(--tier-bg,rgba(217,119,6,.14));border-color:var(--tier-bd,rgba(217,119,6,.45));color:var(--tier-c,var(--esp-o));font-weight:700;}
.esp-badge-t1{--tier-c:#d97706;--tier-bg:rgba(217,119,6,.14);--tier-bd:rgba(217,119,6,.45);}
.esp-badge-t2{--tier-c:#1d73d2;--tier-bg:rgba(29,115,210,.14);--tier-bd:rgba(29,115,210,.45);}
.esp-badge-t3{--tier-c:#dc2626;--tier-bg:rgba(220,38,38,.14);--tier-bd:rgba(220,38,38,.45);}
.esp-badge.price{color:var(--esp-tx);}
.esp-badge-link{text-decoration:none;cursor:pointer;transition:background .15s,border-color .15s,color .15s;}
.esp-badge-link:hover{background:rgba(29,115,210,.12);border-color:rgba(29,115,210,.45);color:var(--esp-blue);}
.esp-hero-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,4fr);gap:9px;margin-top:16px;align-items:start;}
.esp-hero-left{display:flex;flex-direction:column;align-items:stretch;justify-content:flex-start;gap:12px;min-width:0;}
.esp-total{flex:0 0 auto;}
.esp-big{font-size:58px;font-weight:800;color:var(--esp-o);line-height:1.05;letter-spacing:-1px;}
.esp-big small{font-size:16px;font-weight:600;margin-left:5px;color:var(--esp-o);}
.esp-big-sub{font-size:12px;color:var(--esp-dim);margin-bottom:6px;}
.esp-weather{display:flex;align-items:center;gap:10px;flex:0 0 auto;width:calc(100% - 6.75px);background:rgba(255,255,255,.30);border:1px solid var(--esp-line);border-radius:10px;padding:10px 14px;min-width:0;}
.esp-w-ico{display:flex;align-items:center;color:var(--esp-blue);}
.esp-w-ico ha-icon{--mdc-icon-size:32px;width:32px;height:32px;}
.esp-w-main{min-width:0;}
.esp-w-top{display:flex;align-items:baseline;gap:8px;white-space:nowrap;}
.esp-w-temp{font-size:26px;font-weight:800;color:var(--esp-blue);line-height:1.1;}
.esp-w-temp small{font-size:12px;font-weight:600;margin-left:1px;}
.esp-w-city{font-size:11px;color:var(--esp-dim);}
.esp-w-meta{font-size:10px;color:var(--esp-dim);margin-top:3px;white-space:nowrap;}
.esp-cells{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:9px;}
.esp-cells .esp-cell{padding:10px 12px;}
.esp-cells .esp-cell .k{font-size:11px;}
.esp-cells .esp-cell .v{font-size:18px;}
.esp-cell-blank{background:transparent!important;border-color:transparent!important;}
@media(max-width:900px){
  .esp-hero-grid{grid-template-columns:1fr;gap:14px;}
  .esp-hero-left{flex-direction:row;flex-wrap:wrap;align-items:center;gap:12px;}
  .esp-weather{flex:0 0 auto;width:100%;margin-left:0;}
  .esp-cells{grid-template-columns:repeat(2,minmax(0,1fr));}
  .esp-cell-blank{display:none;}
  .esp-badges{justify-content:flex-start;}
  .esp-big{font-size:46px;}
}
.esp-cell{background:rgba(255,255,255,.30);border:1px solid var(--esp-line);border-radius:9px;padding:8px 9px;min-width:0;}
.esp-cell .k{font-size:10px;color:var(--esp-dim);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.esp-cell .v{font-size:17px;font-weight:700;margin-top:3px;color:var(--esp-tx);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.esp-cell .v.o{color:var(--esp-o);} .esp-cell .v.b{color:var(--esp-blue);}
.esp-sec{margin-top:14px;}
.esp-sec-t{font-size:12px;font-weight:700;color:var(--esp-tx);margin:0 0 8px;display:flex;align-items:center;gap:6px;}
.esp-sec-t .bar{width:3px;height:12px;background:var(--esp-o);border-radius:2px;}
.esp-tierbar{height:24px;border-radius:6px;overflow:hidden;position:relative;border:1px solid var(--esp-line);background:rgba(255,255,255,.32);}
.esp-tierbar .track{position:absolute;inset:0;display:flex;}
.esp-tierbar .zone{height:100%;flex:1;display:flex;align-items:center;justify-content:center;font-size:10px;font-weight:600;color:rgba(0,0,0,.48);white-space:nowrap;overflow:hidden;}
.esp-tierbar .z1{background:rgba(245,158,11,.14);border-right:1px solid rgba(0,0,0,.10);}
.esp-tierbar .z2{background:rgba(29,115,210,.12);border-right:1px solid rgba(0,0,0,.10);}
.esp-tierbar .z3{background:rgba(220,38,38,.10);}
.esp-tierbar .fill{position:absolute;left:0;top:0;height:100%;background:linear-gradient(90deg,#f59e0b,#d97706);border-radius:6px 0 0 6px;min-width:4px;transition:width .6s ease;}
.esp-tierbar .fill-tx{position:absolute;right:9px;top:50%;transform:translateY(-50%);font-size:10px;font-weight:700;color:#1f2937;text-shadow:0 1px 2px rgba(255,255,255,.85);}
@media(max-width:900px){.esp-tierbar .zone{font-size:0;}}
.esp-tiers{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-top:9px;}
.esp-tier-1{--tc:#d97706;--tbg:rgba(245,158,11,.14);--tbd:rgba(217,119,6,.35);}
.esp-tier-2{--tc:#1d73d2;--tbg:rgba(29,115,210,.12);--tbd:rgba(29,115,210,.35);}
.esp-tier-3{--tc:#dc2626;--tbg:rgba(220,38,38,.10);--tbd:rgba(220,38,38,.35);}
.esp-tier{background:var(--tbg,rgba(255,255,255,.30));border:1px solid var(--tbd,var(--esp-line));border-left:3px solid var(--tc,var(--esp-o));border-radius:9px;padding:9px;}
.esp-tier-active{box-shadow:0 0 0 1px var(--tc,var(--esp-o));}
.esp-tier-head{display:flex;align-items:center;gap:5px;flex-wrap:wrap;}
.esp-tier-head b{font-size:12px;color:var(--tc,var(--esp-tx));} .esp-tier-head span{font-size:10px;color:var(--esp-dim);}
.esp-tier-head em{font-style:normal;font-size:9px;background:var(--tc,var(--esp-o));color:#fff;border-radius:8px;padding:1px 6px;font-weight:700;}
.esp-tier-price{display:flex;gap:10px;font-size:10px;color:var(--esp-dim);margin:7px 0;}
.esp-tier-price b{color:var(--tc,var(--esp-y));font-size:11px;}
.esp-tier-bar{height:5px;border-radius:3px;background:rgba(0,0,0,.10);overflow:hidden;}
.esp-tier-bar i{display:block;height:100%;background:var(--tc,var(--esp-o));border-radius:3px;}
.esp-tier-foot{font-size:10px;color:var(--esp-dim);margin-top:5px;}
.esp-fg{background:rgba(255,255,255,.30);border:1px solid var(--esp-line);border-radius:9px;padding:10px;margin-top:8px;}
.esp-fg-head{display:flex;justify-content:space-between;font-size:11px;color:var(--esp-dim);margin-bottom:7px;}
.esp-fg-head b{color:var(--esp-tx);}
.esp-svg{width:100%;height:auto;display:block;}
.esp-bl{fill:var(--esp-y);font-size:9px;font-weight:700;}
.esp-xl{fill:var(--esp-dim);font-size:9px;}
.esp-empty{fill:rgba(0,0,0,.40);font-size:11px;}
.esp-sec-n{margin-left:auto;font-size:11px;color:var(--esp-dim);font-weight:500;}
.esp-note{font-size:10px;color:var(--esp-dim);text-align:center;margin-top:4px;}
.esp-split{display:grid;grid-template-columns:1fr 1fr;gap:10px;}
@media(max-width:900px){.esp-split{grid-template-columns:1fr;}}
.esp-panel{background:rgba(255,255,255,.30);border:1px solid var(--esp-line);border-radius:10px;padding:10px;}
.esp-panel .ph{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:6px;}
.esp-panel .ph .t{font-size:11px;color:var(--esp-tx);font-weight:700;}
.esp-panel .ph .n{font-size:18px;font-weight:800;color:var(--esp-o);}
.esp-panel .ph .n small{font-size:10px;color:var(--esp-dim);font-weight:500;margin-left:2px;}
</style>
<div class="esp-wrap">
  <div class="esp-hero">
    <div class="esp-hero-top">
      <div class="esp-meter-row">
        <span class="esp-meter"><span class="esp-bolt">⚡</span>${c.meter_name}</span>
      </div>
      <div class="esp-badges">
        <a class="esp-badge esp-badge-link" data-meter-link href="/config/devices/device/${c.meter_device}" title="查看电表设备详情">${c.badge_text}</a>
        <span class="esp-badge on esp-badge-t${tier}">${tierName}</span>
        <span class="esp-badge price">当前电价 ¥${curPrice.toFixed(4)}</span>
      </div>
    </div>
    <div class="esp-hero-grid">
      <div class="esp-hero-left">
        ${weatherHtml}
        <div class="esp-total">
          <div class="esp-big-sub">${c.year} 年累计用量</div>
          <div class="esp-big">${this._fmt(totalKwh, 1)}<small>度</small></div>
        </div>
      </div>
      <div class="esp-cells">
        <div class="esp-cell"><div class="k">今日用电</div><div class="v o">${this._fmt(todayKwh, 2)} 度</div></div>
        <div class="esp-cell"><div class="k">今日电费</div><div class="v">¥${this._fmt(todayFee, 2)}</div></div>
        <div class="esp-cell"><div class="k">当月用电</div><div class="v o">${this._fmt(monthKwh, 2)} 度</div></div>
        <div class="esp-cell"><div class="k">当月电费</div><div class="v">¥${this._fmt(monthFee, 2)}</div></div>
        <div class="esp-cell"><div class="k">当前电价</div><div class="v">¥${curPrice.toFixed(4)}</div></div>
        <div class="esp-cell"><div class="k">电压</div><div class="v">${this._fmt(voltage, 1)} V</div></div>
        <div class="esp-cell"><div class="k">电流</div><div class="v">${this._fmt(current, 2)} A</div></div>
        <div class="esp-cell"><div class="k">功率因数</div><div class="v">${this._fmt(pf, 2)}</div></div>
        <div class="esp-cell esp-cell-blank"></div>
        <div class="esp-cell esp-cell-blank"></div>
        <div class="esp-cell"><div class="k">频率</div><div class="v">${this._fmt(freq, 2)} Hz</div></div>
        <div class="esp-cell"><div class="k">本阶剩余</div><div class="v">${remainText}</div></div>
      </div>
    </div>
  </div>

  <div class="esp-sec">
    <div class="esp-sec-t"><span class="bar"></span>年度阶梯进度</div>
    <div class="esp-tierbar">
      <div class="track">
        <div class="zone z1">第一档 0-${c.tier1_max}</div>
        <div class="zone z2">第二档 ${c.tier1_max + 1}-${c.tier2_max}</div>
        <div class="zone z3">第三档 ${c.tier2_max + 1}+</div>
      </div>
      <div class="fill" style="width:${fillPct.toFixed(2)}%"></div>
      <div class="fill-tx">已用 ${this._fmt(totalKwh, 1)} 度 · ${overall.toFixed(1)}%</div>
    </div>
    <div class="esp-tiers">${tiersHtml}</div>
  </div>

  <div class="esp-sec">
    <div class="esp-sec-t"><span class="bar"></span>今日 24 小时用电（度）<span class="esp-sec-n">合计 ${hourlyTotal.toFixed(2)} 度</span></div>
    ${this._barChart(hourly, hourLabels.map(h => h % 3 === 0 ? h : ''), 'grad', '')}
  </div>

  <div class="esp-split">
    <div class="esp-panel">
      <div class="ph"><span class="t">月度用电 · 每月</span><span class="n">${this._fmt(monthKwh, 2)}<small>度</small></span></div>
      ${this._barChart(monthlyKwh, monthLabels, '#e08a00', '度')}
    </div>
    <div class="esp-panel">
      <div class="ph"><span class="t">每日电费 · 近10天</span><span class="n">¥${this._fmt(todayFee, 2)}</span></div>
      ${this._barChart(fee10, dayLabels, '#1d73d2', '元')}
    </div>
  </div>

  <div class="esp-sec">
  </div>
</div>`;
  }

  getCardSize() { return 14; }
}

customElements.define('espower-card', ESPowerCard);
