// Classic script: shares top-level names with the other console scripts, loaded in order.
// ---------- Command palette (Ctrl+K) ----------
const palette = byId('palette');
const paletteInput = byId('palette-input');
const paletteList = byId('palette-list');
let paletteItems = [];
let paletteIndex = 0;

const THEME_NAMES = { light: 'Petrol', 'light-cobalt': 'Cobalt', 'light-graphite': 'Graphite', dark: 'Dark', midnight: 'Midnight' };

function paletteCommands() {
  const chat = activeChat();
  const hasChat = Boolean(chat && chat.messages.length);
  const commands = [
    { group: 'Chat', label: 'New chat', keys: 'Ctrl Shift O', run: () => byId('new-chat').click() },
    { group: 'Chat', label: 'Write a message', keys: '/', run: () => input.focus() },
    { group: 'Lab', label: 'Run full investigation', hint: 'Probes the live lab, read-only', run: () => byId('investigate').click() },
    { group: 'Lab', label: byId('probe-label').firstChild.textContent.trim(), hint: 'One probe, read-only', run: () => byId('probe').click() },
    { group: 'Lab', label: 'Refresh latest incident', run: () => byId('incident').click() },
    { group: 'View', label: 'Show incidents', run: () => { setPanel(true); selectTab('incidents'); } },
    { group: 'View', label: 'Show diagnosis', run: () => { setPanel(true); selectTab('diagnosis'); } },
    { group: 'View', label: panelOpen() ? 'Hide the side panel' : 'Show the side panel', run: () => setPanel(!panelOpen()) },
    { group: 'View', label: 'Settings', keys: 'Ctrl ,', run: openSettings },
  ];
  if (hasChat) {
    commands.push({ group: 'Chat', label: 'Export this chat as Markdown', run: () => exportChat('md') },
                  { group: 'Chat', label: 'Export this chat as JSON', run: () => exportChat('json') });
  }
  for (const [theme, name] of Object.entries(THEME_NAMES)) {
    commands.push({ group: 'Theme', label: 'Theme: ' + name, current: currentTheme() === theme, run: () => applyTheme(theme) });
  }
  for (const level of PREF_CHOICES.detail) {
    commands.push({ group: 'Answers', label: 'Answer length: ' + level, current: prefs.detail === level, run: () => setPref('detail', level) });
  }
  for (const other of chats.filter(item => item.messages.length && item.id !== activeId).slice(0, 12)) {
    commands.push({ group: 'Open chat', label: other.title, run: () => { activeId = other.id; renderAll(); } });
  }
  return commands;
}

function paletteMatch(command, words) {
  const text = (command.group + ' ' + command.label + ' ' + (command.hint || '')).toLowerCase();
  return words.every(word => text.includes(word));
}

function renderPalette() {
  const query = paletteInput.value.trim();
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  paletteItems = paletteCommands().filter(command => paletteMatch(command, words));
  if (query && !sending) {
    paletteItems.push({ group: 'Ask', label: 'Ask the agent: ' + query, run: () => send(query) });
  }
  paletteIndex = Math.min(paletteIndex, Math.max(0, paletteItems.length - 1));
  let lastGroup = null;
  const rows = [];
  paletteItems.forEach((command, index) => {
    if (command.group !== lastGroup) {
      lastGroup = command.group;
      const heading = element('li', 'palette-group', command.group);
      heading.setAttribute('role', 'presentation');
      rows.push(heading);
    }
    const row = element('li', 'palette-item');
    row.id = 'palette-option-' + index;
    row.setAttribute('role', 'option');
    row.setAttribute('aria-selected', String(index === paletteIndex));
    row.append(element('span', 'palette-label', command.label));
    if (command.hint) row.append(element('span', 'palette-hint', command.hint));
    if (command.current) row.append(element('span', 'palette-hint', 'Current'));
    if (command.keys) row.append(element('kbd', '', command.keys));
    row.addEventListener('mousemove', () => { if (paletteIndex !== index) { paletteIndex = index; markPalette(); } });
    row.addEventListener('click', () => runPalette(index));
    rows.push(row);
  });
  if (!rows.length) rows.push(element('li', 'palette-empty', 'No command matches. Type a question to ask the agent.'));
  paletteList.replaceChildren(...rows);
  markPalette();
}
function markPalette() {
  paletteList.querySelectorAll('[role="option"]').forEach(row =>
    row.setAttribute('aria-selected', String(row.id === 'palette-option-' + paletteIndex)));
  const active = byId('palette-option-' + paletteIndex);
  if (active) { paletteInput.setAttribute('aria-activedescendant', active.id); active.scrollIntoView({ block: 'nearest' }); }
}
function runPalette(index) {
  const command = paletteItems[index];
  if (!command) return;
  palette.close();
  command.run();
}
function openPalette() {
  if (palette.open) return;
  setMenu(false);
  if (settingsSheet.open) settingsSheet.close();
  paletteInput.value = '';
  paletteIndex = 0;
  renderPalette();
  palette.showModal();
  paletteInput.focus();
}
paletteInput.addEventListener('input', () => { paletteIndex = 0; renderPalette(); });
paletteInput.addEventListener('keydown', event => {
  if (event.key === 'ArrowDown') { event.preventDefault(); paletteIndex = (paletteIndex + 1) % Math.max(1, paletteItems.length); markPalette(); }
  if (event.key === 'ArrowUp') { event.preventDefault(); paletteIndex = (paletteIndex - 1 + paletteItems.length) % Math.max(1, paletteItems.length); markPalette(); }
  if (event.key === 'Enter') { event.preventDefault(); runPalette(paletteIndex); }
});
palette.addEventListener('click', event => { if (event.target === palette) palette.close(); });
byId('open-palette').addEventListener('click', openPalette);
document.addEventListener('keydown', event => {
  if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key.toLowerCase() === 'k') {
    event.preventDefault();
    if (palette.open) palette.close(); else openPalette();
  }
});
