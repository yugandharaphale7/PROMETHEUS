import { NeuralGlobe } from './globe.js';

const els = {
  globe: document.getElementById('globe'),
  globeLabels: document.getElementById('globe-labels'),
  globeTooltip: document.getElementById('globe-tooltip'),
  globeEmpty: document.getElementById('globe-empty'),
  globeWrap: document.getElementById('globe-wrap'),
  nav: document.getElementById('subsystem-nav'),
  inspector: document.getElementById('inspector'),
  telemetry: document.getElementById('telemetry'),
  activityFeed: document.getElementById('activity-feed'),
  conversation: document.getElementById('conversation'),
  commandForm: document.getElementById('command-form'),
  commandInput: document.getElementById('command-input'),
  sendButton: document.getElementById('send-button'),
  consoleMeta: document.getElementById('console-meta'),
  systemState: document.getElementById('system-state'),
  providerState: document.getElementById('provider-state'),
  clock: document.getElementById('clock'),
  connState: document.getElementById('conn-state'),
  backendState: document.getElementById('backend-state'),
  providerDetail: document.getElementById('provider-detail'),
  executionState: document.getElementById('execution-state'),
  permissionState: document.getElementById('permission-state'),
  statEvents: document.getElementById('stat-events'),
  statUptime: document.getElementById('stat-uptime'),
  statRss: document.getElementById('stat-rss'),
  resetView: document.getElementById('reset-view'),
};

const state = {
  conversationId: sessionStorage.getItem('prometheus.conversation'),
  status: null,
  statusFetchedAt: 0,
  selected: null,
  inspectorId: null,
  approvals: new Map(),
  sending: false,
  stream: 'connecting',
  eventSource: null,
  lastExecution: null,
  memoryQuery: '',
  memoryResults: [],
  memoryError: null,
  offlineNotified: false,
};

let globe = null;
let statusTimer = null;

init();

function init() {
  initGlobe();
  bindEvents();
  startClock();
  loadHistory();
  loadRecentEvents();
  refreshStatus();
  connectStream();
}

/* ---------------------------------------------------------------- globe */

function initGlobe() {
  try {
    globe = new NeuralGlobe({
      canvas: els.globe,
      labelLayer: els.globeLabels,
      tooltip: els.globeTooltip,
      onSelect: (id) => selectSubsystem(id),
      onFocus: (id) => selectSubsystem(id),
    });
    els.globeEmpty.textContent = 'Awaiting subsystem data…';
  } catch (error) {
    console.error('Globe unavailable:', error);
    els.globeEmpty.hidden = false;
    els.globeEmpty.textContent = 'WebGL is unavailable; the 3D globe cannot render.';
    globe = null;
  }
}

/* --------------------------------------------------------------- events */

function bindEvents() {
  els.commandForm.addEventListener('submit', (event) => {
    event.preventDefault();
    sendMessage(els.commandInput.value);
  });

  els.commandInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      els.commandForm.requestSubmit();
    }
  });

  els.commandInput.addEventListener('input', () => {
    els.commandInput.style.height = 'auto';
    els.commandInput.style.height = `${Math.min(els.commandInput.scrollHeight, 88)}px`;
    els.sendButton.disabled = state.sending || !els.commandInput.value.trim();
  });

  els.resetView.addEventListener('click', () => {
    globe?.resetView();
  });

  window.addEventListener('beforeunload', () => {
    state.eventSource?.close();
    globe?.dispose();
  });
}

/* --------------------------------------------------------------- stream */

function connectStream() {
  state.eventSource?.close();
  setStream('connecting');
  const source = new EventSource('/api/events');
  state.eventSource = source;

  source.onopen = () => setStream('live');
  source.onerror = () => {
    setStream(source.readyState === EventSource.CLOSED ? 'offline' : 'reconnecting');
  };
  source.onmessage = (message) => {
    let event;
    try {
      event = JSON.parse(message.data);
    } catch {
      return;
    }
    setStream('live');
    handleEvent(event);
  };
}

function handleEvent(event) {
  if (event.kind !== 'stream.open') {
    addActivity(event);
    globe?.markActivity(event.subsystem, event.level);
  }
  if (event.kind === 'approval.requested' && event.payload?.action && !state.sending) {
    ensureApprovalCard(event.payload.action, true);
  }
  if (event.kind === 'execution.succeeded' || event.kind === 'execution.failed') {
    const approvalId = event.payload?.approval_id;
    if (!approvalId || !state.approvals.has(approvalId)) {
      appendSystemMessage(event.message, event.level === 'error' ? 'error' : 'success');
    }
  }
  scheduleStatusRefresh();
}

function setStream(value) {
  state.stream = value;
  const labels = { live: 'Live', connecting: 'Connecting', reconnecting: 'Reconnecting', offline: 'Offline' };
  const states = { live: 'online', connecting: 'connecting', reconnecting: 'waiting', offline: 'offline' };
  els.connState.textContent = labels[value] || value;
  els.connState.dataset.state = states[value] || 'connecting';
  if (value === 'live') {
    els.systemState.textContent = 'Online';
    els.systemState.dataset.state = 'online';
  } else if (value === 'offline') {
    els.systemState.textContent = 'Offline';
    els.systemState.dataset.state = 'offline';
  }
}

/* --------------------------------------------------------------- status */

async function refreshStatus() {
  try {
    const data = await api('/api/status');
    state.status = data;
    state.statusFetchedAt = Date.now();
    state.offlineNotified = false;
    els.systemState.textContent = 'Online';
    els.systemState.dataset.state = 'online';
    if (globe) {
      els.globeEmpty.hidden = true;
    }

    renderNav(data.subsystems);
    globe?.applyStatus(data.subsystems);
    renderTopProvider(data.provider);
    renderInspector();
    renderTelemetry(data);
    renderConnection(data);
    renderExecution(data.last_execution || state.lastExecution);
    renderPermission(data.pending_approvals || []);
    for (const approval of data.pending_approvals || []) {
      ensureApprovalCard(approval, true);
    }
    updateConsoleMeta();
  } catch (error) {
    els.systemState.textContent = 'Offline';
    els.systemState.dataset.state = 'offline';
    els.backendState.textContent = 'Unreachable';
    els.backendState.dataset.state = 'offline';
    if (!state.offlineNotified) {
      state.offlineNotified = true;
      appendSystemMessage(`Backend unreachable: ${error.message}`, 'error');
    }
  }
}

function scheduleStatusRefresh() {
  clearTimeout(statusTimer);
  statusTimer = setTimeout(refreshStatus, 320);
}

function renderTopProvider(provider) {
  if (!provider) {
    return;
  }
  if (provider.configured) {
    els.providerState.textContent = provider.model || 'Configured';
    els.providerState.dataset.state = 'configured';
  } else {
    els.providerState.textContent = 'Not configured';
    els.providerState.dataset.state = 'unconfigured';
  }
  els.providerState.title = provider.problem || provider.endpoint || '';
}

function renderNav(subsystems) {
  if (!els.nav.children.length) {
    for (const subsystem of subsystems) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'nav-item';
      button.dataset.id = subsystem.id;
      button.setAttribute('aria-pressed', 'false');
      const dot = document.createElement('span');
      dot.className = 'nav-dot';
      dot.setAttribute('aria-hidden', 'true');
      const name = document.createElement('span');
      name.className = 'nav-name';
      name.textContent = subsystem.name;
      const status = document.createElement('span');
      status.className = 'nav-state';
      button.append(dot, name, status);
      button.addEventListener('click', () => {
        selectSubsystem(subsystem.id);
        globe?.focus(subsystem.id);
      });
      els.nav.append(button);
    }
  }
  for (const subsystem of subsystems) {
    const button = els.nav.querySelector(`[data-id="${subsystem.id}"]`);
    if (!button) {
      continue;
    }
    button.dataset.state = subsystem.state;
    button.querySelector('.nav-state').textContent = subsystem.state;
    button.setAttribute('aria-pressed', state.selected === subsystem.id ? 'true' : 'false');
    button.setAttribute(
      'aria-label',
      `${subsystem.name}: ${subsystem.state}. ${subsystem.role}`
    );
    button.classList.toggle('is-selected', state.selected === subsystem.id);
  }
}

/* ------------------------------------------------------------- inspector */

function findSubsystem(id) {
  return state.status?.subsystems.find((item) => item.id === id) || null;
}

function selectSubsystem(id) {
  state.selected = id;
  state.inspectorId = null;
  globe?.select(id);
  if (state.status) {
    renderNav(state.status.subsystems);
  }
  renderInspector();
}

function renderInspector() {
  const subsystem = state.selected ? findSubsystem(state.selected) : null;
  if (!subsystem) {
    state.inspectorId = null;
    els.inspector.dataset.rendered = 'default';
    els.inspector.replaceChildren();
    const title = el('h2', '', 'No node selected');
    const role = el(
      'p',
      'role',
      'Select a subsystem on the globe or in the list to inspect its state, capabilities and connections.'
    );
    const list = el('div', 'kv-list');
    if (state.status) {
      list.append(
        kvRow('Workspace', state.status.workspace),
        kvRow('Tools', String(state.status.tools.length)),
        kvRow('Approval TTL', `${state.status.approval_ttl_seconds}s`),
        kvRow('Events logged', String(state.status.database.events))
      );
    }
    els.inspector.append(title, role, list);
    return;
  }

  if (state.inspectorId === subsystem.id && els.inspector.dataset.rendered === 'node') {
    updateInspectorState(subsystem);
    return;
  }

  state.inspectorId = subsystem.id;
  els.inspector.dataset.rendered = 'node';
  els.inspector.replaceChildren();

  const title = el('h2', '', subsystem.name);
  const badge = el('span', 'state-badge', subsystem.state);
  badge.id = 'inspector-badge';
  badge.dataset.state = subsystem.state;
  const role = el('p', 'role', subsystem.role);

  const capabilities = el('ul', 'capability-list');
  if (subsystem.capabilities.length === 0) {
    capabilities.append(el('li', '', 'No capabilities implemented in V1.'));
  } else {
    for (const capability of subsystem.capabilities) {
      capabilities.append(el('li', '', capability));
    }
  }

  const connectionChips = el('div', 'connection-chips');
  for (const connection of subsystem.connections) {
    const target = findSubsystem(connection);
    if (!target) {
      continue;
    }
    const chip = el('button', 'chip-button', target.name);
    chip.type = 'button';
    chip.addEventListener('click', () => {
      selectSubsystem(target.id);
      globe?.focus(target.id);
    });
    connectionChips.append(chip);
  }

  const detail = el('p', 'detail-line', subsystem.detail);
  detail.id = 'inspector-detail';

  els.inspector.append(title, badge, role);
  const capSection = el('div', 'action-section');
  capSection.append(el('h4', '', 'Capabilities'), capabilities);
  els.inspector.append(capSection);

  if (subsystem.connections.length) {
    const connSection = el('div', 'action-section');
    connSection.append(el('h4', '', 'Connections'), connectionChips);
    els.inspector.append(connSection);
  }
  els.inspector.append(detail);

  if (subsystem.id === 'memory') {
    els.inspector.append(buildMemorySearch());
    renderMemoryResults();
  }
}

function updateInspectorState(subsystem) {
  const badge = document.getElementById('inspector-badge');
  if (badge) {
    badge.textContent = subsystem.state;
    badge.dataset.state = subsystem.state;
  }
  const detail = document.getElementById('inspector-detail');
  if (detail) {
    detail.textContent = subsystem.detail;
  }
}

function buildMemorySearch() {
  const wrapper = el('div', 'action-section');
  const form = document.createElement('form');
  form.className = 'memory-search';
  const input = document.createElement('input');
  input.type = 'search';
  input.placeholder = 'Search conversation memory';
  input.maxLength = 200;
  input.value = state.memoryQuery;
  input.setAttribute('aria-label', 'Search conversation memory');
  const button = el('button', '', 'Find');
  button.type = 'submit';
  form.append(input, button);
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    runMemorySearch(input.value);
  });
  const results = el('div', 'memory-results');
  results.id = 'memory-results';
  wrapper.append(el('h4', '', 'Full-text memory'), form, results);
  return wrapper;
}

async function runMemorySearch(query) {
  const trimmed = query.trim();
  state.memoryQuery = query;
  state.memoryError = null;
  if (!trimmed) {
    state.memoryResults = [];
    renderMemoryResults();
    return;
  }
  try {
    const data = await api(`/api/memory/search?q=${encodeURIComponent(trimmed)}`);
    state.memoryResults = data.results;
  } catch (error) {
    state.memoryResults = [];
    state.memoryError = error.message;
  }
  renderMemoryResults();
}

function renderMemoryResults() {
  const container = document.getElementById('memory-results');
  if (!container) {
    return;
  }
  container.replaceChildren();
  if (state.memoryError) {
    container.append(el('div', 'memory-result', state.memoryError));
    return;
  }
  if (state.memoryResults.length === 0) {
    container.append(
      el('div', 'memory-result', state.memoryQuery ? 'No matches.' : 'Search stored messages.')
    );
    return;
  }
  for (const result of state.memoryResults) {
    const item = el('div', 'memory-result');
    const time = el('time', '', formatClock(result.created_at));
    item.append(time, document.createTextNode(result.content));
    container.append(item);
  }
}

/* -------------------------------------------------------------- telemetry */

function renderTelemetry(data) {
  els.telemetry.replaceChildren();
  const telemetry = data.telemetry || {};
  els.telemetry.append(
    kvRow('CPU cores', String(telemetry.cpu_count ?? '—')),
    kvRow('Load 1m', telemetry.load_1m === null ? 'n/a' : String(telemetry.load_1m ?? '—')),
    kvRow('Process RSS', formatBytes(telemetry.rss_bytes)),
    kvRow('Database', formatBytes(data.database.database_bytes)),
    kvRow('Platform', `${telemetry.platform || '—'} · Py ${telemetry.python_version || '—'}`),
    kvRow('FTS index', data.database.fts_enabled ? 'enabled' : 'unavailable')
  );

  els.statEvents.textContent = String(data.database.events);
  els.statRss.textContent = formatBytes(telemetry.rss_bytes);
  updateUptime();
}

function updateUptime() {
  if (!state.status) {
    return;
  }
  const elapsed = (Date.now() - state.statusFetchedAt) / 1000;
  els.statUptime.textContent = formatDuration(state.status.app.uptime_seconds + elapsed);
}

function renderConnection(data) {
  els.backendState.textContent = `v${data.app.version} · ${formatDuration(data.app.uptime_seconds)}`;
  els.backendState.dataset.state = 'online';
  const provider = data.provider;
  if (provider.configured) {
    els.providerDetail.textContent = provider.model;
    els.providerDetail.dataset.state = 'configured';
  } else {
    els.providerDetail.textContent = 'Not configured';
    els.providerDetail.dataset.state = 'unconfigured';
  }
  els.providerDetail.title = provider.problem || provider.endpoint || '';
}

function renderExecution(execution) {
  els.executionState.replaceChildren();
  if (!execution) {
    els.executionState.append(document.createTextNode('No executions recorded.'));
    return;
  }
  const head = el('div', 'execution-head');
  const badge = el('span', 'state-badge', execution.status);
  badge.dataset.state = execution.status;
  head.append(badge, el('span', 'mono', execution.tool));
  els.executionState.append(head);
  els.executionState.append(
    kvRow('Duration', `${execution.duration_ms} ms`),
    kvRow('Finished', formatClock(execution.finished_at || new Date().toISOString()))
  );
  if (execution.error) {
    els.executionState.append(el('div', 'memory-result', execution.error));
  }
}

function renderPermission(pending) {
  els.permissionState.replaceChildren();
  if (!pending.length) {
    els.permissionState.append(
      document.createTextNode('No pending approvals. Every computer action requires explicit approval.')
    );
    return;
  }
  els.permissionState.append(
    document.createTextNode(
      `${pending.length} action${pending.length === 1 ? '' : 's'} awaiting your decision. Approve in the command console.`
    )
  );
  for (const approval of pending) {
    const item = el('div', 'pending-item');
    item.append(el('strong', '', approval.summary));
    const expiry = el('span', '', '');
    expiry.dataset.expires = approval.expires_at;
    item.append(expiry);
    els.permissionState.append(item);
  }
  updateCountdowns();
}

/* ---------------------------------------------------------------- console */

async function loadHistory() {
  try {
    const data = await api('/api/messages?limit=50');
    if (!data.messages.length) {
      renderConversationEmpty();
    } else {
      for (const message of data.messages) {
        appendMessage({
          role: message.role,
          content: message.content,
          meta: message.meta,
          created_at: message.created_at,
        });
      }
      scrollConsole();
    }
  } catch {
    /* the status fetch surfaces connection problems */
  }
}

async function loadRecentEvents() {
  try {
    const data = await api('/api/events/recent?limit=6');
    if (!data.events.length) {
      const placeholder = document.createElement('li');
      placeholder.dataset.placeholder = 'true';
      placeholder.textContent = 'No events yet';
      els.activityFeed.append(placeholder);
      return;
    }
    for (const event of data.events) {
      addActivity(event);
    }
  } catch {
    /* the status fetch surfaces connection problems */
  }
}

function renderConversationEmpty() {
  if (els.conversation.children.length) {
    return;
  }
  const wrapper = el('div', 'conversation-empty');
  wrapper.append(
    document.createTextNode(
      'PROMETHEUS is ready. Every computer action requires your explicit approval. '
    ),
    document.createTextNode('Try: '),
    el('span', 'mono', 'list files in the workspace'),
    document.createTextNode('.')
  );
  els.conversation.append(wrapper);
}

async function sendMessage(rawText) {
  const text = rawText.trim();
  if (!text || state.sending) {
    return;
  }
  state.sending = true;
  els.sendButton.disabled = true;
  els.commandInput.value = '';
  els.commandInput.style.height = 'auto';
  clearConversationEmpty();
  appendMessage({ role: 'user', content: text });
  const thinking = showThinking();

  try {
    const body = await api('/api/chat', {
      method: 'POST',
      json: { message: text, conversation_id: state.conversationId },
    });
    state.conversationId = body.conversation_id;
    sessionStorage.setItem('prometheus.conversation', body.conversation_id);
    thinking.remove();
    appendMessage({
      role: 'assistant',
      content: body.reply,
      meta: { source: body.source, error: body.error },
    });
    if (body.action) {
      ensureApprovalCard(body.action, true);
    }
    updateConsoleMeta();
  } catch (error) {
    thinking.remove();
    appendSystemMessage(`Request failed: ${error.message}`, 'error');
  } finally {
    state.sending = false;
    els.sendButton.disabled = !els.commandInput.value.trim();
    els.commandInput.focus();
    refreshStatus();
  }
}

function appendMessage({ role, content, meta = {}, created_at }) {
  clearConversationEmpty();
  const wrapper = el('div', `message role-${role}`);
  if (meta?.error) {
    wrapper.dataset.error = 'true';
  }
  const metaRow = el('div', 'message-meta');
  const roleLabel = role === 'user' ? 'You' : role === 'assistant' ? 'Prometheus' : 'System';
  metaRow.append(el('span', 'role-label', roleLabel));
  if (role === 'assistant' && meta?.source) {
    metaRow.append(el('span', 'source', meta.source));
  }
  metaRow.append(el('time', '', formatClock(created_at || new Date().toISOString())));
  const body = el('p', 'message-body', content);
  wrapper.append(metaRow, body);
  els.conversation.append(wrapper);
  scrollConsole();
  return wrapper;
}

function appendSystemMessage(text, level = 'info') {
  const wrapper = appendMessage({ role: 'system', content: text });
  wrapper.dataset.level = level;
}

function showThinking() {
  const wrapper = el('div', 'message role-assistant thinking');
  const metaRow = el('div', 'message-meta');
  metaRow.append(el('span', 'role-label', 'Prometheus'), el('span', 'source', 'request'));
  wrapper.append(metaRow, el('p', 'message-body', 'processing'));
  els.conversation.append(wrapper);
  scrollConsole();
  return wrapper;
}

function clearConversationEmpty() {
  const empty = els.conversation.querySelector('.conversation-empty');
  if (empty) {
    empty.remove();
  }
}

function scrollConsole() {
  els.conversation.scrollTop = els.conversation.scrollHeight;
}

function updateConsoleMeta() {
  const thread = state.conversationId ? state.conversationId.slice(0, 8) : 'new thread';
  const provider = state.status?.provider;
  const model = provider?.configured ? provider.model : 'no provider';
  els.consoleMeta.textContent = `thread ${thread} · ${model}`;
}

/* --------------------------------------------------------------- approvals */

function ensureApprovalCard(action, reveal = false) {
  if (!action || state.approvals.has(action.id)) {
    return;
  }
  const card = el('article', 'action-card');
  card.dataset.status = action.status || 'pending';

  const head = el('div', 'action-head');
  const eyebrow = el('span', 'eyebrow', 'Action proposal');
  const headRight = el('div', 'action-head-right');
  const risk = el('span', 'risk-badge', action.risk);
  const countdown = el('span', 'countdown', '');
  headRight.append(risk, countdown);
  head.append(eyebrow, headRight);

  const summary = el('p', 'action-summary', action.summary);

  const meta = el('div', 'action-meta');
  meta.append(
    kvRow('Tool', action.tool),
    kvRow('Approval', `${action.id.slice(0, 10)}…`),
    kvRow('Requested', formatClock(action.created_at)),
    kvRow('Expires', formatClock(action.expires_at))
  );

  const scopeSection = el('div', 'action-section');
  const scopeList = el('ul', 'scope-list');
  for (const line of action.scope) {
    scopeList.append(el('li', '', line));
  }
  scopeSection.append(el('h4', '', 'Exact scope'), scopeList);

  const consequenceSection = el('div', 'action-section');
  consequenceSection.append(
    el('h4', '', 'Consequences'),
    el('p', 'consequences', action.consequences)
  );

  const buttons = el('div', 'action-buttons');
  const approve = el('button', 'primary-button', 'Approve & run');
  approve.type = 'button';
  const deny = el('button', 'secondary-button', 'Deny');
  deny.type = 'button';
  const status = el('span', 'action-status', 'Awaiting your decision.');
  buttons.append(approve, deny, status);

  const output = el('pre', 'action-output');
  output.hidden = true;

  card.append(head, summary, meta, scopeSection, consequenceSection, buttons, output);
  els.conversation.append(card);
  if (reveal) {
    card.scrollIntoView({ block: 'start' });
  } else {
    scrollConsole();
  }

  const entry = {
    action,
    card,
    approve,
    deny,
    status,
    countdown,
    output,
    decided: false,
  };
  state.approvals.set(action.id, entry);

  approve.addEventListener('click', () => decide(action.id, 'approve'));
  deny.addEventListener('click', () => decide(action.id, 'deny'));
  updateCountdowns();
}

async function decide(actionId, decision) {
  const entry = state.approvals.get(actionId);
  if (!entry || entry.decided) {
    return;
  }
  entry.decided = true;
  entry.approve.disabled = true;
  entry.deny.disabled = true;
  entry.countdown.textContent = '';
  entry.status.textContent =
    decision === 'approve' ? 'Executing approved action…' : 'Recording denial…';

  try {
    const result = await api(
      `/api/actions/${encodeURIComponent(actionId)}/${decision}`,
      { method: 'POST' }
    );
    if (decision === 'deny') {
      entry.card.dataset.status = 'denied';
      entry.status.dataset.status = 'denied';
      entry.status.textContent = 'Denied. Nothing was executed.';
      return;
    }
    if (result.status === 'success') {
      entry.card.dataset.status = 'success';
      entry.status.dataset.status = 'success';
      entry.status.textContent = `Executed in ${result.duration_ms} ms · ${result.summary}`;
      if (result.output) {
        entry.output.hidden = false;
        entry.output.textContent = result.output;
      }
    } else {
      entry.card.dataset.status = 'failed';
      entry.status.dataset.status = 'failed';
      entry.status.textContent = `Execution failed: ${result.error}`;
    }
    state.lastExecution = {
      status: result.status,
      tool: result.tool,
      duration_ms: result.duration_ms,
      error: result.error,
      finished_at: new Date().toISOString(),
    };
    renderExecution(state.lastExecution);
    if (!entry.output.hidden) {
      entry.output.scrollIntoView({ block: 'nearest' });
    }
  } catch (error) {
    const expired = /expired/i.test(error.message);
    entry.card.dataset.status = expired ? 'expired' : 'failed';
    entry.status.dataset.status = expired ? 'expired' : 'failed';
    entry.status.textContent = expired
      ? 'Approval expired. Request the action again.'
      : `Approval failed: ${error.message}`;
  } finally {
    entry.approve.hidden = true;
    entry.deny.hidden = true;
    refreshStatus();
  }
}

/* --------------------------------------------------------------- activity */

function addActivity(event) {
  const placeholder = els.activityFeed.querySelector('[data-placeholder="true"]');
  if (placeholder) {
    placeholder.remove();
  }
  const item = document.createElement('li');
  item.dataset.level = event.level || 'info';
  item.append(
    el('time', '', formatClock(event.created_at)),
    el('span', 'activity-text', event.message)
  );
  els.activityFeed.prepend(item);
  while (els.activityFeed.children.length > 6) {
    els.activityFeed.lastElementChild.remove();
  }
}

/* ------------------------------------------------------------------ clock */

function startClock() {
  const tick = () => {
    els.clock.textContent = new Date().toLocaleTimeString('en-GB', { hour12: false });
    updateCountdowns();
    updateUptime();
  };
  tick();
  setInterval(tick, 1000);
}

function updateCountdowns() {
  const now = Date.now();
  for (const entry of state.approvals.values()) {
    if (entry.decided) {
      continue;
    }
    const expires = Date.parse(entry.action.expires_at);
    const remaining = expires - now;
    if (Number.isNaN(expires)) {
      entry.countdown.textContent = '';
      continue;
    }
    if (remaining <= 0) {
      entry.countdown.textContent = 'expired';
      entry.countdown.classList.add('is-expired');
      entry.approve.disabled = true;
      entry.deny.disabled = true;
      entry.card.dataset.status = 'expired';
      entry.status.dataset.status = 'expired';
      entry.status.textContent = 'Approval expired. Request the action again.';
      continue;
    }
    entry.countdown.classList.remove('is-expired');
    entry.countdown.textContent = `expires in ${formatCountdown(remaining)}`;
  }

  for (const element of document.querySelectorAll('[data-expires]')) {
    const expires = Date.parse(element.dataset.expires);
    const remaining = expires - now;
    element.textContent =
      Number.isNaN(expires) || remaining <= 0
        ? 'expired'
        : `expires in ${formatCountdown(remaining)}`;
  }
}

/* ----------------------------------------------------------------- helpers */

async function api(path, options = {}) {
  const init = { method: options.method || 'GET', headers: { Accept: 'application/json' } };
  if (options.json !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(options.json);
  }
  const response = await fetch(path, init);
  const text = await response.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!response.ok) {
    let detail = data?.detail ?? data?.error ?? `HTTP ${response.status}`;
    if (typeof detail !== 'string') {
      detail = JSON.stringify(detail);
    }
    throw new Error(detail);
  }
  return data;
}

function el(tag, className = '', text = '') {
  const element = document.createElement(tag);
  if (className) {
    element.className = className;
  }
  if (text) {
    element.textContent = text;
  }
  return element;
}

function kvRow(label, value) {
  const row = el('div', 'kv');
  row.append(el('span', '', label), el('strong', '', value));
  return row;
}

function formatClock(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return '--:--:--';
  }
  return date.toLocaleTimeString('en-GB', { hour12: false });
}

function formatCountdown(milliseconds) {
  const total = Math.ceil(milliseconds / 1000);
  const minutes = Math.floor(total / 60);
  const seconds = total % 60;
  return `${minutes}:${String(seconds).padStart(2, '0')}`;
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds)) {
    return '—';
  }
  const whole = Math.max(0, Math.round(seconds));
  if (whole < 60) {
    return `${whole}s`;
  }
  const minutes = Math.floor(whole / 60);
  const remainder = whole % 60;
  if (minutes < 60) {
    return `${minutes}m ${String(remainder).padStart(2, '0')}s`;
  }
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${String(minutes % 60).padStart(2, '0')}m`;
}

function formatBytes(bytes) {
  if (!Number.isFinite(bytes)) {
    return '—';
  }
  if (bytes < 1024) {
    return `${bytes} B`;
  }
  const units = ['KB', 'MB', 'GB', 'TB'];
  let value = bytes / 1024;
  let index = 0;
  while (value >= 1024 && index < units.length - 1) {
    value /= 1024;
    index += 1;
  }
  return `${value.toFixed(value >= 10 ? 0 : 1)} ${units[index]}`;
}
