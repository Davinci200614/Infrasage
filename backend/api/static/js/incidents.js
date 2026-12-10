// Classic script: shares top-level names with the other console scripts, loaded in order.
// ---------- Panel tabs ----------
function selectTab(name) {
  for (const tab of ['diagnosis', 'incidents']) {
    const active = tab === name;
    byId('tab-' + tab).hidden = !active;
    byId('tab-' + tab + '-button').setAttribute('aria-selected', String(active));
    byId('tab-' + tab + '-button').tabIndex = active ? 0 : -1;
  }
  if (name === 'incidents' && !incidentsLoaded) void loadIncidents();
}
byId('tab-diagnosis-button').addEventListener('click', () => selectTab('diagnosis'));
byId('tab-incidents-button').addEventListener('click', () => selectTab('incidents'));
document.querySelector('.tabs').addEventListener('keydown', event => {
  if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
  const next = byId('tab-diagnosis').hidden ? 'diagnosis' : 'incidents';
  selectTab(next);
  byId('tab-' + next + '-button').focus();
});

// ---------- Watchdog incidents ----------
let incidentsLoaded = false;
let incidentLimit = 10;
const DECISION_WORDS = { DIAGNOSED: 'Diagnosed', HEALTHY: 'Healthy', ABSTAIN: 'Not confirmed' };

function incidentTone(incident) {
  if (!incident.investigation_ok) return 'warn';
  if (incident.decision === 'HEALTHY') return 'ok';
  return incident.decision === 'DIAGNOSED' ? 'bad' : 'warn';
}
function incidentTrigger(incident) {
  const degraded = Object.entries(incident.degraded || {});
  const parts = degraded.map(([service, signs]) => service + ' ' + (signs || []).join(', ').replaceAll('=', ' '));
  if ((incident.restarted || []).length) parts.push('restarted: ' + incident.restarted.join(', '));
  return parts.join('; ') || humanize(incident.trigger_reason || 'change detected');
}
function incidentQuestion(incident) {
  const when = incident.timestamp ? new Date(incident.timestamp).toLocaleString() : 'recently';
  return 'The watchdog recorded incident ' + incident.incident_id.slice(0, 12) + ' at ' + when + ' (' + incidentTrigger(incident) +
    '). Its investigation said ' + (DECISION_WORDS[incident.decision] || 'nothing') +
    (incident.diagnosed_hypothesis ? ', leader ' + incident.diagnosed_hypothesis : '') +
    '. Is that still the state of the lab now? Check it and tell me what to do.';
}
function incidentRow(incident) {
  const row = element('li', 'incident');
  row.dataset.tone = incidentTone(incident);
  const head = element('div', 'incident-head');
  const when = incident.timestamp ? new Date(incident.timestamp) : null;
  const time = element('time', '', when ? when.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : 'Unknown time');
  if (when) time.dateTime = incident.timestamp;
  head.append(element('span', 'badge', incident.investigation_ok ? (DECISION_WORDS[incident.decision] || 'Unknown') : 'Not investigated'), time);
  row.append(head);
  if (incident.diagnosed_hypothesis && incident.decision !== 'HEALTHY') {
    row.append(element('p', 'incident-title', humanize(incident.diagnosed_hypothesis)));
  }
  row.append(element('p', 'incident-trigger', incidentTrigger(incident)));
  const ask = element('button', 'text-button', 'Ask the agent about this');
  ask.type = 'button';
  ask.addEventListener('click', () => {
    if (sending) return;
    const empty = chats.find(chat => !chat.messages.length);
    activeId = empty ? empty.id : startChat().id;
    renderAll(); closeDrawers();
    void send(incidentQuestion(incident));
  });
  row.append(ask);
  return row;
}
async function loadIncidents() {
  const list = byId('incident-list');
  if (!incidentsLoaded) list.replaceChildren(...[0, 1, 2].map(() => {
    const row = element('li', 'incident'); row.append(element('span', 'skeleton'), element('span', 'skeleton short')); return row;
  }));
  try {
    const result = await request('/api/incidents?limit=' + incidentLimit);
    if (!result.ok) throw new Error(result.error || 'Incidents are unavailable.');
    const { total, incidents } = result.data;
    incidentsLoaded = true;
    byId('incident-count').textContent = total ? String(total) : '';
    if (!incidents.length) {
      list.replaceChildren(element('li', 'incident-empty', 'No incidents yet. Run ./infrasage.sh watch to let the watchdog record them.'));
    } else {
      list.replaceChildren(...incidents.map(incidentRow));
    }
    byId('incidents-more').hidden = incidents.length >= total || incidentLimit >= 50;
  } catch (error) {
    list.replaceChildren(element('li', 'incident-empty', String(error.message || error).replace(/^[A-Za-z]+Error:\s*/, '')));
  }
}
byId('incidents-more').addEventListener('click', () => { incidentLimit = Math.min(50, incidentLimit + 10); void loadIncidents(); });
