/* Mímir panel. Vanilla JS, no build step.
 *
 *   Mimir.mount(element, {
 *     base: "/api/mimir",                 // API prefix
 *     headers: () => ({}),                // extra headers (Huginn passes its token here)
 *     writeMode: undefined,               // omit → the panel shows its own Write toggle
 *                                         // or pass () => bool to follow Huginn's read-only/write switch
 *     theme: undefined,                   // omit → the panel shows its own Theme setting (Auto/Dark/Light,
 *                                         // remembered in localStorage); or pass () => "auto"|"dark"|"light"
 *   })                                    // and call refreshTheme() when it changes
 *
 * File contents are untrusted (some were written by agents, one is literally named
 * "malicious-intent"). Everything from the API is inserted with textContent, never innerHTML.
 */
(function () {
  "use strict";

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "text") el.textContent = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false)
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    return el;
  }

  const TABS = [
    ["look", "Look first"], ["rules", "Rules"], ["memory", "Memory"], ["hooks", "Hooks"], ["settings", "Settings"],
    ["skill", "Skills"], ["catalog", "Catalog"], ["command", "Commands"], ["quarantine", "Quarantine"], ["history", "History"],
  ];

  function mount(root, opts) {
    opts = Object.assign({ base: "/api/mimir", headers: () => ({}) }, opts || {});
    const ownToggle = typeof opts.writeMode !== "function";
    let ownWrite = false;
    const writing = () => (ownToggle ? ownWrite : !!opts.writeMode());

    // Theme: "auto" follows the OS (tokens default to dark). Stored per browser; storage may be blocked.
    const THEMES = ["auto", "dark", "light"];
    const ownTheme = typeof opts.theme !== "function";
    let themePref = "auto";
    if (ownTheme) { try { const v = localStorage.getItem("mimir.theme"); if (THEMES.includes(v)) themePref = v; } catch (e) { /* ignore */ } }
    const theme = () => { const v = ownTheme ? themePref : opts.theme(); return THEMES.includes(v) ? v : "auto"; };
    function applyTheme() { if (theme() === "auto") delete shell.dataset.theme; else shell.dataset.theme = theme(); }

    const S = { scan: null, tab: "look", q: "", sel: null, quarantine: [], journal: [], catalog: null };

    // ------------------------------------------------------------- api
    async function api(path, body) {
      const hd = Object.assign({ "Content-Type": "application/json" }, opts.headers());
      if (body && body.dry_run === false) hd["X-Mimir-Write"] = "1";
      const r = await fetch(opts.base + path, { method: body ? "POST" : "GET", headers: hd, credentials: "same-origin",
        body: body ? JSON.stringify(body) : undefined });
      const ct = r.headers.get("content-type") || "";
      const data = ct.includes("json") ? await r.json() : await r.text();
      if (!r.ok) throw Object.assign(new Error((data && data.detail) || r.statusText), { status: r.status });
      return data;
    }

    // ------------------------------------------------------------- shell
    const top = h("header", { class: "mm-top" });
    const tabsEl = h("div", { class: "mm-tabs" });
    const search = h("input", { type: "search", placeholder: "Filter… (path, agent, program, text)" });
    const list = h("div", { class: "mm-list" });
    const main = h("section", { class: "mm-main" });
    const toastEl = h("div", { class: "mm-toast", role: "status", "aria-live": "polite" });
    const shell = h("div", { class: "mm" }, top,
      h("div", { class: "mm-body" }, h("nav", { class: "mm-side" }, tabsEl, h("div", { class: "mm-search" }, search), list), main),
      toastEl);
    root.replaceChildren(h("div", { class: "mm-wrap" }, shell));
    search.addEventListener("input", () => { S.q = search.value.toLowerCase(); renderList(); });

    let toastT;
    function toast(msg, bad) {
      toastEl.textContent = msg; toastEl.className = "mm-toast show" + (bad ? " bad" : "");
      clearTimeout(toastT); toastT = setTimeout(() => (toastEl.className = "mm-toast"), bad ? 6000 : 3000);
    }

    // Hold-to-confirm danger button: from a mouse, finger, Enter or Space the action runs only after a
    // HOLD_MS hold; releasing early, losing focus or the button being replaced cancels it. A click with no
    // mouse or touch press behind it (detail 0: screen reader, voice control, switch access) runs the action:
    // it only opens a preview, and Write mode plus Apply still guard the real change. The ring is in mimir.css.
    const HOLD_MS = 800;
    function holdButton(label, title, action) {
      const NS = "http://www.w3.org/2000/svg";
      const ring = document.createElementNS(NS, "svg");
      ring.setAttribute("class", "mm-hold-ring"); ring.setAttribute("aria-hidden", "true");
      ring.setAttribute("viewBox", "0 0 100 40"); ring.setAttribute("preserveAspectRatio", "none");
      const rect = document.createElementNS(NS, "rect");
      for (const [k, v] of Object.entries({ x: 1, y: 1, width: 98, height: 38, rx: 8, pathLength: 100 })) rect.setAttribute(k, v);
      ring.append(rect);
      const btn = h("button", { type: "button", class: "mm-danger mm-hold", title: title + " Press and hold.",
        "aria-label": label + " (press and hold)" }, ring, label);
      let t = null, fired = false;
      const onHidden = () => { if (document.hidden) stop(); };
      const stop = () => {
        if (t) { clearTimeout(t); t = null; }
        delete btn.dataset.holding;
        window.removeEventListener("blur", stop);
        document.removeEventListener("visibilitychange", onHidden);
      };
      const start = () => {
        if (t) return;
        fired = false; btn.dataset.holding = "";
        window.addEventListener("blur", stop);
        document.addEventListener("visibilitychange", onHidden);
        t = setTimeout(() => {
          t = null; stop();
          if (!btn.isConnected || document.hidden) return;   // replaced by a rescan or tab hidden: don't act
          fired = true; action();
        }, HOLD_MS);
      };
      btn.addEventListener("pointerdown", (e) => { if (e.button === 0) { btn.setPointerCapture && btn.setPointerCapture(e.pointerId); start(); } });
      for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) btn.addEventListener(ev, stop);
      btn.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" && e.key !== " ") return;
        e.preventDefault();                       // every Enter/Space keydown, repeats too: no native clicks
        if (!e.repeat) start();
      });
      btn.addEventListener("keyup", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); stop(); } });
      btn.addEventListener("blur", stop);
      btn.addEventListener("contextmenu", (e) => e.preventDefault());
      btn.addEventListener("click", (e) => {
        e.preventDefault();
        if (fired) { fired = false; return; }            // the hold already ran the action
        if (e.detail === 0) { action(); return; }        // no mouse/touch press behind it: assistive tech
        toast("Press and hold to quarantine.");          // mouse or touch released early
      });
      return btn;
    }

    function renderTop() {
      // The top bar is rebuilt on every render; remember which control had focus so keyboard users keep their place.
      const was = top.contains(document.activeElement) ? document.activeElement.dataset.k : null;
      const s = S.scan;
      const run = (s && s.running_agents) || [];
      const kids = [h("span", { class: "mm-rune", text: "ᛗ" }), h("span", { class: "mm-title", text: "Mímir" }),
        h("span", { class: "mm-sub", text: s ? `agent rules, memory & hooks · ${s.host} · scanned ${s.scanned_at.slice(11)}` : "scanning…" })];
      if (run.length) kids.push(h("span", { class: "mm-chip warn", title: "Agents running now may edit the same files. Mímir will refuse to overwrite their changes (you'll get a conflict).",
        text: "running: " + run.map((r) => r.agent + (r.count > 1 ? "×" + r.count : "")).join(", ") }));
      kids.push(h("span", { class: "mm-spacer" }));
      kids.push(h("button", { "data-k": "rescan", onclick: () => load(true), text: "Rescan" }));
      kids.push(h("button", { "data-k": "report", onclick: openReport, text: "Audit report" }));
      if (ownTheme) {
        const label = { auto: "Auto", dark: "Dark", light: "Light" }[themePref];
        kids.push(h("button", { class: "mm-theme", "data-k": "theme", title: "Theme: Auto follows your system. Click to switch.",
          "aria-label": `Theme: ${label}. Click to switch.`, onclick: () => {
            themePref = THEMES[(THEMES.indexOf(themePref) + 1) % THEMES.length];
            try { localStorage.setItem("mimir.theme", themePref); } catch (e) { /* ignore */ }
            applyTheme(); renderTop();
          } }, "Theme: " + label));
      }
      if (ownToggle) {
        const cb = h("input", { type: "checkbox", "data-k": "write" }); cb.checked = ownWrite;
        cb.addEventListener("change", () => { ownWrite = cb.checked; shell.classList.toggle("writing", ownWrite); renderMain(); });
        kids.push(h("label", { class: "mm-write", title: "Off: everything is preview-only. On: Apply buttons work." }, cb, ownWrite ? "WRITE" : "Read-only"));
      }
      top.replaceChildren(...kids);
      shell.classList.toggle("writing", writing());
      if (was) { const again = top.querySelector(`[data-k="${was}"]`); if (again) again.focus(); }
    }

    // ------------------------------------------------------------- data
    function itemsOf(cat) { return (S.scan ? S.scan.items : []).filter((i) => i.cat === cat); }
    function count(tab) {
      if (!S.scan) return "";
      if (tab === "look") return S.scan.flags.length;
      if (tab === "hooks") return S.scan.hooks.length;
      if (tab === "quarantine") return S.quarantine.filter((q) => q.status === "off").length;
      if (tab === "history") return S.journal.length;
      if (tab === "rules") return itemsOf("rules").length + itemsOf("hookfile").length;
      if (tab === "catalog") return S.catalog ? S.catalog.total_sets : "";
      return itemsOf(tab).length;
    }
    function match(...fields) { return !S.q || fields.join(" ").toLowerCase().includes(S.q); }

    async function load(refresh) {
      try {
        const [scan, q, j, cat] = await Promise.all([
          api("/scan" + (refresh ? "?refresh=1" : "")),
          api("/quarantine"),
          api("/journal"),
          api("/catalog/status").catch(() => null),
        ]);
        S.scan = scan; S.quarantine = q.entries; S.journal = j.entries; S.catalog = cat;
        if (S.sel && S.sel.kind === "item" && !scan.items.some((i) => i.id === S.sel.id)) S.sel = null;
        renderTop(); renderTabs(); renderList(); renderMain();
        if (refresh) toast(`Rescanned in ${scan.seconds}s`);
      } catch (e) { toast(e.message, true); renderTop(); }
    }

    // ------------------------------------------------------------- side
    function renderTabs() {
      tabsEl.replaceChildren(...TABS.map(([k, label]) => h("button", { class: "mm-tab" + (S.tab === k ? " on" : ""), "aria-pressed": S.tab === k ? "true" : "false",
        onclick: () => { S.tab = k; renderTabs(); renderList(); } }, label, h("span", { class: "n", text: count(k) }))));
    }

    function fileRow(it) {
      const slash = it.path.lastIndexOf("/");
      const badges = [h("span", { class: "mm-badge", text: it.agent })];
      if (it.orders) badges.push(h("span", { class: "mm-badge o", title: "standing-order lines", text: `${it.orders} order${it.orders > 1 ? "s" : ""}` }));
      if (it.links.length > 1) badges.push(h("span", { class: "mm-badge", title: it.links.join("\n"), text: `⛓ ${it.links.length} paths` }));
      if (it.mode === "inspect") badges.push(h("span", { class: "mm-badge bad", text: "inspect only" }));
      else if (it.mode === "readonly") badges.push(h("span", { class: "mm-badge ro", text: it.broken ? "broken link" : "read-only" }));
      if (it.cat === "hookfile") badges.push(h("span", { class: "mm-badge o", text: "plugin code" }));
      const sel = S.sel && S.sel.kind === "item" && S.sel.id === it.id;
      return h("button", { class: "mm-row" + (sel ? " sel" : ""), onclick: () => select({ kind: "item", id: it.id }) },
        h("div", { class: "p" }, it.path.slice(0, slash + 1), h("b", { text: it.name && it.cat === "skill" ? it.name : it.path.slice(slash + 1) })),
        it.desc ? h("div", { class: "m", text: it.desc }) : null, h("div", { class: "m" }, badges));
    }

    function grouped(items, key, rowFn) {
      const out = []; let last = null;
      for (const it of items) {
        const g = key(it);
        if (g !== last) { out.push(h("div", { class: "mm-group", text: g })); last = g; }
        out.push(rowFn(it));
      }
      return out.length ? out : [h("div", { class: "mm-empty", text: S.q ? "Nothing matches the filter." : "Nothing here." })];
    }

    function scopeRank(s) { return s === "master rules" ? 0 : s.startsWith("global") ? 1 : s.startsWith("project") ? 3 : 2; }

    function renderList() {
      if (!S.scan) { list.replaceChildren(h("div", { class: "mm-empty", text: "Scanning…" })); return; }
      const t = S.tab;
      if (t === "look") {
        const fl = S.scan.flags.filter((f) => match(f.title, f.detail));
        const kids = fl.map((f) => h("button", { class: "mm-flag " + f.level, type: "button", onclick: () => openFlag(f) },
          h("div", { class: "t", text: f.title }), h("div", { class: "d", text: f.detail })));
        if (S.scan.secrets_skipped.length) kids.push(h("button", { class: "mm-flag info", type: "button", onclick: () => select({ kind: "secrets" }) },
          h("div", { class: "t", text: `${S.scan.secrets_skipped.length} secret files skipped` }),
          h("div", { class: "d", text: "Listed by name only. Mímir never opens them." })));
        list.replaceChildren(...(kids.length ? kids : [h("div", { class: "mm-empty", text: "Nothing flagged." })]));
        return;
      }
      if (t === "hooks") {
        const hs = S.scan.hooks.filter((x) => match(x.agent, x.event, x.program, x.command, x.scope, x.file, x.state));
        hs.sort((a, b) => a.agent.localeCompare(b.agent) || a.scope.localeCompare(b.scope));
        list.replaceChildren(...grouped(hs, (x) => `${x.agent} · ${x.scope}`, hookRow));
        return;
      }
      if (t === "quarantine") {
        const qs = S.quarantine.filter((q) => match(q.origin_display, q.kind, q.status, q.command || "", q.reason || ""));
        list.replaceChildren(...grouped(qs, (q) => (q.status === "off" ? "In quarantine / turned off" : "Restored"), (q) =>
          h("button", { class: "mm-row" + (S.sel && S.sel.qid === q.id ? " sel" : ""), onclick: () => select({ kind: "q", qid: q.id }) },
            h("div", { class: "p", text: q.kind === "hook" ? `hook · ${q.event || ""} · ${q.command || ""}` : q.origin_display }),
            h("div", { class: "m" }, h("span", { class: "mm-badge", text: q.kind }), h("span", { class: "mm-badge", text: q.ts }),
              q.kind === "hook" ? h("span", { class: "mm-badge", text: q.origin_display }) : null))));
        return;
      }
      if (t === "history") {
        const js = S.journal.filter((e) => match(e.op, e.path, e.hook || "", e.ts));
        list.replaceChildren(...grouped(js, (e) => e.ts.slice(0, 10), (e) =>
          h("button", { class: "mm-row" + (S.sel && S.sel.jid === e.id ? " sel" : ""), onclick: () => select({ kind: "j", jid: e.id }) },
            h("div", { class: "p" }, h("b", { text: e.op }), " ", e.path || ""),
            h("div", { class: "m" }, h("span", { class: "mm-badge", text: e.ts.slice(11) }), e.hook ? h("span", { class: "mm-badge", text: e.hook }) : null,
              e.undone_by ? h("span", { class: "mm-badge off", text: "undone" }) : null))));
        return;
      }
      if (t === "catalog") {
        if (!S.catalog || !S.catalog.vault) {
          list.replaceChildren(h("div", { class: "mm-empty", text: "No catalog vault found." }));
          return;
        }
        const rows = [
          h("button", { class: "mm-row" + (S.sel && S.sel.kind === "catalog_overview" ? " sel" : ""),
            onclick: () => select({ kind: "catalog_overview" }) },
            h("div", { class: "p" }, h("b", { text: "Arsenal Overview" })),
            h("div", { class: "m" }, h("span", { class: "mm-badge", text: `${S.catalog.total_catalog_skills} skills · ${S.catalog.total_sets} sets` }),
              h("span", { class: "mm-badge", text: `rip: ${S.catalog.total_rip_skills}` })))
        ];
        const sets = Object.values(S.catalog.sets).filter((s) => match(s.name, s.status, s.active_targets.join(" ")));
        sets.sort((a, b) => a.name.localeCompare(b.name));
        for (const s of sets) {
          const sel = S.sel && S.sel.kind === "catalog_set" && S.sel.topic === s.name;
          const statClass = s.status === "active" ? "" : s.status === "partial" ? "o" : "ro";
          rows.push(h("button", { class: "mm-row" + (sel ? " sel" : ""), onclick: () => select({ kind: "catalog_set", topic: s.name }) },
            h("div", { class: "p" }, h("b", { text: s.name })),
            h("div", { class: "m" },
              h("span", { class: "mm-badge", text: `${s.total_skills} skills` }),
              h("span", { class: `mm-badge ${statClass}`, text: s.status }),
              s.active_targets.length ? h("span", { class: "mm-badge", text: s.active_targets.join(", ") }) : null)));
        }
        list.replaceChildren(...(rows.length ? rows : [h("div", { class: "mm-empty", text: "Nothing matches the filter." })]));
        return;
      }
      let items = t === "rules" ? itemsOf("rules").concat(itemsOf("hookfile")) : itemsOf(t);
      items = items.filter((i) => match(i.path, i.agent, i.scope, i.name, i.desc, i.links.join(" ")));
      items.sort((a, b) => scopeRank(a.scope) - scopeRank(b.scope) || a.scope.localeCompare(b.scope) || a.path.localeCompare(b.path));
      list.replaceChildren(...grouped(items, (i) => i.scope, fileRow));
    }

    function hookRow(x) {
      const sel = S.sel && S.sel.kind === "hook" && S.sel.id === x.id;
      const st = x.state === "on" ? "on" : "off";
      return h("button", { class: "mm-row" + (sel ? " sel" : ""), onclick: () => select({ kind: "hook", id: x.id }) },
        h("div", { class: "mm-hookrow" }, h("span", { class: "mm-switch" + (st === "on" ? " on" : "") }),
          h("div", { class: "p" }, h("b", { text: x.program }), "  ", x.event + (x.matcher ? ` [${x.matcher}]` : ""))),
        h("div", { class: "m" }, h("span", { class: "mm-badge " + st, text: x.state }),
          x.toggle ? null : h("span", { class: "mm-badge ro", text: "read-only" }), h("span", { class: "mm-badge", text: x.file })));
    }

    function openFlag(f) {
      if (f.item) return select({ kind: "item", id: f.item });
      const m = f.title.match(/^(\S+) runs on \d+ hooks/);
      if (m) { S.tab = "hooks"; search.value = m[1]; S.q = m[1].toLowerCase(); renderTabs(); renderList(); return; }
      if (/memory files/.test(f.title)) { S.tab = "memory"; renderTabs(); renderList(); return; }
      if (/standing-order/.test(f.title)) { S.tab = "rules"; renderTabs(); renderList(); return; }
      select({ kind: "flag", flag: f });
    }

    // ------------------------------------------------------------- main
    let cur = null;      // what's open in the main pane
    function select(sel) { S.sel = sel; renderList(); openSel(); }

    async function openSel() {
      const sel = S.sel;
      cur = { sel };
      if (!sel) return renderMain();
      if (sel.kind === "item") {
        main.replaceChildren(h("div", { class: "mm-empty", text: "Loading…" }));
        try {
          const d = await api("/item/" + sel.id);
          if (S.sel !== sel) return;
          cur = { sel, data: d, text: d.text, plan: null };
        } catch (e) { cur = { sel, error: e.message }; }
      }
      if (sel.kind === "catalog_set") {
        main.replaceChildren(h("div", { class: "mm-empty", text: "Loading set…" }));
        try {
          const d = await api("/catalog/set/" + sel.topic);
          if (S.sel !== sel) return;
          cur = { sel, data: d, plan: null };
        } catch (e) { cur = { sel, error: e.message }; }
      }
      if (sel.kind === "catalog_overview") {
        cur = { sel, data: S.catalog, plan: null };
      }
      renderMain();
    }

    function kv(pairs) {
      return h("dl", { class: "mm-kv" }, pairs.filter((p) => p[1] !== undefined && p[1] !== null && p[1] !== "")
        .flatMap(([k, v]) => [h("dt", { text: k }), h("dd", {}, v)]));
    }

    function renderDiff(diff) {
      const box = h("div", { class: "mm-diff" });
      if (!diff) { box.append(h("div", { class: "f", text: "(no text changes)" })); return box; }
      for (const line of diff.split("\n")) {
        const c = line.startsWith("+++") || line.startsWith("---") ? "f" : line.startsWith("@@") ? "h" :
          line.startsWith("+") ? "a" : line.startsWith("-") ? "d" : "";
        box.append(h("div", { class: c, text: line || " " }));
      }
      return box;
    }

    function planBox(title, plan, apply) {
      const kids = [h("h4", { text: title })];
      for (const e of plan.errors || []) kids.push(h("div", { class: "mm-err", text: "✗ " + e }));
      for (const w of plan.warnings || []) kids.push(h("div", { class: "mm-warnline", text: "⚠ " + w }));
      if (plan.conflict) kids.push(h("div", { class: "mm-err", text: "✗ The file changed after you opened it. Reload before saving." }));
      if (plan.move) kids.push(kv([["move", plan.move + (plan.is_link ? "  (the link only; its target stays)" : plan.is_dir ? "  (whole folder)" : "")],
        ["to", plan.to], ["breaks", (plan.breaks_links || []).join(", ") || "nothing"]]));
      if (plan.restore) kids.push(kv([["put back", plan.restore], ["from", plan.from]]));
      if (plan.diff !== undefined && (plan.diff || !plan.move)) kids.push(renderDiff(plan.diff));
      const run = (S.scan && S.scan.running_agents) || [];
      if (run.length) kids.push(h("div", { class: "mm-hint", text: `Running now: ${run.map((r) => r.agent).join(", ")}. If one of them changes this file first, Apply stops with a conflict instead of overwriting it.` }));
      const ok = !(plan.errors || []).length && !plan.conflict;
      const btn = h("button", { class: "mm-apply", disabled: !writing() || !ok, onclick: async () => {
        btn.disabled = true;
        try { await apply(); } catch (e) { toast(e.message, true); btn.disabled = false; }
      } }, "Apply");
      kids.push(h("div", { class: "mm-actions" }, btn, h("button", { onclick: () => { cur.plan = null; renderMain(); } }, "Cancel"),
        writing() ? h("span", { class: "mm-hint", text: "A backup is taken first; you can undo from History." })
          : h("span", { class: "mm-hint", text: "Preview only. Turn on Write to apply." })));
      return h("div", { class: "mm-plan" }, kids);
    }

    async function preview(path, body, title, after) {
      try {
        const plan = await api(path, Object.assign({}, body, { dry_run: true }));
        cur.plan = planBox(title, plan, async () => {
          const res = await api(path, Object.assign({}, body, { dry_run: false, base_sha: plan.base_sha || body.base_sha }));
          toast("Done. " + (res.applied && res.applied.backup ? "Backup saved." : ""));
          cur.plan = null;
          await load(false);
          if (after) after(res); else openSel();
        });
        renderMain();
        cur.planEl && cur.planEl.scrollIntoView({ behavior: "smooth", block: "nearest" });
      } catch (e) { toast(e.message, true); }
    }

    function renderMain() {
      renderTop();
      if (!cur || !cur.sel) {
        main.replaceChildren(h("div", { class: "mm-empty" }, h("div", { class: "mm-rune", text: "ᛗ" }),
          h("p", { text: "Pick something on the left. Start with “Look first”." }),
          h("p", { class: "mm-hint", text: "Nothing changes until you preview a change, turn on Write, and press Apply." })));
        return;
      }
      const sel = cur.sel;
      if (cur.error) { main.replaceChildren(h("div", { class: "mm-banner danger", text: cur.error })); return; }
      if (sel.kind === "item") return renderItem();
      if (sel.kind === "catalog_overview") return renderCatalogOverview();
      if (sel.kind === "catalog_set") return renderCatalogSet();
      if (sel.kind === "hook") return renderHook();
      if (sel.kind === "q") return renderQ();
      if (sel.kind === "j") return renderJ();
      if (sel.kind === "secrets") {
        main.replaceChildren(h("div", { class: "mm-h", text: "Secret files skipped" }),
          h("p", { class: "mm-hint", text: "These match the secret patterns (credentials, auth.json, .env, tokens, keys). Mímir lists their names and never opens, edits or moves them." }),
          h("pre", { class: "mm-pre", text: S.scan.secrets_skipped.join("\n") }));
        return;
      }
      if (sel.kind === "flag") main.replaceChildren(h("div", { class: "mm-h", text: sel.flag.title }), h("p", { text: sel.flag.detail }));
    }

    function renderItem() {
      const d = cur.data, it = d.item;
      const kids = [h("div", { class: "mm-h", text: it.path })];
      if (it.mode === "inspect") kids.push(h("div", { class: "mm-banner danger", text: "⚠ " + it.reason }));
      else if (d.reason) kids.push(h("div", { class: "mm-banner " + (d.masked ? "warn" : "info"), text: d.reason }));
      kids.push(kv([["kind", it.cat === "hookfile" ? "opencode plugin (code that runs on events)" : it.cat],
        ["loaded by", it.agent], ["scope", it.scope], ["real file", it.real !== it.abs ? it.real.replace(S.scan.home, "~") : ""],
        ["modified", it.mtime], ["size", it.size ? `${it.size} bytes` : ""]]));
      const qBlock = it.quarantine_block;
      if (qBlock) kids.push(h("div", { class: "mm-hint", text: "Can't quarantine this: " + qBlock }));
      if (!qBlock && (it.links.length > 1 || it.cat === "skill")) {
        kids.push(h("div", { class: "mm-hint", text: it.links.length > 1 ? `${it.links.length} paths load this same text. Editing changes all of them. To stop one agent loading it, quarantine just that link:` : "Quarantine moves the whole skill folder:" }));
        kids.push(h("div", { class: "mm-links" }, it.links.map((l) => h("div", { class: "mm-link" },
          holdButton("quarantine", `Quarantine ${l}.`, () => preview(`/item/${it.id}/quarantine`, { path: l }, `Quarantine ${l}`, () => { S.sel = null; renderMain(); })),
          h("span", { text: l })))));
      }
      if (d.orders && d.orders.length) {
        kids.push(h("div", { class: "mm-hint", text: `${d.orders.length} standing-order line(s). Click one to jump to it:` }));
        kids.push(h("div", { class: "mm-orders" }, d.orders.map((o) => h("div", { onclick: () => jump(o.line) }, h("span", { text: o.line }), o.text))));
      }
      let ta = null;
      if (it.mode === "inspect" || !d.text && !d.editable) {
        kids.push(h("pre", { class: "mm-pre", text: d.text || "(nothing to show)" }));
      } else {
        const editable = d.editable && writing();
        ta = h("textarea", { class: "mm-editor", spellcheck: "false", readonly: !editable });
        ta.value = cur.text;
        ta.addEventListener("input", () => { cur.text = ta.value; dirty.textContent = cur.text !== d.text ? "● unsaved" : ""; });
        ta.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key === "s") { e.preventDefault(); doPreview(); } });
        kids.push(ta);
        cur.ta = ta;
      }
      const dirty = h("span", { class: "mm-warnline", text: cur.text !== d.text ? "● unsaved" : "" });
      function doPreview() { preview(`/item/${it.id}/save`, { text: cur.text, base_sha: d.sha }, "Preview: save"); }
      const acts = [];
      if (ta) {
        acts.push(h("button", { class: "mm-primary", disabled: !d.editable, onclick: doPreview }, "Preview changes"));
        acts.push(h("button", { disabled: !d.editable, onclick: () => { cur.text = d.text; cur.plan = null; renderMain(); } }, "Revert"));
      }
      if (!qBlock && it.links.length <= 1 && it.cat !== "skill")
        acts.push(holdButton("Quarantine…", `Quarantine ${it.path}.`, () => preview(`/item/${it.id}/quarantine`, { path: it.abs }, `Quarantine ${it.path}`, () => { S.sel = null; renderMain(); })));
      acts.push(dirty);
      if (d.editable && !writing()) acts.push(h("span", { class: "mm-hint", text: "Read-only mode. Turn on Write to edit." }));
      if (!d.editable && it.mode === "edit" && !d.masked && d.reason) acts.push(h("span", { class: "mm-hint", text: d.reason }));
      kids.push(h("div", { class: "mm-actions" }, acts));
      if (cur.plan) { kids.push(cur.plan); cur.planEl = cur.plan; }
      main.replaceChildren(...kids);
    }

    function jump(line) {
      const ta = cur.ta; if (!ta) return;
      const lines = ta.value.split("\n");
      const start = lines.slice(0, line - 1).join("\n").length + (line > 1 ? 1 : 0);
      ta.focus(); ta.setSelectionRange(start, start + (lines[line - 1] || "").length);
      const lh = parseFloat(getComputedStyle(ta).lineHeight) || 19;
      ta.scrollTop = Math.max(0, (line - 4) * lh);
    }

    function renderHook() {
      const x = S.scan.hooks.find((y) => y.id === cur.sel.id);
      if (!x) { main.replaceChildren(h("div", { class: "mm-empty", text: "That hook is gone. Rescan." })); return; }
      const fi = x.file_item && S.scan.items.find((i) => i.id === x.file_item);
      const kids = [h("div", { class: "mm-h" }, x.program, "  ·  ", x.event),
        kv([["agent", x.agent], ["scope", x.scope], ["state", x.state], ["matcher", x.matcher || "(all)"], ["defined in", x.file]]),
        h("pre", { class: "mm-pre", text: x.command })];
      if (x.note) kids.push(h("div", { class: "mm-banner info", text: x.note }));
      const acts = [];
      if (x.toggle) {
        const on = x.state !== "on";
        acts.push(h("button", { class: on ? "mm-primary" : "mm-danger", onclick: async () => {
          let base = null;
          if (fi && x.toggle !== "quarantine-file") { try { base = (await api("/item/" + fi.id)).sha; } catch (e) { return toast(e.message, true); } }
          preview(`/hook/${x.id}/toggle`, { on, base_sha: base }, on ? "Preview: turn hook on" : "Preview: turn hook off", () => {
            const again = S.scan.hooks.find((y) => y.program === x.program && y.event === x.event && y.file === x.file && y.state !== x.state);
            S.sel = again ? { kind: "hook", id: again.id } : null; renderList(); openSel();
          });
        } }, on ? "Turn on…" : "Turn off…"));
      }
      if (fi) acts.push(h("button", { onclick: () => { S.tab = fi.cat === "hookfile" ? "rules" : "settings"; renderTabs(); select({ kind: "item", id: fi.id }); } }, "Open the file"));
      kids.push(h("div", { class: "mm-actions" }, acts));
      if (cur.plan) kids.push(cur.plan);
      main.replaceChildren(...kids);
    }

    function renderQ() {
      const q = S.quarantine.find((y) => y.id === cur.sel.qid);
      if (!q) { main.replaceChildren(h("div", { class: "mm-empty", text: "Gone. Rescan." })); return; }
      const kids = [h("div", { class: "mm-h", text: q.origin_display }),
        kv([["what", q.kind === "hook" ? "a hook entry (stored here so it can go back exactly)" : q.is_link ? "a symlink" : "a file or folder"],
          ["status", q.status], ["when", q.ts], ["restored", q.restored_ts], ["stored at", q.stored ? q.stored.replace(S.scan.home, "~") : ""],
          ["link target", q.target], ["reason", q.reason]])];
      if (q.command) kids.push(h("pre", { class: "mm-pre", text: q.command }));
      if (q.status === "off" && q.kind === "file")
        kids.push(h("div", { class: "mm-actions" }, h("button", { class: "mm-primary", onclick: () => preview(`/quarantine/${q.id}/restore`, {}, "Preview: restore") }, "Restore…")));
      if (q.status === "off" && q.kind === "hook") kids.push(h("div", { class: "mm-hint", text: "Turn it back on from the Hooks tab (it's listed there as off)." }));
      if (cur.plan) kids.push(cur.plan);
      main.replaceChildren(...kids);
    }

    function renderJ() {
      const e = S.journal.find((y) => y.id === cur.sel.jid);
      if (!e) { main.replaceChildren(h("div", { class: "mm-empty", text: "Gone." })); return; }
      const kids = [h("div", { class: "mm-h" }, e.op, "  ", e.path || ""),
        kv([["when", e.ts], ["hook", e.hook], ["event", e.event], ["backup", e.backup ? e.backup.replace(S.scan.home, "~") : ""],
          ["undo of", e.of], ["undone by", e.undone_by]])];
      if (!e.undone_by && ["save", "hook-off", "hook-on", "quarantine", "undo"].includes(e.op))
        kids.push(h("div", { class: "mm-actions" }, h("button", { onclick: () => preview(`/journal/${e.id}/undo`, {}, "Preview: undo") }, "Undo…")));
      if (cur.plan) kids.push(cur.plan);
      main.replaceChildren(...kids);
    }

    function renderCatalogOverview() {
      const c = S.catalog;
      if (!c) { main.replaceChildren(h("div", { class: "mm-empty", text: "Catalog unavailable." })); return; }
      const targets = Object.entries(c.targets).map(([k, v]) => [
        k.toUpperCase(),
        `${v.total_skills} installed · rip: ${v.rip_count}/${c.total_rip_skills} (${v.rip_pct}%)`
      ]);
      const kids = [
        h("div", { class: "mm-h", text: "Mímir Skill Catalog Arsenal" }),
        h("p", { class: "mm-hint", text: "Sovereign catalog repository holding 2,000+ skills and the rip-it-apart family." }),
        kv([
          ["vault path", c.vault ? c.vault.replace(S.scan.home, "~") : "Not configured"],
          ["total sets", `${c.total_sets} topic sets`],
          ["total catalog skills", `${c.total_catalog_skills} skills`],
          ["rip-it-apart family", `${c.total_rip_skills} diagnostic skills`],
          ...targets
        ]),
        h("div", { class: "mm-actions" },
          h("button", { class: "mm-primary", onclick: () => preview("/catalog/sync-rip", {}, "Preview: Deploy rip-it-apart skills to all runtimes") }, "Sync Rip-it-apart Family…"))
      ];
      if (cur.plan) kids.push(cur.plan);
      main.replaceChildren(...kids);
    }

    function renderCatalogSet() {
      const d = cur.data;
      if (!d) { main.replaceChildren(h("div", { class: "mm-empty", text: "Loading set…" })); return; }
      const topic = d.name;
      const s_info = S.catalog && S.catalog.sets && S.catalog.sets[topic];
      const kids = [
        h("div", { class: "mm-h", text: `Topic Set: ${topic}` }),
        kv([
          ["skills count", `${d.skills.length} skills`],
          ["status", s_info ? s_info.status : "unknown"],
          ["active in", s_info && s_info.active_targets.length ? s_info.active_targets.join(", ") : "none"]
        ]),
        h("div", { class: "mm-actions" },
          h("button", { class: "mm-primary", onclick: () => preview(`/catalog/set/${topic}/enable`, { targets: ["agy", "codex"] }, `Preview: Enable ${topic} (agy + codex)`) }, "Enable Set…"),
          h("button", { class: "mm-danger", onclick: () => preview(`/catalog/set/${topic}/disable`, { targets: ["agy", "codex"] }, `Preview: Disable ${topic}`) }, "Disable Set…"))
      ];
      if (cur.plan) kids.push(cur.plan);

      kids.push(h("h4", { text: `Skills in this set (${d.skills.length})` }));
      const skillRows = d.skills.map((s) => h("div", { class: "mm-row" },
        h("div", { class: "p" }, h("b", { text: s.name })),
        s.description ? h("div", { class: "m", text: s.description }) : null));
      kids.push(h("div", { class: "mm-list" }, ...skillRows));

      main.replaceChildren(...kids);
    }

    async function openReport() {
      try {
        const md = await api("/report");
        cur = { sel: { kind: "flag", flag: { title: "", detail: "" } } };
        main.replaceChildren(h("div", { class: "mm-h", text: "agent_audit.py report" }),
          h("p", { class: "mm-hint", text: "The same markdown report agent_audit.py writes, generated for this machine." }),
          h("div", { class: "mm-actions" }, h("button", { onclick: () => {
            const url = URL.createObjectURL(new Blob([md], { type: "text/markdown" }));
            h("a", { href: url, download: `agent-audit-${S.scan.host}.md` }).click();
            setTimeout(() => URL.revokeObjectURL(url), 1000); } }, "Download .md")),
          h("pre", { class: "mm-pre", text: md }));
      } catch (e) { toast(e.message, true); }
    }

    applyTheme(); renderTop(); renderTabs(); renderList(); renderMain();
    load(false);
    return { reload: () => load(true), refreshWriteMode: () => renderMain(), refreshTheme: applyTheme };
  }

  window.Mimir = { mount };
})();
