// Classic script: shares top-level names with the other console scripts, loaded in order.
// ---------- Model status and account ----------
function updateMode(mode, model, reason) {
  const live = mode === 'llm';
  modelMode = { mode, model };
  const text = live ? (model || 'Model connected') : 'Offline commands' + (reason ? ': ' + reason : '');
  byId('provider-text').textContent = text;
  byId('provider-dot').className = 'dot ' + (live ? 'ok' : 'warn');
  byId('account-dot').className = 'dot ' + (live ? 'ok' : 'warn');
  byId('account-model').textContent = live ? (model || 'Model connected') : 'Offline commands';
  byId('acct-status').textContent = live ? 'Connected' : 'Offline' + (reason ? ' (' + reason + ')' : '');
  refreshWelcome();
}
let adapter = null;
function appTitle() { return (adapter && adapter.title) || 'application'; }
function startCommand() { return (adapter && adapter.start_command) || './infrasage.sh start'; }
async function loadAdapter() {
  adapter = await request('/api/adapter');
  byId('brand-scope').textContent = (adapter.title || humanize(adapter.application)) + ' diagnostics';
  document.title = 'InfraSage – ' + (adapter.title || adapter.application);
  byId('probe-label').firstChild.textContent = 'Probe ' + humanize(adapter.default_probe);
  byId('probe-detail').textContent = 'Runs on ' + adapter.live_probes[adapter.default_probe] + ', read-only';
  return adapter;
}
async function refreshHealth() {
  try {
    health = await request('/api/health');
    updateMode(health.mode, health.model);
    let host = health.base_url;
    try { host = new URL(health.base_url).host; } catch {}
    byId('provider-mode').title = health.base_url;
    byId('acct-provider').textContent = host;
    byId('acct-model').textContent = health.model;
  } catch {
    byId('provider-text').textContent = 'Console unavailable';
    byId('provider-dot').className = 'dot bad';
  }
}

function operatorName() {
  try { return (localStorage.getItem('infrasage.operator') || '').trim() || 'Operator'; } catch { return 'Operator'; }
}
function renderAccount() {
  const name = operatorName();
  byId('account-name').textContent = name;
  const parts = name.split(/\s+/).filter(Boolean);
  byId('avatar').textContent = (parts.length > 1 ? parts[0][0] + parts[1][0] : name.slice(0, 2)).toUpperCase();
  byId('display-name').value = name === 'Operator' ? '' : name;
  byId('display-name').placeholder = 'Operator';
}
byId('display-name').addEventListener('input', event => {
  try { localStorage.setItem('infrasage.operator', event.target.value.trim()); } catch {}
  renderAccount();
  if (!activeChat()?.messages.length) renderThread();
});

const THEMES = ['light', 'light-cobalt', 'light-graphite', 'dark', 'midnight'];
function currentTheme() {
  try {
    const saved = localStorage.getItem('infrasage.theme');
    return THEMES.includes(saved) ? saved : 'light';
  } catch { return 'light'; }
}
function applyTheme(choice) {
  const theme = THEMES.includes(choice) ? choice : 'light';
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem('infrasage.theme', theme); } catch {}
  document.querySelectorAll('[data-theme-choice]').forEach(button =>
    button.setAttribute('aria-pressed', String(button.dataset.themeChoice === theme)));
}
document.querySelectorAll('[data-theme-choice]').forEach(button =>
  button.addEventListener('click', () => applyTheme(button.dataset.themeChoice)));

const accountButton = byId('account-button');
const accountMenu = byId('account-menu');
function setMenu(open) {
  accountMenu.hidden = !open;
  accountButton.setAttribute('aria-expanded', String(open));
  if (open) byId('display-name').focus();
}
accountButton.addEventListener('click', () => setMenu(accountMenu.hidden));
document.addEventListener('click', event => {
  if (!accountMenu.hidden && !byId('account').contains(event.target)) setMenu(false);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape') {
    if (!accountMenu.hidden) { setMenu(false); accountButton.focus(); }
    closeDrawers();
  }
});
let confirmClear = false;
byId('clear-chats').addEventListener('click', event => {
  if (sending) return;
  if (!confirmClear) {
    confirmClear = true; event.currentTarget.textContent = 'Select again to delete every chat';
    setTimeout(() => { confirmClear = false; byId('clear-chats').textContent = 'Delete all chats'; }, 4000);
    return;
  }
  chats = []; activeId = null; saveChats(); renderAll();
  confirmClear = false; event.currentTarget.textContent = 'Delete all chats';
});

// ---------- Panels and drawers ----------
const app = byId('app');
const wide = () => window.matchMedia('(min-width: 1181px)').matches;
function setPanel(open) {
  if (wide()) { app.classList.toggle('panel-closed', !open); app.classList.remove('panel-open'); }
  else { app.classList.toggle('panel-open', open); app.classList.remove('panel-closed'); }
  byId('toggle-panel').setAttribute('aria-label', open ? 'Hide diagnosis panel' : 'Show diagnosis panel');
  byId('toggle-panel').setAttribute('aria-expanded', String(open));
}
const panelOpen = () => wide() ? !app.classList.contains('panel-closed') : app.classList.contains('panel-open');
byId('toggle-panel').addEventListener('click', () => setPanel(!panelOpen()));
byId('close-panel').addEventListener('click', () => setPanel(false));
byId('open-sidebar').addEventListener('click', () => app.classList.add('sidebar-open'));
function closeDrawers() {
  app.classList.remove('sidebar-open');
  if (!wide()) app.classList.remove('panel-open');
}
byId('scrim').addEventListener('click', closeDrawers);

// ---------- Agent toolkit ----------
async function loadToolkit() {
  toolkit = await request('/api/tools');
  const limits = toolkit.limits;
  byId('toolkit-limits').textContent = 'Per message: up to ' + limits.rounds + ' investigation rounds, ' +
    limits.probes + ' probes, ' + limits.validations + ' sandbox validation and ' + limits.tool_steps + ' tool calls.';
  const groups = byId('toolkit-groups');
  groups.replaceChildren(...Object.keys(LAYERS).map(layer => {
    const tools = toolkit.tools.filter(tool => tool.layer === layer);
    if (!tools.length) return document.createTextNode('');
    const group = element('div', 'toolkit-group'); group.dataset.layer = layer;
    const heading = element('h4'); const dot = element('i'); dot.setAttribute('aria-hidden', 'true');
    const on = tools.filter(tool => tool.enabled).length;
    heading.append(dot, document.createTextNode(LAYERS[layer][0]), element('small', '', on + ' of ' + tools.length + ' on'));
    const list = element('ul');
    for (const tool of tools) {
      const item = element('li', tool.enabled ? '' : 'off', tool.name);
      item.title = (tool.writes ? 'Writes to a disposable sandbox only. ' : '') + tool.summary +
        (tool.enabled ? '' : ' Off on this server: set INFRASAGE_AGENT_TWIN_VALIDATION=1.');
      item.tabIndex = 0;
      list.append(item);
    }
    group.append(heading, element('p', '', LAYERS[layer][1]), list);
    return group;
  }));
  const sandbox = toolkit.tools.find(tool => tool.writes);
  const pill = byId('agent-pill');
  pill.hidden = false;
  pill.classList.toggle('sandbox', Boolean(sandbox && sandbox.enabled));
  byId('agent-pill-text').textContent = sandbox && sandbox.enabled ? 'Agent with sandbox checks' : 'Agent, read-only';
  pill.title = toolkit.tools.filter(tool => tool.enabled).length + ' tools available to the agent';
  composerSafety = sandbox && sandbox.enabled ? 'The agent may test a cause in a disposable sandbox; it never changes the lab.'
                                             : 'The agent reads the lab and never changes it.';
  updateComposerHint();
  refreshWelcome(true);
}

// ---------- Keyboard ----------
document.addEventListener('keydown', event => {
  const typing = /^(INPUT|TEXTAREA)$/.test(document.activeElement?.tagName || '');
  if (event.key === '/' && !typing && !event.ctrlKey && !event.metaKey) { event.preventDefault(); input.focus(); }
  if ((event.ctrlKey || event.metaKey) && event.shiftKey && event.key.toLowerCase() === 'o') {
    event.preventDefault(); byId('new-chat').click();
  }
});

// ---------- Density ----------
function applyDensity(choice) {
  const density = choice === 'compact' ? 'compact' : 'comfortable';
  if (density === 'compact') document.documentElement.dataset.density = 'compact';
  else delete document.documentElement.dataset.density;
  try { localStorage.setItem('infrasage.density', density); } catch {}
  document.querySelectorAll('[data-density-choice]').forEach(button =>
    button.setAttribute('aria-pressed', String(button.dataset.densityChoice === density)));
}
document.querySelectorAll('[data-density-choice]').forEach(button =>
  button.addEventListener('click', () => applyDensity(button.dataset.densityChoice)));

