// Classic script: shares top-level names with the other console scripts, loaded in order.
// ---------- Lab services ----------
function serviceTone(info) {
  const state = (info && typeof info === 'object' ? info.status : info) || 'unknown';
  const healthState = info && typeof info === 'object' ? info.health : null;
  if (state === 'unknown') return ['', state];
  if (state === 'running' && healthState === 'unhealthy') return ['bad', 'unhealthy'];
  if (state === 'running') return ['ok', healthState === 'starting' ? 'starting' : 'running'];
  if (['exited', 'dead', 'stopped', 'removing'].includes(state)) return ['bad', state];
  return ['warn', state];
}
function renderServices(services) {
  byId('services').replaceChildren(...Object.keys(services).map(name => {
    const [tone, state] = serviceTone(services[name]);
    const item = element('li', 'service');
    const dot = element('span', 'dot' + (tone ? ' ' + tone : '')); dot.setAttribute('aria-hidden', 'true');
    item.append(dot, element('span', 'name', name), element('span', 'state', state));
    return item;
  }));
}
async function refreshStatus() {
  if (checkingStatus) return;
  checkingStatus = true;
  try {
    const result = await request('/api/status');
    lab.services = result.ok ? (result.data.services || {}) : {};
    lab.statusError = result.ok ? null : result.error;
    lab.checkedAt = new Date();
    renderServices(lab.services);
    byId('status-note').textContent = result.ok
      ? 'Updated ' + lab.checkedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })
      : /manifest/i.test(result.error || '') ? 'Lab not started. Run ' + startCommand() + '.'
      : String(result.error || 'Lab state unavailable.').replace(/^[A-Za-z]+Error:\s*/, '');
  } catch (error) {
    lab.services = {};
    lab.statusError = error.message;
    lab.checkedAt = new Date();
    byId('status-note').textContent = error.message;
  } finally {
    checkingStatus = false;
    refreshWelcome();
  }
}
async function refreshWatchdog() {
  try {
    const result = await request('/api/incidents?limit=1');
    if (result.ok) lab.incidents = result.data.total || 0;
  } catch {}
  refreshWelcome();
}

// ---------- Verdict and posterior ----------
function renderBars() {
  const priors = byId('chart-title').textContent === 'Catalogue priors';
  byId('bars').hidden = priors && !showAll;
  byId('show-more').hidden = priors ? !chartRows.length : chartRows.length <= 6;
  byId('show-more').textContent = priors
    ? (showAll ? 'Hide catalogue priors' : 'Show catalogue priors')
    : (showAll ? 'Show the top six' : 'Show all ' + chartRows.length + ' hypotheses');
  byId('bars').style.setProperty('--threshold', (threshold * 100) + '%');
  byId('bars').replaceChildren(...chartRows.slice(0, showAll ? undefined : 6).map(([hypothesis, value], index) => {
    const row = element('div', 'meter-row' + (index === 0 ? ' leader' : ''));
    row.setAttribute('role', 'listitem');
    const label = element('div', 'meter-label');
    label.append(element('span', '', humanize(hypothesis)), element('strong', '', percent(value)));
    label.title = hypothesis + ': ' + value;
    const track = element('div', 'track'); track.setAttribute('aria-hidden', 'true');
    const fill = element('div', 'fill'); fill.style.width = (value * 100) + '%';
    track.append(fill); row.append(label, track);
    return row;
  }));
  byId('threshold-key').hidden = !chartRows.length || priors;
  byId('threshold-text').textContent = 'Confidence needed for a verdict: ' + Math.round(threshold * 100) + '%';
}

function updateChart(data) {
  const priors = Boolean(data.hypotheses && !Object.keys(data.posterior || {}).length);
  let rows = Object.entries(data.posterior || {});
  let source = data.source === 'daemon_incident' ? 'Watchdog incident' : 'Latest investigation';
  const configured = Number(data.stopping?.confidence_threshold);
  if (configured > 0 && configured <= 1) threshold = configured;
  if (!rows.length && data.hypotheses) {
    rows = data.hypotheses.map(item => [item.id, item.prior]);
  } else if (!rows.length && data.steps?.length) {
    const leader = data.steps.at(-1).leader_after;
    if (leader) rows = [[leader.hypothesis, leader.posterior]];
  }
  chartRows = rows.filter(([name, prob]) =>
    name && Number.isFinite(prob) && prob >= 0 && prob <= 1).sort((a, b) => b[1] - a[1]);
  const verdict = byId('verdict');
  const title = byId('verdict-title');
  const leader = chartRows[0];
  if (priors) {
    byId('chart-title').textContent = 'Catalogue priors';
    verdict.dataset.tone = 'none';
    title.textContent = 'No investigation yet';
    byId('chart-note').textContent = 'Run an investigation to rank the causes with live evidence.';
  } else {
    const decision = String(data.decision || '').toUpperCase();
    const when = data.incident_at ? ', ' + new Date(data.incident_at).toLocaleString() : '';
    byId('chart-title').textContent = source + when;
    if (decision === 'HEALTHY') {
      verdict.dataset.tone = 'healthy'; title.textContent = 'Healthy';
    } else if (decision === 'DIAGNOSED') {
      verdict.dataset.tone = 'diagnosed'; title.textContent = humanize(data.diagnosed_hypothesis || leader?.[0] || 'Diagnosed');
    } else if (decision === 'ABSTAIN') {
      verdict.dataset.tone = 'abstain'; title.textContent = 'Not enough evidence';
    } else {
      verdict.dataset.tone = 'none'; title.textContent = leader ? humanize(leader[0]) : 'No result';
    }
    byId('chart-note').textContent = !leader ? 'No probabilities in the latest result.'
      : decision === 'ABSTAIN'
        ? 'The leading cause, ' + humanize(leader[0]) + ', reached ' + percent(leader[1]) + ', below the ' + Math.round(threshold * 100) + '% needed.'
        : humanize(leader[0]) + ' at ' + percent(leader[1]) + '.';
  }
  lab.verdict = priors || !leader ? null : {
    decision: String(data.decision || '').toUpperCase(),
    leader,
    incident_at: data.incident_at || null,
    source: data.source || null,
  };
  renderBars();
  refreshWelcome();
}

async function refreshIncident() {
  // This session's investigation first, then a watchdog incident, then the catalogue priors.
  let result = await request('/api/tools/get_investigation', {});
  if (!result.ok) result = await request('/api/incidents/latest');
  if (!result.ok) result = await request('/api/tools/explain_hypothesis', {});
  if (!result.ok) throw new Error(result.error);
  updateChart(result.data);
  return result.data;
}

// ---------- Quick actions ----------
async function quickAction(button, action) {
  button.disabled = true;
  byId('action-note').textContent = 'Working…';
  try { byId('action-note').textContent = await action(); }
  catch (error) { byId('action-note').textContent = error.message; }
  finally { button.disabled = false; }
}
let activeRun = null;
let runMax = 8;
function renderRun(status) {
  const events = status.events || [];
  const sig = status.state + ':' + events.length;
  if (byId('run-block').dataset.sig === sig) return;
  byId('run-block').dataset.sig = sig;
  const probes = new Map();
  for (const event of events) {
    if (event.phase === 'probe_started') {
      probes.set(event.test_id, { label: 'Probe ' + humanize(event.test_id), tone: 'running' });
    } else if (event.phase === 'probe_finished') {
      probes.set(event.test_id, {
        label: 'Probe ' + humanize(event.test_id) + ': ' + (event.outcome || event.status || 'done'),
        tone: 'done',
      });
    } else if (event.phase === 'probe_failed') {
      probes.set(event.test_id, { label: 'Probe ' + humanize(event.test_id) + ': failed', tone: 'bad' });
    }
  }
  const steps = [...probes.values()];
  const data = status.result && status.result.data;
  if (status.state === 'done' && data) {
    const label = data.decision === 'HEALTHY' ? 'healthy'
      : data.diagnosed_hypothesis ? humanize(data.diagnosed_hypothesis) : String(data.decision || 'done').toLowerCase();
    steps.push({ label: 'Verdict: ' + label, tone: 'done' });
  } else if (status.state === 'error') {
    steps.push({ label: status.error || (status.result && status.result.error) || 'Investigation failed', tone: 'bad' });
  }
  const ratio = status.state === 'running' ? Math.min(probes.size / runMax, 1) : 1;
  byId('run-fill').style.width = Math.round(ratio * 100) + '%';
  byId('run-status').textContent = status.state === 'running'
    ? 'Running · ' + probes.size + ' of up to ' + runMax + ' probes'
    : status.state === 'done' ? 'Finished' : 'Failed';
  byId('run-steps').replaceChildren(...steps.map(step => {
    const item = element('li', 'run-step ' + step.tone);
    item.append(element('i'), element('span', '', step.label));
    return item;
  }));
}
async function runInvestigation() {
  if (activeRun) return 'An investigation is already running.';
  const started = await request('/api/investigations', {});
  if (!started.run_id) throw new Error(started.error || 'Could not start the investigation.');
  activeRun = started.run_id;
  runMax = Number(started.max_attempts) || 8;
  byId('run-block').hidden = false;
  byId('run-block').dataset.sig = '';
  byId('run-fill').style.width = '0';
  byId('run-status').textContent = 'Starting…';
  byId('run-steps').replaceChildren();
  try {
    let status;
    for (;;) {
      status = await request('/api/investigations/' + activeRun);
      renderRun(status);
      if (status.state !== 'running') break;
      await new Promise(resolve => setTimeout(resolve, 600));
    }
    if (status.state === 'done' && status.result && status.result.ok) {
      updateChart(status.result.data);
      void refreshStatus();
      const data = status.result.data || {};
      const label = data.decision === 'HEALTHY' ? 'healthy'
        : data.diagnosed_hypothesis ? humanize(data.diagnosed_hypothesis) : String(data.decision || 'done').toLowerCase();
      return 'Investigation finished: ' + label + '.';
    }
    throw new Error(status.error || (status.result && status.result.error) || 'The investigation failed.');
  } finally {
    activeRun = null;
  }
}
byId('investigate').addEventListener('click', event => quickAction(event.currentTarget, runInvestigation));
byId('probe').addEventListener('click', event => quickAction(event.currentTarget, async () => {
  const probe = (adapter && adapter.default_probe) || (await loadAdapter()).default_probe;
  const result = await request('/api/tools/run_probe', { probe_name: probe });
  if (!result.ok) throw new Error(result.error);
  const observation = result.data.observation || {};
  return humanize(probe) + ': ' + (observation.observed_outcome || observation.execution_status || 'unavailable') + '.';
}));
byId('incident').addEventListener('click', event => quickAction(event.currentTarget, async () => {
  const data = await refreshIncident();
  void refreshStatus();
  return data.hypotheses ? 'No investigation yet; showing the catalogue priors.' : 'Latest result loaded.';
}));
byId('show-more').addEventListener('click', () => { showAll = !showAll; renderBars(); });

