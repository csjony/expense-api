// Spendwise: a small web app on top of the Expense API. No build step, no framework.
const $ = (id) => document.getElementById(id);
const TOKEN = 'spendwise.token';
const state = { year: 0, month: 0, currency: 'EUR', categories: [] };

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const money = (v) => new Intl.NumberFormat('en-IE', { style: 'currency', currency: state.currency }).format(Number(v));
const pad = (n) => String(n).padStart(2, '0');
const today = () => { const d = new Date(); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };
const monthName = (y, m, style = 'long') => new Date(y, m - 1, 1).toLocaleDateString('en-GB', { month: style, year: style === 'long' ? 'numeric' : undefined });

async function api(path, { method = 'GET', body, form } = {}) {
  const headers = {};
  const token = localStorage.getItem(TOKEN);
  if (token) headers.Authorization = `Bearer ${token}`;
  let payload;
  if (form) { payload = new URLSearchParams(form); } else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
  const r = await fetch(path, { method, headers, body: payload });
  if (r.status === 401 && token) { signOut(); throw new Error('Your session ended. Please sign in again.'); }
  if (r.status === 204) return null;
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(explain(data) || `Request failed (${r.status})`);
  return data;
}

// FastAPI returns either a string or a list of field errors.
function explain(data) {
  if (typeof data.detail === 'string') return data.detail;
  if (Array.isArray(data.detail)) return data.detail.map((d) => `${d.loc?.at(-1) ?? ''}: ${d.msg}`).join(' ');
  return '';
}

// ---- sign-in ----
function show(signedIn) { $('signin').hidden = signedIn; $('app').hidden = !signedIn; $('who').hidden = !signedIn; }
function signOut() { localStorage.removeItem(TOKEN); show(false); }
$('sign-out').addEventListener('click', signOut);

async function start() {
  const now = new Date();
  state.year = now.getFullYear(); state.month = now.getMonth() + 1;
  $('exp-date').value = today();
  if (!localStorage.getItem(TOKEN)) return show(false);
  try {
    const me = await api('/auth/me');
    state.currency = me.currency;
    $('who-email').textContent = me.email;
    show(true);
    await loadAll();
  } catch { show(false); }
}

$('demo-button').addEventListener('click', async () => {
  try { const t = await api('/demo/sign-in', { method: 'POST' }); localStorage.setItem(TOKEN, t.access_token); await start(); }
  catch (e) { $('signin-error').textContent = e.message; }
});
$('signin-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  await signIn();
});
$('register').addEventListener('click', async () => {
  if (!$('signin-form').reportValidity()) return;
  try { await api('/auth/register', { method: 'POST', body: { email: $('email').value, password: $('password').value } }); await signIn(); }
  catch (e) { $('signin-error').textContent = e.message; }
});
async function signIn() {
  $('signin-error').textContent = '';
  try { const t = await api('/auth/token', { method: 'POST', form: { username: $('email').value, password: $('password').value } }); localStorage.setItem(TOKEN, t.access_token); await start(); }
  catch (e) { $('signin-error').textContent = e.message; }
}

// ---- month view ----
$('prev').addEventListener('click', () => shift(-1));
$('next').addEventListener('click', () => shift(1));
function shift(by) {
  const i = state.year * 12 + state.month - 1 + by;
  state.year = Math.floor(i / 12); state.month = (i % 12) + 1;
  loadAll();
}

async function loadAll() {
  $('month-title').textContent = monthName(state.year, state.month);
  const from = `${state.year}-${pad(state.month)}-01`;
  const last = new Date(state.year, state.month, 0).getDate();
  const to = `${state.year}-${pad(state.month)}-${pad(last)}`;
  const [cats, report, trend, page] = await Promise.all([
    api('/categories'),
    api(`/reports/monthly?year=${state.year}&month=${state.month}`),
    api(`/reports/trend?months=6&until=${to}`),
    api(`/expenses?from=${from}&to=${to}&limit=200`),
  ]);
  state.categories = cats;
  renderCategories(cats, report);
  renderTrend(trend);
  renderExpenses(page.items);
  $('exp-cat').innerHTML = '<option value="">No category</option>' + cats.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join('');
}

function renderCategories(cats, report) {
  const rows = new Map(report.categories.map((r) => [r.category_id, r]));
  const list = cats.map((c) => rows.get(c.id) ?? { category_id: c.id, category: c.name, spent: '0', budget: null });
  if (rows.has(null)) list.push(rows.get(null));
  const budget = list.reduce((s, r) => s + Number(r.budget ?? 0), 0);
  const spent = Number(report.total_spent);
  $('total-spent').textContent = money(spent);
  $('total-budget').textContent = money(budget);
  $('total-left').textContent = money(budget - spent);
  $('total-left').classList.toggle('bad', budget - spent < 0);
  $('categories').innerHTML = list.map((r) => {
    const s = Number(r.spent), b = r.budget === null ? null : Number(r.budget);
    const pct = b ? Math.min(100, (s / b) * 100) : 0;
    const level = b === null ? '' : s > b ? 'over' : s > b * 0.85 ? 'warn' : '';
    const figs = b === null ? `${money(s)} spent, no budget` : s > b ? `${money(s)} of ${money(b)}, ${money(s - b)} over` : `${money(s)} of ${money(b)}`;
    const edit = r.category_id === null ? '' : `<button class="linkish" data-edit="${r.category_id}" type="button">${b === null ? 'Set a budget' : 'Change budget'}</button>
      <form class="budget-edit" data-cat="${r.category_id}" hidden><input type="number" min="0" step="0.01" value="${b ?? ''}" aria-label="Budget for ${esc(r.category)}"><button>Save</button></form>`;
    return `<li><div class="head"><span class="name">${esc(r.category)}</span><span class="figs ${level === 'over' ? 'over' : ''}">${figs}</span></div>
      ${b === null ? '' : `<div class="track"><div class="fill ${level}" style="width:${pct}%"></div></div>`}${edit}</li>`;
  }).join('');
}

$('categories').addEventListener('click', (e) => {
  const id = e.target.dataset?.edit;
  if (!id) return;
  const form = document.querySelector(`.budget-edit[data-cat="${id}"]`);
  form.hidden = !form.hidden;
  if (!form.hidden) form.querySelector('input').focus();
});
$('categories').addEventListener('submit', async (e) => {
  e.preventDefault();
  const cat = e.target.dataset.cat;
  const amount = e.target.querySelector('input').value;
  try {
    if (amount === '') await api(`/budgets/${state.year}/${state.month}/${cat}`, { method: 'DELETE' });
    else await api(`/budgets/${state.year}/${state.month}/${cat}`, { method: 'PUT', body: { amount } });
    await loadAll();
  } catch (err) { alertInline(err.message); }
});

$('cat-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  try { await api('/categories', { method: 'POST', body: { name: $('cat-name').value } }); $('cat-name').value = ''; await loadAll(); }
  catch (err) { alertInline(err.message); }
});

function renderTrend(points) {
  const max = Math.max(1, ...points.map((p) => Number(p.spent)));
  const current = `${state.year}-${pad(state.month)}`;
  $('trend').innerHTML = points.map((p) => {
    const [y, m] = p.month.split('-').map(Number);
    return `<div class="col ${p.month.startsWith(current) ? 'current' : ''}"><span class="val">${Math.round(Number(p.spent))}</span>
      <div class="bar" style="height:${(Number(p.spent) / max) * 100}%"></div><span>${monthName(y, m, 'short')}</span></div>`;
  }).join('');
}

function renderExpenses(items) {
  const names = new Map(state.categories.map((c) => [c.id, c.name]));
  $('expenses').tBodies[0].innerHTML = items.length ? items.map((x) => `<tr>
    <td>${new Date(x.spent_on + 'T00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}</td>
    <td>${esc(x.description) || '<span class="muted">-</span>'}</td><td>${esc(names.get(x.category_id) ?? 'Uncategorised')}</td>
    <td class="num">${money(x.amount)}</td><td class="num"><button class="del" data-del="${x.id}" type="button">Delete</button></td></tr>`).join('')
    : '<tr><td colspan="5" class="muted">Nothing spent this month yet.</td></tr>';
}

$('expenses').addEventListener('click', async (e) => {
  const id = e.target.dataset?.del;
  if (!id) return;
  try { await api(`/expenses/${id}`, { method: 'DELETE' }); await loadAll(); } catch (err) { alertInline(err.message); }
});

$('exp-form').addEventListener('submit', async (e) => {
  e.preventDefault();
  $('exp-error').textContent = '';
  try {
    await api('/expenses', { method: 'POST', body: {
      amount: $('exp-amount').value, spent_on: $('exp-date').value,
      category_id: $('exp-cat').value ? Number($('exp-cat').value) : null, description: $('exp-desc').value,
    } });
    $('exp-amount').value = ''; $('exp-desc').value = '';
    await loadAll();
  } catch (err) { $('exp-error').textContent = err.message; }
});

function alertInline(message) { $('exp-error').textContent = message; }

fetch('/config').then((r) => r.json()).then((c) => {
  if (c.demo) { $('demo-box').hidden = false; $('demo-banner').hidden = false; }
}).catch(() => {});
start();
