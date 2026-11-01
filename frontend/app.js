"use strict";
/* سامانه هوشمند بازرسی — SPA بدون وابستگی خارجی (قابل اجرا آفلاین) */
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const nf = (v, d = 2) => v == null ? "—" : Number(v).toLocaleString("fa-IR", { maximumFractionDigits: d });
const pct = v => v == null ? "—" : nf(v * 100, 0) + "٪";
const jd = d => { try { return d ? new Intl.DateTimeFormat("fa-IR-u-ca-persian", { dateStyle: "medium" }).format(new Date(d)) : "—"; } catch { return d; } };
const badge = (v, label) => `<span class="badge b-${esc(v)}">${esc(label ?? v)}</span>`;
const LV = { High: "زیاد", Medium: "متوسط", Low: "کم" };
const lvBadge = l => badge(l, LV[l] || l);
const ROLE_ACT = { ndt: ["inspector", "ndt", "admin"], inspect: ["inspector", "ndt", "corrosion", "manager", "admin"], plan: ["rbi", "manager", "admin"], recompute: ["corrosion", "rbi", "manager", "admin"], audit: ["manager", "hse", "admin"], eq: ["manager", "asset", "admin"] };
const can = k => ROLE_ACT[k].includes(S.user?.role);
const S = { token: localStorage.getItem("token"), user: JSON.parse(localStorage.getItem("user") || "null") };

function toast(m, bad) { const t = $("#toast"); t.textContent = m; t.style.display = "block"; t.style.background = bad ? "var(--crit)" : ""; clearTimeout(t._t); t._t = setTimeout(() => t.style.display = "none", 3500); }

async function api(path, opt = {}) {
  const h = { ...(opt.headers || {}) };
  if (S.token) h.Authorization = "Bearer " + S.token;
  let body = opt.body;
  if (body && !(body instanceof FormData)) { h["Content-Type"] = "application/json"; body = JSON.stringify(body); }
  const r = await fetch(path, { ...opt, headers: h, body });
  if (r.status === 401 && !path.includes("/auth/login")) { logout(); throw new Error("نشست منقضی شد"); }
  if (opt.raw) return r;
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : Array.isArray(j.detail) ? j.detail.map(d => d.msg).join("؛ ") : "خطا " + r.status);
  return j;
}
function logout() { localStorage.clear(); S.token = null; S.user = null; render(); }
const guard = fn => async (...a) => { try { return await fn(...a); } catch (e) { toast(e.message, true); } };

/* ------------------------------------------------------------------ charts */
function lineChart({ series, band, hline, w = 640, h = 280, yLabel = "", xdate = true }) {
  const all = series.flatMap(s => s.pts), bandPts = band || [];
  const xs = all.map(p => p[0]).concat(bandPts.map(p => p[0])), ys = all.map(p => p[1]).concat(bandPts.flatMap(p => [p[1], p[2]])).concat(hline ? [hline.y] : []);
  if (!xs.length) return "<p class='muted'>داده‌ای وجود ندارد</p>";
  const m = { l: 44, r: 10, t: 10, b: 28 }, x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys) - 0.5, y1 = Math.max(...ys) + 0.5;
  const X = x => m.l + (x - x0) / (x1 - x0 || 1) * (w - m.l - m.r), Y = y => h - m.b - (y - y0) / (y1 - y0 || 1) * (h - m.t - m.b);
  let o = `<svg viewBox="0 0 ${w} ${h}" width="100%" role="img" style="direction:ltr">`;
  for (let i = 0; i <= 4; i++) { const v = y0 + (y1 - y0) * i / 4; o += `<line class="ax" x1="${m.l}" x2="${w - m.r}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${m.l - 4}" y="${Y(v) + 4}" text-anchor="end">${nf(v, 1)}</text>`; }
  for (let i = 0; i <= 4; i++) { const v = x0 + (x1 - x0) * i / 4; o += `<text x="${X(v)}" y="${h - 8}" text-anchor="middle">${xdate ? jd(v).split(" ").slice(-1)[0] : nf(v / 1000, 2)}</text>`; }
  if (band?.length) o += `<path d="M${band.map(p => `${X(p[0])},${Y(p[2])}`).join("L")}L${[...band].reverse().map(p => `${X(p[0])},${Y(p[1])}`).join("L")}Z" fill="#1479a3" opacity=".18"/>`;
  if (hline) o += `<line x1="${m.l}" x2="${w - m.r}" y1="${Y(hline.y)}" y2="${Y(hline.y)}" stroke="#b3122b" stroke-dasharray="6 4"/><text x="${w - m.r - 4}" y="${Y(hline.y) - 4}" text-anchor="end" style="fill:#b3122b">${hline.label}</text>`;
  for (const s of series) {
    o += `<polyline fill="none" stroke="${s.color}" stroke-width="2" ${s.dash ? 'stroke-dasharray="6 4"' : ""} points="${s.pts.map(p => `${X(p[0])},${Y(p[1])}`).join(" ")}"/>`;
    if (s.dots) o += s.pts.map(p => `<circle cx="${X(p[0])}" cy="${Y(p[1])}" r="3" fill="${s.color}"><title>${xdate ? jd(p[0]) : nf(p[0] / 1000)}: ${nf(p[1])}</title></circle>`).join("");
  }
  if (yLabel) o += `<text x="12" y="12">${yLabel}</text>`;
  return o + "</svg>";
}
function donut(data, colors) {
  const tot = data.reduce((a, d) => a + d.n, 0) || 1; let a0 = -Math.PI / 2, o = `<svg viewBox="-60 -60 120 120" width="150">`;
  data.forEach((d, i) => { const a1 = a0 + d.n / tot * 2 * Math.PI, big = a1 - a0 > Math.PI ? 1 : 0;
    o += `<path d="M${50 * Math.cos(a0)},${50 * Math.sin(a0)}A50,50 0 ${big} 1 ${50 * Math.cos(a1 - .001)},${50 * Math.sin(a1 - .001)}" stroke="${colors[i % colors.length]}" stroke-width="16" fill="none"><title>${d.label}: ${d.n}</title></path>`; a0 = a1; });
  return o + `<text x="0" y="5" text-anchor="middle" style="font-size:16px;font-weight:700;fill:var(--ink)">${nf(tot, 0)}</text></svg>`;
}
const hbars = (items, key, val, color = "var(--pri2)") => { const mx = Math.max(...items.map(i => i[val]), 1); return items.map(i => `<div class="hbar"><span>${esc(i[key])}</span><div class="bar"><i style="width:${i[val] / mx * 100}%;background:${color}"></i></div><b>${nf(i[val], 0)}</b></div>`).join(""); };
const table = (cols, rows, opt = {}) => `<div class="tw"><table><thead><tr>${cols.map(c => `<th>${c}</th>`).join("")}</tr></thead><tbody>${rows.map(r => `<tr class="${opt.click ? "click" : ""}" ${opt.attr ? opt.attr(r) : ""}>${r.cells.map(c => `<td>${c}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${cols.length}" class="muted">موردی یافت نشد</td></tr>`}</tbody></table></div>`;

async function download(path, name) {
  const r = await api(path, { raw: true });
  if (!r.ok) { const j = await r.json().catch(() => ({})); return toast(j.detail || "خطا در دریافت گزارش", true); }
  const u = URL.createObjectURL(await r.blob());
  if (name.endsWith(".html")) window.open(u, "_blank"); else { const a = document.createElement("a"); a.href = u; a.download = name; a.click(); }
}
window.dl = guard(download);

/* ------------------------------------------------------------------- shell */
const NAV = [["dashboard", "داشبورد"], ["equipment", "تجهیزات و پرونده دیجیتال"], ["ndt", "تحلیل NDT (M1)"], ["engineering", "RBI کمّی · IOW · FFS · CUI"], ["integrations", "اتصال CMMS / DCS"], ["interpret", "تفسیر داده‌ها"], ["corrosion", "پیش‌بینی خوردگی (M2)"], ["risk", "ریسک و What-If (M3)"], ["plans", "برنامه بازرسی"],
  ["inspections", "ثبت بازرسی و ورود داده"], ["assistant", "دستیار هوشمند"], ["reports", "گزارش‌ها"], ["admin", "ممیزی و مدل‌ها"]];

function render() {
  if (!S.token) {
    $("#root").innerHTML = `<form class="card login" id="lf"><h2>ورود به سامانه</h2><label>نام کاربری<input name="u" value="admin" autocomplete="username" required></label>
      <label>گذرواژه<input name="p" type="password" autocomplete="current-password" required></label><button style="width:100%">ورود</button>
      <p class="muted" style="font-size:12px">کاربران نمونه: admin، manager، inspector، ndt، corrosion، rbi، hse، asset (گذرواژه در README)</p></form>`;
    $("#lf").onsubmit = guard(async e => { e.preventDefault(); const f = new FormData(e.target);
      const r = await api("/api/auth/login", { method: "POST", body: { username: f.get("u"), password: f.get("p") } });
      S.token = r.access_token; S.user = r.user; localStorage.setItem("token", S.token); localStorage.setItem("user", JSON.stringify(S.user)); location.hash = "#/dashboard"; render(); });
    return;
  }
  $("#root").innerHTML = `<div id="app"><nav><h1>🛢️ یکپارچگی دارایی<br><small>بازرسی · خوردگی · ریسک</small></h1>${NAV.map(([k, t]) => `<a href="#/${k}" data-k="${k}">${t}</a>`).join("")}
    <div class="user">${esc(S.user.full_name)}<br><span class="muted" style="color:#9cc">${esc(S.user.role_fa)}</span><br><a id="lo" style="color:#fff">خروج</a></div></nav><main id="main"></main></div>`;
  $("#lo").onclick = logout;
  route();
}
async function route() {
  if (!S.token) return;
  const [, k = "dashboard", ...rest] = location.hash.replace("#", "").split("/");
  document.querySelectorAll("nav a[data-k]").forEach(a => a.classList.toggle("active", a.dataset.k === k || (k === "eq" && a.dataset.k === "equipment")));
  const m = $("#main"); m.innerHTML = "<p class='muted'>در حال بارگذاری…</p>";
  try { await (PAGES[k] || PAGES.dashboard)(m, ...rest); } catch (e) { m.innerHTML = `<p class="err">${esc(e.message)}</p>`; }
}
window.addEventListener("hashchange", route);


/* ---------------------------------------------------------- تصاویر / پهپاد */
async function loadImgs(root) {
  root.querySelectorAll("img[data-src]").forEach(async im => {
    try { const r = await api(im.dataset.src, { raw: true }); if (r.ok) im.src = URL.createObjectURL(await r.blob()); } catch { }
  });
}
const GRADE_COL = g => g <= 2 ? "#b3122b" : g <= 4 ? "#e4572e" : g <= 6 ? "#e0a100" : g <= 8 ? "#9bbf3a" : "#2e9d57";
const SEV_BADGE = { "بحرانی": "critical", "شدید": "high", "متوسط": "pending", "خفیف": "approved", "ناچیز": "approved", "بدون زنگ": "approved" };
const LV_FA = { simple: "ساده", average: "متوسط", advanced: "پیشرفته" };
const SRC_FA = { drone: "پهپاد", handheld: "دوربین دستی", robot: "ربات" };
function imgCard(w) {
  return `<div class="card" style="padding:.6rem"><div style="position:relative"><img data-src="/api/vision/images/${w.image_id}/file?overlay=true" alt="" style="width:100%;height:150px;object-fit:cover;border-radius:6px;background:var(--line)">
    ${w.is_synthetic ? `<span class="badge" style="position:absolute;top:6px;right:6px;background:#555">مصنوعی</span>` : ""}</div>
    <div class="row" style="margin:.4rem 0 .2rem"><b>${esc(w.tag || w.equipment_id || "—")}</b> ${badge(SEV_BADGE[w.severity] || "pending", w.severity)} <span class="sp"></span><small class="muted">درجه ${nf(w.rust_grade, 0)} · ${nf(w.corrosion_pct, 1)}٪</small></div>
    <small class="muted">${esc(SRC_FA[w.source] || w.source_fa || "")} · ${jd(w.captured_at)}</small><p style="font-size:12px;margin:.3rem 0 0">${esc(w.description)}</p></div>`;
}
function visionSection(v) {
  const im = v.images, uav = v.uav, mx = Math.max(...v.grades.map(x => x.n), 1);
  return `<h2 style="margin-top:1.6rem">وضعیت تصاویر بازرسی (خوردگی بصری)</h2>
  <p class="muted" style="font-size:12px">${esc(v.note)}</p>
  <div class="grid g4"><div class="card kpi"><div class="v">${nf(im.n, 0)}</div><div class="l">تصویر تحلیل‌شده</div></div><div class="card kpi"><div class="v">${nf(im.avg_pct, 1)}٪</div><div class="l">میانگین پوشش زنگ</div></div>
    <div class="card kpi bad"><div class="v">${nf(im.severe, 0)}</div><div class="l">شدید/بحرانی (درجه ≤ ۴)</div></div><div class="card kpi warn"><div class="v">${nf(im.pending, 0)}</div><div class="l">منتظر تأیید کارشناس</div></div></div>
  <div class="grid g2" style="margin-top:1rem"><div class="card"><h3>توزیع درجه زنگ‌زدگی (ASTM D610؛ ۱۰ = سالم)</h3>
    ${v.grades.map(g => `<div class="hbar"><span>درجه ${nf(g.g, 0)}</span><div class="bar"><i style="width:${g.n / mx * 100}%;background:${GRADE_COL(g.g)}"></i></div><b>${nf(g.n, 0)}</b></div>`).join("")}</div>
    <div class="card"><h3>به تفکیک منبع تصویر</h3>${table(["منبع", "تعداد", "میانگین پوشش زنگ"], v.sources.map(s => ({ cells: [esc(s.source_fa), nf(s.n, 0), nf(s.avg_pct, 1) + "٪"] })))}
    <h3 style="margin-top:1rem">شدت</h3><div class="row">${v.severity.map(s => `<span>${badge(SEV_BADGE[s.severity] || "pending", s.severity)} ${nf(s.n, 0)}</span>`).join(" ")}</div></div></div>
  <h3 style="margin-top:1rem">بدترین تصاویر و توصیف آن‌ها <a href="#/vision" style="font-size:12px">(همه تصاویر)</a></h3>
  <div class="grid g4" id="worstImgs">${v.worst.map(imgCard).join("")}</div>
  <div class="card" style="margin-top:1rem"><h3>داده پهپاد: سناریوهای انتشار خوردگی روی شبکه لوله (${nf(uav.instances, 0)} سناریو)</h3>
    <p class="muted" style="font-size:12px">${esc(uav.source)}</p>
    ${table(["نقشه", "سطح", "سناریو", "میانگین عیب", "میانگین هسته", "میانگین فاصله تا هسته (px)", "تراکم عیب"], uav.by_group.map(g => ({ cells: [esc(g.map), LV_FA[g.level], nf(g.instances, 0), nf(g.avg_defects, 1), nf(g.avg_seeds, 1), nf(g.avg_spread, 1), nf(g.avg_density, 1) + "٪"] })))}
    <div class="grid g4" style="margin-top:1rem">${uav.samples.map(s => `<div><img data-src="/api/uav/instances/${encodeURIComponent(s.instance_id).replace(/%2F/g, "/")}/map.png" alt="" style="width:100%;border-radius:6px;border:1px solid var(--line);background:var(--line);aspect-ratio:1"><small class="muted">${esc(s.map)} · ${LV_FA[s.level]} · ${nf(s.n_defects, 0)} عیب</small></div>`).join("")}</div>
    <small class="muted">خاکستری: شبکه لوله · قرمز: نقاط عیب · حلقه زرد: هسته آغازین خوردگی</small></div>`;
}

/* ------------------------------------------------------------------- pages */
const PAGES = {};
PAGES.dashboard = async m => {
  const d = await api("/api/dashboard"), k = d.kpi;
  const lvC = { High: "#b3122b", Medium: "#e0a100", Low: "#2e9d57" };
  m.innerHTML = `<h2>داشبورد مدیریتی</h2>
  <div class="grid g4">${[["تجهیزات", k.total, ""], ["فعال", k.active, ""], ["میانگین شاخص سلامت", k.avg_health, ""], ["عمر باقیمانده < ۵ سال", k.life_lt5, "warn"], ["عمر باقیمانده < ۲ سال", k.life_lt2, "bad"],
    ["بازرسی معوق", k.overdue_plans, "bad"], ["عیوب منتظر تأیید", k.pending_review, "warn"], ["هشدار باز", k.open_alerts, "bad"]].map(([l, v, c]) => `<div class="card kpi ${c}"><div class="v">${nf(v, 2)}</div><div class="l">${l}</div></div>`).join("")}</div>
  <div class="grid g2" style="margin-top:1rem">
    <div class="card"><h3>توزیع سطح ریسک</h3><div class="row">${donut(d.risk_levels.map(x => ({ label: LV[x.level], n: x.n })), d.risk_levels.map(x => lvC[x.level]))}<div>${d.risk_levels.map(x => `<div>${lvBadge(x.level)} ${nf(x.n, 0)}</div>`).join("")}</div></div></div>
    <div class="card"><h3>وضعیت سلامت</h3>${hbars(d.health, "status", "n")}</div>
    <div class="card"><h3>برنامه بازرسی ۱۲ ماه آینده</h3>${lineChart({ series: [{ pts: d.plans_by_month.map(x => [new Date(x.month + "-15").getTime(), x.n]), color: "#1479a3", dots: true }, { pts: d.plans_by_month.map(x => [new Date(x.month + "-15").getTime(), x.p1]), color: "#b3122b", dots: true }], h: 220 })}<small class="muted">آبی: همه · قرمز: اولویت P1</small></div>
    <div class="card"><h3>عیوب شناسایی‌شده</h3>${hbars(d.defects, "defect_type", "n", "#e4572e")}</div>
    <div class="card"><h3>۱۰ تجهیز پرریسک</h3>${table(["تگ", "نوع", "ریسک", "سطح", "عمر (سال)"], d.top_risk.map(r => ({ id: r.equipment_id, cells: [esc(r.tag), esc(r.equipment_type), nf(r.risk_score, 0), lvBadge(r.risk_level), nf(r.remaining_life_years, 1)] })), { click: 1, attr: r => `onclick="location.hash='#/eq/${r.id}'"` })}</div>
    <div class="card"><h3>هشدارهای باز</h3>${d.alerts.map(a => `<div style="margin:.4rem 0">${badge(a.severity, a.severity === "critical" ? "بحرانی" : "بالا")} <a href="#/eq/${a.equipment_id}">${esc(a.message)}</a> ${can("recompute") ? `<a onclick="ack(${a.alert_id})" title="تأیید">✔</a>` : ""}</div>`).join("") || "<p class='muted'>هشداری نیست</p>"}</div>
  </div><div class="card" style="margin-top:1rem"><b>تفسیر داده‌ها</b> — رادیوگرافی RT، تصاویر خوردگی، داده پهپاد و تحلیل تصویر NDT در صفحه <a href="#/interpret">تفسیر داده‌ها</a> گرد آمده‌اند.</div>`;
};
window.ack = guard(async id => { await api(`/api/alerts/${id}/ack`, { method: "POST" }); toast("هشدار تأیید شد"); route(); });

let eqState = { page: 1, q: "", type: "", status: "", risk_level: "", sort: "risk" };
PAGES.equipment = async m => {
  const f = await api("/api/equipment/facets");
  const load = async () => {
    const qs = new URLSearchParams({ page: eqState.page, page_size: 20, sort: eqState.sort, ...Object.fromEntries(["q", "type", "status", "risk_level"].filter(k => eqState[k]).map(k => [k, eqState[k]])) });
    const r = await api("/api/equipment?" + qs);
    $("#eqt").innerHTML = table(["تگ", "نوع", "جنس", "سیال", "واحد", "وضعیت", "ریسک", "سلامت", "عمر باقیمانده"], r.items.map(e => ({ id: e.equipment_id,
      cells: [`<b>${esc(e.tag)}</b>`, esc(e.equipment_type), esc(e.material), esc(e.fluid), esc(e.location), esc(e.status), e.risk_level ? `${nf(e.risk_score, 0)} ${lvBadge(e.risk_level)}` : "—", e.health_status ? badge(e.health_status) : "—", nf(e.remaining_life_years, 1)] })),
      { click: 1, attr: r => `onclick="location.hash='#/eq/${r.id}'"` });
    const pages = Math.ceil(r.total / 20);
    $("#eqp").innerHTML = `${nf(r.total, 0)} تجهیز · صفحه ${nf(r.page, 0)} از ${nf(pages, 0)} <button class="sec" ${r.page <= 1 ? "disabled" : ""} id="pv">قبلی</button> <button class="sec" ${r.page >= pages ? "disabled" : ""} id="nx">بعدی</button>`;
    $("#pv").onclick = () => { eqState.page--; load(); }; $("#nx").onclick = () => { eqState.page++; load(); };
  };
  const sel = (id, l, opts, cur) => `<label>${l}<select id="${id}"><option value="">همه</option>${opts.map(o => `<option ${o === cur ? "selected" : ""}>${esc(o)}</option>`).join("")}</select></label>`;
  m.innerHTML = `<h2>تجهیزات</h2><div class="row"><label>جستجو<input id="q" value="${esc(eqState.q)}" placeholder="تگ، سیال، جنس…"></label>${sel("type", "نوع", f.equipment_type, eqState.type)}${sel("status", "وضعیت", f.status, eqState.status)}
    <label>سطح ریسک<select id="risk_level"><option value="">همه</option>${["High", "Medium", "Low"].map(l => `<option value="${l}" ${l === eqState.risk_level ? "selected" : ""}>${LV[l]}</option>`).join("")}</select></label>
    <label>مرتب‌سازی<select id="sort">${[["risk", "ریسک"], ["life", "عمر باقیمانده"], ["health", "سلامت"], ["tag", "تگ"]].map(([v, t]) => `<option value="${v}" ${v === eqState.sort ? "selected" : ""}>${t}</option>`).join("")}</select></label><span class="sp"></span>
    ${can("eq") ? `<button id="newEq">+ تجهیز جدید</button>` : ""}</div><div class="card"><div id="eqt"></div><div id="eqp" class="row" style="margin-top:.6rem"></div></div>`;
  ["type", "status", "risk_level", "sort"].forEach(k => $("#" + k).onchange = e => { eqState[k] = e.target.value; eqState.page = 1; load(); });
  let t; $("#q").oninput = e => { clearTimeout(t); t = setTimeout(() => { eqState.q = e.target.value; eqState.page = 1; load(); }, 300); };
  if ($("#newEq")) $("#newEq").onclick = () => newEquipmentDialog(f);
  await load();
};
function newEquipmentDialog(f) {
  const v = prompt("تگ، نوع، جنس، سیال، تاریخ نصب(YYYY-MM-DD)، فشار، دما، ضخامت اسمی، حداقل مجاز، بحرانیت(1-5) را با ویرگول وارد کنید\nمثال: VE-900,Vessel,Carbon Steel A516,Water,2018-05-01,12,120,14,8,3");
  if (!v) return; const a = v.split(",").map(x => x.trim());
  api("/api/equipment", { method: "POST", body: { tag: a[0], equipment_type: a[1], material: a[2], fluid: a[3], install_date: a[4], design_pressure_bar: +a[5], design_temp_c: +a[6], nominal_thickness_mm: +a[7], min_required_thickness_mm: +a[8], criticality: +a[9] } })
    .then(r => { toast("ثبت شد: " + r.equipment_id); location.hash = "#/eq/" + r.equipment_id; }).catch(e => toast(e.message, true));
}

PAGES.eq = async (m, id, tab = "overview") => {
  const [d, th, pr] = await Promise.all([api(`/api/equipment/${id}`), api(`/api/equipment/${id}/thickness`), api(`/api/predictions/corrosion/${id}`).catch(() => null)]);
  const e = d.equipment, r = d.risk, p = d.plan;
  const tabs = [["overview", "نمای کلی"], ["thickness", "ضخامت و پیش‌بینی"], ["inspections", "بازرسی‌ها"], ["ndt", "عیوب NDT"], ["plan", "برنامه و What-If"], ["images", "تصاویر"]];
  m.innerHTML = `<div class="row"><h2 style="margin:0">${esc(e.tag)} <small class="muted">${esc(e.equipment_id)}</small></h2><span class="sp"></span>
    <button class="sec" onclick="dl('/api/reports/${id}?format=html','r.html')">گزارش HTML</button><button class="sec" onclick="dl('/api/reports/${id}?format=pdf','report-${id}.pdf')">PDF</button><button class="sec" onclick="dl('/api/reports/${id}?format=xlsx','report-${id}.xlsx')">Excel</button></div>
  <div class="grid g4">${r ? [["امتیاز ریسک", `${nf(r.risk_score, 0)} ${lvBadge(r.risk_level)}`], ["شاخص سلامت", `${nf(r.health_index)} ${badge(r.health_status)}`], ["عمر باقیمانده", `${nf(r.remaining_life_years, 1)} سال<br><small class="muted">${nf(r.rl_low, 1)}–${nf(r.rl_high, 1)}</small>`], ["نرخ خوردگی", `${nf(r.corrosion_rate_mm_per_year, 3)} mm/y<br><small class="muted">${esc(r.trend)}</small>`]].map(([l, v]) => `<div class="card kpi"><div class="l">${l}</div><div class="v" style="font-size:20px">${v}</div></div>`).join("") : "<p class='muted'>ارزیابی موجود نیست</p>"}</div>
  ${d.alerts.map(a => `<p class="err">⚠ ${esc(a.message)}</p>`).join("")}
  <div class="tabs" style="margin-top:1rem">${tabs.map(([k, t]) => `<a class="${k === tab ? "on" : ""}" href="#/eq/${id}/${k}">${t}</a>`).join("")}</div><div id="tab"></div>`;
  const T = $("#tab");
  if (tab === "overview") T.innerHTML = `<div class="grid g2"><div class="card"><h3>مشخصات</h3><dl class="kv">${[["نوع", e.equipment_type], ["جنس", e.material], ["سیال", e.fluid], ["واحد", e.location], ["تاریخ نصب", jd(e.install_date)], ["فشار طراحی", e.design_pressure_bar + " bar"], ["دمای طراحی", e.design_temp_c + " °C"], ["ضخامت اسمی", e.nominal_thickness_mm + " mm"], ["حداقل مجاز", e.min_required_thickness_mm + " mm"], ["بحرانیت", e.criticality], ["وضعیت", e.status]].map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl></div>
    <div class="card"><h3>خلاصه پرونده</h3><dl class="kv"><dt>تعداد بازرسی</dt><dd>${nf(d.summary.inspection_count, 0)}</dd><dt>رکوردهای NDT</dt><dd>${nf(d.summary.ndt_count, 0)}</dd><dt>عیوب باز</dt><dd>${nf(d.summary.open_defects, 0)}</dd>
    ${r ? `<dt>P(بحرانی) ۱/۳/۵ سال</dt><dd>${pct(r.p_critical_1y)} / ${pct(r.p_critical_3y)} / ${pct(r.p_critical_5y)}</dd><dt>احتمال خرابی / پیامد</dt><dd>${nf(r.pof_score)} / ${nf(r.cof_score)}</dd>` : ""}</dl>
    ${p ? `<h3 style="margin-top:1rem">برنامه بازرسی</h3><p>${badge(p.priority)} ${jd(p.recommended_date)} · ${esc(p.recommended_method)} · ${esc(p.standard)} ${p.overdue ? badge("Reject", "معوق") : ""}</p><p class="muted">${esc(p.rationale)}</p>` : ""}</div></div>`;
  if (tab === "thickness") {
    const t = x => new Date(x).getTime();
    T.innerHTML = `<div class="card"><h3>روند ضخامت و پیش‌بینی ۵ ساله (بازه اطمینان ۹۰٪)</h3>${pr ? lineChart({ series: [{ pts: th.series.map(s => [t(s.date), s.min_mm]), color: "#0b4f6c", dots: true }, { pts: th.series.map(s => [t(s.date), s.mean_mm]), color: "#2e9d57", dash: 1 }, { pts: pr.forecast.map(f => [t(f.date), f.thickness_mm]), color: "#1479a3", dash: 1 }],
      band: pr.forecast.map(f => [t(f.date), f.lower, f.upper]), hline: { y: e.min_required_thickness_mm, label: "حداقل مجاز" }, yLabel: "mm" }) : ""}
      <small class="muted">آبی تیره: کمینه ضخامت · سبز: میانگین · خط‌چین آبی: پیش‌بینی</small>
      ${pr ? `<dl class="kv" style="margin-top:1rem"><dt>نرخ بلندمدت (LT)</dt><dd>${nf(pr.corrosion_rate_lt, 3)} mm/y</dd><dt>نرخ کوتاه‌مدت (ST)</dt><dd>${nf(pr.corrosion_rate_st, 3)} mm/y</dd><dt>نرخ حاکم</dt><dd>${nf(pr.corrosion_rate, 3)} mm/y</dd><dt>تاریخ رسیدن به حد مجاز</dt><dd>${jd(pr.critical_date)}</dd></dl>` : ""}</div>`;
  }
  if (tab === "inspections") {
    T.innerHTML = `<div class="card">${table(["شناسه", "تاریخ", "نوع", "روش", "بازرس", "کمینه ضخامت", "مقایسه"], d.inspections.map(i => ({ cells: [i.inspection_id, jd(i.inspection_date), esc(i.inspection_type), esc(i.method), esc(i.inspector), nf(i.min_thickness_mm), `<input type="checkbox" class="cmp" value="${i.inspection_id}">`] })))}
      <div class="row" style="margin-top:.6rem"><button id="cmpb">مقایسه دو بازرسی انتخابی</button></div><div id="cmpr"></div></div>`;
    $("#cmpb").onclick = guard(async () => { const v = [...document.querySelectorAll(".cmp:checked")].map(x => x.value); if (v.length !== 2) return toast("دقیقاً دو بازرسی انتخاب کنید", true);
      const c = await api(`/api/equipment/${id}/compare?a=${v[0]}&b=${v[1]}`);
      $("#cmpr").innerHTML = `<p>فاصله زمانی ${nf(c.years_between)} سال · کمینه ${nf(c.a.min_mm)} → ${nf(c.b.min_mm)} mm · میانگین تغییر ${nf(c.mean_delta_mm)} mm · بدترین نقطه: ${esc(c.worst_point?.point_id)} (${nf(c.worst_point?.delta_mm)} mm)</p>` +
        table(["نقطه", "A", "B", "تغییر", "نرخ (mm/y)"], c.points.map(p => ({ cells: [p.point_id, nf(p.a), nf(p.b), `<span class="${p.delta_mm < -0.5 ? "err" : ""}">${nf(p.delta_mm)}</span>`, nf(p.rate_mm_per_year, 3)] }))); });
  }
  if (tab === "ndt") T.innerHTML = `<div class="card">${table(["شناسه", "تاریخ", "روش", "عیب", "نتیجه", "اطمینان", "اولویت", "وضعیت", ""], d.ndt_records.map(n => ({ cells: [n.ndt_id, jd(n.date), n.method, n.defect_type, badge(n.result), nf(n.confidence), nf(n.priority_score, 0), badge(n.review_status), n.signal_file ? `<a href="#/ndt/${n.ndt_id}">تحلیل</a>` : ""] })))}</div>`;
  if (tab === "plan") {
    T.innerHTML = `<div class="card"><h3>تحلیل What-If</h3><div class="row"><label>ضریب نرخ خوردگی<input id="wm" type="number" step="0.1" value="1.5"></label><label>تغییر دما (°C)<input id="wt" type="number" value="30"></label><label>تغییر فشار (bar)<input id="wp" type="number" value="0"></label>
      <label>تأخیر بازرسی (ماه)<input id="wd" type="number" value="6"></label><button id="wb">محاسبه</button></div><div id="wr"></div></div>`;
    $("#wb").onclick = guard(async () => { const r = await api("/api/risk/what-if", { method: "POST", body: { equipment_id: id, scenarios: [{ name: "سناریوی کاربر", rate_multiplier: +$("#wm").value, temp_delta: +$("#wt").value, pressure_delta: +$("#wp").value, inspection_delay_months: +$("#wd").value }] } });
      $("#wr").innerHTML = table(["سناریو", "ریسک", "سطح", "عمر باقیمانده", "نرخ", "P(۵ساله)", "بازرسی بعدی", "Δ ریسک"], r.results.map(x => ({ cells: [esc(x.name), nf(x.risk_score, 1), lvBadge(x.risk_level), nf(x.remaining_life_years, 1), nf(x.corrosion_rate_mm_per_year, 3), pct(x.p_critical_5y), jd(x.plan.recommended_date), x.delta_risk == null ? "—" : nf(x.delta_risk, 1)] }))); });
  }
  if (tab === "images") {
    const vi = await api(`/api/vision/images?equipment_id=${id}&page_size=12&sort=new`);
    T.innerHTML = `<div class="card"><h3>تصاویر بازرسی چشمی و پهپاد</h3><div class="grid g4">${vi.items.map(imgCard).join("") || "<p class='muted'>تصویری برای این تجهیز ثبت نشده — از «تصاویر خوردگی و پهپاد» بارگذاری کنید</p>"}</div></div>`;
    loadImgs(T);
  }
};


const visionPanel = async m => {
  try { const v = await api("/api/vision/summary"); if (v.images.n || v.uav.instances) { m.innerHTML = `<div id="visSec">${visionSection(v)}</div><div id="visGal"></div>`; loadImgs($("#visSec")); } else m.innerHTML = `<div id="visGal"></div>`; } catch { m.innerHTML = `<div id="visGal"></div>`; }
  m = $("#visGal");
  const st = PAGES._vs = PAGES._vs || { max_grade: "", source: "", page: 1 };
  const qs = new URLSearchParams({ page: st.page, page_size: 12, sort: "worst", ...Object.fromEntries(["max_grade", "source"].filter(k => st[k]).map(k => [k, st[k]])) });
  const r = await api("/api/vision/images?" + qs);
  m.innerHTML = `<h3 style="margin-top:1.6rem">تحلیل تصویر خوردگی (بازرسی چشمی / پهپاد / ربات)</h3><div class="grid g2">
  <div class="card"><h3>تحلیل تصویر جدید</h3><div class="row"><input type="file" id="vf" accept="image/*"><label>منبع<select id="vsrc"><option value="drone">پهپاد</option><option value="handheld">دوربین دستی</option><option value="robot">ربات</option></select></label>
    <label>تجهیز (برای ذخیره)<input id="veq" placeholder="EQ-000001"></label></div>
    <div class="row"><button id="vb" ${can("ndt") ? "" : "disabled"}>تحلیل</button><label style="flex-direction:row;align-items:center;gap:.4rem"><input type="checkbox" id="vsave"> ذخیره در پرونده تجهیز</label></div><div id="vr"></div></div>
  <div class="card"><h3>روش و محدودیت</h3><p class="muted" style="font-size:13px">قطعه‌بندی رنگی (HSV) برای شناسایی زنگ، سپس محاسبه درصد پوشش، تعداد لکه‌ها و درجه ASTM D610 (۱۰ = بدون زنگ … ۱ = بیش از ۵۰٪). روی تصاویر مصنوعی با ماسک مرجع IoU≈۰٫۸۵ دارد؛ <b>روی عکس‌های واقعی اعتبارسنجی نشده</b> و به نور، سایه و رنگ سطح (رنگ نارنجی/قهوه‌ای غیرزنگ) حساس است. خروجی پیشنهادی است و نیاز به تأیید کارشناس دارد.</p></div></div>
  <div class="row" style="margin-top:1rem"><h3 style="margin:0">گالری (بدترین ابتدا) — ${nf(r.total, 0)} تصویر</h3><span class="sp"></span>
    <label>حداکثر درجه<select id="fg"><option value="">همه</option>${[2, 4, 6, 8].map(g => `<option value="${g}" ${st.max_grade == g ? "selected" : ""}>≤ ${g}</option>`).join("")}</select></label>
    <label>منبع<select id="fs2"><option value="">همه</option>${[["drone", "پهپاد"], ["handheld", "دستی"], ["robot", "ربات"]].map(([v, t]) => `<option value="${v}" ${st.source === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
    <button class="sec" ${st.page <= 1 ? "disabled" : ""} id="vp">قبلی</button><button class="sec" ${st.page * 12 >= r.total ? "disabled" : ""} id="vn">بعدی</button></div>
  <div class="grid g4" id="gal">${r.items.map(imgCard).join("")}</div>`;
  loadImgs($("#gal"));
  $("#fg").onchange = e => { st.max_grade = e.target.value; st.page = 1; route(); }; $("#fs2").onchange = e => { st.source = e.target.value; st.page = 1; route(); };
  $("#vp").onclick = () => { st.page--; route(); }; $("#vn").onclick = () => { st.page++; route(); };
  $("#vb").onclick = guard(async () => { const f = $("#vf").files[0]; if (!f) return toast("تصویر را انتخاب کنید", true); const fd = new FormData(); fd.append("file", f); fd.append("source", $("#vsrc").value);
    if ($("#vsave").checked) { fd.append("save", "true"); fd.append("equipment_id", $("#veq").value.trim()); } $("#vb").disabled = true;
    try { const a = await api("/api/vision/analyze", { method: "POST", body: fd });
      $("#vr").innerHTML = `<p>${badge(SEV_BADGE[a.severity] || "pending", a.severity)} پوشش زنگ <b>${nf(a.corrosion_pct, 2)}٪</b> · درجه <b>${nf(a.rust_grade, 0)}</b> · ${nf(a.patches, 0)} لکه ${a.image_id ? `· ذخیره شد: ${a.image_id}` : ""}</p><p>${esc(a.description)}</p>`;
      if (a.image_id) { $("#vr").insertAdjacentHTML("beforeend", `<img data-src="/api/vision/images/${a.image_id}/file?overlay=true" style="max-width:100%;border-radius:6px">`); loadImgs($("#vr")); } else { $("#vr").insertAdjacentHTML("beforeend", `<img src="${URL.createObjectURL(f)}" style="max-width:100%;border-radius:6px">`); }
    } finally { $("#vb").disabled = false; } });
};



/* ------------------------------------------------------- تفسیر داده‌ها */
PAGES.vision = () => { location.hash = "#/interpret/vision"; };
const RT_RES = { Accept: ["Accept", "پذیرفته"], Reject: ["Reject", "مردود"], Monitor: ["Monitor", "بازبینی کارشناس"], Retake: ["pending", "تکرار رادیوگرافی"] };
const RT_VERD = { reject: ["Reject", "رد"], monitor: ["Monitor", "بازبینی"], accept: ["Accept", "قابل‌قبول"] };
const RT_COL = { crack: "#dc143c", lack_of_fusion: "#ff7800", incomplete_penetration: "#ff7800", slag: "#ffc800", porosity: "#00aaff", cluster_porosity: "#006edc", tungsten: "#be3cff", undercut: "#ff5aa0", unknown: "#969696" };
const rtBadge = r => badge(...(RT_RES[r] || ["pending", r]));
const rtState = { result: "", source: "", page: 1 };

function rtResultHtml(a) {
  const q = a.quality, w = a.weld, seq = a.frames && a.frames.n > 1;
  return `<div class="row" style="margin-top:.8rem">${rtBadge(a.result)}${a.film_id ? `<span class="ok">· ذخیره شد: ${esc(a.film_id)}${a.ndt_id ? " (رکورد NDT: " + esc(a.ndt_id) + ")" : ""}</span>` : ""}</div>
  <p>${esc(a.summary)}</p>
  ${a.overlay ? `<img src="${a.overlay}" alt="" style="max-width:100%;border-radius:6px;border:1px solid var(--line)">` : ""}
  ${seq ? `<p class="muted" style="font-size:12px">${nf(a.frames.n, 0)} فریم · کاهش نویز با میانگین‌گیری ×${nf(a.frames.noise_reduction, 1)} · اندیکاسیون در هر فریم: ${a.frames.indications_per_frame.join("، ")}<br>${esc(a.frames.note)}</p>` : ""}
  ${table(["#", "نوع (ISO 6520)", "طول mm", "عرض mm", "نسبت ابعاد", "زاویه با محور جوش", "موقعیت عرضی", "کنتراست σ", "اطمینان", ...(seq ? ["پایداری"] : []), "حکم", "دلیل"],
    a.indications.map(i => ({ cells: [i.no, `<span style="color:${RT_COL[i.type]}">●</span> ${esc(i.type_fa)} <small class="muted">${esc(i.iso_code)}</small>`, nf(i.length_mm), nf(i.width_mm), nf(i.aspect, 1), nf(i.angle_deg, 0) + "°", nf(i.offset), nf(i.contrast_sigma, 1), pct(i.confidence),
      ...(seq ? [pct(i.persistence)] : []), badge(...RT_VERD[i.verdict]), `<small>${esc(i.reason)}</small>`] })))}
  ${a.global_findings.map(g => `<p class="err">⚠ ${esc(g)}</p>`).join("")}
  <div class="grid g2" style="margin-top:.8rem"><div><h3>کیفیت تصویر</h3><dl class="kv"><dt>نویز (σ)</dt><dd>${nf(q.noise_sigma, 4)}</dd><dt>CNR جوش/فلز پایه</dt><dd>${nf(q.cnr, 1)}</dd><dt>سطح فلز پایه / جوش</dt><dd>${nf(q.base_level, 2)} / ${nf(q.weld_level, 2)}</dd>
    <dt>کلیپ چگالی</dt><dd>${nf(q.clipped_pct, 1)}٪</dd>${q.od_estimate != null ? `<dt>OD تخمینی</dt><dd>${nf(q.od_estimate)}</dd>` : ""}<dt>طول / عرض نوار جوش</dt><dd>${nf(w.length_mm, 0)} / ${nf(w.width_mm, 1)} mm</dd><dt>سطح تجمعی تخلخل</dt><dd>${nf(a.porosity_area_pct, 1)}٪</dd></dl>
    ${q.flags.map(f => `<p class="err" style="margin:.2rem 0">⚠ ${esc(f)}</p>`).join("")}<small class="muted">${esc(q.note)}</small></div>
    <div><h3>پروفایل عرضی چگالی (جوش روشن‌تر)</h3>${lineChart({ series: [{ pts: a.profile.map((v, i) => [i, v]), color: "#0b4f6c" }], w: 420, h: 170, xdate: false })}
    <small class="muted">معیار پذیرش غربالگری: ${esc(a.criteria.basis)}</small></div></div>`;
}

async function rtDetail(fid) {
  const f = await api("/api/rt/films/" + fid), a = f.analysis;
  $("#rtd").innerHTML = `<div class="card" style="margin-top:1rem"><div class="row"><h3 style="margin:0">${esc(f.film_id)} — ${esc(f.tag || "—")} · جوش ${esc(f.weld_id || "—")} · ${esc(f.source_fa)}</h3><span class="sp"></span>${badge(f.review_status)}
    ${can("ndt") ? `<button class="sec" onclick="rtReview('${f.film_id}','approve')">✔ تأیید</button><button class="sec" onclick="rtReview('${f.film_id}','reject')">✖ رد/اصلاح</button>` : ""}<button class="sec" onclick="$('#rtd').innerHTML=''">بستن</button></div>
    ${f.review_comment ? `<p class="muted">توضیح کارشناس (${esc(f.reviewed_by)}): ${esc(f.review_comment)}</p>` : ""}
    ${f.is_synthetic ? `<p class="muted" style="font-size:12px">⚠ تصویر مصنوعی (دمو)</p>` : ""}
    <img data-src="/api/rt/films/${f.film_id}/file?overlay=true" alt="" style="max-width:100%;border-radius:6px;background:var(--line);min-height:60px">${rtResultHtml({ ...a, film_id: null, overlay: null })}</div>`;
  loadImgs($("#rtd")); $("#rtd").scrollIntoView({ behavior: "smooth" });
}
window.rtDetail = guard(rtDetail);
window.rtReview = guard(async (id, decision) => {
  let result = null;
  if (decision === "reject") result = prompt("نتیجهٔ اصلاح‌شده توسط بازرس (Accept / Monitor / Reject / Retake) — خالی = بدون تغییر", "") || null;
  const c = prompt(decision === "approve" ? "توضیح تأیید (اختیاری)" : "دلیل رد/اصلاح (اختیاری)") ?? "";
  await api(`/api/rt/films/${id}/review`, { method: "POST", body: { decision, comment: c, result } }); toast("ثبت شد"); route();
});

async function rtPanel(T) {
  const [s, r, v, recs] = await Promise.all([api("/api/rt/summary"), api(`/api/rt/films?page=${rtState.page}&page_size=12` + (rtState.result ? "&result=" + rtState.result : "") + (rtState.source ? "&source=" + rtState.source : "")),
    api("/api/rt/validation"), api("/api/ndt/records?method=RT&page_size=12")]);
  const k = s.rt;
  T.innerHTML = DISC("تفسیر RT فقط پیشنهادی است و جایگزین بازرس RT سطح ۲/۳ (ISO 9712) نیست. IQI، نشانگرهای موقعیت و OD کالیبره را کارشناس تأیید می‌کند؛ معیارهای پذیرش پارامتریک (مشابه ASME B31.3 جدول 341.3.2) و باید با کد پروژه تطبیق یابند. رادیوگراف‌های «مصنوعی» دمو هستند.") +
    `<div class="grid g4"><div class="card kpi"><div class="v">${nf(k.n, 0)}</div><div class="l">رادیوگراف / فیلم تفسیرشده</div></div><div class="card kpi bad"><div class="v">${nf(k.reject, 0)}</div><div class="l">مردود</div></div>
    <div class="card kpi warn"><div class="v">${nf(k.monitor + k.retake, 0)}</div><div class="l">نیازمند بازبینی/تکرار</div></div><div class="card kpi"><div class="v">${nf(k.accept, 0)}</div><div class="l">پذیرفته</div></div>
    <div class="card kpi warn"><div class="v">${nf(k.pending, 0)}</div><div class="l">منتظر تأیید بازرس</div></div><div class="card kpi"><div class="v">${nf(k.sequences, 0)}</div><div class="l">فیلم/دنباله فریم</div></div></div>
    <div class="grid g2" style="margin-top:1rem"><div class="card"><h3>تفسیر رادیوگراف یا فیلم جدید</h3>
      <div class="row"><label>فایل (تصویر، GIF/TIFF چندفریم یا ویدئو)<input type="file" id="rf" accept="image/*,video/*"></label>
      <label>نوع<select id="rsrc">${Object.entries(s.sources).map(([a, b]) => `<option value="${a}">${b}</option>`).join("")}</select></label></div>
      <div class="row"><label>اندازه پیکسل (mm)<input id="rpx" type="number" step="0.01" value="0.2" style="width:90px"></label><label>ضخامت جداره (mm)<input id="rwt" type="number" value="10" style="width:90px"></label>
      <label>تجهیز (برای ذخیره)<input id="req" placeholder="EQ-000001"></label><label>شناسه جوش<input id="rwd" placeholder="W-001" style="width:90px"></label></div>
      <div class="row"><label style="flex-direction:row;align-items:center;gap:.4rem"><input type="checkbox" id="rvert"> جوش عمودی در تصویر</label><label style="flex-direction:row;align-items:center;gap:.4rem"><input type="checkbox" id="rcal"> اسکن کالیبره (نمایش OD)</label>
      <label style="flex-direction:row;align-items:center;gap:.4rem"><input type="checkbox" id="rsave"> ذخیره + رکورد NDT</label></div>
      <div class="row"><button id="rb" ${can("ndt") ? "" : "disabled"}>تفسیر</button></div><div id="rr"></div></div>
    <div class="card"><h3>روش و اعتبار</h3><p class="muted" style="font-size:13px">۱) تشخیص نوار جوش ۲) تخت‌سازی پروفایل چگالی و برآورد نویز ۳) آستانه‌گذاری اندیکاسیون‌های تیره (حفره، سرباره، ترک، نفوذ ناقص/عدم ذوب) و روشن (تنگستن) ۴) ویژگی‌های شکلی و طبقه‌بندی قاعده‌محور با کد ISO 6520-1 ۵) پذیرش غربالگری. برای فیلم‌های ویدئویی، فریم‌ها هم‌تراز و میانگین‌گیری می‌شوند و «پایداری» هر اندیکاسیون سنجیده می‌شود.</p>
      <h3>خودآزمایی روی رادیوگراف مصنوعی (${nf(v.images, 0)} تصویر)</h3><p>Recall <b>${nf(v.recall, 3)}</b> · Precision <b>${nf(v.precision, 3)}</b> · دقت نوع عیب ${nf(v.type_accuracy_of_detected, 3)} · هشدار کاذب روی تصاویر سالم ${nf(v.false_alarm_rate_on_clean, 3)}</p>
      <small class="muted">${esc(v.note)}</small>
      <h3 style="margin-top:1rem">اندیکاسیون‌ها به تفکیک نوع</h3>${s.by_type.length ? s.by_type.map(t => `<div class="hbar"><span>${esc(t.type_fa)}</span><div class="bar"><i style="width:${t.n / s.by_type[0].n * 100}%;background:${RT_COL[t.type]}"></i></div><b>${nf(t.n, 0)}</b></div>`).join("") : "<p class='muted'>—</p>"}</div></div>
    <div class="row" style="margin-top:1rem"><h3 style="margin:0">آرشیو رادیوگراف‌ها — ${nf(r.total, 0)} مورد (مردودها ابتدا)</h3><span class="sp"></span>
      <label>نتیجه<select id="rfr"><option value="">همه</option>${Object.entries(RT_RES).map(([a, b]) => `<option value="${a}" ${rtState.result === a ? "selected" : ""}>${b[1]}</option>`).join("")}</select></label>
      <label>نوع<select id="rfs"><option value="">همه</option>${Object.entries(s.sources).map(([a, b]) => `<option value="${a}" ${rtState.source === a ? "selected" : ""}>${b}</option>`).join("")}</select></label>
      <button class="sec" id="rpv" ${rtState.page <= 1 ? "disabled" : ""}>قبلی</button><button class="sec" id="rnx" ${rtState.page * 12 >= r.total ? "disabled" : ""}>بعدی</button></div>
    <div class="grid g4" id="rgal">${r.items.map(f => `<div class="card" style="padding:.6rem;cursor:pointer" onclick="rtDetail('${f.film_id}')"><img data-src="/api/rt/films/${f.film_id}/file?overlay=true" alt="" style="width:100%;height:110px;object-fit:cover;border-radius:6px;background:var(--line)">
      <div class="row" style="margin:.4rem 0 .1rem"><b>${esc(f.film_id)}</b> ${rtBadge(f.result)} <span class="sp"></span>${f.is_synthetic ? `<small class="muted">مصنوعی</small>` : ""}</div>
      <small class="muted">${esc(f.tag || "—")} · ${esc(f.source_fa)}${f.n_frames > 1 ? " · " + nf(f.n_frames, 0) + " فریم" : ""} · ${nf(f.n_indications, 0)} اندیکاسیون · ${badge(f.review_status)}</small></div>`).join("") || "<p class='muted'>موردی نیست</p>"}</div>
    <div id="rtd"></div>
    <div class="card" style="margin-top:1rem"><h3>رکوردهای NDT با روش RT (پیوند با پرونده تجهیز)</h3>${table(["شناسه", "تجهیز", "تاریخ", "عیب", "نتیجه", "اطمینان", "وضعیت"], recs.items.map(n => ({ cells: [n.ndt_id, `<a href="#/eq/${n.equipment_id}">${esc(n.tag)}</a>`, jd(n.date), esc(n.defect_type), badge(n.result), nf(n.confidence), badge(n.review_status)] })))}</div>`;
  loadImgs($("#rgal"));
  $("#rfr").onchange = e => { rtState.result = e.target.value; rtState.page = 1; route(); }; $("#rfs").onchange = e => { rtState.source = e.target.value; rtState.page = 1; route(); };
  $("#rpv").onclick = () => { rtState.page--; route(); }; $("#rnx").onclick = () => { rtState.page++; route(); };
  $("#rb").onclick = guard(async () => {
    const f = $("#rf").files[0]; if (!f) return toast("فایل را انتخاب کنید", true);
    const fd = new FormData(); fd.append("file", f); fd.append("source", $("#rsrc").value); fd.append("pixel_mm", $("#rpx").value); fd.append("wall_mm", $("#rwt").value);
    fd.append("weld_id", $("#rwd").value); fd.append("vertical_weld", $("#rvert").checked); fd.append("calibrated", $("#rcal").checked);
    if ($("#rsave").checked) { fd.append("save", "true"); fd.append("equipment_id", $("#req").value.trim()); }
    $("#rb").disabled = true; $("#rr").innerHTML = "<p class='muted'>در حال تفسیر…</p>";
    try { $("#rr").innerHTML = rtResultHtml(await api("/api/rt/analyze", { method: "POST", body: fd })); } catch (e) { $("#rr").innerHTML = ""; throw e; } finally { $("#rb").disabled = false; }
  });
}

async function ndtImgPanel(T) {
  const s = await api("/api/rt/summary");
  T.innerHTML = `<div class="grid g2"><div class="card"><h3>تحلیل تصویر بازرسی (سایر روش‌ها)</h3><p class="muted" style="font-size:12px">خط پایه آستانه‌گذاری برای تصاویر خاکستری؛ برای رادیوگرافی جوش از تب «رادیوگرافی و فیلم RT» استفاده کنید.</p>
    <div class="row"><input type="file" id="imf" accept="image/*"><button id="ib" ${can("ndt") ? "" : "disabled"}>تحلیل تصویر</button></div><div id="ir"></div></div>
    <div class="card"><h3>داده‌های NDT به تفکیک روش</h3>${table(["روش", "رکورد", "دارای عیب", "منتظر تأیید"], s.ndt_methods.map(m => ({ cells: [esc(m.method), nf(m.n, 0), nf(m.defects, 0), nf(m.pending, 0)] })))}
    <p class="muted" style="font-size:12px">سیگنال‌های PAUT/ToFD و صف بررسی کارشناس در صفحه <a href="#/ndt">تحلیل NDT (M1)</a> هستند.</p></div></div>`;
  $("#ib").onclick = guard(async () => { const f = $("#imf").files[0]; if (!f) return toast("تصویر را انتخاب کنید", true); const fd = new FormData(); fd.append("file", f);
    const r = await api("/api/ndt/analyze-image", { method: "POST", body: fd }); $("#ir").innerHTML = `<p>${badge(r.label === "defect" ? "Reject" : "Accept", r.label_fa)} اطمینان ${pct(r.confidence)} · مساحت روشن ${nf(r.bright_area_px, 0)} px ${r.bbox ? "· کادر " + r.bbox.join(",") : ""}</p>`; });
}

PAGES.interpret = async (m, tab = "rt") => {
  const tabs = [["rt", "رادیوگرافی و فیلم RT"], ["vision", "تصاویر خوردگی و پهپاد"], ["ndtimg", "تحلیل تصویر NDT و روش‌ها"]];
  m.innerHTML = `<h2>تفسیر داده‌ها</h2><div class="tabs">${tabs.map(([k, t]) => `<a class="${k === tab ? "on" : ""}" href="#/interpret/${k}">${t}</a>`).join("")}</div><div id="itab"></div>`;
  const T = $("#itab");
  if (tab === "vision") await visionPanel(T); else if (tab === "ndtimg") await ndtImgPanel(T); else await rtPanel(T);
};

/* ------------------------------------------------- مهندسی پیشرفته / اتصالات */
const DISC = t => `<p class="muted" style="font-size:12px;border-right:3px solid var(--warn);padding-right:.6rem">${t}</p>`;
const IOWLV = { critical: ["critical", "بحرانی"], standard: ["high", "استاندارد"], informational: ["pending", "اطلاعاتی"], normal: ["approved", "عادی"] };
const RCLS = { "High": "critical", "Medium-High": "high", "Medium": "pending", "Low": "approved" };

PAGES.engineering = async (m, tab = "iow") => {
  const tabs = [["iow", "IOW (API 584)"], ["rbi", "RBI کمّی (API 581)"], ["ffs", "FFS (API 579) و CUI"]];
  m.innerHTML = `<h2>مهندسی پیشرفته یکپارچگی</h2><div class="tabs">${tabs.map(([k, t]) => `<a class="${k === tab ? "on" : ""}" href="#/engineering/${k}">${t}</a>`).join("")}</div><div id="etab"></div>`;
  const T = $("#etab");
  if (tab === "iow") {
    const r = await api("/api/iow/status?limit=60");
    T.innerHTML = DISC("حدود IOW پیش‌فرض نمونه‌اند و باید توسط مهندس خوردگی/فرایند برای هر مدار تعیین و تأیید شوند. داده فرایندی نمایش‌داده‌شده در این نسخه مصنوعی است (برچسب منبع: synthetic) مگر آنکه از DCS/Historian دریافت شده باشد.") +
      `<div class="grid g4">${Object.entries(r.counts).map(([k, n]) => `<div class="card kpi ${k === "critical" ? "bad" : k === "standard" ? "warn" : ""}"><div class="v">${nf(n, 0)}</div><div class="l">${IOWLV[k][1]}</div></div>`).join("")}</div>
      <div class="card" style="margin-top:1rem"><div class="row"><h3 style="margin:0">تجهیزات تحت پایش (${nf(r.monitored_equipment, 0)})</h3><span class="sp"></span>${can("recompute") ? `<button class="sec" id="iev">ارزیابی مجدد و به‌روزرسانی ریسک</button>` : ""}</div>
      ${table(["تجهیز", "نوع", "وضعیت", "ضریب شتاب خوردگی", "متغیرهای خارج از حد"], r.items.map(i => ({ id: i.equipment_id, cells: [`<b>${esc(i.tag)}</b>`, esc(i.equipment_type), badge(...IOWLV[i.level]), nf(i.multiplier, 2) + "×",
        i.variables.map(v => `${esc(v.variable)}=${nf(v.latest, 1)} ${badge(...IOWLV[v.level])}`).join(" ")] })), { click: 1, attr: r => `onclick="iowDetail('${r.id}')"` })}</div><div id="iowd"></div>`;
    if ($("#iev")) $("#iev").onclick = guard(async () => { $("#iev").disabled = true; const x = await api("/api/iow/evaluate", { method: "POST" }); toast(`${x.excursions} تجهیز دارای خروج از حد؛ ${x.assessed} ارزیابی به‌روز شد`); route(); });
  }
  if (tab === "rbi") {
    const r = await api("/api/rbi581/ranking?limit=40");
    T.innerHTML = DISC(esc(r.disclaimer) + " ضرایب جدول‌ها پارامتریک/نماینده‌اند؛ جداول رسمی (دارای مجوز) را در data/config/rbi581_tables.json قرار دهید.") +
      `<div class="grid g4"><div class="card kpi"><div class="v">${nf(r.total, 0)}</div><div class="l">تجهیز ارزیابی‌شده</div></div>${Object.entries(r.by_class).map(([k, n]) => `<div class="card kpi"><div class="v">${nf(n, 0)}</div><div class="l">${badge(RCLS[k] || "pending", k)}</div></div>`).join("")}
      <div class="card kpi"><div class="v">${r.spearman_vs_semi_quantitative ?? "—"}</div><div class="l">همبستگی رتبه با ریسک نیمه‌کمّی (Spearman)</div></div></div>
      <div class="card" style="margin-top:1rem"><h3>رتبه‌بندی بر اساس ریسک مالی (${esc(r.currency)} در سال)</h3>${table(["#", "تگ", "نوع", "Art", "Df", "دسته Pf", "دسته CoF", "مساحت (ft²)", "ریسک / سال", "کلاس", "سال تا ریسک هدف"], r.items.map(i => ({ id: i.equipment_id,
        cells: [i.rank, `<b>${esc(i.tag)}</b>`, esc(i.equipment_type), nf(i.art, 2), nf(i.df, 1), i.pf_category, i.cof_category, nf(i.area_ft2, 0), nf(i.risk_per_year, 0), badge(RCLS[i.risk_class] || "pending", i.risk_class), i.years_to_target == null ? ">۱۰" : nf(i.years_to_target, 0)] })), { click: 1, attr: r => `onclick="rbiDetail('${r.id}')"` })}</div><div id="rbid"></div>`;
  }
  if (tab === "ffs") {
    const top = await api("/api/risk/ranking?limit=40");
    T.innerHTML = DISC("FFS: غربالگری سطح ۱/۲ شبیه API 579-1 (Folias) — جایگزین ارزیابی گواهی‌شده توسط مهندس صلاحیت‌دار نیست. CUI: امتیازدهی غربالگری بر پایه دما، عایق، پوشش، اقلیم و سن.") +
      `<div class="card"><div class="row"><label>تجهیز<select id="fe">${top.items.map(i => `<option value="${i.equipment_id}">${esc(i.tag)} — ${esc(i.equipment_id)}</option>`).join("")}</select></label>
      <label>طول عیب s (mm)<input id="fs" type="number" placeholder="پیش‌فرض ۱۰۰" style="width:110px"></label><label>FCA (mm)<input id="ff" type="number" step=".1" style="width:90px"></label>
      <label>قطر داخلی D (mm)<input id="fd" type="number" style="width:110px"></label><label>MAWP (bar)<input id="fm" type="number" style="width:90px"></label><button id="fb">ارزیابی FFS + CUI</button></div><div id="fr"></div></div>`;
    $("#fb").onclick = guard(async () => {
      const id = $("#fe").value, num = x => $(x).value === "" ? null : +$(x).value;
      const [f, c] = await Promise.all([api("/api/ffs/" + id, { method: "POST", body: { s_mm: num("#fs"), fca_mm: num("#ff"), d_mm: num("#fd"), mawp_bar: num("#fm") } }), api("/api/cui/" + id)]);
      const L = f.local_thin_area, g = f.general_metal_loss;
      $("#fr").innerHTML = `<div class="grid g2" style="margin-top:1rem"><div class="card"><h3>FFS — ${badge(f.verdict.startsWith("پذیرفتنی") ? "approved" : "critical", f.verdict)}</h3>
        <dl class="kv"><dt>RSF</dt><dd>${nf(L.rsf, 3)} (مجاز ≥ ${L.rsf_allowable})</dd><dt>R_t</dt><dd>${nf(L.rt, 3)}</dd><dt>λ / M_t</dt><dd>${nf(L.lambda, 2)} / ${nf(L.mt, 2)}</dd>
        <dt>حداقل ضخامت سطح ۱</dt><dd>${L.level1_ok ? "✔" : "✖"} (کف ${nf(L.level1_floor_mm, 1)} mm)</dd><dt>تلفات عمومی (۵ سال)</dt><dd>${g.acceptable ? "✔" : "✖"}</dd>
        <dt>MAWP کاهش‌یافته</dt><dd>${f.mawp_reduced_bar == null ? "—" : nf(f.mawp_reduced_bar, 1) + " bar"}</dd><dt>عمر باقیمانده عیب</dt><dd>${nf(f.remaining_life_years, 1)} سال</dd></dl>
        ${f.assumptions.map(a => `<p class="muted" style="font-size:12px">⚠ ${esc(a)}</p>`).join("")}</div>
        <div class="card"><h3>CUI — ${c.applicable ? badge(c.level === "High" ? "critical" : c.level === "Medium" ? "pending" : "approved", c.level_fa) + " " + nf(c.score, 0) + "/۱۰۰" : "مصداق ندارد"}</h3>
        ${c.applicable ? `<p>${esc(c.mechanism)}</p><dl class="kv">${Object.entries(c.factors).map(([k, v]) => `<dt>${k}</dt><dd>${nf(v, 2)}</dd>`).join("")}</dl><p>${esc(c.recommendation)}</p>` : `<p class="muted">${esc(c.reason)}</p>`}</div></div>`;
    });
  }
};
window.iowDetail = guard(async id => {
  const d = await api("/api/iow/" + id), ev = d.evaluation.filter(e => e.status === "ok"), t = x => new Date(x).getTime();
  $("#iowd").innerHTML = `<div class="card" style="margin-top:1rem"><h3>${esc(id)} — جزئیات IOW (ضریب خوردگی ${nf(d.corrosion_multiplier, 2)}×)</h3><div class="grid g2">${ev.map(e => `<div><b>${esc(e.variable)}</b> (${esc(e.unit || "")}) ${badge(...IOWLV[e.level])}
    <small class="muted">حد استاندارد: ${e.std_low ?? "—"} … ${e.std_high ?? "—"} · بحرانی: ${e.crit_low ?? "—"} … ${e.crit_high ?? "—"}</small>
    ${lineChart({ series: [{ pts: (d.series[e.variable] || []).map(p => [t(p[0]), p[1]]), color: "#0b4f6c" }], hline: e.std_high != null ? { y: e.std_high, label: "حد استاندارد" } : (e.std_low != null ? { y: e.std_low, label: "حد استاندارد" } : null), h: 200 })}</div>`).join("")}</div>
    <p class="muted" style="font-size:12px">${esc(d.note)}</p></div>`;
});
window.rbiDetail = guard(async id => {
  const a = await api("/api/rbi581/" + id);
  $("#rbid").innerHTML = `<div class="card" style="margin-top:1rem"><h3>${esc(a.tag)} — ${esc(a.level)}</h3><div class="grid g2"><div><dl class="kv"><dt>اثربخشی بازرسی</dt><dd>${a.inspection_effectiveness} (${a.n_inspections} بازرسی)</dd>
    <dt>Art / Df</dt><dd>${nf(a.thinning.art, 2)} / ${nf(a.thinning.df, 1)}</dd><dt>Pf</dt><dd>${a.pf.toExponential(2)} در سال</dd><dt>پیامد</dt><dd>${nf(a.consequence.area_ft2, 0)} ft² (${a.consequence.cof_category}) · ${nf(a.consequence.financial, 0)}</dd>
    <dt>ریسک</dt><dd>${nf(a.risk_per_year, 0)} / سال — ${badge(RCLS[a.risk_class] || "pending", a.risk_class)}</dd><dt>بازرسی پیشنهادی</dt><dd>${a.recommended_inspection_within_years == null ? "فراتر از افق" : "ظرف " + nf(a.recommended_inspection_within_years, 1) + " سال"}</dd></dl></div>
    <div>${lineChart({ series: [{ pts: a.curve.map(c => [c.years * 1000, c.risk_per_year]), color: "#b3122b", dots: true }], hline: { y: a.target_risk_per_year, label: "ریسک هدف" }, xdate: false, h: 220, yLabel: "ریسک/سال" })}<small class="muted">محور افقی: سال از امروز</small></div></div>
    <p class="muted" style="font-size:12px">${esc(a.disclaimer)}</p></div>`;
});

PAGES.integrations = async m => {
  const mgr = ["manager", "asset", "admin"].includes(S.user.role);
  if (!mgr) { m.innerHTML = "<p class='err'>دسترسی ندارید</p>"; return; }
  const [kinds, list, wos] = await Promise.all([api("/api/integrations/kinds"), api("/api/integrations"), api("/api/cmms/work-orders")]);
  m.innerHTML = `<h2>اتصال به CMMS / ERP / DCS</h2>${DISC("آداپتورها فقط با سرور ساختگی و فایل/SQLite تست شده‌اند؛ روی SAP/Maximo/PI/OPC UA واقعی تست نشده‌اند و نگاشت فیلدها باید در هر استقرار تنظیم و آزمون شود. اسرار فقط از متغیر محیطی (auth_env) خوانده می‌شوند.")}
  <div class="card"><h3>اتصال‌های تعریف‌شده</h3>${table(["نام", "نوع", "جهت", "فعال", "آخرین اجرا", "وضعیت", ""], list.map(i => ({ cells: [`<b>${esc(i.name)}</b>`, esc(i.kind), i.direction_fa, i.enabled ? "✔" : "—", i.last_run ? jd(i.last_run) : "—",
    i.last_status ? badge(i.last_status === "ok" ? "approved" : "critical", i.last_status) + " " + esc(i.last_message || "") : "—", i.direction === "inbound" ? `<a onclick="runInt(${i.integration_id})">اجرا</a>` : ""] })))}</div>
  <div class="grid g2" style="margin-top:1rem"><div class="card"><h3>انواع پشتیبانی‌شده</h3>${table(["نوع", "جهت", "توضیح", "کلیدهای الزامی config"], kinds.map(k => ({ cells: [k.kind, k.direction === "inbound" ? "ورودی" : "خروجی", esc(k.description), esc(k.required_config.join("، "))] })))}</div>
  <div class="card"><h3>ایجاد اتصال (فقط مدیر سیستم)</h3><label>نام<input id="in_n"></label><label>نوع<select id="in_k">${kinds.map(k => `<option>${k.kind}</option>`).join("")}</select></label>
    <label>config (JSON؛ بدون گذرواژه — از auth_env استفاده کنید)<textarea id="in_c" rows="6" placeholder='{"url":"https://...","records_path":"d.results","target":"inspections","columns":{"Equnr":"equipment_id","Date":"inspection_date"},"auth_env":"SAP_TOKEN"}'></textarea></label>
    <div class="row" style="margin-top:.5rem"><button id="in_b" ${S.user.role === "admin" ? "" : "disabled"}>ایجاد</button></div>
    <p class="muted" style="font-size:12px">Push داده فرایندی: <code>POST /api/integrations/process-data</code> با هدر <code>X-API-Key</code> (متغیر INTEGRATION_API_KEY).</p></div></div>
  <div class="card" style="margin-top:1rem"><h3>دستورهای کار ثبت‌شده</h3>${table(["#", "تجهیز", "شرح", "اولویت", "تاریخ برنامه", "وضعیت", "شناسه خارجی"], wos.map(w => ({ cells: [w.wo_id, esc(w.tag), esc(w.description), badge(w.priority), jd(w.planned_date), badge(w.status === "dry_run" ? "pending" : "approved", w.status), esc(w.external_id || "—")] })))}
    <small class="muted">ایجاد دستور کار از صفحه «برنامه بازرسی» یا API: <code>POST /api/cmms/work-orders</code></small></div>`;
  $("#in_b").onclick = guard(async () => { let cfg; try { cfg = JSON.parse($("#in_c").value || "{}"); } catch { return toast("JSON نامعتبر است", true); }
    await api("/api/integrations", { method: "POST", body: { name: $("#in_n").value.trim(), kind: $("#in_k").value, config: cfg } }); toast("ایجاد شد"); route(); });
};
window.runInt = guard(async id => { const r = await api(`/api/integrations/${id}/run`, { method: "POST" }); toast(`${r.status}: ${r.message}`, r.status !== "ok"); route(); });
window.mkWO = guard(async id => { const r = await api("/api/cmms/work-orders", { method: "POST", body: { equipment_id: id } }); toast(r.status === "dry_run" ? "پیش‌نمایش دستور کار ثبت شد (اتصال CMMS تنظیم نشده)" : `دستور کار ${r.status}: ${r.external_id || ""}`); route(); });

/* NDT */
PAGES.ndt = async (m, ndtId) => {
  const [q, card] = await Promise.all([api("/api/ndt/queue?limit=25"), api("/api/ndt/model-card")]);
  m.innerHTML = `<h2>تحلیل هوشمند داده‌های بازرسی (M1)</h2><div class="grid g2">
  <div class="card"><h3>تحلیل سیگنال PAUT / ToFD</h3><div class="row"><label>فایل سیگنال (.npy/.csv/.json)<input type="file" id="sf"></label><label>شناسه تجهیز (برای ذخیره)<input id="seq" placeholder="EQ-000001"></label>
    <label>ضخامت جداره (mm)<input id="swt" type="number" value="30" style="width:90px"></label></div><div class="row"><button id="sb" ${can("ndt") ? "" : "disabled"}>تحلیل</button><label style="flex-direction:row;align-items:center;gap:.4rem"><input type="checkbox" id="ssave"> ذخیره به‌عنوان رکورد NDT</label></div><div id="sr"></div></div>
  <div class="card"><h3>تحلیل تصویر، رادیوگرافی و فیلم</h3><p class="muted" style="font-size:13px">تحلیل تصویر بازرسی (و تفسیر رادیوگرافی RT) به صفحه <a href="#/interpret/ndtimg">تفسیر داده‌ها</a> منتقل شد.</p>
    <h3 style="margin-top:1rem">کارت مدل</h3><p class="muted" style="font-size:12px">${esc(card.model)}<br>تشخیص عیب: Precision ${nf(card.detection.precision, 3)} · Recall ${nf(card.detection.recall, 3)}<br>طبقه‌بندی (میانگین): Precision ${nf(card.macro_precision, 3)} · Recall ${nf(card.macro_recall, 3)} (هدف ≥ ۰٫۸۵ / ۰٫۸۰)</p></div></div>
  <div class="card" style="margin-top:1rem"><h3>صف بررسی کارشناس — مرتب‌شده بر اساس اولویت (${nf(q.total_pending, 0)} مورد در انتظار)</h3>${table(["اولویت", "شناسه", "تجهیز", "عیب", "نتیجه", "اطمینان", "سیگنال", "اقدام"], q.items.map(n => ({ cells: [`${badge(n.priority_level)} ${nf(n.priority_score, 0)}`, n.ndt_id, `<a href="#/eq/${n.equipment_id}">${esc(n.tag)}</a>`, `${esc(n.defect_type_fa)}`, badge(n.result), nf(n.confidence), n.signal_file ? `<a href="#/ndt/${n.ndt_id}">نمایش</a>` : "—",
    can("ndt") ? `<a onclick="rv('${n.ndt_id}','approve')">✔ تأیید</a> · <a onclick="rv('${n.ndt_id}','reject')" class="err">✖ رد</a>` : ""] })))}</div>`;
  const show = a => `<p>${badge(a.priority_level)} <b>${esc(a.defect_type_fa)}</b> (${esc(a.defect_type)}) · اطمینان ${pct(a.confidence)} · SNR ${nf(a.snr, 1)} · اولویت ${nf(a.priority_score, 0)} · نتیجه پیشنهادی ${badge(a.suggested_result)}</p>
    <p class="muted">اندازه ${nf(a.defect_size_mm)} · عمق ${nf(a.defect_depth_mm)} · طول ${nf(a.defect_length_mm)} mm · زمان تحلیل ${nf(a.elapsed_s, 2)} ثانیه ${a.ndt_id ? `· ذخیره شد: ${a.ndt_id}` : ""}</p>` +
    lineChart({ series: [{ pts: a.trace.x.map((x, i) => [x * 1000, a.trace.raw[i]]), color: "#9aa7b5" }, { pts: a.trace.x.map((x, i) => [x * 1000, a.trace.filtered[i]]), color: "#b3122b" }], w: 560, h: 220, xdate: false }) +
    `<small class="muted">خاکستری: خام · قرمز: پس از نویززدایی — خروجی پیشنهادی است و نیازمند تأیید کارشناس.</small>`;
  $("#sb").onclick = guard(async () => { const f = $("#sf").files[0]; if (!f) return toast("فایل را انتخاب کنید", true); const fd = new FormData(); fd.append("file", f); fd.append("wall_thickness_mm", $("#swt").value);
    if ($("#ssave").checked) { fd.append("save", "true"); fd.append("equipment_id", $("#seq").value); } $("#sb").disabled = true;
    try { $("#sr").innerHTML = show(await api("/api/ndt/analyze", { method: "POST", body: fd })); } finally { $("#sb").disabled = false; } });
  if (ndtId) { const r = await api("/api/ndt/" + ndtId); if (r.analysis) { r.analysis.elapsed_s = 0; $("#sr").innerHTML = `<p><b>${esc(r.ndt_id)}</b> — ${esc(r.tag)}</p>` + show(r.analysis); } }
};
window.rv = guard(async (id, decision) => { const c = prompt(decision === "approve" ? "توضیح تأیید (اختیاری)" : "دلیل رد (اختیاری)") ?? ""; await api(`/api/ndt/${id}/review`, { method: "POST", body: { decision, comment: c } }); toast("ثبت شد"); route(); });

/* خوردگی */
PAGES.corrosion = async (m, id) => {
  const metrics = await api("/api/predictions/metrics");
  const top = await api("/api/risk/ranking?limit=30");
  m.innerHTML = `<h2>پیش‌بینی خوردگی و سلامت تجهیز (M2)</h2><div class="card"><div class="row"><label>تجهیز<select id="ce">${top.items.map(i => `<option value="${i.equipment_id}" ${i.equipment_id === id ? "selected" : ""}>${esc(i.tag)} — ${esc(i.equipment_id)}</option>`).join("")}</select></label>
    <label>افق (سال)<input id="ch" type="number" min="1" max="15" value="5" style="width:80px"></label><label>ضریب نرخ<input id="cm" type="number" step="0.1" value="1" style="width:80px"></label><button id="cb">پیش‌بینی</button></div><div id="cr"></div></div>
    <div class="card" style="margin-top:1rem"><h3>اعتبارسنجی مدل (بک‌تست روی آخرین اندازه‌گیری)</h3><p>نمونه: ${nf(metrics.n, 0)} تجهیز · MAE = <b class="${metrics.meets_target ? "ok" : "err"}">${nf(metrics.mae_mm, 3)} mm</b> (هدف ≤ ۰٫۵) · میانه ${nf(metrics.median_ae_mm, 3)} · صدک ۹۰ ${nf(metrics.p90_ae_mm, 3)}</p></div>`;
  const run = guard(async () => { const e = $("#ce").value; const p = await api(`/api/predictions/corrosion/${e}?horizon_years=${$("#ch").value}&rate_multiplier=${$("#cm").value}`); const t = x => new Date(x).getTime();
    $("#cr").innerHTML = lineChart({ series: [{ pts: p.history.map(h => [t(h.date), h.min_mm]), color: "#0b4f6c", dots: true }, { pts: p.forecast.map(f => [t(f.date), f.thickness_mm]), color: "#1479a3", dash: 1 }], band: p.forecast.map(f => [t(f.date), f.lower, f.upper]), hline: { y: p.min_required_thickness_mm, label: "حداقل مجاز" } }) +
      `<div class="grid g4"><div class="card kpi"><div class="l">عمر باقیمانده</div><div class="v">${nf(p.remaining_life_years, 1)}</div><small>${nf(p.rl_low, 1)}–${nf(p.rl_high, 1)} سال</small></div><div class="card kpi"><div class="l">شاخص سلامت</div><div class="v">${nf(p.health_index)}</div>${badge(p.health_status)}</div>
      <div class="card kpi"><div class="l">نرخ حاکم</div><div class="v">${nf(p.corrosion_rate, 3)}</div><small>LT ${nf(p.corrosion_rate_lt, 3)} · ST ${nf(p.corrosion_rate_st, 3)}</small></div><div class="card kpi ${p.p_critical_5y > .5 ? "bad" : ""}"><div class="l">P(بحرانی) ۱/۳/۵ ساله</div><div class="v" style="font-size:18px">${pct(p.p_critical_1y)} / ${pct(p.p_critical_3y)} / ${pct(p.p_critical_5y)}</div></div></div>`; });
  $("#cb").onclick = run; $("#ce").onchange = run; run();
};

/* ریسک */
PAGES.risk = async m => {
  const [hm, rk] = await Promise.all([api("/api/risk/heatmap"), api("/api/risk/ranking?limit=40")]);
  const col = (p, c) => { const s = p * c; return s >= 16 ? "#b3122b" : s >= 9 ? "#e4572e" : s >= 4 ? "#e0a100" : "#2e9d57"; };
  m.innerHTML = `<h2>ارزیابی ریسک (M3)</h2><div class="grid g2"><div class="card"><h3>نقشه حرارتی ریسک (احتمال × پیامد)</h3><div class="heat">${[5, 4, 3, 2, 1].map(p => `<div class="lab">${p}</div>` + [1, 2, 3, 4, 5].map(c => { const cell = hm.grid[p - 1][c - 1]; return `<div style="background:${col(p, c)};opacity:${cell.count ? 1 : .25}" data-p="${p}" data-c="${c}" title="${cell.equipment.map(e => e.tag).join("، ")}">${cell.count || ""}</div>`; }).join("")).join("")}
    <div class="lab"></div>${[1, 2, 3, 4, 5].map(c => `<div class="lab">${c}</div>`).join("")}</div><p class="muted">محور عمودی: احتمال خرابی · افقی: پیامد</p><div id="hc"></div></div>
    <div class="card"><h3>What-If</h3><div class="row"><label>تجهیز<select id="we">${rk.items.map(i => `<option value="${i.equipment_id}">${esc(i.tag)}</option>`).join("")}</select></label></div>
    <div class="row"><label>نرخ ×<input id="a1" type="number" step=".1" value="1.5" style="width:70px"></label><label>Δدما<input id="a2" type="number" value="30" style="width:70px"></label><label>Δفشار<input id="a3" type="number" value="0" style="width:70px"></label><label>تأخیر (ماه)<input id="a4" type="number" value="6" style="width:70px"></label>
    <label>سیال<select id="a5"><option value="">بدون تغییر</option>${["Acid Gas", "Natural Gas", "Hydrocarbon", "Crude Oil", "Steam", "Water", "Cooling Water"].map(f => `<option>${f}</option>`).join("")}</select></label><button id="wb">مقایسه</button></div><div id="wr"></div></div></div>
    <div class="card" style="margin-top:1rem"><div class="row"><h3 style="margin:0">رتبه‌بندی تجهیزات بر اساس ریسک</h3><span class="sp"></span>${can("recompute") ? `<button class="sec" id="rc">محاسبه مجدد همه</button>` : ""}</div>
    ${table(["#", "تگ", "نوع", "سیال", "ریسک", "سطح", "P-cat", "C-cat", "عمر (سال)", "سلامت"], rk.items.map(r => ({ id: r.equipment_id, cells: [r.rank, `<b>${esc(r.tag)}</b>`, esc(r.equipment_type), esc(r.fluid), nf(r.risk_score, 1), lvBadge(r.risk_level), r.pof_category, r.cof_category, nf(r.remaining_life_years, 1), nf(r.health_index)] })), { click: 1, attr: r => `onclick="location.hash='#/eq/${r.id}'"` })}</div>`;
  document.querySelectorAll(".heat div[data-p]").forEach(d => d.onclick = () => { const c = hm.grid[d.dataset.p - 1][d.dataset.c - 1]; $("#hc").innerHTML = c.equipment.map(e => `<a href="#/eq/${e.equipment_id}">${esc(e.tag)}</a> (${nf(e.risk_score, 0)})`).join(" · ") || ""; });
  $("#wb").onclick = guard(async () => { const r = await api("/api/risk/what-if", { method: "POST", body: { equipment_id: $("#we").value, scenarios: [{ name: "سناریو", rate_multiplier: +$("#a1").value, temp_delta: +$("#a2").value, pressure_delta: +$("#a3").value, inspection_delay_months: +$("#a4").value, fluid: $("#a5").value || null }] } });
    $("#wr").innerHTML = table(["", "ریسک", "سطح", "عمر", "P(۵ساله)", "بازرسی بعدی"], r.results.map(x => ({ cells: [esc(x.name), nf(x.risk_score, 1) + (x.delta_risk != null ? ` (${x.delta_risk > 0 ? "+" : ""}${nf(x.delta_risk, 1)})` : ""), lvBadge(x.risk_level), nf(x.remaining_life_years, 1), pct(x.p_critical_5y), jd(x.plan.recommended_date)] }))); });
  if ($("#rc")) $("#rc").onclick = guard(async () => { $("#rc").disabled = true; const r = await api("/api/risk/recompute", { method: "POST" }); toast(`${r.assessed} تجهیز ارزیابی شد`); route(); });
};

PAGES.plans = async m => {
  const st = PAGES._pl = PAGES._pl || { priority: "", overdue: "", plan_status: "" };
  const r = await api("/api/plans?page_size=100" + Object.entries(st).filter(([, v]) => v !== "").map(([k, v]) => `&${k}=${v}`).join(""));
  m.innerHTML = `<h2>برنامه بازرسی مبتنی بر ریسک (RBI)</h2><p class="muted">پوشش: ${nf(r.plans_total, 0)} برنامه برای ${nf(r.active_equipment, 0)} تجهیز فعال/آماده. فاصله بازرسی = min(½ عمر باقیمانده، سقف سطح ریسک).</p>
  <div class="row"><label>اولویت<select id="fp"><option value="">همه</option>${["P1", "P2", "P3"].map(p => `<option ${st.priority === p ? "selected" : ""}>${p}</option>`).join("")}</select></label>
  <label>معوق<select id="fo"><option value="">همه</option><option value="true" ${st.overdue === "true" ? "selected" : ""}>فقط معوق</option></select></label>
  <label>وضعیت<select id="fs"><option value="">همه</option>${[["proposed", "پیشنهادی"], ["scheduled", "زمان‌بندی‌شده"], ["done", "انجام‌شده"]].map(([v, t]) => `<option value="${v}" ${st.plan_status === v ? "selected" : ""}>${t}</option>`).join("")}</select></label>
  ${r.by_priority.map(b => `<span>${badge(b.priority)} ${nf(b.n, 0)} (معوق ${nf(b.overdue, 0)})</span>`).join(" ")}</div>
  <div class="card">${table(["اولویت", "تگ", "نوع", "تاریخ پیشنهادی", "روش", "ریسک", "عمر", "مبنا", "وضعیت", ""], r.items.map(p => ({ cells: [badge(p.priority), `<a href="#/eq/${p.equipment_id}">${esc(p.tag)}</a>`, esc(p.equipment_type), jd(p.recommended_date) + (p.overdue ? ` ${badge("Reject", "معوق")}` : ""), esc(p.recommended_method), nf(p.risk_score, 0), nf(p.remaining_life_years, 1), esc(p.standard), esc(p.plan_status),
    can("plan") && p.plan_status === "proposed" ? `<a onclick="sch('${p.equipment_id}','scheduled')">زمان‌بندی</a> · <a onclick="mkWO('${p.equipment_id}')">دستور کار</a>` : can("plan") && p.plan_status === "scheduled" ? `<a onclick="sch('${p.equipment_id}','done')">انجام شد</a>` : ""] })))}</div>`;
  [["fp", "priority"], ["fo", "overdue"], ["fs", "plan_status"]].forEach(([id, k]) => $("#" + id).onchange = e => { st[k] = e.target.value; route(); });
};
window.sch = guard(async (id, s) => { await api("/api/plans/" + id, { method: "PATCH", body: { plan_status: s } }); toast("به‌روز شد"); route(); });

PAGES.inspections = async m => {
  const r = await api("/api/inspections?page_size=15");
  m.innerHTML = `<h2>ثبت بازرسی و ورود داده</h2><div class="grid g2"><div class="card"><h3>ثبت بازرسی جدید با ضخامت‌سنجی</h3>
  <div class="row"><label>شناسه تجهیز<input id="ie" placeholder="EQ-000001"></label><label>تاریخ<input id="id" type="date"></label><label>روش<select id="im"><option>UT</option><option>PAUT</option><option>ToFD</option><option>VT</option><option>RT</option></select></label></div>
  <label>نقاط ضخامت (هر خط: شناسه نقطه، ضخامت mm)<textarea id="it" rows="6" placeholder="P-001, 11.2&#10;P-002, 11.4"></textarea></label><div class="row" style="margin-top:.6rem"><button id="ib" ${can("inspect") ? "" : "disabled"}>ثبت و محاسبه مجدد ریسک</button></div><div id="ir"></div></div>
  <div class="card"><h3>ورود فایل (CSV / Excel / JSON)</h3><p class="muted">ستون‌های الزامی: تجهیزات: tag, equipment_type, material, fluid, install_date, nominal_thickness_mm, min_required_thickness_mm — بازرسی‌ها: equipment_id, inspection_date — ضخامت: equipment_id, inspection_id, point_id, measurement_date, thickness_mm — NDT: equipment_id, method, date, defect_type</p>
  <div class="row"><select id="ik"><option value="equipment">تجهیزات</option><option value="inspections">بازرسی‌ها</option><option value="thickness">ضخامت‌سنجی</option><option value="ndt">NDT</option></select><input type="file" id="if"><button id="iu">بارگذاری</button></div><div id="iur"></div></div></div>
  <div class="card" style="margin-top:1rem"><h3>آخرین بازرسی‌ها</h3>${table(["شناسه", "تجهیز", "تاریخ", "نوع", "روش", "بازرس"], r.items.map(i => ({ cells: [i.inspection_id, `<a href="#/eq/${i.equipment_id}">${esc(i.tag)}</a>`, jd(i.inspection_date), esc(i.inspection_type), esc(i.method), esc(i.inspector)] })))}</div>`;
  $("#id").value = new Date().toISOString().slice(0, 10);
  $("#ib").onclick = guard(async () => { const th = $("#it").value.split("\n").map(l => l.split(/[,،\t]/).map(x => x.trim())).filter(a => a.length >= 2 && a[0]).map(a => ({ point_id: a[0], thickness_mm: +a[1] }));
    const r = await api("/api/inspections", { method: "POST", body: { equipment_id: $("#ie").value.trim(), inspection_date: $("#id").value, method: $("#im").value, thickness: th } });
    $("#ir").innerHTML = `<p class="ok">ثبت شد: ${r.inspection_id}</p>${r.warnings.map(w => `<p class="err">⚠ ${esc(w)}</p>`).join("")}<p>ریسک جدید: ${nf(r.risk.risk_score, 1)} ${lvBadge(r.risk.risk_level)} · عمر باقیمانده ${nf(r.risk.remaining_life_years, 1)} سال</p>`; });
  $("#iu").onclick = guard(async () => { const f = $("#if").files[0]; if (!f) return toast("فایل را انتخاب کنید", true); const fd = new FormData(); fd.append("file", f);
    const r = await api("/api/import/" + $("#ik").value, { method: "POST", body: fd });
    $("#iur").innerHTML = `<p>${nf(r.accepted, 0)} از ${nf(r.total, 0)} رکورد پذیرفته شد (${pct(r.accept_rate)}) ${r.meets_95pct ? '<span class="ok">✔ ≥ ۹۵٪</span>' : '<span class="err">✖ &lt; ۹۵٪</span>'}</p>` + r.errors.slice(0, 10).map(e => `<div class="err">سطر ${e.row}: ${esc(e.error)}</div>`).join(""); });
};

PAGES.assistant = async m => {
  const ex = await api("/api/assistant/examples");
  m.innerHTML = `<h2>دستیار هوشمند بازرسی</h2><div class="card"><div class="chat" id="ch"><div class="msg a">سلام! از داده‌های ثبت‌شده در سامانه می‌پرسید؛ پاسخ‌ها مبتنی بر داده و دارای منبع هستند.</div></div>
  <div class="row" style="margin-top:.6rem"><input id="aq" style="flex:1" placeholder="پرسش خود را بنویسید…"><button id="ab">ارسال</button></div><div class="row">${ex.map(e => `<a class="ex">${esc(e)}</a>`).join(" · ")}</div></div>`;
  const ask = guard(async t => { t = t || $("#aq").value.trim(); if (!t) return; $("#aq").value = ""; const c = $("#ch"); c.insertAdjacentHTML("beforeend", `<div class="msg u">${esc(t)}</div>`);
    const r = await api("/api/assistant/query", { method: "POST", body: { question: t } });
    c.insertAdjacentHTML("beforeend", `<div class="msg a">${esc(r.answer).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")}${r.table.rows.length ? table(r.table.columns, r.table.rows.map(x => ({ cells: x.map(v => typeof v === "number" ? nf(v, 2) : esc(v)) }))) : ""}<div class="muted" style="font-size:11px">منبع: ${r.sources.join("، ") || "—"} · ${nf(r.elapsed_s, 2)} ثانیه</div></div>`); c.scrollTop = c.scrollHeight; });
  $("#ab").onclick = () => ask(); $("#aq").onkeydown = e => e.key === "Enter" && ask(); document.querySelectorAll(".ex").forEach(a => a.onclick = () => ask(a.textContent));
};

PAGES.reports = async m => {
  m.innerHTML = `<h2>گزارش‌ها</h2><div class="grid g2"><div class="card"><h3>گزارش مدیریتی</h3><p class="muted">خلاصه وضعیت، ۲۰ تجهیز پرریسک، برنامه بازرسی و عیوب.</p><div class="row"><button onclick="dl('/api/reports/management?format=html','management.html')">HTML / چاپ</button><button class="sec" onclick="dl('/api/reports/management?format=pdf','management.pdf')">PDF</button><button class="sec" onclick="dl('/api/reports/management?format=xlsx','management.xlsx')">Excel</button></div></div>
  <div class="card"><h3>گزارش تجهیز / تحلیل NDT</h3><div class="row"><input id="rid" placeholder="EQ-000001 یا NDT-0000001"></div><div class="row"><button id="r1">HTML</button><button class="sec" id="r2">PDF</button><button class="sec" id="r3">Excel</button></div></div></div>`;
  [["r1", "html"], ["r2", "pdf"], ["r3", "xlsx"]].forEach(([b, f]) => $("#" + b).onclick = () => { const v = $("#rid").value.trim(); v ? dl(`/api/reports/${v}?format=${f}`, `report-${v}.${f}`) : toast("شناسه را وارد کنید", true); });
};

PAGES.admin = async m => {
  if (!can("audit")) { m.innerHTML = "<p class='err'>دسترسی ندارید</p>"; return; }
  const [a, v] = await Promise.all([api("/api/audit?limit=60"), api("/api/audit/verify")]);
  m.innerHTML = `<h2>ممیزی (Audit Trail)</h2><div class="card"><p>زنجیره هش: ${v.valid ? `<span class="ok">✔ سالم (${nf(v.checked, 0)} رکورد)</span>` : `<span class="err">✖ دستکاری شناسایی شد (رکورد ${v.broken_at_id})</span>`}</p>
  ${table(["#", "زمان", "کاربر", "اقدام", "موجودیت", "شناسه", "جزئیات"], a.map(x => ({ cells: [x.id, esc(x.ts.replace("T", " ").slice(0, 19)), esc(x.username), esc(x.action), esc(x.entity), esc(x.entity_id), `<span class="muted">${esc((x.detail || "").slice(0, 80))}</span>`] })))}</div>`;
};

render();
