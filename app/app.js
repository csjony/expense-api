// Spendwise web app on top of the API. Plain JavaScript, no build step, no framework.
const $ = (id) => document.getElementById(id);
const TOKEN = 'spendwise.token';
const S = { me: null, currency: 'EUR', accounts: [], categories: [], canWrite: false, isOwner: false };
const month = { y: new Date().getFullYear(), m: new Date().getMonth() + 1 };

// ---------- helpers ----------
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const money = (v, opts = {}) => new Intl.NumberFormat('en-IE', { style: 'currency', currency: S.currency, ...opts }).format(Number(v));
const short = (v) => new Intl.NumberFormat('en-IE', { style: 'currency', currency: S.currency, notation: 'compact', maximumFractionDigits: 1 }).format(Number(v));
const pad = (n) => String(n).padStart(2, '0');
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const today = () => iso(new Date());
const parseDay = (s) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
const dayLabel = (s) => { const d = parseDay(s); return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric' }); };
const monthLabel = (y, m, style = 'long') => new Date(y, m - 1, 1).toLocaleDateString('en-GB', { month: style, year: style === 'long' ? 'numeric' : undefined });
const initials = (s) => (s || '?').split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('');
const kindName = { checking: 'Checking', savings: 'Savings', credit_card: 'Credit card', cash: 'Cash' };
const catById = (id) => S.categories.find((c) => c.id === id);

function signed(t) {
  const cls = t.kind === 'transfer' ? 'muted' : t.direction > 0 ? 'pos' : 'neg';
  return `<span class="${cls}">${t.direction > 0 ? '+' : '−'}${money(t.amount)}</span>`;
}

async function api(path, { method = 'GET', body, form, multipart, raw } = {}) {
  const headers = {};
  const token = localStorage.getItem(TOKEN);
  if (token) headers.Authorization = `Bearer ${token}`;
  let payload;
  if (form) payload = new URLSearchParams(form);
  else if (multipart) payload = multipart;
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
  const r = await fetch(path, { method, headers, body: payload });
  if (r.status === 401 && token) { signOut(); throw new Error('Your session ended. Please sign in again.'); }
  if (raw) { if (!r.ok) throw new Error(`Request failed (${r.status})`); return r; }
  if (r.status === 204) return null;
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(explain(data) || `Request failed (${r.status})`);
  return data;
}

// FastAPI answers with a message or a list of field errors.
function explain(data) {
  if (typeof data.detail === 'string') return data.detail;
  if (Array.isArray(data.detail)) return data.detail.map((d) => `${d.loc?.at(-1) ?? ''}: ${d.msg}`).join(' ');
  return '';
}

function toast(msg) {
  const t = $('toast');
  t.textContent = msg; t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, 2600);
}

// A form in a dialog. onOk gets the FormData; throw to show an error and keep it open.
function modal(title, html, onOk, okLabel = 'Save') {
  const dlg = $('modal');
  const form = $('modal-form');
  $('modal-title').textContent = title;
  $('modal-body').innerHTML = html;
  $('modal-error').textContent = '';
  $('modal-ok').textContent = okLabel;
  return new Promise((resolve) => {
    form.onsubmit = async (e) => {
      if (e.submitter?.value === 'cancel') return;
      e.preventDefault();
      try { await onOk(new FormData(form)); dlg.close(); resolve(true); } catch (err) { $('modal-error').textContent = err.message; }
    };
    dlg.onclose = () => resolve(false);
    dlg.showModal();
  });
}

const options = (items, selected, label = (x) => x.name) => items.map((x) => `<option value="${x.id}" ${String(x.id) === String(selected) ? 'selected' : ''}>${esc(label(x))}</option>`).join('');
const catOptions = (kind, selected) => `<option value="">No category</option>${options(S.categories.filter((c) => c.kind === kind), selected)}`;
const openAccounts = () => S.accounts.filter((a) => !a.archived);

// ---------- charts (plain SVG) ----------
function axis(max, W, H, L, T, B) {
  let out = '';
  for (let i = 0; i <= 4; i++) {
    const v = (max / 4) * i;
    const y = H - B - ((H - B - T) * i) / 4;
    out += `<line class="grid-line" x1="${L}" x2="${W - 8}" y1="${y}" y2="${y}"/><text x="${L - 6}" y="${y + 4}" text-anchor="end">${short(v)}</text>`;
  }
  return out;
}
function niceMax(v) { if (v <= 0) return 1; const p = 10 ** Math.floor(Math.log10(v)); return Math.ceil(v / p / 0.5) * 0.5 * p; }

function cashflowChart(rows) {
  const W = 760, H = 250, L = 56, T = 10, B = 28;
  const max = niceMax(Math.max(...rows.flatMap((r) => [Number(r.income), Number(r.spent)])));
  const slot = (W - L - 8) / rows.length;
  const bw = Math.min(16, slot * 0.32);
  const y = (v) => H - B - ((H - B - T) * Number(v)) / max;
  let bars = '';
  rows.forEach((r, i) => {
    const x = L + slot * i + slot / 2;
    const [yy, mm] = r.month.split('-').map(Number);
    const label = monthLabel(yy, mm, 'long');
    bars += `<rect x="${x - bw - 1}" y="${y(r.income)}" width="${bw}" height="${H - B - y(r.income)}" rx="3" fill="#22a06b"><title>${label} income ${money(r.income)}</title></rect>`;
    bars += `<rect x="${x + 1}" y="${y(r.spent)}" width="${bw}" height="${H - B - y(r.spent)}" rx="3" fill="#3d2b56"><title>${label} spending ${money(r.spent)}</title></rect>`;
    bars += `<text x="${x}" y="${H - 8}" text-anchor="middle">${monthLabel(yy, mm, 'short')}</text>`;
  });
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Income and spending per month">${axis(max, W, H, L, T, B)}${bars}</svg>
    <div class="legend"><span><i class="dot" style="background:#22a06b"></i>Income</span><span><i class="dot" style="background:#3d2b56"></i>Spending</span></div>
    ${flowTotals(rows)}`;
}

// The year in three numbers under the chart: what came in, what went out and the share kept.
function flowTotals(rows) {
  const inc = rows.reduce((a, r) => a + Number(r.income), 0), out = rows.reduce((a, r) => a + Number(r.spent), 0);
  const kept = inc > 0 ? Math.round(((inc - out) / inc) * 100) : 0;
  const best = rows.reduce((b, r) => (Number(r.income) - Number(r.spent) > Number(b.income) - Number(b.spent) ? r : b), rows[0]);
  const [by, bm] = best.month.split('-').map(Number);
  return `<dl class="flow-sum">
    <div><dt>Money in</dt><dd class="pos">${money(inc)}</dd></div>
    <div><dt>Money out</dt><dd>${money(out)}</dd></div>
    <div><dt>Kept</dt><dd>${kept}%</dd></div>
    <div><dt>Best month</dt><dd>${monthLabel(by, bm, 'long')}</dd></div></dl>`;
}

// A month calendar shaded by what was spent each day, Monday first, with the day's total on hover and focus.
function spendCalendar(daily, mo) {
  const spent = daily.map((d, i) => (d.this_month == null ? null : Number(d.this_month) - (i ? Number(daily[i - 1].this_month ?? 0) : 0)));
  const max = Math.max(1, ...spent.filter((v) => v != null));
  const lead = (new Date(mo.y, mo.m - 1, 1).getDay() + 6) % 7;
  const level = (v) => (v == null ? 'f' : v <= 0 ? 0 : Math.min(4, Math.ceil((v / max) * 4)));
  const cells = Array.from({ length: lead }, () => '<span class="cal-pad"></span>').concat(daily.map((d, i) => {
    const v = spent[i];
    const date = new Date(mo.y, mo.m - 1, d.day).toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' });
    const label = v == null ? `${date}: still to come` : `${date}: ${money(Math.max(0, v))} spent`;
    return `<span class="cal-day l${level(v)}" tabindex="0" title="${esc(label)}" aria-label="${esc(label)}">${d.day}</span>`;
  }));
  const top = spent.map((v, i) => [v ?? 0, daily[i].day]).sort((a, b) => b[0] - a[0])[0];
  const quiet = spent.filter((v) => v != null && v <= 0).length;
  return `<div class="cal" role="group" aria-label="Spending per day">${['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'].map((w) => `<span class="cal-head" aria-hidden="true">${w}</span>`).join('')}${cells.join('')}</div>
    <div class="cal-key" aria-hidden="true"><span>less</span><i class="l0"></i><i class="l1"></i><i class="l2"></i><i class="l3"></i><i class="l4"></i><span>more</span></div>
    <p class="muted small cal-note">${top && top[0] > 0 ? `Biggest day: the ${top[1]}${ordinal(top[1])}, ${money(top[0])}. ` : ''}${quiet} ${quiet === 1 ? 'day' : 'days'} with no spending.</p>`;
}
const ordinal = (n) => (n % 10 === 1 && n !== 11 ? 'st' : n % 10 === 2 && n !== 12 ? 'nd' : n % 10 === 3 && n !== 13 ? 'rd' : 'th');

function cumulativeChart(daily) {
  const W = 760, H = 240, L = 56, T = 10, B = 26;
  const vals = daily.flatMap((d) => [Number(d.last_month), d.this_month == null ? 0 : Number(d.this_month)]);
  const max = niceMax(Math.max(...vals));
  const x = (day) => L + ((W - L - 8) * (day - 1)) / Math.max(1, daily.length - 1);
  const y = (v) => H - B - ((H - B - T) * Number(v)) / max;
  const last = daily.map((d) => `${x(d.day)},${y(d.last_month)}`).join(' ');
  const now = daily.filter((d) => d.this_month != null);
  const nowPts = now.map((d) => `${x(d.day)},${y(d.this_month)}`).join(' ');
  const area = now.length ? `<polygon points="${x(now[0].day)},${H - B} ${nowPts} ${x(now.at(-1).day)},${H - B}" fill="#fde8f0" opacity=".7"/>` : '';
  const ticks = daily.filter((d) => d.day === 1 || d.day % 5 === 0).map((d) => `<text x="${x(d.day)}" y="${H - 8}" text-anchor="middle">${d.day}</text>`).join('');
  const end = now.at(-1);
  const marker = end ? `<circle cx="${x(end.day)}" cy="${y(end.this_month)}" r="4.5" fill="#b0245a"><title>Day ${end.day}: ${money(end.this_month)}</title></circle>` : '';
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Spending so far this month against last month">${axis(max, W, H, L, T, B)}${area}
    <polyline points="${last}" fill="none" stroke="#94a3b8" stroke-width="2" stroke-dasharray="5 4"/>
    <polyline points="${nowPts}" fill="none" stroke="#b0245a" stroke-width="3" stroke-linejoin="round"/>${marker}${ticks}</svg>
    <div class="legend"><span><i class="dot" style="background:#b0245a"></i>This month</span><span><i class="dot" style="background:#94a3b8"></i>Last month</span></div>`;
}

function donut(parts) {
  const total = parts.reduce((s, p) => s + Number(p.value), 0);
  const r = 62, C = 2 * Math.PI * r;
  let offset = 0;
  const arcs = parts.map((p) => {
    const len = total ? (Number(p.value) / total) * C : 0;
    const arc = `<circle r="${r}" cx="90" cy="90" fill="none" stroke="${p.color}" stroke-width="26" stroke-dasharray="${len} ${C - len}" stroke-dashoffset="${-offset}"><title>${esc(p.label)} ${money(p.value)}</title></circle>`;
    offset += len;
    return arc;
  }).join('');
  return `<svg viewBox="0 0 180 180" width="180" height="180" role="img" aria-label="Spending by category"><g transform="rotate(-90 90 90)"><circle r="${r}" cx="90" cy="90" fill="none" stroke="#f1f5f9" stroke-width="26"/>${arcs}</g>
    <text x="90" y="86" text-anchor="middle" font-size="12" fill="#64748b">Spent</text><text x="90" y="106" text-anchor="middle" font-size="17" font-weight="700" fill="#0f172a">${short(total)}</text></svg>`;
}

function sparkline(values) {
  const nums = values.map(Number);
  const min = Math.min(...nums), max = Math.max(...nums);
  const W = 220, H = 44;
  const x = (i) => (W * i) / Math.max(1, nums.length - 1);
  const y = (v) => (max === min ? H / 2 : 4 + (H - 8) * (1 - (v - min) / (max - min)));
  const pts = nums.map((v, i) => `${x(i)},${y(v)}`).join(' L');
  return `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true"><path class="area" d="M0,${H} L${pts} L${W},${H} Z"/><path d="M${pts}"/></svg>`;
}

function lineChart(values, labels) {
  const W = 760, H = 220, L = 64, T = 12, B = 26;
  const nums = values.map(Number);
  const lo = Math.min(...nums), hi = Math.max(...nums);
  const span = niceMax(hi - lo || hi || 1);
  const base = Math.max(0, Math.floor((lo - span * 0.25) / (span / 4)) * (span / 4));
  const top = base + niceMax(hi - base);
  const x = (i) => L + ((W - L - 16) * i) / Math.max(1, nums.length - 1);
  const y = (v) => H - B - ((H - B - T) * (v - base)) / (top - base);
  let grid = '';
  for (let i = 0; i <= 4; i++) {
    const v = base + ((top - base) / 4) * i;
    grid += `<line class="grid-line" x1="${L}" x2="${W - 8}" y1="${y(v)}" y2="${y(v)}"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${short(v)}</text>`;
  }
  const pts = nums.map((v, i) => `${x(i)},${y(v)}`).join(' ');
  const dots = nums.map((v, i) => `<circle cx="${x(i)}" cy="${y(v)}" r="4" fill="#b0245a"><title>${labels[i]}: ${money(v)}</title></circle><text x="${x(i)}" y="${H - 8}" text-anchor="middle">${labels[i]}</text>`).join('');
  return `<svg class="chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Net worth over time">${grid}<polygon points="${x(0)},${H - B} ${pts} ${x(nums.length - 1)},${H - B}" fill="#fde8f0" opacity=".6"/><polyline points="${pts}" fill="none" stroke="#b0245a" stroke-width="3"/>${dots}</svg>`;
}

function hbars(rows) {
  const max = Math.max(1, ...rows.map((r) => Number(r.value)));
  return rows.map((r) => `<div class="hbar"><span title="${esc(r.label)}">${esc(r.label)}</span><span class="track"><i style="width:${(Number(r.value) / max) * 100}%"></i></span><span class="num">${money(r.value)}</span></div>`).join('');
}

// ---------- views ----------
const views = {};
const titles = { overview: 'Overview', transactions: 'Transactions', accounts: 'Accounts', budgets: 'Budgets', recurring: 'Recurring payments', insights: 'Insights', import: 'Import a bank statement', activity: 'Activity', settings: 'Household' };

function monthPicker(onChange) {
  const box = document.createElement('div');
  box.className = 'month-pick';
  box.innerHTML = `<button class="btn sm" type="button" aria-label="Previous month" data-step="-1">←</button><b>${monthLabel(month.y, month.m)}</b><button class="btn sm" type="button" aria-label="Next month" data-step="1">→</button>`;
  box.addEventListener('click', (e) => {
    const step = Number(e.target.dataset.step || 0);
    if (!step) return;
    const idx = month.y * 12 + month.m - 1 + step;
    month.y = Math.floor(idx / 12); month.m = (idx % 12) + 1;
    onChange();
  });
  return box;
}

function txRow(t, { actions = true } = {}) {
  const badges = [t.kind === 'transfer' ? '<span class="badge tr">transfer</span>' : '', t.recurring ? '<span class="badge rec">recurring</span>' : '', t.imported ? '<span class="badge imp">imported</span>' : '', ...t.tags.map((g) => `<span class="badge">#${esc(g)}</span>`)].join(' ');
  const cat = t.category ? `<span class="chip"><i class="dot" style="background:${esc(t.category_color)}"></i>${esc(t.category)}</span>` : t.kind === 'transfer' ? '' : '<span class="chip">Uncategorised</span>';
  const buttons = actions && S.canWrite ? `<td class="row-actions">${t.kind === 'transfer' ? '' : `<button class="btn sm ghost" data-edit="${t.id}" type="button">Edit</button>`}<button class="btn sm ghost danger" data-del="${t.id}" type="button" aria-label="Delete ${esc(t.merchant)}">Delete</button></td>` : actions ? '<td></td>' : '';
  return `<tr class="tx"><td class="muted nowrap tx-date">${dayLabel(t.occurred_on)}</td><td class="tx-merchant"><b>${esc(t.merchant || '(no merchant)')}</b><span>${esc(t.description)} ${badges}</span></td><td class="tx-cat">${cat}</td><td class="muted tx-acc">${esc(t.account)}</td><td class="num tx-amt">${signed(t)}</td>${buttons}</tr>`;
}

views.overview = async (el) => {
  const [o, flow] = await Promise.all([api('/reports/overview'), api('/reports/cashflow?months=12')]);
  const change = Number(o.last_month_spent) ? (Number(o.month_spent) / Number(o.last_month_spent) - 1) * 100 : null;
  const changeText = change == null ? '' : `<em class="${change > 0 ? 'up' : 'down'}">${change > 0 ? '+' : ''}${change.toFixed(0)}% against this point last month</em>`;
  el.innerHTML = `
    <div class="grid g4">
      <div class="card kpi"><span>Net worth</span><b>${money(o.net_worth)}</b><em>across ${o.accounts.filter((a) => !a.archived).length} accounts</em></div>
      <div class="card kpi"><span>Income this month</span><b>${money(o.month_income)}</b><em>${monthLabel(new Date().getFullYear(), new Date().getMonth() + 1)}</em></div>
      <div class="card kpi"><span>Spent this month</span><b>${money(o.month_spent)}</b>${changeText}</div>
      <div class="card kpi"><span>Savings rate</span><b>${o.savings_rate == null ? '–' : `${Number(o.savings_rate).toFixed(0)}%`}</b><em>of this month's income kept</em></div>
    </div>
    ${o.alerts.length ? `<div class="alerts" style="margin-top:18px">${o.alerts.map((a) => `<div class="alert ${a.level}">${esc(a.message)}</div>`).join('')}</div>` : ''}
    <div class="grid g3" style="margin-top:18px">
      <div class="card"><h2>Cash flow <small>last 12 months</small></h2>${cashflowChart(flow)}</div>
      <div class="card"><h2>Coming up <small>next 30 days</small></h2><div class="list">${o.upcoming.map((r) => `<div class="list-item"><div><b>${esc(r.merchant)}</b><div class="muted">${dayLabel(r.next_date)} · ${esc(r.account)}</div></div><span class="num ${r.kind === 'income' ? 'pos' : ''}">${r.kind === 'income' ? '+' : '−'}${money(r.amount)}</span></div>`).join('') || '<p class="empty">Nothing due.</p>'}</div></div>
    </div>
    <div class="grid g3" style="margin-top:18px">
      <div class="card"><h2>Recent transactions <a href="#/transactions" class="small">See all</a></h2><table><tbody>${o.recent.map((t) => txRow(t, { actions: false })).join('') || '<tr><td class="empty">No transactions yet.</td></tr>'}</tbody></table></div>
      <div class="card"><h2>Accounts <a href="#/accounts" class="small">Manage</a></h2><div class="list">${o.accounts.filter((a) => !a.archived).map((a) => `<div class="list-item"><div><b>${esc(a.name)}</b><div class="muted">${kindName[a.kind]}</div></div><span class="num ${Number(a.balance) < 0 ? '' : 'pos'}">${money(a.balance)}</span></div>`).join('')}</div></div>
    </div>`;
};

const txState = { q: '', account_id: '', category_id: '', kind: '', from: '', to: '', sort: 'newest', offset: 0, limit: 25 };
function txQuery(extra = {}) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries({ ...txState, ...extra })) {
    if (v === '' || v == null) continue;
    if (k === 'category_id' && v === 'none') p.set('uncategorised', 'true');
    else p.set(k, v);
  }
  return p.toString();
}

views.transactions = async (el, actions) => {
  if (S.canWrite) {
    actions.innerHTML = '<button class="btn" id="export" type="button">Export CSV</button><button class="btn" id="add-transfer" type="button">Transfer</button><button class="btn primary" id="add-tx" type="button">Add transaction</button>';
    $('add-tx').onclick = () => editTransaction();
    $('add-transfer').onclick = () => addTransfer();
  } else actions.innerHTML = '<button class="btn" id="export" type="button">Export CSV</button>';
  $('export').onclick = async () => {
    const r = await api(`/transactions/export.csv?${txQuery({ offset: '', limit: '', sort: '' })}`, { raw: true });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(await r.blob());
    a.download = 'spendwise-transactions.csv';
    a.click();
  };
  el.innerHTML = `<div class="card">
    <form class="filters" id="tx-filters">
      <label>Search <input type="search" name="q" value="${esc(txState.q)}" placeholder="Merchant or note"></label>
      <label>Account <select name="account_id"><option value="">All accounts</option>${options(S.accounts, txState.account_id)}</select></label>
      <label>Category <select name="category_id"><option value="">All categories</option><option value="none" ${txState.category_id === 'none' ? 'selected' : ''}>Uncategorised</option>${options(S.categories, txState.category_id)}</select></label>
      <label>Type <select name="kind"><option value="">Everything</option>${['expense', 'income', 'transfer'].map((k) => `<option ${txState.kind === k ? 'selected' : ''} value="${k}">${k[0].toUpperCase() + k.slice(1)}</option>`).join('')}</select></label>
      <label>From <input type="date" name="from" value="${txState.from}"></label>
      <label>To <input type="date" name="to" value="${txState.to}"></label>
      <label>Sort <select name="sort">${['newest', 'oldest', 'largest'].map((k) => `<option ${txState.sort === k ? 'selected' : ''}>${k}</option>`).join('')}</select></label>
    </form>
    <div id="tx-list" class="skeleton">Loading…</div></div>`;
  const filters = $('tx-filters');
  let timer;
  filters.addEventListener('input', () => {
    clearTimeout(timer);
    timer = setTimeout(() => { Object.assign(txState, Object.fromEntries(new FormData(filters)), { offset: 0 }); loadTx(); }, 250);
  });
  filters.addEventListener('submit', (e) => e.preventDefault());
  await loadTx();
};

async function loadTx() {
  const page = await api(`/transactions?${txQuery()}`);
  const box = $('tx-list');
  if (!box) return;
  box.className = '';
  const end = Math.min(page.total, page.offset + page.items.length);
  box.innerHTML = `
    <div class="totals"><span><b>${page.total}</b> transactions</span><span>Income <b class="pos">${money(page.sum_in)}</b></span><span>Spending <b>${money(page.sum_out)}</b></span><span class="muted">transfers not counted</span></div>
    <table><thead><tr><th>Date</th><th>Merchant</th><th>Category</th><th>Account</th><th class="num">Amount</th><th><span class="sr">Actions</span></th></tr></thead>
    <tbody>${page.items.map((t) => txRow(t)).join('') || '<tr><td colspan="6" class="empty">Nothing matches these filters.</td></tr>'}</tbody></table>
    <div class="pager"><span>${page.total ? `${page.offset + 1}–${end} of ${page.total}` : ''}</span><span><button class="btn sm" id="pg-prev" type="button" ${page.offset ? '' : 'disabled'}>Previous</button> <button class="btn sm" id="pg-next" type="button" ${end < page.total ? '' : 'disabled'}>Next</button></span></div>`;
  $('pg-prev').onclick = () => { txState.offset = Math.max(0, txState.offset - txState.limit); loadTx(); };
  $('pg-next').onclick = () => { txState.offset += txState.limit; loadTx(); };
  box.querySelectorAll('[data-edit]').forEach((b) => { b.onclick = () => editTransaction(page.items.find((t) => t.id === Number(b.dataset.edit))); });
  box.querySelectorAll('[data-del]').forEach((b) => {
    b.onclick = async () => {
      const t = page.items.find((x) => x.id === Number(b.dataset.del));
      const ok = await modal('Delete this transaction?', `<p>${esc(t.merchant)} · ${money(t.amount)} on ${dayLabel(t.occurred_on)}${t.kind === 'transfer' ? '<br><span class="muted">Both sides of the transfer are removed.</span>' : ''}</p>`, () => api(`/transactions/${t.id}`, { method: 'DELETE' }), 'Delete');
      if (ok) { toast('Deleted'); await refreshAccounts(); loadTx(); }
    };
  });
}

async function editTransaction(t) {
  const kind = t?.kind ?? 'expense';
  const ok = await modal(t ? 'Edit transaction' : 'Add a transaction', `<div class="form-grid">
    <label>Type <select name="kind" id="f-kind"><option value="expense" ${kind === 'expense' ? 'selected' : ''}>Expense</option><option value="income" ${kind === 'income' ? 'selected' : ''}>Income</option></select></label>
    <label>Account <select name="account_id" required>${options(openAccounts(), t?.account_id ?? txState.account_id)}</select></label>
    <label>Amount <input name="amount" type="number" min="0.01" step="0.01" required value="${t?.amount ?? ''}"></label>
    <label>Date <input name="occurred_on" type="date" required value="${t?.occurred_on ?? today()}"></label>
    <label>Merchant <input name="merchant" maxlength="80" value="${esc(t?.merchant ?? '')}"></label>
    <label>Category <select name="category_id" id="f-cat">${catOptions(kind, t?.category_id)}</select></label>
    <label class="span2">Note <input name="description" maxlength="200" value="${esc(t?.description ?? '')}"></label>
    <label class="span2">Tags <input name="tags" placeholder="comma separated, e.g. trip, gift" value="${esc((t?.tags ?? []).join(', '))}"></label></div>`,
  async (fd) => {
    const body = Object.fromEntries(fd);
    body.account_id = Number(body.account_id);
    body.category_id = body.category_id ? Number(body.category_id) : null;
    body.tags = body.tags.split(',').map((s) => s.trim().toLowerCase()).filter(Boolean);
    await api(t ? `/transactions/${t.id}` : '/transactions', { method: t ? 'PUT' : 'POST', body });
  }, t ? 'Save' : 'Add');
  // (listener added below runs while the dialog is open)
  if (ok) { toast(t ? 'Saved' : 'Added'); await refreshAccounts(); if (location.hash === '#/transactions') loadTx(); else render(); }
}
document.addEventListener('change', (e) => {
  if (e.target.id === 'f-kind') $('f-cat').innerHTML = catOptions(e.target.value);
});

async function addTransfer() {
  const accs = openAccounts();
  const ok = await modal('Move money between accounts', `<div class="form-grid">
    <label>From <select name="from_account_id">${options(accs, accs[0]?.id)}</select></label>
    <label>To <select name="to_account_id">${options(accs, accs[1]?.id)}</select></label>
    <label>Amount <input name="amount" type="number" min="0.01" step="0.01" required></label>
    <label>Date <input name="occurred_on" type="date" required value="${today()}"></label>
    <label class="span2">Note <input name="description" maxlength="200" placeholder="e.g. Monthly saving"></label></div>
    <p class="muted small">Transfers change both balances but don't count as income or spending.</p>`,
  async (fd) => {
    const body = Object.fromEntries(fd);
    body.from_account_id = Number(body.from_account_id); body.to_account_id = Number(body.to_account_id);
    await api('/transfers', { method: 'POST', body });
  }, 'Transfer');
  if (ok) { toast('Transfer saved'); await refreshAccounts(); if (location.hash === '#/transactions') loadTx(); else render(); }
}

views.accounts = async (el, actions) => {
  await refreshAccounts();
  if (S.canWrite) {
    actions.innerHTML = '<button class="btn primary" id="add-acc" type="button">Add account</button>';
    $('add-acc').onclick = () => editAccount();
  }
  const live = S.accounts.filter((a) => !a.archived);
  const archived = S.accounts.filter((a) => a.archived);
  const card = (a) => `<div class="card account"><span class="kind">${kindName[a.kind]}${a.archived ? ' · archived' : ''}</span><b>${esc(a.name)}</b><b class="bal ${Number(a.balance) < 0 ? '' : 'pos'}">${money(a.balance)}</b>${sparkline(a.history)}
    <span class="muted small">${a.transactions} transactions · balance at each month end</span>
    <div class="actions"><a class="btn sm" href="#/transactions" data-acc="${a.id}">Transactions</a>${S.canWrite ? `<button class="btn sm ghost" data-edit-acc="${a.id}" type="button">Edit</button>` : ''}</div></div>`;
  const total = live.reduce((s, a) => s + Number(a.balance), 0);
  const months = live[0]?.history.length ?? 0;
  const worth = Array.from({ length: months }, (_, i) => live.reduce((s, a) => s + Number(a.history[i]), 0));
  const labels = Array.from({ length: months }, (_, i) => { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - (months - 1 - i)); return d.toLocaleDateString('en-GB', { month: 'short' }); });
  el.innerHTML = `<div class="grid g3" style="margin-bottom:18px"><div class="card"><h2>Net worth <small>at each month end, this month so far</small></h2>${lineChart(worth, labels)}</div>
    <div class="card kpi"><span>Net worth today</span><b>${money(total)}</b><em>assets minus what's owed on cards</em><div class="list" style="margin-top:12px">${Object.entries(kindName).map(([k, n]) => { const sum = live.filter((a) => a.kind === k).reduce((s, a) => s + Number(a.balance), 0); return live.some((a) => a.kind === k) ? `<div class="list-item"><span>${n}</span><span class="num">${money(sum)}</span></div>` : ''; }).join('')}</div></div></div>
    <div class="accounts">${live.map(card).join('')}</div>${archived.length ? `<h2 style="margin:24px 0 12px">Archived</h2><div class="accounts">${archived.map(card).join('')}</div>` : ''}`;
  el.querySelectorAll('[data-acc]').forEach((a) => { a.onclick = () => { Object.assign(txState, { account_id: a.dataset.acc, offset: 0 }); }; });
  el.querySelectorAll('[data-edit-acc]').forEach((b) => { b.onclick = () => editAccount(S.accounts.find((a) => a.id === Number(b.dataset.editAcc))); });
};

async function editAccount(a) {
  const ok = await modal(a ? `Edit ${a.name}` : 'Add an account', `<div class="form-grid">
    <label class="span2">Name <input name="name" maxlength="60" required value="${esc(a?.name ?? '')}"></label>
    <label>Type <select name="kind">${Object.entries(kindName).map(([k, n]) => `<option value="${k}" ${a?.kind === k ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
    <label>Opening balance <input name="opening_balance" type="number" step="0.01" value="${a?.opening_balance ?? '0'}"></label>
    ${a ? `<label class="span2" style="display:flex;gap:8px;align-items:center"><input type="checkbox" name="archived" ${a.archived ? 'checked' : ''}> Archived (kept for history, hidden from new entries)</label>` : ''}</div>`,
  async (fd) => {
    const body = Object.fromEntries(fd);
    body.archived = fd.has('archived');
    await api(a ? `/accounts/${a.id}` : '/accounts', { method: a ? 'PUT' : 'POST', body });
  }, a ? 'Save' : 'Add account');
  if (ok) { toast('Saved'); render(); }
}

views.budgets = async (el, actions) => {
  actions.innerHTML = '';
  actions.append(monthPicker(render));
  if (S.canWrite) {
    const copy = document.createElement('button');
    copy.className = 'btn'; copy.type = 'button'; copy.textContent = "Copy last month's budgets";
    copy.onclick = async () => {
      const prev = new Date(month.y, month.m - 2, 1);
      const old = await api(`/budgets/${prev.getFullYear()}/${prev.getMonth() + 1}`);
      await Promise.all(old.map((b) => api(`/budgets/${month.y}/${month.m}/${b.category_id}`, { method: 'PUT', body: { amount: b.amount } })));
      toast(`Copied ${old.length} budgets`); render();
    };
    actions.append(copy);
  }
  const status = await api(`/budgets/${month.y}/${month.m}/status`);
  const byCat = Object.fromEntries(status.map((s) => [s.category_id, s]));
  const now = new Date();
  const days = new Date(month.y, month.m, 0).getDate();
  const isNow = now.getFullYear() === month.y && now.getMonth() + 1 === month.m;
  const future = new Date(month.y, month.m - 1, 1) > now;
  const pace = isNow ? now.getDate() / days : future ? 0 : 1;
  const totals = status.reduce((t, s) => ({ b: t.b + Number(s.budget), s: t.s + Number(s.spent) }), { b: 0, s: 0 });
  const rows = S.categories.filter((c) => c.kind === 'expense').map((c) => {
    const s = byCat[c.id];
    const input = S.canWrite ? `<form class="budget-input" data-cat="${c.id}"><input type="number" min="0" step="1" name="amount" aria-label="Budget for ${esc(c.name)}" value="${s ? Number(s.budget) : ''}" placeholder="Budget"><button class="btn sm">Set</button></form>` : '';
    if (!s) return `<div class="budget"><b><i class="dot" style="background:${esc(c.color)}"></i> ${esc(c.name)}</b><span class="muted small">No budget this month</span><span></span>${input}</div>`;
    const pct = Math.min(100, s.percent);
    const words = Number(s.remaining) >= 0 ? `${money(s.remaining)} left` : `${money(-Number(s.remaining))} over`;
    const heading = isNow && s.level !== 'over' ? ` · heading for ${money(s.projected)}` : '';
    return `<div class="budget"><b><i class="dot" style="background:${esc(c.color)}"></i> ${esc(c.name)} <span class="badge ${s.level}">${s.level === 'ok' ? 'on track' : s.level}</span></b>
      <div class="bar" title="${s.percent}% used"><i class="${s.level}" style="width:${pct}%"></i>${isNow ? `<u style="left:${pace * 100}%" title="Where spending would be at an even pace"></u>` : ''}</div>
      <span class="small">${money(s.spent)} of ${money(s.budget)} · ${words}${heading}</span>${input}</div>`;
  }).join('');
  el.innerHTML = `<div class="grid g4" style="margin-bottom:18px">
      <div class="card kpi"><span>Budgeted</span><b>${money(totals.b)}</b><em>${status.length} categories</em></div>
      <div class="card kpi"><span>Spent in budgets</span><b>${money(totals.s)}</b><em>${totals.b ? Math.round((totals.s / totals.b) * 100) : 0}% used</em></div>
      <div class="card kpi"><span>Left</span><b>${money(totals.b - totals.s)}</b><em>${isNow ? `${days - now.getDate()} days to go` : future ? 'not started' : 'month closed'}</em></div>
      <div class="card kpi"><span>Needing attention</span><b>${status.filter((s) => s.level !== 'ok').length}</b><em>warning or over</em></div></div>
    <div class="card"><h2>${monthLabel(month.y, month.m)} <small>${isNow ? 'The thin line marks an even pace for today. Warnings start when the month is heading over budget, or at 90%.' : ''}</small></h2>${rows}</div>`;
  el.querySelectorAll('.budget-input').forEach((f) => {
    f.onsubmit = async (e) => {
      e.preventDefault();
      const amount = new FormData(f).get('amount');
      try {
        if (amount === '') await api(`/budgets/${month.y}/${month.m}/${f.dataset.cat}`, { method: 'DELETE' });
        else await api(`/budgets/${month.y}/${month.m}/${f.dataset.cat}`, { method: 'PUT', body: { amount } });
        toast('Budget saved'); render();
      } catch (err) { toast(err.message); }
    };
  });
};

views.recurring = async (el, actions) => {
  const rules = await api('/recurring');
  if (S.canWrite) {
    actions.innerHTML = '<button class="btn" id="run-due" type="button">Book due payments now</button><button class="btn primary" id="add-rule" type="button">Add recurring</button>';
    $('add-rule').onclick = () => editRule();
    $('run-due').onclick = async () => { const r = await api('/recurring/run', { method: 'POST' }); toast(r.created ? `Booked ${r.created} payments` : 'Nothing was due'); render(); };
  }
  const out = rules.filter((r) => r.active && r.kind === 'expense').reduce((s, r) => s + Number(r.monthly), 0);
  const inc = rules.filter((r) => r.active && r.kind === 'income').reduce((s, r) => s + Number(r.monthly), 0);
  el.innerHTML = `<div class="grid g4" style="margin-bottom:18px">
      <div class="card kpi"><span>Committed each month</span><b>${money(out)}</b><em>bills and subscriptions</em></div>
      <div class="card kpi"><span>Regular income</span><b>${money(inc)}</b><em>per month</em></div>
      <div class="card kpi"><span>Left after bills</span><b>${money(inc - out)}</b><em>for everything else</em></div>
      <div class="card kpi"><span>Active rules</span><b>${rules.filter((r) => r.active).length}</b><em>${rules.filter((r) => !r.active).length} paused</em></div></div>
    <div class="card"><p class="muted small" style="margin-top:0">Due payments book themselves when someone opens Spendwise, each one exactly once.</p><table class="stack"><thead><tr><th>Payment</th><th>Category</th><th>Account</th><th>Repeats</th><th>Next</th><th class="num">Amount</th><th class="num">Per month</th><th><span class="sr">Actions</span></th></tr></thead><tbody>
    ${rules.map((r) => `<tr style="${r.active ? '' : 'opacity:.55'}"><td><b>${esc(r.merchant)}</b>${r.active ? '' : ' <span class="badge">paused</span>'}</td><td data-l="Category">${r.category ? esc(r.category) : '<span class="muted">–</span>'}</td><td class="muted" data-l="Account">${esc(r.account)}</td><td data-l="Repeats">${r.cadence}</td><td class="nowrap" data-l="Next">${dayLabel(r.next_date)}</td>
      <td class="num ${r.kind === 'income' ? 'pos' : ''}" data-l="Amount">${r.kind === 'income' ? '+' : '−'}${money(r.amount)}</td><td class="num muted" data-l="Per month">${money(r.monthly)}</td>
      <td class="row-actions">${S.canWrite ? `<button class="btn sm ghost" data-toggle="${r.id}" type="button">${r.active ? 'Pause' : 'Resume'}</button><button class="btn sm ghost" data-edit-rule="${r.id}" type="button">Edit</button><button class="btn sm ghost danger" data-del-rule="${r.id}" type="button">Delete</button>` : ''}</td></tr>`).join('') || '<tr><td colspan="8" class="empty">No recurring payments yet.</td></tr>'}
    </tbody></table></div>`;
  const find = (id) => rules.find((r) => r.id === Number(id));
  const bodyOf = (r) => ({ account_id: r.account_id, category_id: r.category_id, kind: r.kind, amount: r.amount, merchant: r.merchant, cadence: r.cadence, next_date: r.next_date, active: r.active });
  el.querySelectorAll('[data-toggle]').forEach((b) => { b.onclick = async () => { const r = find(b.dataset.toggle); await api(`/recurring/${r.id}`, { method: 'PUT', body: { ...bodyOf(r), active: !r.active } }); render(); }; });
  el.querySelectorAll('[data-edit-rule]').forEach((b) => { b.onclick = () => editRule(find(b.dataset.editRule)); });
  el.querySelectorAll('[data-del-rule]').forEach((b) => {
    b.onclick = async () => {
      const r = find(b.dataset.delRule);
      if (await modal('Delete this recurring payment?', `<p>${esc(r.merchant)}. Payments already booked stay in your transactions.</p>`, () => api(`/recurring/${r.id}`, { method: 'DELETE' }), 'Delete')) render();
    };
  });
};

async function editRule(r) {
  const kind = r?.kind ?? 'expense';
  const ok = await modal(r ? 'Edit recurring payment' : 'Add a recurring payment', `<div class="form-grid">
    <label class="span2">Name <input name="merchant" maxlength="80" required value="${esc(r?.merchant ?? '')}" placeholder="e.g. Rent"></label>
    <label>Type <select name="kind" id="f-kind"><option value="expense" ${kind === 'expense' ? 'selected' : ''}>Payment</option><option value="income" ${kind === 'income' ? 'selected' : ''}>Income</option></select></label>
    <label>Category <select name="category_id" id="f-cat">${catOptions(kind, r?.category_id)}</select></label>
    <label>Amount <input name="amount" type="number" min="0.01" step="0.01" required value="${r?.amount ?? ''}"></label>
    <label>Account <select name="account_id">${options(openAccounts(), r?.account_id)}</select></label>
    <label>Repeats <select name="cadence">${['weekly', 'monthly', 'yearly'].map((c) => `<option ${(r?.cadence ?? 'monthly') === c ? 'selected' : ''}>${c}</option>`).join('')}</select></label>
    <label>Next date <input name="next_date" type="date" required value="${r?.next_date ?? today()}"></label></div>`,
  async (fd) => {
    const body = Object.fromEntries(fd);
    body.account_id = Number(body.account_id);
    body.category_id = body.category_id ? Number(body.category_id) : null;
    body.active = r?.active ?? true;
    await api(r ? `/recurring/${r.id}` : '/recurring', { method: r ? 'PUT' : 'POST', body });
  }, r ? 'Save' : 'Add');
  if (ok) { toast('Saved'); render(); }
}

views.insights = async (el, actions) => {
  actions.innerHTML = '';
  actions.append(monthPicker(render));
  const [ins, rep] = await Promise.all([api(`/reports/insights?year=${month.y}&month=${month.m}`), api(`/reports/monthly?year=${month.y}&month=${month.m}`)]);
  const cats = rep.categories.filter((c) => Number(c.spent) > 0);
  const prevName = monthLabel(month.m === 1 ? month.y - 1 : month.y, month.m === 1 ? 12 : month.m - 1, 'long').split(' ')[0];
  el.innerHTML = `<div class="grid g4">
      <div class="card kpi"><span>Spent</span><b>${money(rep.total_spent)}</b><em>income ${money(rep.total_income)}</em></div>
      <div class="card kpi"><span>Savings rate</span><b>${ins.savings_rate == null ? '–' : `${Number(ins.savings_rate).toFixed(0)}%`}</b><em>income not spent</em></div>
      <div class="card kpi"><span>Average day</span><b>${money(ins.average_daily_spend)}</b><em>spent per day so far</em></div>
      <div class="card kpi"><span>Recurring bills</span><b>${money(ins.recurring_monthly)}</b><em>committed per month</em></div></div>
    <div class="grid g3" style="margin-top:18px">
      <div class="card"><h2>Spending through the month <small>running total against ${prevName}</small></h2>${cumulativeChart(ins.daily)}</div>
      <div class="card"><h2>Day by day <small>darker is more spent</small></h2>${spendCalendar(ins.daily, month)}</div></div>
    <div class="grid g2" style="margin-top:18px">
      <div class="card"><h2>Where it went</h2>${cats.length ? `<div class="donut-wrap">${donut(cats.map((c) => ({ label: c.category, value: c.spent, color: c.color })))}<div>${cats.map((c) => `<div class="list-item"><span><i class="dot" style="background:${esc(c.color)}"></i> ${esc(c.category)}</span><span class="num">${money(c.spent)} <span class="muted small">${Math.round((Number(c.spent) / Number(rep.total_spent)) * 100)}%</span></span></div>`).join('')}</div></div>` : '<p class="empty">No spending this month.</p>'}</div>
      <div class="card"><h2>Top merchants</h2>${hbars(ins.top_merchants.map((m) => ({ label: `${m.merchant} (${m.count})`, value: m.total })))|| '<p class="empty">Nothing yet.</p>'}</div>
    </div>
    <div class="grid g2" style="margin-top:18px">
      <div class="card"><h2>Biggest changes <small>against ${prevName}</small></h2><div class="list">${ins.category_changes.map((c) => `<div class="list-item"><span><i class="dot" style="background:${esc(c.color)}"></i> ${esc(c.category)}</span><span class="num"><b class="${Number(c.change) > 0 ? '' : 'pos'}">${Number(c.change) > 0 ? '+' : '−'}${money(Math.abs(Number(c.change)))}</b> <span class="muted small">${money(c.last_month)} → ${money(c.this_month)}</span></span></div>`).join('') || '<p class="empty">No change.</p>'}</div></div>
      <div class="card"><h2>Largest payments</h2><div class="list">${ins.largest.map((t) => `<div class="list-item"><div><b>${esc(t.merchant)}</b><div class="muted">${dayLabel(t.occurred_on)} · ${esc(t.category ?? 'Uncategorised')} · ${esc(t.account)}</div></div><span class="num">${signed(t)}</span></div>`).join('') || '<p class="empty">None.</p>'}</div></div>
    </div>`;
};

const SAMPLE_CSV = `Date;Description;Amount
${(() => { const d = new Date(); const f = (n) => { const x = new Date(d.getFullYear(), d.getMonth(), d.getDate() - n); return `${pad(x.getDate())}.${pad(x.getMonth() + 1)}.${x.getFullYear()}`; }; return [`${f(6)};FRESH MARKET 0423;-41,85`, `${f(5)};CAFE LUMEN;-4,20`, `${f(4)};Payroll Northwind GmbH;3.850,00`, `${f(3)};CITY METRO ONLINE;-2,90`, `${f(2)};Homeware Store;-64,99`, `${f(1)};Sushi Garden;-38,50`].join('\n'); })()}
`;

views.import = async (el) => {
  const accs = openAccounts();
  el.innerHTML = `<div class="grid g3">
    <div class="card"><h2>1. Choose the account and the file</h2>
      <div class="form-grid"><label>Account <select id="imp-acc">${options(accs, accs.find((a) => a.kind === 'credit_card')?.id ?? accs[0]?.id)}</select></label><span></span></div>
      <div class="drop" id="drop" style="margin-top:14px"><p><b>Drop a bank CSV here</b> or <label class="link" style="display:inline">choose a file<input type="file" id="imp-file" accept=".csv,text/csv" hidden></label></p><p class="muted small">Comma or semicolon separated, any of the usual date formats, one signed amount or debit and credit columns. Up to 2 MB.</p></div>
      <div id="imp-result" style="margin-top:16px"></div></div>
    <div class="card"><h2>How it works</h2><div class="list">
      <div class="list-item"><span>Spendwise reads the columns and the date and number format.</span></div>
      <div class="list-item"><span>You see a preview first. Nothing is saved until you import.</span></div>
      <div class="list-item"><span>Categories are suggested from earlier transactions with the same merchant.</span></div>
      <div class="list-item"><span>Rows that are already in the account are skipped, so the same statement can be imported twice safely.</span></div></div>
      <p><button class="link" id="sample" type="button">Download a sample statement</button> to try it.</p></div></div>`;
  let file = null;
  const send = async (commit) => {
    const fd = new FormData();
    fd.append('file', file); fd.append('account_id', $('imp-acc').value); fd.append('commit', commit);
    return api('/imports/csv', { method: 'POST', multipart: fd });
  };
  const preview = async () => {
    const box = $('imp-result');
    box.innerHTML = '<p class="muted">Reading the file…</p>';
    try {
      const res = await send(false);
      box.innerHTML = `<h2 style="margin-bottom:8px">2. Check the preview</h2><p class="small muted">${esc(file.name)}: ${esc(res.format)}</p>
        <div class="totals" style="margin-bottom:8px"><span><span class="badge new">${res.new} new</span></span><span><span class="badge duplicate">${res.duplicates} already there</span></span><span><span class="badge error">${res.errors} unreadable</span></span></div>
        <table><thead><tr><th>Line</th><th>Date</th><th>Merchant</th><th>Category</th><th class="num">Amount</th><th>Status</th></tr></thead><tbody>
        ${res.rows.map((r) => `<tr><td class="muted">${r.line}</td><td class="nowrap">${r.occurred_on ? dayLabel(r.occurred_on) : '–'}</td><td>${esc(r.merchant)}</td><td data-l="Category">${r.category ? esc(r.category) : '<span class="muted">–</span>'}</td><td class="num ${r.kind === 'income' ? 'pos' : ''}" data-l="Amount">${r.amount == null ? '' : (r.kind === 'income' ? '+' : '−') + money(r.amount)}</td><td><span class="badge ${r.status}">${r.status}</span>${r.error ? ` <span class="small muted">${esc(r.error)}</span>` : ''}</td></tr>`).join('')}</tbody></table>
        ${S.canWrite && res.new ? `<p><button class="btn primary" id="imp-go" type="button">Import ${res.new} new rows</button></p>` : ''}`;
      const go = $('imp-go');
      if (go) go.onclick = async () => {
        const done = await send(true);
        toast(`Imported ${done.imported} transactions`);
        await refreshAccounts();
        Object.assign(txState, { account_id: $('imp-acc').value, offset: 0, sort: 'newest' });
        location.hash = '#/transactions';
      };
    } catch (err) { box.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
  };
  const pick = (f) => { if (f) { file = f; preview(); } };
  $('imp-file').onchange = (e) => pick(e.target.files[0]);
  $('imp-acc').onchange = () => file && preview();
  const drop = $('drop');
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
  drop.ondragleave = () => drop.classList.remove('over');
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); pick(e.dataTransfer.files[0]); };
  $('sample').onclick = () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([SAMPLE_CSV], { type: 'text/csv' }));
    a.download = 'sample-statement.csv';
    a.click();
  };
};

const actState = { offset: 0 };
views.activity = async (el) => {
  const page = await api(`/activity?limit=30&offset=${actState.offset}`);
  const ago = (s) => {
    const mins = Math.round((Date.now() - new Date(s)) / 60000);
    if (mins < 60) return `${Math.max(1, mins)} min ago`;
    if (mins < 1440) return `${Math.round(mins / 60)} h ago`;
    return new Date(s).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' });
  };
  el.innerHTML = `<div class="card"><p class="muted small" style="margin-top:0">Every change anyone in the household makes is recorded here, in the same database transaction as the change itself.</p><div class="list">
    ${page.items.map((e) => `<div class="list-item"><div style="display:flex;gap:12px;align-items:center"><span class="avatar sm">${initials(e.actor)}</span><div><b>${esc(e.summary)}</b><div class="muted">${esc(e.actor ?? 'Spendwise')} · ${ago(e.at)}</div></div></div><span class="badge act" title="${esc(e.action)}">${esc(e.action.split('.')[0])}</span></div>`).join('') || '<p class="empty">Nothing yet.</p>'}</div>
    <div class="pager"><span>${page.total} events</span><span><button class="btn sm" id="ap" type="button" ${actState.offset ? '' : 'disabled'}>Newer</button> <button class="btn sm" id="an" type="button" ${actState.offset + 30 < page.total ? '' : 'disabled'}>Older</button></span></div></div>`;
  $('ap').onclick = () => { actState.offset = Math.max(0, actState.offset - 30); render(); };
  $('an').onclick = () => { actState.offset += 30; render(); };
};

views.settings = async (el) => {
  const h = await api('/household');
  const roleSel = (m) => `<select data-member="${m.id}" aria-label="Role for ${esc(m.name || m.email)}" ${S.isOwner ? '' : 'disabled'}>${['owner', 'member', 'viewer'].map((r) => `<option ${m.role === r ? 'selected' : ''}>${r}</option>`).join('')}</select>`;
  el.innerHTML = `<div class="grid g2">
    <div class="card"><h2>Household</h2><form id="hh" class="form-grid">
      <label>Name <input name="name" maxlength="80" required value="${esc(h.household.name)}" ${S.isOwner ? '' : 'disabled'}></label>
      <label>Currency <input name="currency" maxlength="3" pattern="[A-Z]{3}" required value="${esc(h.household.currency)}" ${S.isOwner ? '' : 'disabled'}></label>
      ${S.isOwner ? '<div class="span2"><button class="btn primary">Save</button></div>' : '<p class="muted small span2">Only owners can change these.</p>'}</form></div>
    <div class="card"><h2>Roles</h2><div class="list"><div class="list-item"><span><b>Owner</b> manages members and settings</span></div><div class="list-item"><span><b>Member</b> adds and edits money, budgets and bills</span></div><div class="list-item"><span><b>Viewer</b> sees everything, changes nothing (for an accountant)</span></div></div></div></div>
    <div class="card" style="margin-top:18px"><h2>Members</h2><table><tbody>${h.members.map((m) => `<tr><td style="width:44px"><span class="avatar sm">${initials(m.name || m.email)}</span></td><td><b>${esc(m.name || m.email)}</b>${m.id === S.me.id ? ' <span class="badge">you</span>' : ''}<div class="muted small">${esc(m.email)}</div></td><td class="num">${roleSel(m)}</td><td class="row-actions">${(S.isOwner || m.id === S.me.id) && h.members.length > 1 ? `<button class="btn sm ghost danger" data-remove="${m.id}" type="button">${m.id === S.me.id ? 'Leave' : 'Remove'}</button>` : ''}</td></tr>`).join('')}</tbody></table></div>
    <div class="card" style="margin-top:18px"><h2>Invitations</h2>
      ${h.invites.length ? `<table><tbody>${h.invites.map((i) => `<tr><td>${esc(i.email)}</td><td><span class="badge">${i.role}</span></td><td class="muted small">until ${dayLabel(i.expires_at.slice(0, 10))}</td><td class="row-actions">${S.isOwner ? `<button class="btn sm ghost danger" data-uninvite="${i.id}" type="button">Withdraw</button>` : ''}</td></tr>`).join('')}</tbody></table>` : '<p class="muted">No open invitations.</p>'}
      ${S.isOwner ? `<form id="invite" class="filters" style="margin-top:12px"><label>Email <input name="email" type="email" required placeholder="partner@example.com"></label><label>Role <select name="role"><option>member</option><option>viewer</option><option>owner</option></select></label><button class="btn primary">Invite</button></form><p class="muted small">You get a link to send them. It works once, for that email, for seven days.</p>` : ''}</div>
    <div class="card" style="margin-top:18px"><h2>Your sign-in</h2><p class="muted small">Changing the password signs out every other device. Signing out everywhere ends this session too.</p><div class="actions"><button class="btn" id="password-change" type="button">Change password</button> <button class="btn ghost" id="everywhere" type="button">Sign out everywhere</button></div></div>`;
  const hh = $('hh');
  hh.onsubmit = async (e) => { e.preventDefault(); try { await api('/household', { method: 'PUT', body: Object.fromEntries(new FormData(hh)) }); await loadMe(); toast('Saved'); render(); } catch (err) { toast(err.message); } };
  const inv = $('invite');
  if (inv) inv.onsubmit = async (e) => {
    e.preventDefault();
    try {
      const made = await api('/household/invites', { method: 'POST', body: Object.fromEntries(new FormData(inv)) });
      // The code stays after the #, so it never reaches a server log.
      const link = `${location.origin}${location.pathname}#/join/${made.code}`;
      render();
      await modal(`Invitation for ${made.email}`, `<label>Send them this link <input id="invite-link" readonly value="${esc(link)}"></label><p class="muted small">It is shown this once. Inviting the same email again makes a new link and ends this one.</p>`, () => navigator.clipboard?.writeText(link).then(() => toast('Link copied')), 'Copy link');
    } catch (err) { toast(err.message); }
  };
  $('password-change').onclick = () => modal('Change your password', '<label>Current password <input name="current_password" type="password" autocomplete="current-password" required></label><label>New password <input name="new_password" type="password" autocomplete="new-password" minlength="10" required></label>', async (f) => {
    const t = await api('/auth/password', { method: 'PUT', body: Object.fromEntries(f) });
    localStorage.setItem(TOKEN, t.access_token);
    toast('Password changed');
  }, 'Change');
  $('everywhere').onclick = async () => { try { await api('/auth/sign-out-everywhere', { method: 'POST' }); signOut(); } catch (err) { toast(err.message); } };
  el.querySelectorAll('[data-remove]').forEach((b) => {
    b.onclick = async () => {
      const m = h.members.find((x) => x.id === Number(b.dataset.remove)), self = m.id === S.me.id;
      const ok = await modal(self ? 'Leave this household?' : `Remove ${esc(m.name || m.email)}?`, `<p>${self ? 'You lose' : 'They lose'} access to it at once. What was added stays here.</p>`, () => api(`/household/members/${m.id}`, { method: 'DELETE' }), self ? 'Leave' : 'Remove');
      if (ok) { await loadMe(); if (self) await refreshAccounts(); render(); }
    };
  });
  el.querySelectorAll('[data-uninvite]').forEach((b) => { b.onclick = async () => { await api(`/household/invites/${b.dataset.uninvite}`, { method: 'DELETE' }); render(); }; });
  el.querySelectorAll('[data-member]').forEach((s) => {
    s.onchange = async () => { try { await api(`/household/members/${s.dataset.member}`, { method: 'PUT', body: { role: s.value } }); toast('Role changed'); await loadMe(); render(); } catch (err) { toast(err.message); render(); } };
  });
};

// ---------- routing and sign-in ----------
async function render() {
  const view = (location.hash.match(/^#\/(\w+)/) || [])[1] || 'overview';
  if (!views[view]) { location.hash = '#/overview'; return; }
  document.querySelectorAll('#nav a').forEach((a) => a.classList.toggle('active', a.dataset.view === view));
  document.querySelector('#nav a.active').scrollIntoView({ block: 'nearest', inline: 'center' });
  $('view-title').textContent = titles[view];
  $('toast').hidden = true;
  const actions = $('view-actions');
  actions.innerHTML = '';
  const el = $('view');
  el.innerHTML = '<p class="skeleton">Loading…</p>';
  try { await views[view](el, actions); } catch (err) { el.innerHTML = `<p class="error">${esc(err.message)}</p>`; }
}

async function refreshAccounts() { S.accounts = await api('/accounts'); }
async function loadMe() {
  S.me = await api('/auth/me');
  S.currency = S.me.currency;
  S.canWrite = S.me.role !== 'viewer';
  S.isOwner = S.me.role === 'owner';
  $('me-name').textContent = S.me.name || S.me.email;
  $('me-role').textContent = ` ${S.me.household.name} · ${S.me.role}`;
  $('me-avatar').textContent = initials(S.me.name || S.me.email);
}

function showApp(on) {
  $('landing').hidden = on; $('shell').hidden = !on;
  if (!on && joinCode) $('sign-in').scrollIntoView();
}
function signOut() { localStorage.removeItem(TOKEN); showApp(false); if (location.hash.startsWith('#/')) history.replaceState(null, '', location.pathname); }
$('sign-out').addEventListener('click', signOut);

async function enter() {
  await loadMe();
  // Book anything due before showing numbers, so the dashboard is current.
  if (S.canWrite) await api('/recurring/run', { method: 'POST' }).catch(() => {});
  [S.categories] = await Promise.all([api('/categories'), refreshAccounts()]);
  showApp(true);
  if (!location.hash.startsWith('#/')) location.hash = '#/overview';
  else render();
}

async function start() {
  const wait = setTimeout(() => { $('demo-wait').textContent = 'Waking the demo server. The first visit after a quiet spell can take up to a minute.'; }, 2500);
  const settled = () => { clearTimeout(wait); $('demo-wait').textContent = ''; };
  api('/config').then((c) => {
    settled();
    if (!c.demo) return;
    $('demo-banner').hidden = false; $('demo-cta').hidden = false; $('demo-note').hidden = false;
  }).catch(settled);
  if (!localStorage.getItem(TOKEN)) return showApp(false);
  try { await enter(); } catch { signOut(); }
}

document.querySelectorAll('[data-demo]').forEach((b) => {
  b.addEventListener('click', async () => {
    // The free server may be waking up, so say what's happening while the first calls run.
    const label = b.innerHTML;
    document.querySelectorAll('[data-demo]').forEach((x) => { x.disabled = true; });
    b.setAttribute('aria-busy', 'true');
    b.textContent = 'Opening the demo…';
    const slow = setTimeout(() => { $('demo-wait').textContent = 'Waking the demo server. The first visit after a quiet spell can take up to a minute.'; }, 3000);
    let note = '';
    try {
      const t = await api(`/demo/sign-in?as=${b.dataset.demo}`, { method: 'POST' });
      localStorage.setItem(TOKEN, t.access_token);
      await enter();
    } catch (e) { note = `The demo didn't open (${e.message}). Please try again.`; }
    clearTimeout(slow);
    $('demo-wait').textContent = note;
    document.querySelectorAll('[data-demo]').forEach((x) => { x.disabled = false; });
    b.removeAttribute('aria-busy'); b.innerHTML = label;
  });
});

const joinCode = (location.hash.match(/^#\/join\/([\w-]+)$/) || [])[1];
let registering = false;
function setRegistering(on) {
  registering = on;
  $('auth-title').textContent = registering ? (joinCode ? 'Join the household' : 'Create your household') : 'Sign in';
  $('auth-submit').textContent = registering ? 'Create account' : 'Sign in';
  $('auth-switch').textContent = registering ? 'Already have an account? Sign in' : 'New here? Create an account';
  $('name-field').hidden = !registering;
  $('password').autocomplete = registering ? 'new-password' : 'current-password';
}
$('auth-switch').addEventListener('click', () => setRegistering(!registering));
if (joinCode) {
  setRegistering(true);
  $('join-note').hidden = false;
}
$('auth-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('auth-error').textContent = '';
  const email = $('email').value, password = $('password').value;
  try {
    if (registering) await api('/auth/register', { method: 'POST', body: { email, password, name: $('name').value, ...(joinCode ? { invite_code: joinCode } : {}) } });
    const t = await api('/auth/token', { method: 'POST', form: { username: email, password } });
    localStorage.setItem(TOKEN, t.access_token);
    if (joinCode) {
      if (!registering) await api('/household/join', { method: 'POST', body: { invite_code: joinCode } });
      history.replaceState(null, '', location.pathname);
    }
    await enter();
  } catch (err) { $('auth-error').textContent = err.message; }
});

window.addEventListener('hashchange', () => { if (!$('shell').hidden) render(); });
start();
