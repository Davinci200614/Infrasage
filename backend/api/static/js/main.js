// Classic script: shares top-level names with the other console scripts, loaded in order.
// ---------- Start ----------
chats = loadChats();
applyTheme(currentTheme());
applyDensity((() => { try { return localStorage.getItem('infrasage.density'); } catch { return null; } })());
applyPrefs();
renderAccount();
activeId = chats.find(chat => chat.messages.length)?.id || null;
renderServices({});
renderAll();
setPanel(wide());
selectTab('diagnosis');
void refreshHealth();
loadAdapter().then(() => refreshWelcome(true)).catch(() => {});
loadToolkit().catch(() => { byId('toolkit-limits').textContent = 'The tool list is unavailable.'; });
void refreshStatus();
void refreshWatchdog();
setInterval(() => { if (!document.hidden) void refreshStatus(); }, 15000);
refreshIncident().catch(error => { byId('chart-note').textContent = error.message; });
void loadIncidents();
checkSession().then(open => { if (open) void syncChatsFromServer(); });
