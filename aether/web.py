"""The page ``aether serve`` shows a browser at ``/``. No Qt.

The page holds no data: it asks for the token, keeps it in that browser, and reads the same JSON routes as any
other client. Everything it shows is set as text, never as HTML."""
from __future__ import annotations

import base64
import hashlib

from aether.config.palettes import DEFAULT_PALETTE, flat_palettes
from aether.theme.derive import derive_palette_tokens

STYLE = """
body{margin:0;padding:12px;background:var(--bg);color:var(--fg);font:16px/1.4 system-ui,sans-serif}
header,form{display:flex;gap:8px;flex-wrap:wrap;align-items:center;max-width:40em;margin:0 auto 12px}
h1{font-size:1.2em;margin:0;flex:1}
h2{font-size:1em;margin:0 0 6px;color:var(--accent)}
section{background:var(--panel);border:1px solid var(--border);border-radius:12px;padding:12px;
max-width:40em;margin:0 auto 12px}
p{margin:2px 0;overflow-wrap:anywhere}
.bad{color:var(--bad)}
input,button{font:inherit;color:var(--fg);background:var(--panel);border:1px solid var(--border);
border-radius:8px;padding:6px 10px}
input{flex:1;min-width:0}
[hidden]{display:none}
"""

SCRIPT = """
'use strict';
const KEY = 'aether-token';
const by = (id) => document.getElementById(id);
const when = (s) => new Date(s * 1000).toLocaleString();
const card = {
  fleet: ['Fleet', (d) => Object.entries(d.hosts).sort().flatMap(([name, h]) => [
    `${name} (${h.kind}, ${h.arch})`,
    h.snapshot ? `\\u00a0\\u00a0${h.snapshot.total} items, ${h.snapshot.mcp_servers} MCP, snapshot ` +
      h.snapshot.generated.slice(0, 10) : '\\u00a0\\u00a0no inventory snapshot'])],
  skills: ['Skills', (d) => [`${d.total} total, ${d.verified_clean} clean`,
    `audit: ${d.audit_totals.ERROR} err, ${d.audit_totals.HIGH} high, ${d.audit_totals.MED} med`]],
  skillsets: ['Skill sets', (d) => d.sets.flatMap((g) => [g.name, '\\u00a0\\u00a0' + Object.entries(g.summary)
    .filter(([, s]) => s.total)
    .map(([place, s]) => `${place} ${s.present}/${s.total}${s.differs ? '*' : ''}`).join(', ')])],
  repos: ['Repos', (d) => {
    const loud = d.repos.flatMap((r) => {
      const words = [r.error, r.dirty && `${r.dirty} uncommitted`, r.ahead && `${r.ahead} to push`,
        r.behind && `${r.behind} behind`].filter(Boolean);
      return words.length ? [`${r.path} (${r.branch}): ${words.join(', ')}`] : [];
    });
    return [...loud, `${d.repos.length} repositories, ${d.repos.length - loud.length} with nothing to do`];
  }],
  activity: ['Activity', (d) => [...d.events.map((e) => `${when(e.when)} ${e.source}: ${e.text}`), ...d.notes]],
  checkpoints: ['Checkpoints', (d) => d.rows.map((r) => `${r.repo || r.kind}: ${r.name} (${r.date}, ${r.state})`)],
};

function fill(name, lines, bad) {
  const box = by(name);
  box.replaceChildren();
  for (const [tag, text] of [['h2', card[name][0]], ...lines.map((l) => ['p', l])]) {
    const el = document.createElement(tag);
    el.textContent = text;
    if (bad && tag === 'p') el.className = 'bad';
    box.append(el);
  }
}

function signIn(message) {
  localStorage.removeItem(KEY);
  by('login').hidden = false;
  by('cards').hidden = true;
  by('note').textContent = message || '';
}

async function load(name) {
  try {
    const answer = await fetch('/api/aether/' + name,
      { headers: { Authorization: 'Bearer ' + localStorage.getItem(KEY) } });
    if (answer.status === 401) return signIn('That token was not accepted.');
    const body = await answer.json();
    if (!body.ok) return fill(name, ['unavailable: ' + body.error], true);
    const lines = card[name][1](body.data);
    fill(name, lines.length ? lines : ['nothing to show']);
  } catch (error) {
    fill(name, ['unavailable: ' + error.message], true);
  }
}

function refresh() {
  if (!localStorage.getItem(KEY)) return;
  by('login').hidden = true;
  by('cards').hidden = false;
  by('note').textContent = '';
  Object.keys(card).forEach(load);
}

for (const name of Object.keys(card)) {
  const box = document.createElement('section');
  box.id = name;
  by('cards').append(box);
  fill(name, ['loading']);
}
by('login').addEventListener('submit', (event) => {
  event.preventDefault();
  localStorage.setItem(KEY, by('token').value.trim());
  by('token').value = '';
  refresh();
});
by('refresh').addEventListener('click', refresh);
by('forget').addEventListener('click', () => signIn('Token removed from this browser.'));
setInterval(() => { if (!document.hidden) refresh(); }, 60000);
if (localStorage.getItem(KEY)) refresh(); else signIn();
"""


def _colours(palette: str) -> str:
    c = flat_palettes()[palette]
    accent = derive_palette_tokens(c)
    names = {"fg": c[0], "border": c[3], "panel": c[5], "bg": c[6], "accent": accent["accent_amber"],
             "bad": accent["accent_crimson"]}
    return ":root{" + ";".join(f"--{k}:{v}" for k, v in names.items()) + "}"


def _hash(text: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(text.encode()).digest()).decode() + "'"


def page(palette: str = DEFAULT_PALETTE) -> tuple[bytes, str]:
    """The HTML and the Content-Security-Policy that allows exactly its own style and script."""
    style = _colours(palette) + STYLE
    html = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Aether</title><style>{style}</style></head><body>"
        '<header><h1>Aether</h1><button id="refresh">Refresh</button><button id="forget">Forget token</button>'
        "</header>"
        '<form id="login" hidden><input id="token" type="password" autocomplete="off" required '
        'placeholder="Server token" aria-label="Server token"><button>Open</button></form>'
        '<header><p id="note" role="status"></p></header>'
        f'<main id="cards" hidden></main><script>{SCRIPT}</script></body></html>'
    )
    policy = (f"default-src 'none'; style-src {_hash(style)}; script-src {_hash(SCRIPT)}; connect-src 'self'; "
              "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
    return html.encode(), policy
