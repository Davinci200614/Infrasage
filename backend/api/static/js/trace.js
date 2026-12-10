// Classic script: shares top-level names with the other console scripts, loaded in order.
// ---------- Investigation trace and verdict card ----------
const STAGES = ['Gather', 'Diagnose', 'Check', 'Refine', 'Validate'];
const LAYERS = {
  evidence: ['Evidence', 'reads facts: services, logs, events, config'],
  inference: ['Inference', 'runs probes and the Bayesian engine, then checks the result'],
  sandbox_action: ['Sandbox action', 'writes only to a disposable sandbox copy'],
};
let toolkit = null;
const fmtMs = ms => !Number.isFinite(ms) ? '' : ms < 1000 ? ms + ' ms' : (ms / 1000).toFixed(ms < 10000 ? 1 : 0) + ' s';

function stageOf(step) {
  if (step.name === 'validate_in_twin') return 4;
  if (step.name === 'run_investigation') return /^Resume/.test(step.label || '') ? 3 : 1;
  if (step.name === 'run_probe') return 1;
  if (step.layer === 'evidence') return 0;
  return 2;
}
function stepsFromEvents(events) {
  const steps = [];
  for (const event of events || []) {
    if (event.phase === 'note') steps.push({ note: event.text });
    else if (event.phase === 'tool_started') {
      steps.push({ name: event.tool, layer: event.layer, label: event.label || humanize(event.tool), running: true });
    } else if (event.phase === 'tool_finished') {
      const open = [...steps].reverse().find(step => step.name === event.tool && step.running);
      const target = open || {}; if (!open) steps.push(target);
      Object.assign(target, { name: event.tool, layer: event.layer, label: event.label || humanize(event.tool),
                              running: false, ok: event.ok, summary: event.summary, duration_ms: event.duration_ms,
                              leader: event.leader || null });
    }
  }
  return steps;
}
function stepsFromCalls(calls) {
  // Chats saved before step labels existed still render, with the tool name as the label.
  return (calls || []).map(call => ({ ...call, label: call.label || humanize(call.name), running: false }));
}
function stageStrip(steps, live) {
  const list = element('ol', 'stages');
  list.setAttribute('aria-label', 'Investigation loop');
  const touched = new Set(steps.filter(step => step.name).map(stageOf));
  const running = [...steps].reverse().find(step => step.running);
  const active = running ? stageOf(running) : live ? null : -1;
  STAGES.forEach((name, index) => {
    const item = element('li', index === active ? 'active' : touched.has(index) ? 'done' : '', name);
    if (index === active) item.setAttribute('aria-current', 'step');
    list.append(item);
  });
  return list;
}
function traceList(steps) {
  const list = element('ol', 'trace');
  list.style.setProperty('--threshold', (threshold * 100) + '%');
  for (const step of steps) {
    if (step.note) {
      const row = element('li', 'step note');
      const line = element('p', 'note-line');
      line.append(element('b', '', 'Agent: '), document.createTextNode(step.note));
      row.append(element('span', 'step-node'), line);
      list.append(row);
      continue;
    }
    const tone = step.running ? 'running' : step.ok === false ? 'bad' : 'done';
    const row = element('li', 'step ' + tone);
    row.dataset.layer = step.layer || 'inference';
    const node = element('span', 'step-node'); node.setAttribute('aria-hidden', 'true');
    row.append(node, element('span', 'step-label', step.label),
               element('span', 'step-time', step.running ? 'running' : fmtMs(step.duration_ms)));
    if (step.summary || step.running) row.append(element('span', 'step-summary', step.running ? 'Working…' : step.summary));
    const value = step.leader && typeof step.leader.posterior === 'number' ? step.leader.posterior : NaN;
    if (Number.isFinite(value) && value >= 0 && value <= 1) {
      const bar = element('span', 'step-bar'); bar.setAttribute('aria-hidden', 'true');
      const fill = element('i'); fill.style.width = (value * 100) + '%';
      bar.append(fill); row.append(bar);
    }
    if (step.arguments && Object.keys(step.arguments).length) {
      const details = element('details');
      details.append(element('summary', '', 'Arguments'), element('pre', '', JSON.stringify(step.arguments, null, 2)));
      row.append(details);
    }
    list.append(row);
  }
  return list;
}
function layerLegend(steps) {
  const used = [...new Set(steps.filter(step => step.layer).map(step => step.layer))];
  const row = element('div', 'legend-row');
  for (const layer of used) {
    const item = element('span'); const dot = element('i', layer); dot.setAttribute('aria-hidden', 'true');
    item.append(dot, document.createTextNode((LAYERS[layer] || [humanize(layer)])[0]));
    row.append(item);
  }
  return row;
}

const unknownCauses = () => new Set((adapter && adapter.unknown_hypotheses) || ['other_unknown']);
function caseView(rounds) {
  const done = (rounds || []).filter(round => round.ok && round.decision && round.top_beliefs?.length);
  if (!done.length) return null;
  const last = done.at(-1);
  const [leader, runner] = last.top_beliefs;
  const decision = String(last.decision).toUpperCase();
  const unknown = unknownCauses().has(leader.hypothesis);
  const tone = decision === 'HEALTHY' ? 'healthy' : decision === 'DIAGNOSED' ? 'diagnosed' : unknown ? 'unknown' : 'abstain';
  const badge = { healthy: 'Healthy', diagnosed: 'Diagnosed', unknown: 'Unknown cause', abstain: 'Not confirmed' }[tone];
  const title = tone === 'healthy' ? 'No fault found'
    : tone === 'diagnosed' ? humanize(leader.hypothesis)
    : tone === 'unknown' ? 'No catalogued cause fits the evidence'
    : 'Leading suspect: ' + humanize(leader.hypothesis);
  const validation = [...done].reverse().map(round => round.validation).find(Boolean) || null;
  return { tone, badge, title, leader, runner, decision, rounds: done, validation };
}
function caseCard(rounds) {
  const view = caseView(rounds);
  if (!view) return null;
  const card = element('section', 'case');
  card.dataset.tone = view.tone;
  card.setAttribute('aria-label', 'Engine verdict');
  const head = element('div', 'case-head');
  head.append(element('span', 'badge', view.badge), element('p', 'case-title', view.title));
  card.append(head);
  const meter = element('div', 'case-meter');
  const track = element('div', 'track'); track.setAttribute('aria-hidden', 'true');
  track.style.setProperty('--threshold', (threshold * 100) + '%');
  const fill = element('div', 'fill'); fill.style.width = (view.leader.posterior * 100) + '%';
  track.append(fill);
  const value = element('strong', '', percent(view.leader.posterior));
  value.title = view.leader.hypothesis + ' = ' + view.leader.posterior;
  meter.append(track, value);
  card.append(meter);
  card.append(element('p', 'case-note', 'Posterior of ' + humanize(view.leader.hypothesis) + ' from the engine; ' +
    Math.round(threshold * 100) + '% is needed for a verdict.' +
    (view.runner ? ' Runner-up: ' + humanize(view.runner.hypothesis) + ', ' + percent(view.runner.posterior) + '.' : '')));
  const path = element('ol', 'path');
  path.setAttribute('aria-label', 'Decision path');
  const said = { HEALTHY: 'healthy', DIAGNOSED: 'diagnosed', ABSTAIN: 'not confirmed' };
  view.rounds.forEach((round, index) => {
    const top = round.top_beliefs[0];
    const item = element('li');
    item.title = top.hypothesis + ' = ' + top.posterior;
    item.append(document.createTextNode('Round ' + (index + 1) + ': ' +
      (said[String(round.decision).toUpperCase()] || String(round.decision).toLowerCase()) + ' '),
      element('b', '', percent(top.posterior)));
    path.append(item);
    const action = round.assessment && round.assessment.recommended_action;
    if (action) path.append(element('li', '', 'check says ' + action));
  });
  if (view.validation) {
    const label = view.validation.ok ? 'sandbox ' + (view.validation.interpretation || 'done') : 'sandbox failed';
    path.append(element('li', 'sandbox', label));
  }
  card.append(path);
  return card;
}

function reportMarkdown(message) {
  const view = caseView(message.rounds);
  const lines = ['# InfraSage investigation report', '', 'Generated ' + new Date(message.at || Date.now()).toLocaleString() + '.', ''];
  if (message.question) lines.push('**Question:** ' + message.question, '');
  if (view) {
    lines.push('## Engine verdict', '', '- State: ' + view.badge, '- Leader: ' + view.leader.hypothesis + ' ' + view.leader.posterior);
    if (view.runner) lines.push('- Runner-up: ' + view.runner.hypothesis + ' ' + view.runner.posterior);
    lines.push('- Threshold: ' + threshold);
    if (view.validation) lines.push('- Sandbox validation: ' + (view.validation.interpretation || 'failed'));
    lines.push('');
  }
  lines.push('## Answer', '', message.content || '', '');
  const steps = stepsFromCalls(message.calls);
  if (steps.length) {
    lines.push('## Steps', '', '| # | Step | Layer | Result | Time |', '| --- | --- | --- | --- | --- |');
    steps.forEach((step, index) => lines.push('| ' + (index + 1) + ' | ' + step.label.replaceAll('|', '\\|') + ' | ' +
      (step.layer || '') + ' | ' + String(step.summary || (step.ok ? 'done' : 'failed')).replaceAll('|', '\\|') + ' | ' + fmtMs(step.duration_ms) + ' |'));
    lines.push('');
  }
  lines.push('Probabilities come from the Bayesian engine. Sandbox validation never changes them.');
  return lines.join('\n');
}
function messageAction(label, iconName, handler) {
  const button = element('button', 'text-button'); button.type = 'button';
  button.append(icon(iconName, 14), element('span', '', label));
  button.addEventListener('click', async () => {
    try { button.lastChild.textContent = await handler(); }
    catch { button.lastChild.textContent = label + ' failed'; }
    setTimeout(() => { button.lastChild.textContent = label; }, 1600);
  });
  return button;
}

function messageNode(message) {
  if (message.role === 'user') {
    const entry = element('article', 'message user');
    entry.append(element('div', 'content', message.content));
    return entry;
  }
  const entry = element('article', 'message assistant');
  const mark = element('div', 'avatar-assistant'); mark.append(icon('mark', 18));
  const body = element('div', 'content');
  if (message.notice) {
    const notice = element('div', 'notice' + (message.error ? ' error' : ''), message.notice);
    body.append(notice);
  }
  const card = caseCard(message.rounds);
  if (card) body.append(card);
  body.append(markdown(message.content));
  const steps = stepsFromCalls(message.calls);
  if (steps.length) {
    const worked = element('details', 'worked');
    worked.open = prefs.trace === 'open';
    const summary = element('summary');
    const total = steps.reduce((sum, step) => sum + (Number(step.duration_ms) || 0), 0);
    const failed = steps.filter(step => step.ok === false).length;
    summary.append(icon('chevron', 14), element('span', '', 'How I worked it out: ' + steps.length +
      (steps.length === 1 ? ' step' : ' steps') + (failed ? ', ' + failed + ' failed' : '')),
      element('em', '', total ? fmtMs(total) : ''));
    const inner = element('div', 'worked-body');
    inner.append(layerLegend(steps), stageStrip(steps, false), traceList(steps));
    worked.append(summary, inner);
    body.append(worked);
  }
  if (message.context) {
    const details = element('details', 'tool-calls context-call');
    const summary = element('summary');
    summary.append(icon('chevron', 14), element('span', '', 'Context: lab snapshot'));
    details.append(summary, element('pre', '', message.context));
    body.append(details);
  }
  const tools = element('div', 'message-tools');
  tools.append(messageAction('Copy', 'copy', async () => {
    await navigator.clipboard.writeText(message.content); return 'Copied';
  }));
  if (!message.error) {
    tools.append(messageAction('Copy report', 'copy', async () => {
      await navigator.clipboard.writeText(reportMarkdown(message)); return 'Report copied';
    }));
    tools.append(messageAction('Download report', 'download', async () => {
      const blob = new Blob([reportMarkdown(message)], { type: 'text/markdown' });
      const link = element('a'); link.href = URL.createObjectURL(blob);
      link.download = 'infrasage-report-' + new Date(message.at || Date.now()).toISOString().slice(0, 19).replaceAll(':', '') + '.md';
      document.body.append(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      return 'Downloaded';
    }));
  }
  body.append(tools);
  entry.setAttribute('aria-label', 'InfraSage reply');
  entry.append(mark, body);
  return entry;
}

function renderThread() {
  const chat = activeChat();
  byId('export-chat').disabled = !chat || !chat.messages.length;
  const inner = byId('thread-inner');
  const empty = !chat || !chat.messages.length;
  byId('chat-title').textContent = empty ? 'InfraSage' : chat.title;
  if (empty) {
    inner.replaceChildren(renderWelcome());
    inner.dataset.welcomeSig = welcomeSignature();
  } else {
    inner.replaceChildren(...chat.messages.map(messageNode));
    delete inner.dataset.welcomeSig;
  }
  const thread = byId('thread');
  thread.scrollTop = empty ? 0 : thread.scrollHeight;
}
function renderAll() { renderHistory(); renderThread(); }

