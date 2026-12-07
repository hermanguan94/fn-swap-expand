const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((res) => setTimeout(res, ms));

// 主题：浅色/深色切换（localStorage 记忆）
(function initTheme(){
  const saved = localStorage.getItem("fnswap-theme");
  const theme = saved === "light" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", theme);
})();
function currentTheme(){ return document.documentElement.getAttribute("data-theme")==="light" ? "light" : "dark"; }
function updateThemeBtn(theme){
  const b = $("btnTheme"); if(!b) return;
  b.textContent = theme === "light" ? "☀️ 浅色" : "🌙 深色";
  b.title = "当前：" + (theme==="light"?"浅色":"深色") + "，点击切换";
}
function applyTheme(theme){
  document.documentElement.setAttribute("data-theme", theme);
  try { localStorage.setItem("fnswap-theme", theme); } catch(_) {}
  updateThemeBtn(theme);
}

function mb(kb) { return (kb / 1024).toFixed(0) + " MB"; }
function gb(kb) { return (kb / 1024 / 1024).toFixed(2) + " GB"; }
function logLine(s) {
  const el = $("log");
  el.textContent += (el.textContent ? "\n" : "") + s;
  el.scrollTop = el.scrollHeight;
}

async function api(path, opts) {
  const r = await fetch(path, opts);
  const ct = r.headers.get("content-type") || "";
  if (!ct.includes("json")) {
    const t = await r.text();
    throw new Error("非 JSON 响应：" + t.slice(0, 200));
  }
  return r.json();
}

function render(st) {
  $("badge").textContent = st.root ? "运行中" : "非 root";
  $("dot").className = "dot " + (st.root ? "ok" : "bad");
  $("who").textContent = st.root ? "root" : "非 root";
  $("mem").textContent = gb(st.mem_total_kb) + "（可用 " + gb(st.mem_available_kb) + "）";
  $("swap").textContent = gb(st.swap_used_kb) + " / " + gb(st.swap_total_kb);
  $("swapness").textContent = st.swappiness;
  $("noRootHint").hidden = !!st.root;
  if ($("portLine")) $("portLine").textContent = "安装设定的端口：" + (st.port != null ? st.port : "-") + "（仅记录/展示，不单独监听）";

  $("swCur").textContent = st.swappiness;
  $("swOrig").textContent = (st.swappiness_original != null) ? "（原始 " + st.swappiness_original + "）" : "（尚无原始记录）";
  $("swPersist").checked = !!st.swappiness_persist;
  if (!$("swVal").dataset.touched) $("swVal").value = st.swappiness;

  const tb = $("swaps").querySelector("tbody");
  tb.innerHTML = "";
  (st.swaps || []).forEach((s) => {
    const tr = document.createElement("tr");
    const tag = s.managed === "managed" ? "本应用" : "系统";
    tr.innerHTML =
      "<td>" + s.file + " <span class='tag " + s.managed + "'>" + tag + "</span></td>" +
      "<td>" + gb(s.size_kb) + "</td>" +
      "<td>" + gb(s.used_kb) + "</td>" +
      "<td>" + s.type + "</td>" +
      "<td>" + (s.persisted ? "✓ 已写入" : "<span class='muted'>未写入</span>") + "</td>";
    tb.appendChild(tr);
  });

  const sel = $("removeSel");
  sel.innerHTML = "";
  const swaps = (st.swaps || []);
  if (swaps.length === 0) {
    const o = document.createElement("option");
    o.textContent = "（当前没有 swap）";
    o.value = "";
    sel.appendChild(o);
    $("btnRemove").disabled = true;
  } else {
    swaps.forEach((s) => {
      const o = document.createElement("option");
      o.value = s.file;
      o.textContent = s.file + (s.managed === "managed" ? "" : "（系统/外部）") + " — 已用 " + gb(s.used_kb);
      sel.appendChild(o);
    });
    $("btnRemove").disabled = !st.root;
  }
  if (st.defaults) {
    if (!$("size").dataset.touched) $("size").value = st.defaults.size_mb;
    if (!$("path").dataset.touched) $("path").value = st.defaults.path;
  }
}

async function refresh() {
  try {
    const st = await api("api/status");
    if (!st.ok) throw new Error(st.error || "状态读取失败");
    render(st);
  } catch (e) {
    $("badge").textContent = "读取失败：" + e.message;
    logLine("状态读取失败：" + e.message);
  }
}

async function doAdd() {
  const size = parseInt($("size").value, 10);
  const path = $("path").value.trim();
  if (!size || size < 128) return logLine("请填写 ≥128 的整数 MB。");
  $("btnAdd").disabled = true;
  logLine("开始追加 " + path + "（" + size + " MB）…");
  try {
    const r = await api("api/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ size_mb: size, path: path, auto_enable: $("auto").checked }),
    });
    if (!r.ok) logLine("失败：" + r.error);
    else { logLine("已追加并启用：" + path + "（" + size + " MB）"); render(r); }
  } catch (e) {
    logLine("出错：" + e.message);
  } finally {
    $("btnAdd").disabled = false;
  }
}

async function doRemove() {
  const path = $("removeSel").value;
  if (!path) return;
  if (!confirm("确认移除并停用 " + path + " ？\n会 swapoff 并删除该 swap（文件类型会删文件、并清理 /etc/fstab 对应条目）。\n注意：若该 swap 里有较多已用数据，迁移到其它 swap 可能需要 1-3 分钟，请勿关闭页面。")) return;
  $("btnRemove").disabled = true;
  logLine("正在移除 " + path + "（大 swap 需迁移数据，可能要 1-3 分钟）…");
  try {
    const r = await api("api/remove", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: path }),
    });
    if (!r.ok) { logLine("失败：" + r.error); }
    else { logLine("已移除：" + path); render(r); }
    $("btnRemove").disabled = false;
    await refresh();
  } catch (e) {
    // 网关有响应超时：后端 swapoff 可能仍在继续，转为轮询状态
    logLine("接口未及时返回（可能是网关超时，后端仍在迁移），开始轮询结果…");
    await pollRemoved(path);
  }
}

async function pollRemoved(path) {
  for (let i = 0; i < 80; i++) {           // 最多约 4 分钟
    await sleep(3000);
    try {
      const st = await api("api/status");
      const still = (st.swaps || []).some((s) => s.file === path);
      if (!still) {
        logLine("✅ 已完成移除：" + path + "（已不在 swap 中）");
        render(st);
        $("btnRemove").disabled = !st.root;
        return true;
      }
      logLine("…仍在迁移，已等待 " + ((i + 1) * 3) + "s");
    } catch (_) { /* 忽略瞬时错误继续轮询 */ }
  }
  logLine("轮询超时：请刷新页面查看；若仍残留可再点一次移除。");
  $("btnRemove").disabled = false;
  await refresh();
  return false;
}

async function doSwappiness(restore) {
  const val = restore ? null : parseInt($("swVal").value, 10);
  if (!restore && (isNaN(val) || val < 0 || val > 100)) return logLine("swappiness 需为 0-100 的整数。");
  const btn = restore ? $("btnSwRestore") : $("btnSw");
  btn.disabled = true;
  logLine(restore ? "恢复 swappiness…" : ("设置 swappiness = " + val + " …"));
  try {
    const r = restore
      ? await api("api/swappiness/restore", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) })
      : await api("api/swappiness", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ value: val, persist: $("swPersist").checked }) });
    if (!r.ok) logLine("失败：" + r.error);
    else { logLine("完成，当前 swappiness = " + r.swappiness); render(r); }
  } catch (e) { logLine("出错：" + e.message); }
  finally { btn.disabled = false; }
}

let usageRows = [];
let usageTotal = 0;
let usageExpanded = false;
const USAGE_PREVIEW = 8;

function renderUsage() {
  const total = usageTotal;
  const rows = usageRows;
  const tb = $("usageTable").querySelector("tbody");
  tb.innerHTML = "";
  const shown = usageExpanded ? rows : rows.slice(0, USAGE_PREVIEW);
  shown.forEach((x) => {
    const pct = total > 0 ? (x.swap_kb / total * 100) : 0;
    const tr = document.createElement("tr");
    tr.innerHTML = "<td>" + x.name + " <span class='tag system'>" + x.procs + " 进程</span></td>" +
      "<td>" + gb(x.swap_kb) + "</td><td>" + pct.toFixed(1) + "%</td>";
    tb.appendChild(tr);
  });
  if (rows.length === 0) {
    const tr = document.createElement("tr");
    tr.innerHTML = "<td colspan='3' class='muted'>当前没有进程占用 swap</td>";
    tb.appendChild(tr);
  }
  const more = $("btnUsageMore");
  if (rows.length > USAGE_PREVIEW) {
    more.hidden = false;
    more.textContent = usageExpanded ? "收起" : ("展开全部 (" + rows.length + ")");
  } else {
    more.hidden = true;
  }
}

async function loadUsage() {
  $("btnUsage").disabled = true;
  try {
    const r = await api("api/swapusage");
    if (!r.ok) throw new Error(r.error || "读取失败");
    usageTotal = r.total_swap_kb || 0;
    usageRows = r.byname || [];
    $("swapUsageSum").textContent = "共 " + r.count + " 个进程占用 " + gb(usageTotal);
    renderUsage();
  } catch (e) {
    $("swapUsageSum").textContent = "读取失败：" + e.message;
    logLine("swap 占用读取失败：" + e.message);
  } finally {
    $("btnUsage").disabled = false;
  }
}

$("size").addEventListener("input", () => { $("size").dataset.touched = "1"; });
$("path").addEventListener("input", () => { $("path").dataset.touched = "1"; });
$("swVal").addEventListener("input", () => { $("swVal").dataset.touched = "1"; });
$("btnAdd").addEventListener("click", doAdd);
$("btnRemove").addEventListener("click", doRemove);
$("btnSw").addEventListener("click", () => doSwappiness(false));
$("btnSwRestore").addEventListener("click", () => doSwappiness(true));
$("btnUsage").addEventListener("click", loadUsage);
$("btnUsageMore").addEventListener("click", () => { usageExpanded = !usageExpanded; renderUsage(); });
async function doRepairFstab() {
  const btn = $("btnRepairFstab");
  btn.disabled = true;
  logLine("检查并补写 /etc/fstab …");
  try {
    const r = await api("api/repair-fstab", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({}) });
    if (!r.ok) logLine("失败：" + r.error);
    else { logLine("已执行修复，正在刷新（见上方「开机自启」列）"); render(r); }
  } catch (e) { logLine("出错：" + e.message); }
  finally { btn.disabled = false; await refresh(); }
}
$("btnRepairFstab").addEventListener("click", doRepairFstab);

(function themeBoot(){
  updateThemeBtn(currentTheme());
  const b = $("btnTheme");
  if (b) b.addEventListener("click", () => applyTheme(currentTheme()==="light" ? "dark" : "light"));
})();
refresh();
loadUsage();
