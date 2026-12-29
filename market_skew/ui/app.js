// Sorting, filters, watchlist stars, the run button, the theme switch and the page chat. No libraries.
(() => {
  const token = document.querySelector('meta[name="skew-token"]').content;
  const post = (path, body) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Skew-Token": token }, body: JSON.stringify(body || {}) }).then((r) => r.json());

  // Sortable tables: numbers sort on data-v, text on its content.
  document.querySelectorAll("table.sortable").forEach((table) => {
    const heads = [...table.querySelectorAll("th")];
    heads.forEach((th, col) => {
      if (!th.dataset.sort) return;
      th.tabIndex = 0;
      const sort = () => {
        const now = th.getAttribute("aria-sort"); // first click: biggest number first, names from A
        const down = now ? now !== "descending" : th.dataset.sort === "num";
        heads.forEach((h) => h.removeAttribute("aria-sort"));
        th.setAttribute("aria-sort", down ? "descending" : "ascending");
        const body = table.tBodies[0];
        const key = (row) => {
          const cell = row.cells[col];
          return th.dataset.sort === "num" ? parseFloat(cell.dataset.v ?? "0") : cell.textContent.trim().toLowerCase();
        };
        const rows = [...body.rows].sort((a, b) => {
          const x = key(a), y = key(b);
          const order = typeof x === "number" ? x - y : x.localeCompare(y);
          return down ? -order : order;
        });
        rows.forEach((row) => body.appendChild(row));
      };
      th.addEventListener("click", sort);
      th.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); sort(); } });
    });
  });

  // Stocks: bucket chips and ticker search.
  const chips = [...document.querySelectorAll("[data-filter]")];
  const search = document.querySelector("[data-search]");
  const sectorPick = document.querySelector("[data-sector]");
  const filterKey = `filter:${document.body.dataset.view}`;
  const applyFilter = () => {
    const active = chips.find((c) => c.getAttribute("aria-pressed") === "true")?.dataset.filter || "all";
    const text = (search?.value || "").trim().toUpperCase();
    document.querySelectorAll("table.stocks tbody tr").forEach((row) => {
      const inBucket = active === "all" || (active === "watch" ? row.dataset.watch === "1" : row.dataset.bucket === active);
      const inSector = !sectorPick?.value || row.dataset.sector === sectorPick.value;
      const matches = !text || row.dataset.symbol.startsWith(text) || (row.dataset.name || "").includes(text);
      row.hidden = !(inBucket && inSector && matches);
    });
    const none = document.querySelector("[data-none]");
    if (none) none.hidden = !!document.querySelector("table.stocks tbody tr:not([hidden])");
    try { sessionStorage.setItem(filterKey, JSON.stringify([active, search?.value || "", sectorPick?.value || ""])); } catch { /* storage off: filters just start fresh */ }
  };
  chips.forEach((chip) => chip.addEventListener("click", () => {
    chips.forEach((c) => c.setAttribute("aria-pressed", String(c === chip)));
    applyFilter();
  }));
  search?.addEventListener("input", applyFilter);
  sectorPick?.addEventListener("change", applyFilter);
  // Coming back from a company card keeps the list as it was left.
  if (chips.length) {
    try {
      const [active, text, sector] = JSON.parse(sessionStorage.getItem(filterKey)) || [];
      const chip = chips.find((c) => c.dataset.filter === active);
      if (chip) {
        chips.forEach((c) => c.setAttribute("aria-pressed", String(c === chip)));
        if (search) search.value = text || "";
        if (sectorPick) { sectorPick.value = sector || ""; if (sectorPick.selectedIndex < 0) sectorPick.value = ""; }
        applyFilter();
      }
    } catch { /* same */ }
  }

  document.querySelectorAll("[data-star]").forEach((star) => star.addEventListener("click", async () => {
    const result = await post("/watch", { symbol: star.dataset.star }).catch(() => ({ error: true }));
    if (result.error) return;
    star.setAttribute("aria-pressed", String(result.on));
    star.closest("tr").dataset.watch = result.on ? "1" : "0";
  }));

  // "Not on EasyEquities" hides the card and leaves an Undo in its place; Undo puts it back.
  document.querySelectorAll("[data-exclude]").forEach((btn) => btn.addEventListener("click", async () => {
    const symbol = btn.dataset.exclude;
    btn.disabled = true;
    const result = await post("/exclude", { symbol }).catch(() => ({ error: true }));
    btn.disabled = false;
    if (result.error) return;
    const card = btn.closest(".pick");
    const bar = document.createElement("div");
    bar.className = "pick undo-bar";
    bar.setAttribute("role", "status");
    const text = document.createElement("span");
    text.textContent = `${symbol} hidden: not on EasyEquities.`;
    const undo = document.createElement("button");
    undo.type = "button"; undo.className = "quiet small"; undo.textContent = "Undo";
    undo.addEventListener("click", async () => {
      undo.disabled = true;
      const back = await post("/include", { symbol }).catch(() => ({ error: true }));
      if (back.error) { undo.disabled = false; text.textContent = `Could not undo ${symbol}; try again.`; return; }
      bar.remove(); card.hidden = false; btn.focus();
    });
    bar.append(text, undo);
    card.hidden = true;
    card.after(bar);
    undo.focus();
  }));
  document.querySelectorAll("[data-include]").forEach((btn) => btn.addEventListener("click", async () => {
    btn.disabled = true;
    const result = await post("/include", { symbol: btn.dataset.include }).catch(() => ({ error: true }));
    if (result.error) { btn.disabled = false; return; }
    location.reload();
  }));

  let saving = Promise.resolve(); // the first screen's last save, waited for before the page reloads
  // First screen: the split is drawn by the server as you type, and saved once you pause or leave the box.
  const home = document.querySelector("[data-home]");
  if (home) {
    const amount = home.querySelector("[data-home-amount]");
    const stocks = home.querySelector("[data-home-stocks]");
    const most = home.querySelector("[data-home-tfsa]");
    const strat = home.querySelector("[data-home-strategy]");
    const out = home.querySelector("[data-home-result]");
    let seq = 0, drawTimer, saveTimer, drawn = null;
    // Untouched boxes send the exact rand behind them, so a rounded dollar amount never replaces what was saved.
    const exact = (box) => (box.value === box.defaultValue && box.dataset.exact ? box.dataset.exact : undefined);
    const typed = () => ({ currency: home.dataset.currency, amount: amount.value, amount_rand: exact(amount), stocks: stocks.checked, tfsa_max: most.value, tfsa_max_rand: exact(most), strategy: strat ? strat.value : undefined });
    const draw = (r) => {
      // Only when it changed: redrawing under a click (leaving the amount box saves) would lose the tick.
      if (r.html !== drawn) { out.innerHTML = r.html; drawn = r.html; } // built and escaped by the server
      home.querySelector("[data-home-note]").textContent = r.note;
    };
    const send = async (save) => {
      const mine = ++seq;
      const r = await post("/split", { ...typed(), save })
        .catch(() => ({ error: "The app did not answer. Try again." }));
      if (mine !== seq) return; // an older answer never overwrites a newer one
      if (r.error) { out.textContent = r.error; drawn = null; return; }
      draw(r);
    };
    const saveNow = () => { clearTimeout(drawTimer); clearTimeout(saveTimer); saving = send(true); };
    const reformat = (box) => {
      const pos = box.selectionStart;
      const before = box.value;
      const commasBefore = (before.slice(0, pos).match(/,/g) || []).length;
      const digits = before.replace(/[^\d.]/g, "");
      const dot = digits.indexOf(".");
      const whole = dot === -1 ? digits : digits.slice(0, dot);
      const dec = dot === -1 ? "" : "." + digits.slice(dot + 1, dot + 3);
      const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
      box.value = grouped + dec;
      const commasAfter = (box.value.slice(0, pos).match(/,/g) || []).length;
      const newPos = Math.max(0, pos + commasAfter - commasBefore);
      box.setSelectionRange(newPos, newPos);
    };
    [amount, most].forEach((box) => {
      box.addEventListener("input", () => {
        reformat(box);
        home.querySelector("[data-home-hint]").textContent = "";
        clearTimeout(drawTimer); clearTimeout(saveTimer);
        drawTimer = setTimeout(() => send(false), 120);
        saveTimer = setTimeout(() => send(true), 700);
      });
      box.addEventListener("change", saveNow);
      box.addEventListener("keydown", (ev) => { if (ev.key === "Enter") saveNow(); });
    });
    stocks.addEventListener("change", saveNow);
    if (strat) strat.addEventListener("change", saveNow);
    // Tick a line off once the money is in it. The server saves it and draws the list again.
    out.addEventListener("change", async (ev) => {
      const box = ev.target.closest("[data-bought]");
      if (!box) return;
      clearTimeout(drawTimer); clearTimeout(saveTimer);
      const mine = ++seq;
      const { account, symbol, rand } = box.dataset;
      const on = box.checked;
      const boxes = out.querySelectorAll("[data-bought]");
      boxes.forEach((b) => { b.disabled = true; }); // one at a time, so an older answer never hides a newer tick
      const r = await post("/bought", { ...typed(), account, symbol, rand: Number(rand), on }).catch(() => ({ error: "The app did not answer, so that wasn't saved. Try again." }));
      if (mine !== seq) { send(false); return; } // typed meanwhile: draw what is true now
      if (r.error) {
        boxes.forEach((b) => { b.disabled = false; });
        box.checked = !on;
        out.querySelector("[data-bought-note]").textContent = r.error;
        return;
      }
      drawn = null;
      draw(r);
      if (r.stale) out.querySelector("[data-bought-note]").textContent = "The split changed since this was drawn, so nothing was ticked. Check it and tick again.";
      [...out.querySelectorAll("[data-bought]")].find((b) => b.dataset.account === account && b.dataset.symbol === symbol && b.checked === on)?.focus({ preventScroll: true });
    });
    amount.addEventListener("focus", () => amount.select());
  }

  // Rows that open in place stay open across the reload after a save.
  document.querySelectorAll("details.fold[id]").forEach((row) => {
    const key = `fold:${document.body.dataset.view}:${row.id}`;
    try { if (sessionStorage.getItem(key)) row.open = true; } catch { /* storage off: rows just start closed */ }
    row.addEventListener("toggle", () => { try { row.open ? sessionStorage.setItem(key, "1") : sessionStorage.removeItem(key); } catch { /* same */ } });
  });

  // Money tab: holdings editor, money inputs and sleeve targets. Each saves with its own button, then reloads.
  const say = (el, text) => { if (el) el.textContent = text; };
  const holdingsEl = document.querySelector("[data-holdings]");
  if (holdingsEl) {
    const body = holdingsEl.querySelector("[data-rows]");
    const status = holdingsEl.querySelector("[data-holdings-status]");
    holdingsEl.querySelector("[data-add-row]").addEventListener("click", () => {
      body.appendChild(holdingsEl.querySelector("[data-row-template]").content.cloneNode(true));
    });
    body.addEventListener("click", (ev) => { const b = ev.target.closest("[data-remove-row]"); if (b) b.closest("tr").remove(); });
    holdingsEl.querySelector("[data-save-holdings]").addEventListener("click", async () => {
      const rows = [...body.querySelectorAll("tr[data-holding]")].map((tr) => {
        const get = (f) => tr.querySelector(`[data-f="${f}"]`);
        return { symbol: get("symbol").value.trim().toUpperCase(), account: get("account").value,
                 category: get("category").value, kind: tr.dataset.kind, units: get("units").value,
                 avg_price: get("avg_price").value, last_buy: get("last_buy").value,
                 stop: get("stop").value, target: get("target").value,
                 until: get("until").value, new_money: get("new_money").checked };
      }).filter((r) => r.symbol);
      const out = await post("/holdings", { holdings: rows }).catch(() => ({ error: "The app did not answer." }));
      if (out.error) return say(status, out.error);
      say(status, "Saved."); location.reload();
    });
  }
  const milestonesEl = document.querySelector("[data-milestones]");
  if (milestonesEl) {
    const body = milestonesEl.querySelector("[data-rows]");
    milestonesEl.querySelector("[data-add-row]").addEventListener("click", () => {
      body.appendChild(milestonesEl.querySelector("[data-row-template]").content.cloneNode(true));
    });
    body.addEventListener("click", (ev) => { const b = ev.target.closest("[data-remove-row]"); if (b) b.closest("tr").remove(); });
    milestonesEl.querySelector("[data-save-milestones]").addEventListener("click", async () => {
      const items = [...body.querySelectorAll("tr[data-milestone]")].map((tr) => {
        const get = (f) => tr.querySelector(`[data-f="${f}"]`);
        return { label: get("label").value.trim(), kind: get("kind").value, value: get("value").value };
      }).filter((m) => m.label || m.value);
      const status = milestonesEl.querySelector("[data-milestones-status]");
      const out = await post("/milestones", { milestones: items }).catch(() => ({ error: "The app did not answer." }));
      if (out.error) return say(status, out.error);
      say(status, "Saved."); location.reload();
    });
  }
  const formValues = (form) => Object.fromEntries([...form.querySelectorAll("input[name]")].map((i) => [i.name, i.value]));
  document.querySelector("[data-money-form]")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const note = ev.currentTarget.querySelector("[data-money-status]");
    const out = await post("/money", { money: formValues(ev.currentTarget) }).catch(() => ({ error: "The app did not answer." }));
    if (out.error) return say(note, out.error);
    say(note, "Saved."); location.reload();
  });
  document.querySelector("[data-goal-form]")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const note = ev.currentTarget.querySelector("[data-goal-status]");
    const goal = { ...formValues(ev.currentTarget), actual: ev.currentTarget.elements.actual.checked };
    const out = await post("/goal", { goal }).catch(() => ({ error: "The app did not answer." }));
    if (out.error) return say(note, out.error);
    say(note, "Saved."); location.reload();
  });
  document.querySelector("[data-targets-form]")?.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const note = ev.currentTarget.querySelector("[data-targets-status]");
    const out = await post("/targets", { targets: formValues(ev.currentTarget) }).catch(() => ({ error: "The app did not answer." }));
    if (out.error) return say(note, out.error);
    say(note, "Saved."); location.reload();
  });

  // One-time "not financial advice" screen.
  document.querySelector("[data-accept]")?.addEventListener("click", async () => {
    const result = await post("/accept").catch(() => ({ error: "The app did not answer." }));
    if (!result.error) location.reload();
  });

  // Theme: saved by the app, so it survives a restart.
  document.querySelectorAll("[data-show-in]").forEach((btn) => btn.addEventListener("click", async () => {
    if (btn.getAttribute("aria-pressed") === "true") return;
    await saving;
    const r = await post("/currency", { currency: btn.dataset.showIn }).catch(() => ({ error: "The app did not answer. Try again." }));
    if (r.error) {
      const group = btn.closest(".currency"), note = group.previousElementSibling || document.createElement("span");
      note.className = "hint"; note.setAttribute("role", "status"); note.textContent = r.error;
      group.before(note);
      return;
    }
    location.reload();
  }));
  // The Mac window takes its title bar colour from this tag. Empty while the theme follows the Mac, so the window does too.
  const tint = document.querySelector('meta[name="theme-color"]');
  const paintWindow = () => {
    if (tint) tint.content = document.documentElement.dataset.theme === "system" ? "" : getComputedStyle(document.body).backgroundColor;
  };
  paintWindow();
  document.querySelector("[data-theme-next]")?.addEventListener("click", async (e) => {
    const current = document.documentElement.dataset.theme;
    const showingDark = current === "dark" || (current === "system" && matchMedia("(prefers-color-scheme: dark)").matches);
    const next = showingDark ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    e.currentTarget.textContent = next === "dark" ? "Light" : "Dark";
    paintWindow();
    if (token) post("/theme", { theme: next });
  });

  const typed = new Set(); // editors holding something not saved yet
  // Settings: the SEC contact email.
  document.querySelector("[data-settings]")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.currentTarget, note = document.querySelector("[data-settings-status]");
    const out = await post("/settings", { sec_contact: form.sec_contact.value }).catch(() => ({ error: "The app did not answer." }));
    note.textContent = out.error || "Saved.";
    if (!out.error) typed.delete(form);
  });

  // Run now, then follow progress until the report is ready.
  const runButton = document.querySelector("[data-run]");
  const runStatus = document.querySelector("[data-run-status]");
  const panel = document.querySelector("[data-progress]");
  const stages = { 1: "Step 1 of 3 · Prices", 2: "Step 2 of 3 · Option bets", 3: "Step 3 of 3 · Retries" };
  const etaText = (sec) => !sec ? "Working out time left…" : sec < 60 ? "Less than a minute left" : `About ${Math.round(sec / 60)} min left`;
  let etaAt = null; // count down smoothly between status updates
  const paint = (s) => {
    if (!panel) return;
    panel.hidden = false;
    panel.querySelector("[data-p-stage]").textContent = (s.step || "").startsWith("Google") ? "Step 3 of 3 · Google's prediction" : stages[s.stage] || "Starting";
    const bar = panel.querySelector("[data-p-bar]");
    const share = s.total ? s.done / s.total : 0;
    bar.classList.toggle("indeterminate", !s.total);
    bar.setAttribute("aria-valuenow", String(Math.round(share * 100)));
    bar.querySelector(".progress-fill").style.width = `${(share * 100).toFixed(1)}%`;
    panel.querySelector("[data-p-note]").textContent = s.total ? `${s.step} · ${s.done.toLocaleString()} of ${s.total.toLocaleString()}` : s.step || "";
    if (s.eta) etaAt = Date.now() + s.eta * 1000;
  };
  setInterval(() => { if (etaAt && panel && !panel.hidden) panel.querySelector("[data-p-eta]").textContent = etaText(Math.max(0, (etaAt - Date.now()) / 1000)); }, 1000);
  let homeTypedAt = 0; // the first screen saves itself a moment after typing, so a reload only has to wait for a pause
  document.querySelector("main").addEventListener("input", (ev) => { 
    const editor = ev.target.closest("[data-holdings], [data-milestones], form");
    if (editor) typed.add(editor);
    if (ev.target.closest("[data-home]")) homeTypedAt = Date.now();
  });
  document.querySelector("main").addEventListener("click", (ev) => { 
    if (ev.target.closest("[data-add-row], [data-remove-row]")) typed.add(ev.target.closest("[data-holdings], [data-milestones]") || ev.target);
  }, true);
  const chatting = () => !!document.querySelector(".chat-log")?.childElementCount || !!document.querySelector(".chat textarea")?.value.trim();
  const typingAmount = () => Date.now() - homeTypedAt < (document.activeElement?.closest("[data-home]") ? 30000 : 3000);
  const offerReload = () => {
    if (document.querySelector("[data-fresh]")) return;
    const bar = document.createElement("div"), text = document.createElement("span"), go = document.createElement("button");
    bar.className = "update-bar"; bar.dataset.fresh = ""; bar.setAttribute("role", "status");
    text.textContent = typed.size ? "The scan is done. Save what you typed first, then show the new numbers." : "The scan is done. Showing the new numbers clears this chat.";
    go.type = "button"; go.textContent = "Show them"; go.addEventListener("click", () => location.reload());
    bar.append(text, go); document.querySelector("header.top").before(bar);
  };
  // Always watching, not only after "Run now": the app starts its own scan on open (and the scheduled one runs on its own),
  // often after this page was drawn. A missed or failed check never stops the watching.
  let sawRun = !!runButton?.disabled;
  let watching = false;
  const follow = () => {
    if (watching) return;
    watching = true;
    const tick = async () => {
      const s = await fetch("/status").then((r) => r.json()).catch(() => ({}));
      if (s.state === "running") {
        sawRun = true;
        if (runButton) { runButton.disabled = true; runButton.textContent = "Scanning…"; }
        if (runStatus) runStatus.textContent = s.eta ? etaText(s.eta) : "Working";
        paint(s);
      } else if (s.state === "done" && sawRun) {
        if (typingAmount()) { setTimeout(tick, 2000); return; }
        if (!typed.size && !chatting()) { location.reload(); return; }
        sawRun = false; // never reload over something half typed, or a chat: offer the new numbers instead
        if (panel) panel.hidden = true;
        if (runButton) { runButton.disabled = false; runButton.textContent = "Run now"; }
        if (runStatus) runStatus.textContent = "New numbers are ready";
        offerReload();
      } else if (s.state === "failed" && sawRun) {
        sawRun = false;
        if (panel) panel.hidden = true;
        if (runButton) { runButton.disabled = false; runButton.textContent = "Run now"; }
        if (runStatus) runStatus.textContent = `Last run failed: ${s.step}`;
      }
      setTimeout(tick, s.state === "running" ? 2000 : 5000);
    };
    tick();
  };
  runButton?.addEventListener("click", async () => {
    runButton.disabled = true;
    const result = await post("/run").catch(() => ({ error: "The app did not answer." }));
    if (result.error) { runButton.disabled = false; runStatus.textContent = result.error; return; }
    sawRun = true;
    follow();
  });
  follow();

  // Ask about this page.
  const chat = document.querySelector(".chat");
  if (!chat) return; // the first screen, My money and More have no chat
  const opener = document.querySelector("[data-chat-open]");
  const log = chat.querySelector(".chat-log");
  const form = chat.querySelector("[data-chat-form]");
  const box = form.querySelector("textarea");
  let turns = [];
  const line = (text, kind) => { const p = document.createElement("p"); p.className = `ask-line ${kind}`; p.textContent = text; log.appendChild(p); log.scrollTop = log.scrollHeight; return p; };
  const open = (on) => { chat.hidden = !on; opener.hidden = on; document.body.classList.toggle("chat-on", on); if (on) box.focus(); };
  opener.addEventListener("click", () => open(true));
  chat.querySelector("[data-chat-close]").addEventListener("click", () => open(false));
  chat.querySelector("[data-chat-clear]").addEventListener("click", () => { turns = []; log.replaceChildren(); });
  let busy = false;
  const ask = async (question) => {
    if (!question.trim() || busy) return;
    busy = true;
    line(question, "question");
    const waiting = line("Thinking…", "thinking");
    box.value = ""; form.querySelector("button").disabled = true;
    const result = await post("/ask", { question, turns, view: document.body.dataset.view, date: document.body.dataset.date }).catch(() => ({ error: "The app did not answer." }));
    waiting.remove(); form.querySelector("button").disabled = false; busy = false;
    if (result.error) { line(result.error, "problem"); return; }
    line(result.answer, "answer");
    turns = [...turns, [question, result.answer]].slice(-6);
  };
  form.addEventListener("submit", (e) => { e.preventDefault(); ask(box.value); });
  box.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(box.value); } });
  chat.querySelectorAll("[data-suggest]").forEach((b) => b.addEventListener("click", () => ask(b.textContent)));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !chat.hidden) open(false); });
})();

// The update bar: says when a new version is out; one click installs it, restarts the app and reloads the page.
(() => {
  const bar = document.querySelector("[data-update]");
  const text = bar.querySelector("[data-update-text]"), now = bar.querySelector("[data-update-now]"), later = bar.querySelector("[data-update-later]");
  const token = document.querySelector('meta[name="skew-token"]').content;
  const post = (path) => fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-Skew-Token": token }, body: "{}" }).then((r) => r.json());
  const show = (message, buttons) => { text.textContent = message; now.hidden = later.hidden = !buttons; bar.hidden = false; };
  let version = "", updating = false;

  const check = async () => {
    if (updating) return;
    const r = await post("/update/check").catch(() => null);
    if (!r || updating) return;
    version = r.version || "";
    if (r.last === "failed") show("The update didn't install. Your current version still works.", Boolean(version));
    else if (r.last === "done") { show("Market Skew is up to date.", false); setTimeout(() => { if (!updating && now.hidden) bar.hidden = true; }, 6000); }
    else if (version && sessionStorage.getItem("update-later") !== version) show("A new version of Market Skew is ready.", true);
  };

  // The restarted app hands out a new token, which is how the page knows the new version is answering.
  const back = async () => {
    const page = await fetch("/", { cache: "no-store" }).then((r) => r.text()).catch(() => "");
    const found = page.match(/name="skew-token" content="([^"]+)"/);
    return Boolean(found) && found[1] !== token;
  };

  now.addEventListener("click", async () => {
    updating = true;
    show("Updating. The app restarts by itself, usually in under a minute.", false);
    const r = await post("/update").catch(() => null);
    if (!r || !r.restarting) { updating = false; return show("The update couldn't start. Try again.", true); }
    const started = Date.now();
    while (!(await back())) {
      if (Date.now() - started > 600000) return show("This is taking too long. Close Market Skew and open it again to finish.", false);
      await new Promise((done) => setTimeout(done, 1000));
    }
    location.reload();
  });
  later.addEventListener("click", () => { sessionStorage.setItem("update-later", version); bar.hidden = true; });
  check();
  setInterval(check, 3600000);
})();
