// Classic script: shares top-level names with the other console scripts, loaded in order.
// ---------- Conversations (browser storage, mirrored to the server's chat store) ----------
function loadChats() {
  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) || '[]');
    return Array.isArray(saved) ? saved.filter(chat => chat && Array.isArray(chat.messages)) : [];
  } catch { return []; }
}
function saveChats() {
  const pinned = chats.filter(chat => chat.pinned);
  chats = [...pinned, ...chats.filter(chat => !chat.pinned).slice(0, Math.max(0, MAX_CHATS - pinned.length))]
    .sort((a, b) => chats.indexOf(a) - chats.indexOf(b));
  try { localStorage.setItem(STORE_KEY, JSON.stringify(chats)); } catch {}
  scheduleChatSync();
}
// The server copy lets a chat follow the operator to another browser. A failed sync keeps the local copy.
let chatSyncTimer = null;
let chatSyncReady = false;
function scheduleChatSync() {
  if (!chatSyncReady) return;
  clearTimeout(chatSyncTimer);
  chatSyncTimer = setTimeout(() => {
    request('/api/chats', { chats: chats.filter(chat => chat.messages.length) }, 'PUT').catch(() => {});
  }, 800);
}
function mergeChats(local, remote) {
  const byKey = new Map(local.map(chat => [chat.id, chat]));
  for (const chat of remote) {
    const mine = byKey.get(chat.id);
    if (!mine || (chat.messages || []).length > (mine.messages || []).length) byKey.set(chat.id, chat);
  }
  const order = [...local.map(chat => chat.id), ...remote.map(chat => chat.id).filter(id => !local.some(c => c.id === id))];
  return order.map(id => byKey.get(id)).filter(chat => chat && Array.isArray(chat.messages));
}
async function syncChatsFromServer() {
  try {
    const stored = await request('/api/chats');
    chats = mergeChats(chats, Array.isArray(stored.chats) ? stored.chats : []);
    chatSyncReady = true;
    saveChats();
    if (!activeId) activeId = chats.find(chat => chat.messages.length)?.id || null;
    renderAll();
  } catch { chatSyncReady = false; }
}
const activeChat = () => chats.find(chat => chat.id === activeId) || null;
function startChat() {
  const chat = { id: String(Date.now()) + Math.random().toString(16).slice(2, 6), title: 'New chat', messages: [], history: [] };
  chats.unshift(chat); activeId = chat.id; saveChats();
  return chat;
}

let chatQuery = '';
let renaming = null;
function chatMatches(chat, query) {
  if (!query) return true;
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const text = (chat.title + ' ' + chat.messages.map(message => message.content || '').join(' ')).toLowerCase();
  return words.every(word => text.includes(word));
}
function historyRow(chat) {
  const item = element('li', 'history-item' + (chat.id === activeId ? ' active' : '') + (chat.pinned ? ' pinned' : ''));
  if (renaming === chat.id) {
    const field = element('input', 'rename');
    field.value = chat.title; field.maxLength = 80; field.setAttribute('aria-label', 'Chat name');
    const finish = keep => {
      if (renaming !== chat.id) return;
      renaming = null;
      if (keep && field.value.trim()) { chat.title = field.value.trim(); saveChats(); }
      renderHistory();
    };
    field.addEventListener('keydown', event => {
      if (event.key === 'Enter') { event.preventDefault(); finish(true); }
      if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); finish(false); }
    });
    field.addEventListener('blur', () => finish(true));
    item.append(field);
    requestAnimationFrame(() => { field.focus(); field.select(); });
    return item;
  }
  const open = element('button', 'open', chat.title);
  open.type = 'button'; open.title = chat.title;
  if (chat.id === activeId) open.setAttribute('aria-current', 'true');
  open.addEventListener('click', () => { if (!sending) { activeId = chat.id; renderAll(); closeDrawers(); } });
  open.addEventListener('dblclick', () => { renaming = chat.id; renderHistory(); });
  const tools = element('span', 'row-tools');
  const button = (name, label, handler, pressed) => {
    const control = element('button', 'icon-button');
    control.type = 'button'; control.setAttribute('aria-label', label + ': ' + chat.title); control.title = label;
    if (pressed !== undefined) control.setAttribute('aria-pressed', String(pressed));
    control.append(icon(name, 15));
    control.addEventListener('click', event => { event.stopPropagation(); if (!sending) handler(); });
    return control;
  };
  tools.append(
    button('pin', chat.pinned ? 'Unpin' : 'Pin', () => { chat.pinned = !chat.pinned; saveChats(); renderHistory(); }, Boolean(chat.pinned)),
    button('edit', 'Rename', () => { renaming = chat.id; renderHistory(); }),
    button('trash', 'Delete', () => {
      chats = chats.filter(other => other.id !== chat.id);
      if (activeId === chat.id) activeId = null;
      saveChats(); renderAll();
    }));
  item.append(open, tools);
  return item;
}
function renderHistory() {
  const list = byId('history');
  const items = chats.filter(chat => chat.messages.length);
  if (!items.length) { list.replaceChildren(element('p', 'history-empty', 'Your chats will appear here.')); return; }
  const found = items.filter(chat => chatMatches(chat, chatQuery));
  if (!found.length) { list.replaceChildren(element('p', 'history-empty', 'No chat mentions “' + chatQuery + '”.')); return; }
  const groups = [['Pinned', found.filter(chat => chat.pinned)], [chatQuery ? 'Matches' : 'Recent', found.filter(chat => !chat.pinned)]];
  list.replaceChildren(...groups.filter(([, group]) => group.length).map(([title, group]) => {
    const section = element('div', 'history-group');
    const rows = element('ul'); rows.append(...group.map(historyRow));
    section.append(element('h3', 'sidebar-heading', title), rows);
    return section;
  }));
}
byId('chat-search').addEventListener('input', event => { chatQuery = event.target.value.trim(); renderHistory(); });

// ---------- First screen state ----------
function checkedTime() {
  return lab.checkedAt
    ? lab.checkedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
    : '';
}
function labView() {
  const services = lab.services || {};
  const names = Object.keys(services);
  const known = names.filter(name => services[name]);
  const running = names.filter(name => {
    const info = services[name];
    return info && info.status === 'running' && info.health !== 'unhealthy';
  });
  const down = names.filter(name => {
    const info = services[name];
    return info && ['exited', 'dead', 'stopped', 'removing'].includes(info.status);
  });
  const verdict = lab.verdict;
  const base = { running: running.length, total: names.length, down, verdict };
  if (lab.statusError && /manifest/i.test(lab.statusError)) return { ...base, kind: 'missing' };
  if (lab.statusError) return { ...base, kind: 'error', error: lab.statusError };
  if (!known.length) return { ...base, kind: 'checking' };
  if (down.length) return { ...base, kind: 'fault' };
  if (verdict && verdict.decision === 'DIAGNOSED') return { ...base, kind: 'fault' };
  if (verdict && verdict.decision === 'HEALTHY') return { ...base, kind: 'healthy' };
  if (verdict && verdict.decision === 'ABSTAIN') return { ...base, kind: 'abstain' };
  if (running.length === names.length) return { ...base, kind: 'healthy' };
  return { ...base, kind: 'unknown' };
}
function verdictValue(verdict) {
  if (!verdict) return 'none';
  if (verdict.decision === 'DIAGNOSED' && verdict.leader) return humanize(verdict.leader[0]);
  if (verdict.leader) return (verdict.decision ? verdict.decision + ' ' : '') + percent(verdict.leader[1]);
  return verdict.decision || 'unknown';
}
function stateBanner(view) {
  const tones = { missing: 'warn', checking: '', error: 'warn', healthy: 'ok', fault: 'bad', abstain: 'warn', unknown: 'warn' };
  const titles = { missing: 'Lab not started', checking: 'Checking the lab', error: 'Lab state unavailable',
                   healthy: 'Lab healthy', fault: 'Fault', abstain: 'Not enough evidence', unknown: 'Lab state unknown' };
  const tone = tones[view.kind];
  const banner = element('section', 'state-banner' + (tone ? ' ' + tone : ''));
  const head = element('p', 'state-head');
  const dot = element('i', 'dot' + (tone ? ' ' + tone : ''));
  dot.setAttribute('aria-hidden', 'true');
  head.append(dot, element('strong', '', titles[view.kind]));
  head.append(element('span', '', view.kind === 'missing' ? 'no manifest' : checkedTime()));
  banner.append(head);
  appendBannerCopy(banner, view);
  if (view.kind === 'missing') {
    const row = element('div', 'state-cmd');
    row.append(element('code', '', startCommand()));
    const copy = element('button', '', 'Copy');
    copy.type = 'button';
    copy.addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(startCommand()); copy.textContent = 'Copied'; }
      catch { copy.textContent = 'Copy failed'; }
      setTimeout(() => { copy.textContent = 'Copy'; }, 1600);
    });
    row.append(copy);
    banner.append(row);
  }
  return banner;
}
function appendBannerCopy(banner, view) {
  const line = element('p');
  const leader = view.verdict && view.verdict.leader;
  if (view.kind === 'missing') {
    line.textContent = 'The ' + appTitle() + ' lab is not running, so probes and investigations are unavailable. Start it in a terminal:';
  } else if (view.kind === 'checking') {
    line.textContent = 'Reading the lab state.';
  } else if (view.kind === 'error') {
    line.textContent = String(view.error || 'The console could not read the lab state.').slice(0, 160);
  } else if (view.kind === 'healthy') {
    line.textContent = 'All ' + (adapter ? adapter.services.length + ' ' : '') + 'services are running.';
    if (view.verdict) line.textContent += ' Last result: ' + verdictValue(view.verdict) + '.';
    else line.textContent += ' No investigation has run in this server process.';
  } else if (view.kind === 'fault') {
    if (view.down.length) line.textContent = view.down.join(', ') + ' not running.';
    else if (leader) line.textContent = 'The last investigation named ' + humanize(leader[0]) + ' at ' + percent(leader[1]) + '.';
    else line.textContent = 'The last investigation named a fault.';
    line.textContent += ' Run a diagnosis or read the evidence.';
  } else if (view.kind === 'abstain') {
    line.textContent = leader
      ? 'The leading cause, ' + humanize(leader[0]) + ', reached ' + percent(leader[1]) +
        ', below the ' + Math.round(threshold * 100) + '% needed.'
      : 'The last investigation did not reach the confidence threshold.';
  } else {
    line.textContent = view.down.length
      ? view.down.join(', ') + ' not running.'
      : 'Some services do not report a healthy state. Check the status.';
  }
  banner.append(line);
}
function contextChips(view) {
  const row = element('div', 'context-row');
  const chip = (label, value) => {
    const node = element('span', 'chip');
    node.append(document.createTextNode(label + ' '), element('b', '', value));
    return node;
  };
  row.append(
    chip('Lab', view.kind === 'missing' ? 'not started' : view.kind === 'checking' ? 'checking' : view.running + '/' + view.total + ' running'),
    chip('Last result', verdictValue(view.verdict)),
    chip('Watchdog', lab.incidents == null ? 'checking' : lab.incidents ? lab.incidents + ' recorded' : 'no incidents'),
    chip('Catalogue', '90-run calibrated'),
    chip('Mode', modelMode.mode === 'llm' ? (modelMode.model || 'connected') : modelMode.mode === null ? 'checking' : 'offline'),
  );
  return row;
}
function welcomePrompts(view) {
  const leader = view.verdict && view.verdict.leader;
  const downService = view.down[0];
  if (view.kind === 'missing') return [
    ['Check the lab status', 'Services, health, ports and restarts', 'status'],
    ['Run a full investigation', 'Needs a running lab', 'investigate'],
    ['Explain the last incident', 'The watchdog record and why it fired', 'incident'],
    ['What does the no_fault hypothesis mean?', 'How a HEALTHY verdict is reached', 'explain no_fault'],
  ];
  if (view.kind === 'fault') {
    const rows = [['Run a full investigation', 'Probe the live lab and rank every catalogued cause', 'investigate']];
    if (leader) rows.push(['Explain ' + leader[0], 'Prior, likelihoods and observability', 'explain ' + leader[0]]);
    else if (downService) rows.push(['Read the ' + downService + ' logs', 'Bounded, redacted log lines', 'logs ' + downService]);
    rows.push(['Check the lab status', 'Services, health, ports and restarts', 'status']);
    rows.push(['Explain the last incident', 'The watchdog record and why it fired', 'incident']);
    return rows.slice(0, 4);
  }
  if (view.kind === 'abstain') return [
    ['Run a full investigation', 'Probe the live lab and rank every catalogued cause', 'investigate'],
    ['Trace the last investigation', 'Every probe and its outcome', 'trace'],
    ['Check the lab status', 'Services, health, ports and restarts', 'status'],
    ['What does the no_fault hypothesis mean?', 'How a HEALTHY verdict is reached', 'explain no_fault'],
  ];
  return [
    ['Run a full investigation', 'Probe the live lab and rank every catalogued cause', 'investigate'],
    ['Check the lab status', 'Services, health, ports and restarts', 'status'],
    ['Show recent events', 'Container and network lifecycle events', 'events'],
    ['What does the no_fault hypothesis mean?', 'How a HEALTHY verdict is reached', 'explain no_fault'],
  ];
}
function renderWelcome() {
  const view = labView();
  const box = element('div', 'welcome');
  box.append(stateBanner(view));
  const counts = toolkit && toolkit.catalogue;
  const serviceCount = adapter ? adapter.services.length : null;
  box.append(element('h2', '', 'What is wrong with the lab?'),
             element('p', 'welcome-copy', (counts && serviceCount
               ? 'The agent gathers evidence across ' + serviceCount + ' services, ranks ' + counts.hypotheses +
                 ' causes with ' + counts.probes + ' live probes, checks its own result and shows every step. '
               : 'The agent gathers evidence, ranks the catalogued causes with live probes, checks its own result and shows every step. ') +
               (toolkit && toolkit.tools.some(tool => tool.writes && tool.enabled)
                 ? 'It can confirm a cause in a disposable sandbox; the lab itself is never changed.'
                 : 'It reads the lab and never changes it.')));
  box.append(element('p', 'context-label', 'Assistant context'));
  box.append(contextChips(view));
  const grid = element('div', 'suggestions');
  for (const [prompt, hint, command] of welcomePrompts(view)) {
    const button = element('button', 'suggestion');
    button.type = 'button';
    button.append(element('strong', '', prompt), element('span', '', hint), element('em', 'cmd-hint', command));
    button.addEventListener('click', () => void send(prompt));
    grid.append(button);
  }
  box.append(grid);
  return box;
}
function welcomeSignature() {
  const view = labView();
  const leader = view.verdict && view.verdict.leader;
  return [view.kind, view.running, view.total, view.down.join(','),
          view.verdict ? view.verdict.decision : '', leader ? leader[0] : '',
          leader ? leader[1].toFixed(3) : '', lab.incidents == null ? '' : lab.incidents,
          modelMode.mode || '', modelMode.model || ''].join('|');
}
function refreshWelcome(force) {
  if (sending) return;
  const chat = activeChat();
  if (chat && chat.messages.length) return;
  const inner = byId('thread-inner');
  if (!force && inner.dataset.welcomeSig === welcomeSignature()) return;
  renderThread();
}

