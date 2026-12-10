// Classic script: shares top-level names with the other console scripts, loaded in order.
// ---------- Sending ----------
function pendingNode() {
  const entry = element('article', 'message assistant');
  const mark = element('div', 'avatar-assistant'); mark.append(icon('mark', 18));
  const body = element('div', 'content live-trace');
  const status = element('div', 'pending');
  const dots = element('span', 'pulse'); dots.append(element('i'), element('i'), element('i'));
  const label = element('span', '', 'Reading the question');
  status.append(dots, label);
  const strip = element('div'); const trace = element('div');
  body.append(status, strip, trace);
  entry.append(mark, body);
  const started = Date.now();
  let stepCount = 0;
  const tick = () => {
    const seconds = Math.round((Date.now() - started) / 1000);
    label.textContent = (stepCount ? 'Working: ' + stepCount + (stepCount === 1 ? ' step' : ' steps') : 'Reading the question') +
      (seconds >= 2 ? ', ' + seconds + ' s' : '');
  };
  const timer = setInterval(tick, 1000);
  const render = events => {
    const steps = stepsFromEvents(events);
    stepCount = steps.filter(step => step.name).length;
    tick();
    if (!steps.length) return;
    strip.replaceChildren(stageStrip(steps, true));
    trace.replaceChildren(traceList(steps));
  };
  return { entry, render, stop: () => clearInterval(timer) };
}

function setSending(value) {
  sending = value;
  byId('send').disabled = value;
  byId('new-chat').disabled = value;
}

async function send(text) {
  const message = (text || '').trim();
  if (!message || sending) return;
  const chat = activeChat() || startChat();
  if (!chat.messages.length) chat.title = message.length > 48 ? message.slice(0, 47) + '…' : message;
  chat.messages.push({ role: 'user', content: message });
  saveChats(); renderAll();
  setSending(true);
  const pending = pendingNode();
  byId('thread-inner').append(pending.entry);
  byId('thread').scrollTop = byId('thread').scrollHeight;
  try {
    const started = await request('/api/chat/runs', { message, history: chat.history || [], detail: prefs.detail });
    let response;
    let seen = -1;
    for (;;) {
      await new Promise(resolve => setTimeout(resolve, 400));
      const state = await request('/api/chat/runs/' + started.run_id);
      if ((state.events || []).length !== seen) {
        seen = (state.events || []).length;
        pending.render(state.events);
        byId('thread').scrollTop = byId('thread').scrollHeight;
      }
      if (state.state === 'running') continue;
      if (state.state === 'error') throw new Error(state.error || 'The chat run failed.');
      response = state.result;
      break;
    }
    if (!response) throw new Error('The chat run returned no result.');
    chat.history = response.history;
    // Keep only what the trace and the report need: the browser stores every chat.
    const calls = (response.tool_calls || []).map(call => ({
      name: call.name, arguments: call.arguments, ok: call.ok, label: call.label, summary: call.summary,
      layer: call.layer, duration_ms: call.duration_ms,
      leader: call.name === 'run_investigation' ? (call.result?.data?.top_beliefs || [])[0] || null : null,
    }));
    const reply = { role: 'assistant', content: response.reply, calls, rounds: response.rounds || [],
                    question: message, at: new Date().toISOString() };
    if (response.context) reply.context = response.context;
    if (response.mode === 'offline_fallback') {
      reply.notice = 'Answered by offline commands' + (response.fallback_reason ? ': ' + response.fallback_reason + '.' : '.');
      updateMode(response.mode, null, response.fallback_reason);
    } else {
      void refreshHealth();
    }
    chat.messages.push(reply);
    if (calls.some(call => call.ok && call.name === 'run_investigation')) {
      refreshIncident().catch(error => { byId('chart-note').textContent = error.message; });
    }
    if (calls.some(call => call.name === 'list_services')) void refreshStatus();
  } catch (error) {
    chat.messages.push({ role: 'assistant', error: true, content: 'Start the console with `./infrasage.sh serve`, then send the message again.',
                         notice: 'The console could not reach InfraSage. ' + error.message });
  } finally {
    pending.stop();
    setSending(false);
    saveChats(); renderAll();
    byId('message').focus();
  }
}

const input = byId('message');
function autosize() { input.style.height = 'auto'; input.style.height = Math.min(input.scrollHeight, 220) + 'px'; }
input.addEventListener('input', autosize);
input.addEventListener('keydown', event => {
  const modifier = event.ctrlKey || event.metaKey;
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing && (prefs.send === 'ctrl-enter' ? modifier : !modifier)) {
    event.preventDefault();
    byId('composer').requestSubmit();
  }
});
byId('composer').addEventListener('submit', event => {
  event.preventDefault();
  if (sending) return;
  const message = input.value.trim();
  if (!message) return;
  input.value = ''; autosize();
  void send(message);
});
byId('new-chat').addEventListener('click', () => {
  if (sending) return;
  const empty = chats.find(chat => !chat.messages.length);
  activeId = empty ? empty.id : startChat().id;
  renderAll(); closeDrawers(); input.focus();
});

