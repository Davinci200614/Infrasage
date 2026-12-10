// Classic script: shares top-level names with the other console scripts, loaded in order.
// ---------- Preferences (this browser only) ----------
const PREF_KEY = 'infrasage.prefs';
const PREF_CHOICES = {
  accent: ['theme', 'indigo', 'forest', 'graphite'],
  text: ['s', 'm', 'l'],
  detail: ['brief', 'standard', 'detailed'],
  trace: ['closed', 'open'],
  send: ['enter', 'ctrl-enter'],
};
const PREF_DEFAULTS = { accent: 'theme', text: 'm', detail: 'standard', trace: 'closed', send: 'enter' };
const prefs = (() => {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(PREF_KEY) || '{}') || {}; } catch {}
  const chosen = {};
  for (const [name, values] of Object.entries(PREF_CHOICES)) {
    chosen[name] = values.includes(saved[name]) ? saved[name] : PREF_DEFAULTS[name];
  }
  return chosen;
})();

function applyPrefs() {
  const root = document.documentElement;
  if (prefs.accent === 'theme') delete root.dataset.accent; else root.dataset.accent = prefs.accent;
  if (prefs.text === 'm') delete root.dataset.text; else root.dataset.text = prefs.text;
  document.querySelectorAll('[data-pref]').forEach(button =>
    button.setAttribute('aria-pressed', String(prefs[button.dataset.pref] === button.dataset.value)));
  byId('composer-hint').dataset.send = prefs.send;
  updateComposerHint();
}
function setPref(name, value) {
  if (!(PREF_CHOICES[name] || []).includes(value)) return;
  prefs[name] = value;
  try { localStorage.setItem(PREF_KEY, JSON.stringify(prefs)); } catch {}
  applyPrefs();
  if (name === 'trace') renderThread();
}
document.querySelectorAll('[data-pref]').forEach(button =>
  button.addEventListener('click', () => setPref(button.dataset.pref, button.dataset.value)));

let composerSafety = 'The agent reads the lab and never changes it.';
function updateComposerHint() {
  const keys = prefs.send === 'ctrl-enter' ? 'Ctrl+Enter sends, Enter adds a line' : 'Enter sends, Shift+Enter adds a line';
  byId('composer-hint').textContent = keys + ', Ctrl+K opens commands. ' + composerSafety;
}

// ---------- Settings sheet ----------
const settingsSheet = byId('settings');
function openSettings() {
  setMenu(false);
  if (!settingsSheet.open) settingsSheet.showModal();
}
byId('open-settings').addEventListener('click', openSettings);
settingsSheet.addEventListener('click', event => {
  // A click on the backdrop lands on the dialog element itself.
  if (event.target === settingsSheet || event.target.closest('[data-close]')) settingsSheet.close();
});

// ---------- Export the whole chat ----------
function download(name, type, text) {
  const link = element('a');
  link.href = URL.createObjectURL(new Blob([text], { type }));
  link.download = name;
  document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}
function chatFileName(chat, extension) {
  const slug = chat.title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 40) || 'chat';
  return 'infrasage-' + slug + '.' + extension;
}
function chatMarkdown(chat) {
  const parts = ['# ' + chat.title, ''];
  for (const message of chat.messages) {
    if (message.role === 'user') parts.push('## Question', '', message.content, '');
    else if (message.rounds || message.calls) parts.push(reportMarkdown(message).replace(/^# .*\n/, '## Answer\n'), '');
    else parts.push('## Answer', '', message.content || '', '');
  }
  return parts.join('\n');
}
function exportChat(kind) {
  const chat = activeChat();
  if (!chat || !chat.messages.length) return;
  if (kind === 'json') {
    const { history, ...rest } = chat;
    download(chatFileName(chat, 'json'), 'application/json', JSON.stringify({ exported_at: new Date().toISOString(), ...rest }, null, 2));
  } else {
    download(chatFileName(chat, 'md'), 'text/markdown', chatMarkdown(chat));
  }
}
const exportButton = byId('export-chat');
const exportMenu = byId('export-menu');
function setExportMenu(open) {
  exportMenu.hidden = !open;
  exportButton.setAttribute('aria-expanded', String(open));
  if (open) exportMenu.querySelector('button').focus();
}
exportButton.addEventListener('click', event => { event.stopPropagation(); setExportMenu(exportMenu.hidden); });
exportMenu.addEventListener('click', event => {
  const choice = event.target.closest('[data-export]');
  if (!choice) return;
  setExportMenu(false);
  exportChat(choice.dataset.export);
});
document.addEventListener('click', event => {
  if (!exportMenu.hidden && !exportMenu.contains(event.target)) setExportMenu(false);
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !exportMenu.hidden) { setExportMenu(false); exportButton.focus(); }
  if ((event.ctrlKey || event.metaKey) && event.key === ',') { event.preventDefault(); openSettings(); }
});
