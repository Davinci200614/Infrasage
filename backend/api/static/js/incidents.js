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
  const agent = incident.agent;
  if (agent && agent.status === 'answered') {
    const line = element('p', 'incident-agent');
    line.append(element('b', '', 'Agent: '), document.createTextNode(agent.verdict.replace(/^Verdict:\s*/i, '')));
    row.append(line);
    const open = element('button', 'text-button', 'Open the agent’s answer');
    open.type = 'button';
    open.addEventListener('click', () => openAgentAnswer(incident).catch(error => {
      open.textContent = String(error.message || error);
    }));
    row.append(open);
  } else if (agent && agent.note) {
    row.append(element('p', 'incident-agent muted', 'Agent did not run: ' + agent.note));
  }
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
// The watchdog's stored agent answer opens as a normal chat, verdict card and steps included.
async function openAgentAnswer(incident) {
  if (sending) return;
  const result = await request('/api/tools/get_incident', { incident_id: incident.incident_id });
  const run = result.ok && result.data.agent_run;
  if (!run || !run.reply) throw new Error('The agent answer is unavailable.');
  const existing = chats.find(chat => chat.incidentRun === run.run_id);
  if (existing) { activeId = existing.id; renderAll(); closeDrawers(); return; }
  const chat = startChat();
  chat.incidentRun = run.run_id;
  chat.title = 'Incident ' + new Date(incident.timestamp).toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
  chat.messages.push({ role: 'user', content: run.question },
                     { role: 'assistant', content: run.reply, rounds: run.rounds || [], calls: run.steps || [],
                       question: run.question, at: incident.timestamp,
                       notice: 'Asked by the watchdog when it recorded this incident.' });
  saveChats(); renderAll(); closeDrawers();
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
      list.replaceChildren(element('li', 'incident-empty', 'No incidents yet. Run ' + ((adapter && adapter.watch_command) || './infrasage.sh watch') + ' to let the watchdog record them.'));
    } else {
      list.replaceChildren(...incidents.map(incidentRow));
    }
    byId('incidents-more').hidden = incidents.length >= total || incidentLimit >= 50;
  } catch (error) {
    list.replaceChildren(element('li', 'incident-empty', String(error.message || error).replace(/^[A-Za-z]+Error:\s*/, '')));
  }
}
byId('incidents-more').addEventListener('click', () => { incidentLimit = Math.min(50, incidentLimit + 10); void loadIncidents(); });
