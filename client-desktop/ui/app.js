"use strict";
/**
 * The window: sign in, choose a folder, send, and see what became of each delivery. Everything it
 * does goes through `window.saba` (preload.cjs); it reaches nothing itself.
 */
(() => {
  const F = window.SabaFormat;
  const saba = window.saba;
  const $ = (id) => document.getElementById(id);
  let state = null;
  let sending = false;
  let poll = null;

  function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    for (const [name, value] of Object.entries(props)) {
      if (name === "class") node.className = value;
      else if (name === "text") node.textContent = value;
      else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
      else if (value !== null && value !== undefined && value !== false) node.setAttribute(name, value === true ? "" : value);
    }
    for (const child of children) if (child) node.append(child);
    return node;
  }

  function icon(path) {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
    line.setAttribute("d", path);
    svg.append(line);
    return svg;
  }

  const ICONS = {
    accepted: "M5 12l5 5 9-10",
    duplicate: "M8 8h11v11H8zM5 16V5h11",
    rejected: "M6 6l12 12M18 6L6 18",
    quarantined: "M12 8v5M12 16.5v.5M10.3 3.9L2.6 17.3A2 2 0 0 0 4.3 20h15.4a2 2 0 0 0 1.7-2.7L13.7 3.9a2 2 0 0 0-3.4 0z",
    trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
  };

  async function call(name, ...args) {
    const answer = await saba[name](...args);
    if (!answer || !answer.ok) {
      if (answer && answer.signedOut) setTimeout(refreshState, 0);
      throw new Error(answer && answer.error ? answer.error : "Something went wrong.");
    }
    return answer.value;
  }

  // ------------------------------------------------------------------ theme

  function savedTheme() {
    try {
      return localStorage.getItem("theme");
    } catch {
      return null;
    }
  }

  function applyTheme(theme) {
    if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
    else delete document.documentElement.dataset.theme;
  }

  $("theme").addEventListener("click", () => {
    const dark =
      document.documentElement.dataset.theme === "dark" ||
      (!document.documentElement.dataset.theme && window.matchMedia("(prefers-color-scheme: dark)").matches);
    const next = dark ? "light" : "dark";
    applyTheme(next);
    try {
      localStorage.setItem("theme", next);
    } catch {
      // the choice lasts while the window is open
    }
  });

  // ------------------------------------------------------------------ messages

  function banner(text) {
    $("banner").textContent = text || "";
    $("banner").hidden = !text;
  }

  function result(text, bad = false) {
    $("result").textContent = text || "";
    $("result").className = bad ? "result bad" : "result";
    $("result").hidden = !text;
  }

  // ------------------------------------------------------------------ state

  async function refreshState() {
    try {
      state = await call("state");
    } catch (error) {
      banner(error.message);
      return;
    }
    render();
  }

  function render() {
    if (!state) return;
    $("signed-out").hidden = state.signedIn;
    $("signed-in").hidden = !state.signedIn;
    $("who").hidden = !state.signedIn;
    if (state.signedIn) {
      const member = state.member || {};
      $("who-name").textContent = member.display_name || member.email || "";
      $("avatar").textContent = F.initials(member);
    }
    if (!state.ready) banner("This copy of the app was built without the hub's key, so nothing can be sent. Install the copy from sabamobela.com.");
    $("version").textContent = `Version ${state.version}`;
    $("kept").textContent = state.keptSignIn
      ? "Your sign-in is kept on this PC, protected by Windows."
      : "Your sign-in is not kept on this PC: sign in each time.";
    const busy = state.busy || sending;
    $("pick").disabled = busy;
    $("clear").disabled = busy;
    $("send-waiting").disabled = busy;
    renderPicked(busy);
    renderOutbox(busy);
    if (state.signedIn) startPolling();
    else stopPolling();
  }

  function renderPicked(busy) {
    const picked = state.picked;
    $("picked").hidden = !picked;
    $("pick-hint").hidden = Boolean(picked);
    if (!picked) return;
    $("picked-name").textContent = picked.name;
    $("ready-count").textContent = picked.accounts.toLocaleString("en");
    $("ready-size").textContent = F.bytes(picked.bytes);
    $("problem-count").textContent = picked.problemCount.toLocaleString("en");
    $("problems").hidden = picked.problemCount === 0;
    const list = $("problem-list");
    list.replaceChildren(
      ...picked.problems.map((problem) => el("li", {}, el("b", { text: problem.name }), el("span", { text: problem.reason }))),
    );
    if (picked.problemCount > picked.problems.length) {
      list.append(el("li", {}, el("span", { text: `…and ${picked.problemCount - picked.problems.length} more.` })));
    }
    $("send-label").textContent = picked.accounts ? `Send ${F.plural(picked.accounts, "account", "accounts")}` : "Nothing to send";
    $("send").disabled = busy || !picked.accounts || !state.ready;
  }

  function renderOutbox(busy) {
    const queue = state.waiting || [];
    $("outbox").hidden = queue.length === 0;
    $("outbox-list").replaceChildren(
      ...queue.map((batch) => {
        const words = `${F.plural(batch.accounts, "account", "accounts")} · ${F.bytes(batch.bytes)}${batch.madeAt ? ` · ${F.when(batch.madeAt)}` : ""}${batch.note ? ` · ${batch.note}` : ""}`;
        const row = el("li", {}, el("span", { text: words }));
        const discard = el("button", { class: "icon", type: "button", "aria-label": "Discard this batch", disabled: busy || null }, icon(ICONS.trash));
        discard.addEventListener("click", () => {
          const sure = el("button", { class: "ghost small", type: "button", text: "Discard" });
          const keep = el("button", { class: "ghost small", type: "button", text: "Keep" });
          sure.addEventListener("click", async () => {
            try {
              state = await call("discard", batch.batchId);
              render();
            } catch (error) {
              result(error.message, true);
            }
          });
          keep.addEventListener("click", render);
          discard.replaceWith(sure, keep);
        });
        row.append(discard);
        return row;
      }),
    );
  }

  // ------------------------------------------------------------------ deliveries

  async function loadDeliveries() {
    if (!state || !state.signedIn) return;
    let batches;
    try {
      batches = await call("deliveries");
    } catch (error) {
      $("no-batches").hidden = false;
      $("no-batches").textContent = error.message;
      return;
    }
    $("no-batches").textContent = "Nothing sent yet.";
    $("no-batches").hidden = batches.length > 0;
    $("batches").replaceChildren(...batches.map(batchRow));
  }

  function batchRow(batch) {
    const head = el(
      "div",
      { class: "batch-head" },
      el("span", { class: "batch-when", text: F.when(batch.committedAt || batch.createdAt) }),
      el("span", {
        class: "batch-note",
        text: batch.note ? `${batch.note} · ${F.plural(batch.files, "account", "accounts")}` : F.plural(batch.files, "account", "accounts"),
      }),
      el("span", { class: `badge ${batch.state}`, text: batch.label }),
    );
    const bar = el("div", { class: "split", role: "img", "aria-label": "How the accounts went" });
    for (const share of F.shares(batch)) {
      const part = el("i", { class: share.kind });
      part.style.width = `${share.percent}%`;
      bar.append(part);
    }
    const counts = el("div", { class: "counts" });
    for (const [kind, words] of [
      ["accepted", "accepted"],
      ["duplicate", "already there"],
      ["rejected", "refused"],
      ["quarantined", "held"],
    ]) {
      counts.append(el("span", {}, icon(ICONS[kind]), el("b", { text: String(batch[kind]) }), words));
    }
    const row = el("li", { class: "batch" }, head, bar, counts);
    if (batch.problems.length) {
      const list = el("ul", { class: "problem-list" });
      for (const problem of batch.problems) {
        const who = problem.phone ? `+${problem.phone}` : `File ${problem.position + 1}`;
        list.append(el("li", {}, el("b", { text: who }), el("span", { text: problem.reason })));
      }
      row.append(el("details", { class: "problems" }, el("summary", { text: "Why some were not accepted" }), list));
    }
    if (batch.error) row.append(el("p", { class: "batch-error", text: batch.error }));
    return row;
  }

  function startPolling() {
    if (poll) return;
    poll = setInterval(() => {
      if (document.visibilityState === "visible") loadDeliveries();
    }, 30000);
  }

  function stopPolling() {
    if (poll) clearInterval(poll);
    poll = null;
  }

  // ------------------------------------------------------------------ progress

  saba.onProgress((progress) => {
    if (progress.step === "idle") {
      $("progress").hidden = true;
      refreshState().then(loadDeliveries);
      return;
    }
    if (progress.step === "stopped") {
      result(`Sending stopped: ${progress.message} What is not sent stays sealed on this PC.`, true);
      return;
    }
    if (progress.step === "sent") {
      result("Everything that was waiting on this PC is sent.");
      return;
    }
    const shown = F.progressText(progress);
    if (!shown) return;
    $("progress").hidden = false;
    $("progress-step").textContent = shown.text;
    $("progress-batch").textContent = shown.batch;
    $("meter").setAttribute("aria-valuenow", String(shown.percent));
    $("meter-fill").style.width = `${shown.percent}%`;
  });

  // ------------------------------------------------------------------ actions

  $("sign-in").addEventListener("click", async () => {
    banner("");
    $("sign-in").hidden = true;
    $("waiting-browser").hidden = false;
    try {
      state = await call("signIn");
      render();
      loadDeliveries();
    } catch (error) {
      if (error.message !== "Cancelled.") banner(error.message);
    } finally {
      $("sign-in").hidden = false;
      $("waiting-browser").hidden = true;
    }
  });

  $("cancel-sign-in").addEventListener("click", () => saba.cancelSignIn());

  $("sign-out").addEventListener("click", async () => {
    try {
      state = await call("signOut");
      $("batches").replaceChildren();
      result("");
      render();
    } catch (error) {
      result(error.message, true);
    }
  });

  $("pick").addEventListener("click", async () => {
    result("");
    try {
      const picked = await call("pickFolder");
      state = { ...state, picked };
      render();
    } catch (error) {
      result(error.message, true);
    }
  });

  $("clear").addEventListener("click", async () => {
    await call("clearFolder").catch(() => null);
    state = { ...state, picked: null };
    render();
  });

  $("send").addEventListener("click", async () => {
    sending = true;
    result("");
    render();
    try {
      const sent = await call("send", $("note").value);
      $("note").value = "";
      const batches = sent.batches.length;
      result(
        `Sent: ${F.plural(sent.accounts, "account", "accounts")}${batches > 1 ? ` in ${batches} batches` : ""}. The hub checks them now; see Deliveries.`,
      );
    } catch (error) {
      result(`${error.message}`, true);
    } finally {
      sending = false;
      await refreshState();
      loadDeliveries();
    }
  });

  $("send-waiting").addEventListener("click", async () => {
    sending = true;
    result("");
    render();
    try {
      await call("sendWaiting");
      result("Everything that was waiting on this PC is sent.");
    } catch (error) {
      result(error.message, true);
    } finally {
      sending = false;
      await refreshState();
      loadDeliveries();
    }
  });

  $("refresh").addEventListener("click", loadDeliveries);

  applyTheme(savedTheme());
  refreshState().then(loadDeliveries);
})();
