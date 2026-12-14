/* Passbook web app. Plain JavaScript, no build step. Talks to the same API you see in /docs. */
(() => {
  'use strict';

  /* ---------- small helpers ---------- */
  const store = {
    get(k) { try { return sessionStorage.getItem(k); } catch { return null; } },
    set(k, v) { try { sessionStorage.setItem(k, v); } catch { /* storage blocked: stay signed in for this page only */ } },
    del(k) { try { sessionStorage.removeItem(k); } catch { /* ignore */ } },
  };

  // Build DOM nodes without innerHTML, so user text can never be run as markup.
  function add(el, kids) {
    for (const k of kids.flat(Infinity)) {
      if (k === null || k === undefined || k === false) continue;
      el.append(k instanceof Node ? k : document.createTextNode(String(k)));
    }
  }
  function h(tag, props, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
      else if (k === 'value' || k === 'checked' || k === 'disabled' || k === 'hidden') el[k] = v;
      else el.setAttribute(k, v === true ? '' : v);
    }
    add(el, kids);
    return el;
  }

  // Small line icons (24x24 grid, drawn with the current text colour).
  const ICONS = {
    in: 'M17 7L7 17M7 17H15M7 17V9',
    out: 'M7 17L17 7M17 7H9M17 7V15',
    shield: 'M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6l7-3zM9 12l2 2 4-4',
    check: 'M5 12.5l4.5 4.5L19 7.5',
    logout: 'M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 17l5-5-5-5M15 12H4',
    lock: 'M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3',
    chat: 'M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z',
    eye: 'M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z',
    eyeoff: 'M3 3l18 18M10.6 5.1A10 10 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3.2 4M6.5 6.6C3.7 8.4 2 12 2 12s3.5 7 10 7a9.8 9.8 0 0 0 4-.8M9.9 9.9a3 3 0 0 0 4.2 4.2',
  };
  function icon(name, size = 20) {
    const NS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(NS, 'svg');
    for (const [k, v] of Object.entries({ viewBox: '0 0 24 24', width: size, height: size, fill: 'none', stroke: 'currentColor',
      'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' })) svg.setAttribute(k, v);
    const path = document.createElementNS(NS, 'path');
    path.setAttribute('d', ICONS[name]);
    svg.append(path);
    return svg;
  }

  const initials = (name) => String(name || '?').trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase();
  const avatar = (kids, cls = '') => h('span', { class: 'avatar ' + cls }, kids);
  const inr = (n) => '₹' + Number(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const inr0 = (n) => '₹' + Number(n).toLocaleString('en-IN', { maximumFractionDigits: 0 });
  const toDate = (s) => new Date(String(s).replace(' ', 'T') + 'Z');   // server stores UTC
  function when(s) {
    const d = toDate(s);
    if (isNaN(d)) return '';
    const sec = (Date.now() - d) / 1000;
    if (sec < 45) return 'just now';
    if (sec < 3600) return Math.round(sec / 60) + ' min ago';
    if (sec < 86400) return Math.round(sec / 3600) + ' h ago';
    return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' });
  }
  const stampTime = (s) => toDate(s).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' });

  function toast(msg, kind) {
    const el = h('div', { class: 'toast' + (kind === 'error' ? ' error' : '') }, msg);
    const box = document.getElementById('toasts');
    box.append(el);
    while (box.children.length > 2) box.firstChild.remove();   // never let notices cover the page
    setTimeout(() => el.remove(), kind === 'error' ? 6000 : 3800);
  }

  /* ---------- state & API ---------- */
  const state = {
    token: store.get('pb_token'),
    me: null,
    threshold: 5000,
    tx: [],
    comments: [],
    pending: [],
    audit: [],
    prevStatus: {},
    revealed: new Set(),   // flagged comments a manager chose to read unblurred
    replyOpen: new Set(),
    drafts: {},
    timer: null,
    tick: 0,
  };
  const ui = {};           // live DOM containers for the signed-in screen
  const app = document.getElementById('app');
  const mount = (...nodes) => app.replaceChildren(...nodes);

  function errorText(data, status) {
    if (data && typeof data.detail === 'string') return data.detail;
    if (data && Array.isArray(data.detail)) {
      return data.detail.map((e) => `${(e.loc || []).slice(1).join(' ')}: ${e.msg}`.replace(/^: /, '')).join('. ');
    }
    return `Something went wrong (error ${status}).`;
  }

  async function api(path, { method = 'GET', body } = {}) {
    const headers = { 'Content-Type': 'application/json' };
    if (state.token) headers.Authorization = 'Bearer ' + state.token;
    let res;
    try {
      res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined });
    } catch {
      throw new Error('Cannot reach the server. Check that it is still running.');
    }
    let data = null;
    try { data = await res.json(); } catch { /* empty body */ }
    if (!res.ok) {
      if (res.status === 401 && state.me) signOut(true);
      throw new Error(errorText(data, res.status));
    }
    return data;
  }

  /* ---------- shared pieces ---------- */
  const logo = (light) => h('div', { class: 'logo' + (light ? ' light' : '') },
    h('span', { class: 'logo-mark' }, icon('shield', 18)), h('span', { class: 'logo-text' }, 'Passbook'));

  function topbar() {
    const isMgr = state.me.role === 'manager';
    return h('header', { class: 'nav' }, h('div', { class: 'nav-in' },
      logo(),
      h('div', { class: 'nav-right' },
        h('div', { class: 'user-chip' },
          avatar(initials(state.me.full_name), 'sm ' + (isMgr ? 'mgr' : '')),
          h('span', { class: 'user-name' }, state.me.full_name),
          isMgr ? h('span', { class: 'tag mgr' }, 'Manager') : null),
        h('button', { class: 'btn ghost small', type: 'button', onclick: () => signOut() }, icon('logout', 16), 'Sign out'))));
  }

  const STATUS = {
    COMPLETED: { label: 'Completed', tone: 'ok' },
    REJECTED: { label: 'Rejected', tone: 'bad' },
    FAILED: { label: 'Failed', tone: 'bad' },
    CANCELLED: { label: 'Cancelled', tone: 'muted' },
    VALIDATING: { label: 'Checking', tone: 'muted' },
    AWAITING_USER_CONFIRMATION: { label: 'Needs you', tone: 'warn' },
    AWAITING_MANAGER_APPROVAL: { label: 'With manager', tone: 'info' },
  };
  const STEP = { VALIDATING: 0, AWAITING_USER_CONFIRMATION: 1, AWAITING_MANAGER_APPROVAL: 2 };
  const STEPS = ['Requested', 'You confirm', 'Manager approves', 'Done'];

  function tracker(step) {
    return h('ol', { class: 'track', 'aria-label': `Approval progress: ${STEPS[step]}` },
      STEPS.map((label, i) => h('li', { class: i < step ? 'done' : i === step ? 'now' : '' }, label)));
  }

  /* ---------- sign in / create account ---------- */
  function authView(mode = 'login') {
    const reg = mode === 'register';
    const error = h('p', { class: 'form-error', role: 'alert', hidden: true });
    // Password fields get a Show/Hide button so people can check what they typed.
    const passwordBox = (input) => {
      const btn = h('button', { class: 'pw-toggle', type: 'button', 'aria-label': 'Show password', title: 'Show password' }, icon('eye', 20));
      btn.addEventListener('click', () => {
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        const label = show ? 'Hide password' : 'Show password';
        btn.setAttribute('aria-label', label);
        btn.title = label;
        btn.replaceChildren(icon(show ? 'eyeoff' : 'eye', 20));
      });
      return h('div', { class: 'pw-wrap' }, input, btn);
    };
    const field = (id, label, attrs = {}, hint) => {
      const input = h('input', { id, name: id, ...attrs });
      return h('div', { class: 'field' },
        h('label', { for: id }, label),
        attrs.type === 'password' ? passwordBox(input) : input,
        hint ? h('p', { class: 'hint' }, hint) : null);
    };
    const submit = h('button', { class: 'btn block', type: 'submit' }, reg ? 'Create account' : 'Sign in');

    const form = h('form', {
      class: 'auth-form',
      onsubmit: async (e) => {
        e.preventDefault();
        error.hidden = true;
        const d = Object.fromEntries(new FormData(form));
        submit.disabled = true;
        try {
          if (reg) {
            await api('/register', { method: 'POST', body: {
              full_name: d.full_name.trim(), email: d.email.trim(), phone: d.phone.trim(),
              address: (d.address || '').trim() || null, password: d.password,
            } });
          }
          await signIn(d.email.trim(), d.password);
        } catch (ex) {
          error.textContent = ex.message;
          error.hidden = false;
          submit.disabled = false;
        }
      },
    },
    reg ? field('full_name', 'Full name', { autocomplete: 'name', required: true, minlength: '2' }) : null,
    field('email', 'Email', { type: 'email', autocomplete: 'email', required: true }),
    reg ? field('phone', 'Phone number', { type: 'tel', autocomplete: 'tel', required: true, minlength: '7' }) : null,
    reg ? field('address', 'Address (optional)', { autocomplete: 'street-address' }) : null,
    field('password', 'Password', { type: 'password', required: true, minlength: reg ? '6' : null,
      autocomplete: reg ? 'new-password' : 'current-password' }, reg ? 'At least 6 characters.' : null),
    error, submit);

    const tab = (m, label) => h('button', {
      class: 'tab', type: 'button', role: 'tab', 'aria-selected': String(m === mode),
      onclick: () => mount(authView(m)),
    }, label);

    // a small, static example of the approval flow, so people see what to expect
    const preview = h('div', { class: 'preview', 'aria-hidden': 'true' },
      h('div', { class: 'tx' },
        h('span', { class: 'tx-icon in' }, icon('in', 18)),
        h('div', {}, h('div', { class: 'tx-kind' }, 'Deposit'), h('time', {}, 'Example request')),
        h('div', { class: 'tx-side' }, h('div', { class: 'tx-amt in' }, '+' + inr(6000)), h('span', { class: 'pill info' }, 'With manager'))),
      tracker(2));

    return h('div', { class: 'auth' },
      h('section', { class: 'brand-panel' },
        logo(true),
        h('div', { class: 'brand-copy' },
          h('h1', {}, 'Big payments get a second check.'),
          h('p', {}, 'Everyday amounts go through straight away. Larger ones wait for your confirmation and then a manager.')),
        preview,
        h('ul', { class: 'points' },
          h('li', {}, icon('check', 18), `You confirm requests of ${inr0(state.threshold)} or more`),
          h('li', {}, icon('check', 18), 'A manager approves before any money moves'),
          h('li', {}, icon('check', 18), 'Every action is logged for audit'))),
      h('main', { class: 'auth-panel' },
        h('div', { class: 'auth-card' },
          h('h2', {}, reg ? 'Open your account' : 'Welcome back'),
          h('p', { class: 'sub' }, reg ? 'It takes a minute. You can sign in again any time.' : 'Sign in to see your balance and activity.'),
          h('div', { class: 'tabs', role: 'tablist' }, tab('login', 'Sign in'), tab('register', 'Create account')),
          form)));
  }

  async function signIn(email, password) {
    const r = await api('/login', { method: 'POST', body: { email, password } });
    state.token = r.token;
    store.set('pb_token', r.token);
    state.me = await api('/account');
    await enter();
  }

  function signOut(expired) {
    if (state.token && !expired) fetch('/logout', { method: 'POST', headers: { Authorization: 'Bearer ' + state.token } }).catch(() => {});
    stopPolling();
    state.token = null; state.me = null;
    state.prevStatus = {}; state.drafts = {};
    state.replyOpen.clear(); state.revealed.clear();
    store.del('pb_token');
    mount(authView());
    if (expired) toast('Your session has ended. Sign in again.', 'error');
  }

  /* ---------- question board ---------- */
  function blurredBody(c, isMgr) {
    const showOriginal = isMgr && c.flagged && state.revealed.has(c.id);
    return h('p', { class: 'q-body' + (showOriginal ? ' orig' : '') },
      showOriginal
        ? c.original
        : c.segments.map((s) => (s.b ? h('span', { class: 'blurred', role: 'img', 'aria-label': 'Hidden word' }, s.t) : s.t)));
  }

  async function deleteComment(c) {
    if (!window.confirm('Delete this message and any replies to it?')) return;
    try {
      await api(`/comments/${c.id}`, { method: 'DELETE' });
      state.replyOpen.delete(c.id);
      toast('Deleted.');
      await refreshBoard();
    } catch (e) { toast(e.message, 'error'); }
  }

  function replyForm(q) {
    const ta = h('textarea', { 'aria-label': 'Your reply', maxlength: '500', placeholder: 'Write a reply', 'data-reply-for': q.id });
    ta.value = state.drafts[q.id] || '';
    ta.addEventListener('input', () => { state.drafts[q.id] = ta.value; });
    const send = h('button', { class: 'btn small', type: 'submit' }, 'Send reply');
    return h('form', {
      class: 'reply-form',
      onsubmit: async (e) => {
        e.preventDefault();
        const text = ta.value.trim();
        if (text.length < 2) { toast('Write a little more before sending.', 'error'); return; }
        send.disabled = true;
        try {
          await api(`/comments/${q.id}/reply`, { method: 'POST', body: { text } });
          state.replyOpen.delete(q.id); delete state.drafts[q.id];
          toast('Reply sent.');
          await refreshBoard();
        } catch (err) { toast(err.message, 'error'); send.disabled = false; }
      },
    },
    h('div', { class: 'field' }, ta),
    h('div', { class: 'q-tools' }, send,
      h('button', { class: 'btn small ghost', type: 'button', onclick: () => { state.replyOpen.delete(q.id); paintThreads(); } }, 'Cancel')));
  }

  function replyView(r, isMgr) {
    return h('div', { class: 'reply' },
      avatar(icon('shield', 14), 'sm mgr'),
      h('div', { class: 'q-main' },
        h('div', { class: 'q-head' },
          h('strong', {}, 'Bank manager'),
          h('time', { datetime: toDate(r.created_at).toISOString() }, when(r.created_at))),
        blurredBody(r, isMgr),
        isMgr ? h('div', { class: 'q-tools' },
          h('button', { class: 'btn link', type: 'button', onclick: () => deleteComment(r) }, 'Delete reply')) : null));
  }

  function questionView(q, isMgr) {
    const tools = isMgr ? h('div', { class: 'q-tools' },
      h('button', { class: 'btn small ghost', type: 'button', onclick: () => {
        state.replyOpen.add(q.id); paintThreads();
        const box = document.querySelector(`[data-reply-for="${q.id}"]`);
        if (box) box.focus();
      } }, 'Reply'),
      q.flagged ? h('button', { class: 'btn link', type: 'button', onclick: () => {
        if (state.revealed.has(q.id)) state.revealed.delete(q.id); else state.revealed.add(q.id);
        paintThreads();
      } }, state.revealed.has(q.id) ? 'Hide original' : 'Show original') : null,
      h('button', { class: 'btn link', type: 'button', onclick: () => deleteComment(q) }, 'Delete')) : null;

    return h('article', { class: 'q' },
      avatar(initials(q.mine ? state.me.full_name : q.author), q.mine ? 'me' : ''),
      h('div', { class: 'q-main' },
        h('div', { class: 'q-head' },
          h('strong', {}, q.mine ? 'You' : q.author),
          isMgr && q.flagged ? h('span', { class: 'tag flag' }, 'Has blurred words') : null,
          h('time', { datetime: toDate(q.created_at).toISOString() }, when(q.created_at))),
        blurredBody(q, isMgr),
        tools,
        q.replies.length ? h('div', { class: 'replies' }, q.replies.map((r) => replyView(r, isMgr))) : null,
        isMgr && state.replyOpen.has(q.id) ? replyForm(q) : null));
  }

  function paintThreads() {
    const isMgr = state.me.role === 'manager';
    if (!state.comments.length) {
      ui.threads.replaceChildren(h('p', { class: 'empty' }, isMgr ? 'No questions yet.' : 'No questions yet. Ask the first one.'));
      return;
    }
    ui.threads.replaceChildren(...state.comments.map((q) => questionView(q, isMgr)));
  }

  async function refreshBoard() {
    state.comments = await api('/comments');
    paintThreads();
  }

  function composer() {
    const ta = h('textarea', { id: 'q-text', maxlength: '500', rows: '3', placeholder: 'For example: how long does manager approval usually take?' });
    const counter = h('span', { class: 'counter' }, '0 / 500');
    const post = h('button', { class: 'btn', type: 'submit' }, 'Post question');
    ta.addEventListener('input', () => { counter.textContent = `${ta.value.length} / 500`; });
    return h('form', {
      class: 'composer',
      onsubmit: async (e) => {
        e.preventDefault();
        const text = ta.value.trim();
        if (text.length < 2) { toast('Write a little more before posting.', 'error'); return; }
        post.disabled = true;
        try {
          const c = await api('/comments', { method: 'POST', body: { text } });
          ta.value = ''; counter.textContent = '0 / 500';
          toast(c.flagged ? 'Posted. Some words were blurred.' : 'Question posted.');
          await refreshBoard();
        } catch (err) { toast(err.message, 'error'); } finally { post.disabled = false; }
      },
    },
    h('div', { class: 'field' }, h('label', { for: 'q-text' }, 'Your question'), ta),
    h('div', { class: 'composer-foot' }, counter, post));
  }

  function boardSection() {
    const isMgr = state.me.role === 'manager';
    ui.threads = h('div', { class: 'threads' });
    return h('section', { class: 'card board', 'aria-labelledby': 'board-title' },
      h('div', { class: 'card-head' },
        h('h2', { id: 'board-title' }, 'Questions'),
        h('p', {}, isMgr ? 'Answer customers here.' : 'Just ask a question.')),
      isMgr ? null : composer(),
      ui.threads);
  }

  /* ---------- customer screen ---------- */
  async function userDecision(id, approve, e) {
    e.currentTarget.disabled = true;
    try {
      await api(`/transactions/${id}/confirm`, { method: 'POST', body: { approve } });
      toast(approve ? 'Confirmed. A manager will review it.' : 'Request cancelled.');
      await refreshCustomer();
    } catch (err) { toast(err.message, 'error'); e.target.disabled = false; }
  }

  function txRow(t) {
    const st = STATUS[t.status] || { label: t.status, tone: 'muted' };
    const was = state.prevStatus[t.id];
    const changed = was !== undefined && was !== t.status;
    state.prevStatus[t.id] = t.status;
    const isDeposit = t.type === 'deposit';
    const step = STEP[t.status];
    const closedWithReason = ['REJECTED', 'FAILED', 'CANCELLED'].includes(t.status) && t.reason;
    const extra = [];
    if (step !== undefined) extra.push(tracker(step));
    if (t.status === 'AWAITING_USER_CONFIRMATION') {
      extra.push(h('div', { class: 'tx-actions' },
        h('button', { class: 'btn small', type: 'button', onclick: (e) => userDecision(t.id, true, e) }, 'Confirm'),
        h('button', { class: 'btn small ghost', type: 'button', onclick: (e) => userDecision(t.id, false, e) }, 'Cancel request')));
    }
    if (closedWithReason) extra.push(h('p', { class: 'tx-reason' }, t.reason));

    return h('li', { class: 'tx' },
      h('span', { class: 'tx-icon ' + (isDeposit ? 'in' : 'out') }, icon(isDeposit ? 'in' : 'out', 18)),
      h('div', {},
        h('div', { class: 'tx-kind' }, isDeposit ? 'Deposit' : 'Withdrawal'),
        h('time', { datetime: toDate(t.created_at).toISOString() }, stampTime(t.created_at))),
      h('div', { class: 'tx-side' },
        h('div', { class: 'tx-amt' + (isDeposit ? ' in' : '') }, (isDeposit ? '+' : '−') + inr(t.amount)),
        h('span', { class: `pill ${st.tone}` + (changed ? ' pill-new' : '') }, st.label)),
      extra.length ? h('div', { class: 'tx-extra' }, extra) : null);
  }

  function paintCustomer() {
    ui.balance.textContent = inr(state.me.balance);
    ui.holder.textContent = state.me.full_name;
    ui.meta.replaceChildren(...[state.me.email, state.me.phone, state.me.address].filter(Boolean).map((t) => h('span', {}, t)));
    const waiting = state.tx.filter((t) => t.status === 'AWAITING_USER_CONFIRMATION').length;
    ui.notice.hidden = waiting === 0;
    ui.notice.textContent = waiting === 1
      ? '1 request needs your confirmation before a manager can see it.'
      : `${waiting} requests need your confirmation before a manager can see them.`;
    ui.ledger.replaceChildren(...(state.tx.length
      ? state.tx.map(txRow)
      : [h('li', { class: 'empty' }, 'No transactions yet. Make a deposit above to get started.')]));
  }

  async function refreshCustomer() {
    const [me, tx] = await Promise.all([api('/account'), api('/transactions')]);
    state.me = me; state.tx = tx;
    paintCustomer();
  }

  function txForm() {
    const defaultHint = () => `Amounts of ${inr0(state.threshold)} or more need your confirmation, then a manager's approval. Smaller ones go through straight away.`;
    const hint = h('p', { class: 'hint', id: 'amount-hint' }, defaultHint());
    const amount = h('input', { id: 'amount', name: 'amount', type: 'number', min: '0.01', step: '0.01',
      inputmode: 'decimal', placeholder: '0.00', required: true, 'aria-describedby': 'amount-hint' });
    const go = h('button', { class: 'btn', type: 'submit' }, 'Request deposit');
    const seg = (value, label, checked) => h('label', {},
      h('input', { type: 'radio', name: 'type', value, checked }), h('span', {}, label));

    amount.addEventListener('input', () => {
      const v = parseFloat(amount.value);
      hint.textContent = v >= state.threshold
        ? `This needs your confirmation, then a manager's approval, before ${inr(v)} moves.`
        : Number.isNaN(v) ? defaultHint() : 'This will go through straight away.';
    });

    const form = h('form', {
      class: 'tx-form',
      onchange: () => { go.textContent = form.elements.type.value === 'deposit' ? 'Request deposit' : 'Request withdrawal'; },
      onsubmit: async (e) => {
        e.preventDefault();
        const type = form.elements.type.value;
        const value = parseFloat(amount.value);
        if (!(value > 0)) { toast('Enter an amount greater than zero.', 'error'); return; }
        go.disabled = true;
        try {
          const t = await api('/transactions', { method: 'POST', body: { type, amount: value } });
          if (t.status === 'COMPLETED') toast(`${inr(t.amount)} ${type === 'deposit' ? 'deposited' : 'withdrawn'}.`);
          else if (t.status === 'REJECTED') toast(t.reason || 'Request rejected.', 'error');
          else toast('Confirm it in your activity list to send it to a manager.');
          amount.value = ''; hint.textContent = defaultHint();
          await refreshCustomer();
        } catch (err) { toast(err.message, 'error'); } finally { go.disabled = false; }
      },
    },
    h('div', { class: 'tx-form-row' },
      h('div', { class: 'seg', role: 'radiogroup', 'aria-label': 'Transaction type' }, seg('deposit', 'Deposit', true), seg('withdraw', 'Withdraw', false)),
      h('div', { class: 'field' }, h('label', { for: 'amount' }, 'Amount'), h('div', { class: 'money' }, h('span', {}, '₹'), amount)),
      go),
    hint);
    return form;
  }

  function customerView() {
    ui.balance = h('div', { class: 'balance-figure' }, '…');
    ui.holder = h('div', { class: 'bc-holder' });
    ui.meta = h('div', { class: 'account-meta' });
    ui.notice = h('div', { class: 'notice', role: 'status', hidden: true });
    ui.ledger = h('ol', { class: 'ledger' });
    return h('div', {}, topbar(),
      h('main', { class: 'dash' },
        h('div', { class: 'col' },
          h('section', { class: 'balance-card', 'aria-label': 'Account' },
            h('p', { class: 'balance-label' }, 'Available balance'), ui.balance,
            h('div', { class: 'bc-foot' }, ui.holder, ui.meta)),
          h('section', { class: 'card', 'aria-labelledby': 'new-title' },
            h('div', { class: 'card-head' }, h('h2', { id: 'new-title' }, 'New transaction')),
            txForm()),
          h('section', { class: 'card', 'aria-labelledby': 'ledger-title' },
            h('div', { class: 'card-head' }, h('h2', { id: 'ledger-title' }, 'Recent activity'), h('p', {}, 'Newest first')),
            ui.notice, ui.ledger)),
        boardSection()));
  }

  /* ---------- manager screen ---------- */
  function approvalRow(p) {
    const note = h('input', { class: 'inline-input', type: 'text', maxlength: '200', placeholder: 'Note (optional)',
      'aria-label': `Note for ${p.full_name}'s ${p.type}` });
    const decide = async (approve, e) => {
      const row = e.currentTarget.closest('.approval');
      row.querySelectorAll('button').forEach((b) => { b.disabled = true; });
      try {
        await api(`/manager/transactions/${p.id}/decision`, { method: 'POST', body: { approve, note: note.value.trim() || null } });
        toast(`${approve ? 'Approved' : 'Rejected'}: ${inr(p.amount)} for ${p.full_name}.`);
        await refreshManager();
      } catch (err) {
        toast(err.message, 'error');
        row.querySelectorAll('button').forEach((b) => { b.disabled = false; });
      }
    };
    return h('li', { class: 'approval' },
      avatar(initials(p.full_name)),
      h('div', {},
        h('div', { class: 'who-line' }, p.full_name),
        h('div', { class: 'sub' }, `${p.type === 'deposit' ? 'Deposit' : 'Withdrawal'} requested ${when(p.created_at)} by ${p.email}`)),
      h('div', { class: 'tx-amt' }, inr(p.amount)),
      h('div', { class: 'approval-act' }, note,
        h('button', { class: 'btn small ok', type: 'button', onclick: (e) => decide(true, e) }, 'Approve'),
        h('button', { class: 'btn small danger', type: 'button', onclick: (e) => decide(false, e) }, 'Reject')));
  }

  function auditDetails(raw) {
    try {
      return Object.entries(JSON.parse(raw || '{}')).map(([k, v]) => `${k}: ${v}`).join(', ');
    } catch { return raw || ''; }
  }

  function paintManager() {
    ui.count.textContent = state.pending.length;
    ui.approvals.replaceChildren(...(state.pending.length
      ? state.pending.map(approvalRow)
      : [h('li', { class: 'empty' }, 'Nothing is waiting. New requests appear here once the customer has confirmed them.')]));
    ui.auditBody.replaceChildren(...state.audit.map((a) => h('tr', {},
      h('td', {}, stampTime(a.ts)), h('td', {}, a.actor), h('td', {}, a.event), h('td', {}, auditDetails(a.details)))));
  }

  async function refreshManager() {
    const [pending, audit] = await Promise.all([api('/manager/pending'), api('/manager/audit?limit=40')]);
    state.pending = pending; state.audit = audit;
    paintManager();
  }

  function managerView() {
    ui.approvals = h('ol', { class: 'approvals' });
    ui.auditBody = h('tbody');
    ui.count = h('span', { class: 'count' }, '0');
    return h('div', {}, topbar(),
      h('main', { class: 'dash' },
        h('div', { class: 'col' },
          h('section', { class: 'card', 'aria-labelledby': 'appr-title' },
            h('div', { class: 'card-head' },
              h('h2', { id: 'appr-title' }, 'Waiting for your approval', ui.count),
              h('p', {}, 'Only requests the customer has already confirmed')),
            ui.approvals),
          h('section', { class: 'card' },
            h('details', { class: 'audit' },
              h('summary', {}, 'Audit trail'),
              h('div', { class: 'audit-wrap' },
                h('table', { class: 'audit-table' },
                  h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, 'Time'), h('th', { scope: 'col' }, 'Who'),
                    h('th', { scope: 'col' }, 'Event'), h('th', { scope: 'col' }, 'Details'))),
                  ui.auditBody))))),
        boardSection()));
  }

  /* ---------- start-up & refresh ---------- */
  function stopPolling() { if (state.timer) clearInterval(state.timer); state.timer = null; }

  function startPolling() {
    stopPolling();
    state.timer = setInterval(async () => {
      if (document.hidden || !state.token || !state.me) return;
      state.tick += 1;
      try {
        if (state.me.role === 'manager') await refreshManager(); else await refreshCustomer();
        if (state.tick % 2 === 0 && state.replyOpen.size === 0) await refreshBoard();
      } catch { /* a failed background refresh is not worth a message */ }
    }, 8000);
  }

  async function enter() {
    const isMgr = state.me.role === 'manager';
    mount(isMgr ? managerView() : customerView());
    window.scrollTo(0, 0);
    try {
      await Promise.all([isMgr ? refreshManager() : refreshCustomer(), refreshBoard()]);
    } catch (e) { toast(e.message, 'error'); }
    startPolling();
  }

  async function boot() {
    try { state.threshold = (await api('/config')).approval_threshold; } catch { /* keep default */ }
    if (state.token) {
      try { state.me = await api('/account'); await enter(); return; } catch { state.token = null; store.del('pb_token'); }
    }
    mount(authView());
  }

  boot();
})();