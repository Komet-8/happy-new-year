// 数字人工作台 - 前端逻辑
// 设计上保持单文件原生 JS，不引入框架，便于本地部署。

const KIND_LABELS = {
  avatars: "数字人形象",
  voices: "声音样本",
  backgrounds: "背景",
  bgm: "背景音乐",
};
const KIND_HINTS = {
  avatars: "支持 png / jpg / mp4。绿幕素材请勾选「绿幕抠像」以便换背景。",
  voices: "wav 格式，用于声音克隆。需要填写对应的提示文本。",
  backgrounds: "支持 png / jpg / mp4。竖屏 9:16 效果最好。",
  bgm: "支持 m4a / mp3 / wav。音量会自动压低做背景。",
};

const state = {
  token: localStorage.getItem("dhp.token") || "",
  activeTab: "render",
  libraryKind: "avatars",
  picked: { avatar: null, background: null, bgm: null },
  assets: { avatars: [], voices: [], backgrounds: [], bgm: [] },
  jobs: [],
};

// ===== API 封装 =====
async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (state.token) headers["Authorization"] = "Bearer " + state.token;
  const res = await fetch(path, { ...opts, headers });
  if (!res.ok) {
    const t = await res.text();
    throw new Error(`${res.status}: ${t}`);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.blob();
}

async function uploadAsset(kind, file, extra) {
  const fd = new FormData();
  fd.append("file", file);
  if (extra.chroma_key) fd.append("chroma_key", "true");
  if (extra.prompt_text) fd.append("prompt_text", extra.prompt_text);
  return api(`/api/library/${kind}`, { method: "POST", body: fd });
}

// ===== Tab 切换 =====
function setTab(name) {
  state.activeTab = name;
  document.querySelectorAll(".tab").forEach((t) =>
    t.classList.toggle("active", t.dataset.tab === name)
  );
  document.querySelectorAll(".panel").forEach((p) =>
    p.classList.toggle("active", p.id === "panel-" + name)
  );
  if (name === "library") refreshLibrary();
  if (name === "jobs") refreshJobs();
  if (name === "render") refreshPickers();
}

// ===== Token =====
document.getElementById("token").value = state.token;
document.getElementById("save-token").onclick = () => {
  state.token = document.getElementById("token").value.trim();
  localStorage.setItem("dhp.token", state.token);
  flash("令牌已保存", "ok");
  refreshPickers();
};

// ===== 渲染面板 =====
const scriptEl = document.getElementById("script");
scriptEl.addEventListener("input", () => {
  const n = scriptEl.value.length;
  document.getElementById("char-count").textContent = `${n} 字`;
  // 估时：中文播报约每分钟 240 字
  const sec = Math.round((n / 240) * 60);
  document.getElementById("est-time").textContent = `≈ ${sec} 秒`;
});

function renderPicker(containerId, list, key) {
  const el = document.getElementById(containerId);
  el.innerHTML = "";
  if (!list || list.length === 0) {
    el.innerHTML = `<div class="pick-empty">还没有素材<br>去「素材库」上传</div>`;
    return;
  }
  const tpl = document.getElementById("t-pick-item");
  for (const a of list) {
    const node = tpl.content.cloneNode(true);
    const btn = node.querySelector(".pick-item");
    const thumb = node.querySelector(".pick-thumb");
    const name = node.querySelector(".pick-name");
    name.textContent = a.name;
    if (a.mime.startsWith("image/")) {
      thumb.style.backgroundImage = `url(/api/library/${a.kind}/${a.id}/file)`;
    } else if (a.mime.startsWith("video/")) {
      thumb.textContent = "▶ 视频";
    } else if (a.mime.startsWith("audio/")) {
      thumb.textContent = "♪ 音频";
    }
    if (state.picked[key] === a.id) btn.classList.add("selected");
    btn.onclick = () => {
      state.picked[key] = state.picked[key] === a.id ? null : a.id;
      renderPicker(containerId, list, key);
    };
    el.appendChild(node);
  }
}

async function refreshPickers() {
  if (!state.token) return;
  try {
    const [avs, bgs, mus] = await Promise.all([
      api("/api/library/avatars"),
      api("/api/library/backgrounds"),
      api("/api/library/bgm"),
    ]);
    state.assets.avatars = avs;
    state.assets.backgrounds = bgs;
    state.assets.bgm = mus;
    renderPicker("pick-avatars", avs, "avatar");
    renderPicker("pick-backgrounds", bgs, "background");
    renderPicker("pick-bgm", mus, "bgm");
  } catch (e) {
    flash("加载素材失败：" + e.message, "err");
  }
}

document.getElementById("render-btn").onclick = async () => {
  const script = scriptEl.value.trim();
  if (!script) return flash("请先填写脚本", "err");
  if (!state.token) return flash("请先填写访问令牌", "err");
  const encrypt = document.getElementById("encrypt").checked;
  const passphrase = document.getElementById("passphrase").value;
  if (encrypt && !passphrase) return flash("启用加密时必须填密码", "err");

  const fd = new FormData();
  fd.append("script", script);
  if (state.picked.avatar) fd.append("avatar_id", state.picked.avatar);
  if (state.picked.background) fd.append("background_id", state.picked.background);
  if (state.picked.bgm) fd.append("bgm_id", state.picked.bgm);
  fd.append("resolution", document.getElementById("resolution").value);
  fd.append("encrypt", encrypt ? "true" : "false");
  if (encrypt) fd.append("passphrase", passphrase);

  try {
    const rec = await api("/api/jobs", { method: "POST", body: fd });
    flash(`已提交任务 ${rec.id}`, "ok");
    setTimeout(() => setTab("jobs"), 600);
  } catch (e) {
    flash("提交失败：" + e.message, "err");
  }
};

document.getElementById("render-batch-btn").onclick = async () => {
  const text = scriptEl.value.trim();
  if (!text) return flash("请先填写脚本", "err");
  const parts = text.split(/\n\s*\n/).map((s) => s.trim()).filter(Boolean);
  if (parts.length <= 1) return flash("用空行分段后才能批量提交", "err");
  const res = document.getElementById("resolution").value;
  for (const p of parts) {
    const fd = new FormData();
    fd.append("script", p);
    if (state.picked.avatar) fd.append("avatar_id", state.picked.avatar);
    if (state.picked.background) fd.append("background_id", state.picked.background);
    if (state.picked.bgm) fd.append("bgm_id", state.picked.bgm);
    fd.append("resolution", res);
    try { await api("/api/jobs", { method: "POST", body: fd }); }
    catch (e) { flash("提交失败：" + e.message, "err"); return; }
  }
  flash(`已批量提交 ${parts.length} 个任务`, "ok");
  setTimeout(() => setTab("jobs"), 600);
};

function flash(msg, cls) {
  const el = document.getElementById("render-msg");
  el.textContent = msg;
  el.className = "msg " + (cls || "");
  if (cls === "ok") setTimeout(() => { el.textContent = ""; el.className = "msg"; }, 3000);
}

// ===== 素材库 =====
document.querySelectorAll(".lib-tab").forEach((b) => {
  b.onclick = () => {
    state.libraryKind = b.dataset.kind;
    document.querySelectorAll(".lib-tab").forEach((t) =>
      t.classList.toggle("active", t === b)
    );
    refreshLibrary();
  };
});

const dz = document.getElementById("dropzone");
const fileInput = document.getElementById("file-input");
document.getElementById("pick-file").onclick = () => fileInput.click();
fileInput.onchange = () => doUpload([...fileInput.files]);
["dragover", "dragenter"].forEach((ev) =>
  dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); })
);
["dragleave", "drop"].forEach((ev) =>
  dz.addEventListener(ev, () => dz.classList.remove("drag"))
);
dz.addEventListener("drop", (e) => {
  e.preventDefault();
  doUpload([...e.dataTransfer.files]);
});

async function doUpload(files) {
  if (!state.token) return alert("请先填写访问令牌");
  if (!files.length) return;
  const fd = new FormData();
  for (const f of files) fd.append("files", f);
  try {
    const result = await api("/api/upload", { method: "POST", body: fd });
    showUploadResult(result);
  } catch (e) {
    alert("批量上传失败：" + e.message);
  }
  refreshLibrary();
  refreshPickers();
}

function showUploadResult(result) {
  const box = document.getElementById("upload-result");
  box.hidden = false;
  const byKind = {};
  for (const it of result.accepted) {
    byKind[it.kind] = (byKind[it.kind] || 0) + 1;
  }
  const acceptedTxt = Object.entries(byKind)
    .map(([k, n]) => `${KIND_LABELS[k]} ${n} 个`).join(" · ");
  let html = `<div class="ur-accepted">✓ 已接收：${acceptedTxt || '无'}</div>`;
  if (result.rejected.length) {
    html += `<div class="ur-rejected">⚠ 跳过：${result.rejected.map(r =>
      `${r.name}（${r.reason}）`).join("、")}</div>`;
  }
  box.innerHTML = html;
  setTimeout(() => { box.hidden = true; }, 8000);
}

async function refreshLibrary() {
  if (!state.token) return;
  const kind = state.libraryKind;
  const grid = document.getElementById("asset-grid");
  grid.innerHTML = `<div class="empty">加载中…</div>`;
  try {
    let list;
    if (kind === "all") {
      // 合并四类
      const [av, vo, bg, mu] = await Promise.all([
        api("/api/library/avatars"),
        api("/api/library/voices"),
        api("/api/library/backgrounds"),
        api("/api/library/bgm"),
      ]);
      list = [...av, ...vo, ...bg, ...mu]
        .sort((a, b) => b.created_at - a.created_at);
    } else {
      list = await api(`/api/library/${kind}`);
      state.assets[kind] = list;
    }
    grid.innerHTML = "";
    if (list.length === 0) {
      grid.innerHTML = `<div class="empty">${KIND_LABELS[kind] || '素材库'}还是空的，上传一些素材吧</div>`;
      return;
    }
    const tpl = document.getElementById("t-asset-card");
    for (const a of list) {
      const node = tpl.content.cloneNode(true);
      const thumb = node.querySelector(".thumb");
      node.querySelector(".name").textContent = a.name;
      const sizeKb = (a.size / 1024).toFixed(0);
      const extraBits = [KIND_LABELS[a.kind]];
      if (a.extra?.chroma_key) extraBits.push("绿幕");
      if (a.extra?.prompt_text) extraBits.push("含提示文本");
      node.querySelector(".sub").textContent =
        `${sizeKb} KB · ${extraBits.join(" / ")}`;
      if (a.mime.startsWith("image/")) {
        thumb.style.backgroundImage = `url(/api/library/${a.kind}/${a.id}/file)`;
      } else if (a.mime.startsWith("video/")) {
        thumb.textContent = "▶ 视频";
      } else if (a.mime.startsWith("audio/")) {
        thumb.classList.add("audio");
      }
      node.querySelector(".del").onclick = async () => {
        if (!confirm(`删除「${a.name}」？`)) return;
        try { await api(`/api/library/${a.kind}/${a.id}`, { method: "DELETE" }); refreshLibrary(); refreshPickers(); }
        catch (e) { alert("删除失败：" + e.message); }
      };
      grid.appendChild(node);
    }
  } catch (e) {
    grid.innerHTML = `<div class="empty">加载失败：${e.message}</div>`;
  }
}

// ===== 任务队列 =====
const STAGE_LABEL = {
  tts: "配音中", align: "字幕对齐中",
  lipsync: "嘴型驱动中", compose: "合成成片中",
};
const STATUS_LABEL = {
  queued: "排队中", running: "渲染中", done: "完成", failed: "失败",
};

// 记住已展开日志的任务 id（刷新不丢状态）
const expandedLogs = new Set();

async function refreshJobs() {
  if (!state.token) return;
  const list = document.getElementById("job-list");
  try {
    const jobs = await api("/api/jobs");
    state.jobs = jobs;
    list.innerHTML = "";
    if (jobs.length === 0) {
      list.innerHTML = `<div class="empty">还没有任务，从「渲染」开始</div>`;
      return;
    }
    const tpl = document.getElementById("t-job-row");
    for (const j of jobs) {
      const node = tpl.content.cloneNode(true);
      node.querySelector(".job-id").textContent = j.id;
      const st = node.querySelector(".job-status");
      st.textContent = STATUS_LABEL[j.status] || j.status;
      st.classList.add(j.status);
      node.querySelector(".job-time").textContent = formatTime(j);
      node.querySelector(".job-script").textContent = j.script;
      node.querySelector(".bar-fill").style.width =
        Math.min(100, Math.round((j.progress || 0) * 100)) + "%";
      node.querySelector(".job-stage").textContent =
        j.status === "running" ? (STAGE_LABEL[j.stage] || j.stage) : "";

      // 日志按钮（运行中默认展开，完成后默认收起）
      const logBox = node.querySelector(".job-log");
      const logBtn = node.querySelector(".log-toggle");
      const hasMessages = (j.messages || []).length > 0;
      if (hasMessages) {
        logBtn.hidden = false;
        const shouldOpen = expandedLogs.has(j.id) || j.status === "running";
        if (shouldOpen) {
          expandedLogs.add(j.id);
          logBox.hidden = false;
          logBtn.textContent = "隐藏日志";
          renderLog(logBox, j.messages);
        } else {
          logBtn.textContent = "显示日志";
        }
        logBtn.onclick = () => {
          const open = logBox.hidden;
          logBox.hidden = !open;
          logBtn.textContent = open ? "隐藏日志" : "显示日志";
          if (open) { expandedLogs.add(j.id); renderLog(logBox, j.messages); }
          else expandedLogs.delete(j.id);
        };
      }

      // 完成态：另存为 + 直接下载
      const a = node.querySelector(".download");
      const saveBtn = node.querySelector(".save-as");
      if (j.status === "done" && j.output) {
        const filename = j.output.split(/[\\/]/).pop();
        a.hidden = false;
        a.href = "#";
        a.onclick = async (e) => {
          e.preventDefault();
          const blob = await api(`/api/jobs/${j.id}/download`);
          triggerDownload(blob, filename);
        };
        // 优先用 File System Access API（Chrome/Edge）让用户选保存位置
        if (window.showSaveFilePicker) {
          saveBtn.hidden = false;
          saveBtn.onclick = () => saveAs(j.id, filename);
        }
      }
      if (j.error) node.querySelector(".job-err").textContent = j.error;
      list.appendChild(node);
    }
  } catch (e) {
    list.innerHTML = `<div class="empty">加载失败：${e.message}</div>`;
  }
}

function renderLog(box, messages) {
  box.innerHTML = messages.map((m) => {
    const d = new Date(m.ts * 1000);
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    const ss = String(d.getSeconds()).padStart(2, "0");
    return `<div class="lg-line">
      <span class="lg-time">${hh}:${mm}:${ss}</span>
      <span class="lg-stage">${escapeHtml(m.stage || '-')}</span>
      <span class="lg-text">${escapeHtml(m.text)}</span>
    </div>`;
  }).join("");
  box.scrollTop = box.scrollHeight;
}

function triggerDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

async function saveAs(jid, filename) {
  try {
    const handle = await window.showSaveFilePicker({
      suggestedName: filename,
      types: [{ description: "视频/加密文件",
                accept: { "application/octet-stream": [".mp4", ".dhp"] }}],
    });
    const blob = await api(`/api/jobs/${jid}/download`);
    const writable = await handle.createWritable();
    await writable.write(blob);
    await writable.close();
  } catch (e) {
    if (e.name !== "AbortError") alert("保存失败：" + e.message);
  }
}

// ===== 诊断面板 =====
document.getElementById("diag-btn").onclick = async () => {
  const panel = document.getElementById("diag-panel");
  if (!panel.hidden) { panel.hidden = true; return; }
  panel.hidden = false;
  panel.innerHTML = "加载中…";
  try {
    const d = await api("/api/diagnose");
    panel.innerHTML = renderDiag(d);
  } catch (e) {
    panel.innerHTML = `<div class="dg-hint">加载失败：${e.message}</div>`;
  }
};

function renderDiag(d) {
  const torch = d.torch;
  const gpus = d.gpus || [];
  const sys = d.system;
  const cfg = d.config;
  const hints = (d.hints || []).map(h => `<div class="dg-hint">⚠ ${escapeHtml(h)}</div>`).join("");
  return `
    ${hints || '<div style="color:var(--ok)">✓ 未发现明显问题</div>'}
    <div class="dg-section">
      <div class="dg-title">PyTorch</div>
      <pre>${escapeHtml(JSON.stringify(torch, null, 2))}</pre>
    </div>
    <div class="dg-section">
      <div class="dg-title">GPU 实时状态（nvidia-smi）</div>
      <pre>${gpus.length ? escapeHtml(JSON.stringify(gpus, null, 2)) : '未检测到 GPU 或 nvidia-smi 不可用'}</pre>
    </div>
    <div class="dg-section">
      <div class="dg-title">系统</div>
      <pre>${escapeHtml(JSON.stringify(sys, null, 2))}</pre>
    </div>
    <div class="dg-section">
      <div class="dg-title">流水线配置</div>
      <pre>${escapeHtml(JSON.stringify(cfg, null, 2))}</pre>
    </div>
  `;
}

function formatTime(j) {
  if (j.finished_at) {
    const dur = Math.round(j.finished_at - (j.started_at || j.created_at));
    return `用时 ${dur}s`;
  }
  if (j.started_at) {
    const dur = Math.round(Date.now() / 1000 - j.started_at);
    return `已运行 ${dur}s`;
  }
  return "排队中";
}

// 任务面板激活时每 2 秒刷新
setInterval(() => {
  if (state.activeTab === "jobs") refreshJobs();
}, 2000);

// ===== Tabs 绑定 =====
document.querySelectorAll(".tab").forEach((t) => {
  t.onclick = () => setTab(t.dataset.tab);
});

// ===== 环境检查 =====
async function refreshSetup() {
  if (!state.token) return;
  const banner = document.getElementById("setup-banner");
  const list = document.getElementById("sb-list");
  const summary = document.getElementById("sb-summary");
  try {
    const data = await api("/api/setup/status");
    const failed = data.checks.filter((c) => !c.ok);
    banner.hidden = false;
    banner.classList.toggle("ok", data.ok);
    banner.classList.toggle("warn", !data.ok);
    summary.textContent = data.ok
      ? `所有环境检查通过（${data.checks.length} 项）`
      : `${failed.length} / ${data.checks.length} 项未通过，点开看修复方法`;
    list.innerHTML = "";
    for (const c of data.checks) {
      const row = document.createElement("div");
      row.className = "sb-item";
      row.innerHTML = `
        <div class="sb-icon ${c.ok ? 'ok' : 'bad'}">${c.ok ? '✓' : '✗'}</div>
        <div>
          <div class="sb-name">${escapeHtml(c.name)}</div>
          <div class="sb-detail">${escapeHtml(c.detail || '')}</div>
          ${c.ok || !c.fix ? '' : `<div class="sb-fix">→ ${escapeHtml(c.fix)}</div>`}
        </div>
      `;
      list.appendChild(row);
    }
    // 有失败项默认展开
    if (!data.ok) showSetupList(true);
  } catch (e) {
    banner.hidden = false;
    banner.classList.add("warn");
    summary.textContent = "无法加载环境检查：" + e.message;
  }
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showSetupList(open) {
  const list = document.getElementById("sb-list");
  const btn = document.getElementById("sb-toggle");
  list.hidden = !open;
  btn.textContent = open ? "收起" : "展开";
}
document.getElementById("sb-toggle").onclick = () => {
  const list = document.getElementById("sb-list");
  showSetupList(list.hidden);
};

// ===== 初始化 =====
document.getElementById("dz-hint").textContent = KIND_HINTS.avatars;
if (state.token) {
  refreshPickers();
  refreshSetup();
}

// URL ?token=xxx 自动注入（桌面模式）
const params = new URLSearchParams(location.search);
const urlToken = params.get("token");
if (urlToken && !state.token) {
  state.token = urlToken;
  localStorage.setItem("dhp.token", urlToken);
  document.getElementById("token").value = urlToken;
  refreshPickers();
  refreshSetup();
}

// 保存令牌后也跑一次检查
document.getElementById("save-token").addEventListener("click", refreshSetup);
