/* 服务器监控大屏 · 从 Flask API 拉取真实聚合数据并用 ECharts 渲染 */

const C = {
  green: "#22e06b", yellow: "#f5c211", orange: "#ff7a2f", red: "#ff3b5c",
  cyan: "#22d3ee", blue: "#3b82f6", purple: "#a855f7", text: "#cfe6ff",
  dim: "#6f92bd", grid: "rgba(80,140,220,.12)",
};
const PALETTE = [C.cyan, C.blue, C.purple, C.green, C.orange, C.yellow, C.red];
const api = (p) => fetch("/api/" + p).then((r) => r.json());
const charts = {};
const init = (id) => (charts[id] = charts[id] || echarts.init(document.getElementById(id)));
const axisBase = {
  axisLine: { lineStyle: { color: C.dim } },
  axisLabel: { color: C.dim, fontSize: 10 },
  splitLine: { lineStyle: { color: C.grid } },
};
const barColor = (v) => (v >= 85 ? C.red : v >= 70 ? C.orange : v >= 50 ? C.yellow : C.green);

/* 时钟 */
function tickClock() {
  document.getElementById("clock").textContent = new Date().toLocaleTimeString("zh-CN");
}
setInterval(tickClock, 1000); tickClock();

/* KPI 概览 */
async function loadOverview() {
  const o = await api("overview");
  document.getElementById("k-total").textContent = o.total;
  document.getElementById("k-online").textContent = o.online;
  document.getElementById("k-warning").textContent = o.warning;
  document.getElementById("k-health").innerHTML = o.avg_health + '<small>/100</small>';
  document.getElementById("k-cpu").innerHTML = o.avg_cpu + '<small>%</small>';
  document.getElementById("k-alarms").innerHTML = o.alarms + ' <small>/ ' + o.alarms_critical + '</small>';
  document.getElementById("snapshot").textContent = "数据快照 " + o.snapshot;
  renderGauge(o.avg_health);
  renderResource(o);
}

/* TOP-10 横向条形 */
async function loadTop(metric, id, unit) {
  const data = (await api("top/" + metric)).reverse();
  init(id).setOption({
    grid: { left: 68, right: 46, top: 10, bottom: 20 },
    tooltip: { trigger: "axis", formatter: (p) => {
      const d = data[p[0].dataIndex]; return `${d.full}<br/>${p[0].value}${unit}`; } },
    xAxis: { type: "value", max: 100, ...axisBase },
    yAxis: { type: "category", data: data.map((d) => d.hostname), ...axisBase,
             axisLabel: { color: C.text, fontSize: 10 } },
    series: [{
      type: "bar", barWidth: 11,
      data: data.map((d) => ({ value: d.value, itemStyle: { color: barColor(d.value), borderRadius: 5 } })),
      label: { show: true, position: "right", color: C.text, fontSize: 10, formatter: "{c}" + unit },
    }],
  });
}

/* 健康分仪表 */
function renderGauge(score) {
  const color = score >= 70 ? C.green : score >= 45 ? C.yellow : C.red;
  init("gauge").setOption({
    series: [{
      type: "gauge", radius: "88%", startAngle: 220, endAngle: -40, min: 0, max: 100,
      progress: { show: true, width: 14, itemStyle: { color } },
      axisLine: { lineStyle: { width: 14, color: [[1, "rgba(80,140,220,.15)"]] } },
      axisTick: { show: false }, splitLine: { show: false },
      axisLabel: { color: C.dim, fontSize: 9, distance: 14 }, pointer: { show: false },
      detail: { valueAnimation: true, fontSize: 44, fontWeight: 700, color,
                offsetCenter: [0, 0], formatter: "{value}" },
      title: { offsetCenter: [0, "32%"], color: C.dim, fontSize: 12 },
      data: [{ value: score, name: "健康分" }],
    }],
  });
}

/* 机房分布环图 */
async function loadDist() {
  const data = await api("distribution/idc");
  init("dist").setOption({
    tooltip: { trigger: "item", formatter: "{b}: {c} 台 ({d}%)" },
    legend: { bottom: 0, textStyle: { color: C.dim, fontSize: 10 }, icon: "circle" },
    color: PALETTE,
    series: [{
      type: "pie", radius: ["42%", "66%"], center: ["50%", "44%"],
      itemStyle: { borderColor: "#06101f", borderWidth: 2 },
      label: { color: C.text, fontSize: 10, formatter: "{b}\n{c}台" },
      data,
    }],
  });
}

/* 平均资源使用率 */
function renderResource(o) {
  const rows = [["CPU", o.avg_cpu], ["内存", o.avg_mem], ["磁盘", o.avg_disk]];
  init("resource").setOption({
    grid: { left: 60, right: 46, top: 20, bottom: 20 },
    tooltip: { trigger: "axis", valueFormatter: (v) => v + "%" },
    xAxis: { type: "value", max: 100, ...axisBase },
    yAxis: { type: "category", data: rows.map((r) => r[0]), ...axisBase,
             axisLabel: { color: C.text, fontSize: 13 } },
    series: [{
      type: "bar", barWidth: 22,
      data: rows.map((r) => ({ value: r[1], itemStyle: {
        borderRadius: 11,
        color: new echarts.graphic.LinearGradient(0, 0, 1, 0,
          [{ offset: 0, color: C.blue }, { offset: 1, color: barColor(r[1]) }]),
      } })),
      label: { show: true, position: "right", color: C.text, formatter: "{c}%" },
    }],
  });
}

/* 集群资源趋势 */
async function loadTrend() {
  const t = await api("trend");
  const area = (c) => new echarts.graphic.LinearGradient(0, 0, 0, 1,
    [{ offset: 0, color: c + "66" }, { offset: 1, color: c + "00" }]);
  init("trend").setOption({
    tooltip: { trigger: "axis" },
    legend: { data: ["CPU %", "内存 %"], textStyle: { color: C.dim }, top: 0 },
    grid: { left: 45, right: 25, top: 34, bottom: 26 },
    xAxis: { type: "category", boundaryGap: false, data: t.ts, ...axisBase,
             axisLabel: { color: C.dim, fontSize: 9, interval: Math.floor(t.ts.length / 8) } },
    yAxis: { type: "value", max: 100, ...axisBase },
    series: [
      { name: "CPU %", type: "line", smooth: true, showSymbol: false, data: t.cpu,
        lineStyle: { color: C.orange, width: 2 }, areaStyle: { color: area(C.orange) } },
      { name: "内存 %", type: "line", smooth: true, showSymbol: false, data: t.memory,
        lineStyle: { color: C.cyan, width: 2 }, areaStyle: { color: area(C.cyan) } },
    ],
  });
}

/* 主机状态矩阵 (可点击) */
async function loadHosts() {
  const hosts = await api("hosts");
  const el = document.getElementById("hosts");
  el.innerHTML = hosts.map((h) => `
    <div class="host ${h.status}" data-id="${h.hostid}" data-name="${h.hostname}"
         title="${h.hostname} · ${h.idc} · 负责人${h.owner} · ${h.model}">
      ${h.hostid}
      <span class="m">CPU ${h.cpu}% · 健康 ${h.health}</span>
    </div>`).join("");
  el.querySelectorAll(".host").forEach((n) =>
    n.addEventListener("click", () => openHostTrend(n.dataset.id, n.dataset.name)));
}

/* 告警图表 */
const LEVEL_COLOR = { critical: C.red, major: C.orange, minor: C.yellow, info: C.blue };
const LEVEL_CN = { critical: "严重", major: "重要", minor: "次要", info: "提示" };
async function loadAlarms() {
  const s = await api("alarms/stats");
  init("alarmLevel").setOption({
    tooltip: { trigger: "item", formatter: "{b}: {c} ({d}%)" },
    legend: { bottom: 0, textStyle: { color: C.dim, fontSize: 10 } },
    series: [{
      type: "pie", roseType: "radius", radius: ["25%", "62%"], center: ["50%", "44%"],
      itemStyle: { borderColor: "#06101f", borderWidth: 2 },
      label: { color: C.text, fontSize: 10, formatter: "{b}\n{c}" },
      data: s.by_level.map((d) => ({ name: LEVEL_CN[d.name] || d.name, value: d.value,
        itemStyle: { color: LEVEL_COLOR[d.name] || C.blue } })),
    }],
  });
  const cats = s.by_category;
  init("alarmCat").setOption({
    grid: { left: 40, right: 24, top: 20, bottom: 24 },
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: cats.map((c) => c.name), ...axisBase,
             axisLabel: { color: C.text, fontSize: 11 } },
    yAxis: { type: "value", ...axisBase },
    series: [{
      type: "bar", barWidth: 22, data: cats.map((c) => c.value),
      itemStyle: { borderRadius: [4, 4, 0, 0],
        color: new echarts.graphic.LinearGradient(0, 0, 0, 1,
          [{ offset: 0, color: C.cyan }, { offset: 1, color: C.blue }]) },
      label: { show: true, position: "top", color: C.text, fontSize: 11 },
    }],
  });
}

/* 实时告警滚动 */
async function loadTicker() {
  const rows = await api("alarms/recent");
  const li = (a) => `<li>
      <span class="tag ${a.level}">${LEVEL_CN[a.level]}</span>
      <span class="who">${a.hostname}</span>
      <span class="msg">${a.category} · ${a.message}</span>
      <span class="t">${a.ts_label}</span></li>`;
  document.querySelector("#ticker ul").innerHTML = rows.map(li).join("") + rows.map(li).join("");
}

/* 主机 CPU 走势弹层 (任务三B 风格) */
async function openHostTrend(hostid, name) {
  document.getElementById("modal").style.display = "flex";
  document.getElementById("modal-title").textContent = name + " · CPU 使用率走势 (近7天逐小时)";
  const t = await api("host_trend/" + hostid);
  const ch = echarts.init(document.getElementById("hostTrend"));
  ch.setOption({
    tooltip: { trigger: "axis" },
    grid: { left: 45, right: 25, top: 20, bottom: 30 },
    xAxis: { type: "category", boundaryGap: false, data: t.ts, ...axisBase,
             axisLabel: { color: C.dim, fontSize: 9, interval: Math.floor(t.ts.length / 10) } },
    yAxis: { type: "value", max: 100, ...axisBase },
    series: [{ type: "line", smooth: true, showSymbol: false, data: t.cpu,
      lineStyle: { color: C.cyan, width: 2 },
      areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1,
        [{ offset: 0, color: C.cyan + "66" }, { offset: 1, color: C.cyan + "00" }]) } }],
  });
  charts.__modal = ch;
}
function closeModal() {
  document.getElementById("modal").style.display = "none";
  if (charts.__modal) { charts.__modal.dispose(); delete charts.__modal; }
}
window.closeModal = closeModal;

/* 编排 */
async function refresh() {
  await Promise.all([
    loadOverview(), loadTop("cpu", "topCpu", "%"), loadTop("disk", "topDisk", "%"),
    loadDist(), loadTrend(), loadHosts(), loadAlarms(), loadTicker(),
  ]);
}
refresh();
setInterval(refresh, 30000);
window.addEventListener("resize", () => Object.values(charts).forEach((c) => c && c.resize()));
