// Classic script: shares top-level names with the other console scripts, loaded in order.
const byId = id => document.getElementById(id);
const STORE_KEY = 'infrasage.chats.v1';
const MAX_CHATS = 30;
let chats = [];
let activeId = null;
let chartRows = [];
let threshold = 0.8;
let showAll = false;
let sending = false;
let checkingStatus = false;
let health = null;
let lab = { services: {}, statusError: null, checkedAt: null, verdict: null, incidents: null };
let modelMode = { mode: null, model: null };

// ---------- Small helpers ----------
function element(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}
function icon(name, size = 16) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('width', size); svg.setAttribute('height', size); svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  use.setAttribute('href', '#i-' + name);
  svg.append(use);
  return svg;
}
const humanize = id => String(id).replaceAll('_', ' ');
const percent = value => (value * 100).toFixed(1) + '%';

async function request(path, body, method) {
  const options = body === undefined ? {} : {
    method: method || 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body)
  };
  const response = await fetch(path, options);
  if (response.status === 401 && typeof askSignIn === 'function') { askSignIn(); throw new Error('Sign in to use the console.'); }
  if (!response.ok) throw new Error('The server answered ' + response.status + '.');
  return response.json();
}

// ---------- Markdown (DOM only: model and log text is never parsed as HTML) ----------
function inline(text) {
  const fragment = document.createDocumentFragment();
  const pattern = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\s\n][^*\n]*\*)|(\[[^\]\n]+\]\((https?:\/\/[^)\s]+)\))/g;
  let last = 0;
  for (const match of text.matchAll(pattern)) {
    if (match.index > last) fragment.append(text.slice(last, match.index));
    const token = match[0];
    if (match[1]) fragment.append(element('code', '', token.slice(1, -1)));
    else if (match[2]) { const strong = element('strong'); strong.append(inline(token.slice(2, -2))); fragment.append(strong); }
    else if (match[3]) { const em = element('em'); em.append(inline(token.slice(1, -1))); fragment.append(em); }
    else {
      const link = element('a', '', token.slice(1, token.indexOf('](')));
      link.href = match[5]; link.target = '_blank'; link.rel = 'noopener noreferrer';
      fragment.append(link);
    }
    last = match.index + token.length;
  }
  if (last < text.length) fragment.append(text.slice(last));
  return fragment;
}
function cells(line) {
  // Split on unescaped pipes only; "\|" stays inside the cell as a literal pipe.
  return line.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '').split(/(?<!\\)\|/)
    .map(cell => cell.trim().replaceAll('\\|', '|'));
}
function markdown(source) {
  const root = element('div', 'md');
  const lines = String(source || '').replace(/\r\n?/g, '\n').split('\n');
  let paragraph = [];
  const flush = () => {
    if (!paragraph.length) return;
    const p = element('p');
    paragraph.forEach((line, index) => { if (index) p.append(element('br')); p.append(inline(line)); });
    root.append(p); paragraph = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^\s*```/.test(line)) {
      flush();
      const body = [];
      while (++i < lines.length && !/^\s*```/.test(lines[i])) body.push(lines[i]);
      const pre = element('pre'); pre.append(element('code', '', body.join('\n'))); root.append(pre);
    } else if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1] || '')) {
      flush();
      const table = element('table'); const head = element('thead'); const headRow = element('tr');
      cells(line).forEach(cell => { const th = element('th'); th.append(inline(cell)); headRow.append(th); });
      head.append(headRow); table.append(head);
      const tbody = element('tbody'); i += 1;
      while (i + 1 < lines.length && /^\s*\|.*\|\s*$/.test(lines[i + 1])) {
        const row = element('tr');
        cells(lines[++i]).forEach(cell => { const td = element('td'); td.append(inline(cell)); row.append(td); });
        tbody.append(row);
      }
      table.append(tbody);
      const wrap = element('div', 'table-wrap'); wrap.append(table); root.append(wrap);
    } else if (/^#{1,6}\s+/.test(line)) {
      flush();
      const level = line.match(/^#+/)[0].length;
      const heading = element(level <= 2 ? 'h3' : 'h4'); heading.append(inline(line.replace(/^#+\s+/, '')));
      root.append(heading);
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      flush(); root.append(element('hr'));
    } else if (/^\s*[-*+]\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
      flush();
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const list = element(ordered ? 'ol' : 'ul');
      const marker = ordered ? /^\s*\d+[.)]\s+/ : /^\s*[-*+]\s+/;
      i -= 1;
      while (i + 1 < lines.length && marker.test(lines[i + 1])) {
        const item = element('li'); item.append(inline(lines[++i].replace(marker, ''))); list.append(item);
      }
      root.append(list);
    } else if (/^\s*>\s?/.test(line)) {
      flush();
      const quote = element('blockquote'); const quoted = [];
      i -= 1;
      while (i + 1 < lines.length && /^\s*>\s?/.test(lines[i + 1])) quoted.push(lines[++i].replace(/^\s*>\s?/, ''));
      quote.append(inline(quoted.join(' '))); root.append(quote);
    } else if (!line.trim()) {
      flush();
    } else {
      paragraph.push(line);
    }
  }
  flush();
  return root;
}

