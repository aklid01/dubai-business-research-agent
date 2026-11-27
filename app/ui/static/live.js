(function () {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const app = $("#app");
  if (!app) return;
  const sid = app.dataset.session || location.pathname.split("/").filter(Boolean)[1] || "";
  const TERMINAL = ["completed", "stopped", "failed"];
  const STAGES = ["plan", "research", "analyze", "coverage", "write", "export"];
  const st = {
    status: "created",
    last: 0,
    seen: new Set(),
    buf: [],
    sources: [],
    local: {},
    blocked: new Set(),
    questions: [],
    es: null,
    tries: 0,
    shown: false,
  };
  const esc = (s) =>
    String(s == null ? "" : s).replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
    );
  const trunc = (s, n) => {
    s = String(s == null ? "" : s);
    return s.length > n ? s.slice(0, n) + "…" : s;
  };
  const hostOf = (u) => {
    try {
      return new URL(u).hostname.replace(/^www\./, "");
    } catch (e) {
      return "";
    }
  };
  const sn = (id) => {
    const s = st.sources.find((x) => x.id === id) || st.local[id] || {};
    return esc(s.domain || s.title || id || "?");
  };

  function describe(ev) {
    const p = ev.payload || {};
    switch (ev.type) {
      case "session_created":
        return ["info", "Session created"];
      case "plan_started":
        return ["stage", "Planning: " + esc(trunc(p.topic, 120))];
      case "plan_ready":
        return ["stage", "Plan ready: " + (p.questions || []).length + " questions"];
      case "iteration_started":
        return ["stage", "Research round " + esc(p.iteration)];
      case "query_issued":
        return ["query", "Search: " + esc(p.query)];
      case "source_found":
        return [
          "source",
          "Found " + esc(p.title || p.url) + " <small>" + esc(p.domain) + "</small>",
        ];
      case "source_blocked":
        return ["warn", "Blocked source " + sn(p.source_id)];
      case "source_substituted":
        return ["warn", "Substituted source: " + esc(p.reason || p.url || "")];
      case "fetch_started":
        return ["fetch", "Fetching " + esc(trunc(p.url, 90))];
      case "fetch_ok":
        return ["ok", "Fetched " + sn(p.source_id) + " (" + esc(p.chars) + " chars)"];
      case "fetch_blocked":
        return ["warn", "Site blocked us: " + sn(p.source_id) + " " + esc(p.error)];
      case "fetch_failed":
        return ["warn", "Fetch failed: " + sn(p.source_id) + " " + esc(p.error)];
      case "extract_skipped":
        return [
          "warn",
          "Skipped " + sn(p.source_id) + ": the model content filter rejected this page",
        ];
      case "evidence_added":
        return ["evidence", esc(trunc(p.finding, 160)) + " <small>" + sn(p.source_id) + "</small>"];
      case "conflict_found":
        return [
          "conflict",
          "Conflict: " + esc(trunc(p.claim, 140)) + (p.note ? " - " + esc(trunc(p.note, 140)) : ""),
        ];
      case "analyze_done":
        return [
          "stage",
          "Analysed a question: " + esc(p.claims) + " claims, coverage " + esc(p.coverage),
        ];
      case "coverage_decision":
        return [
          "stage",
          (p.done ? "Coverage OK. " : "More research needed. ") + esc(trunc(p.reason, 140)),
        ];
      case "write_started":
        return ["stage", "Writing report"];
      case "report_ready":
        return ["ok", "Draft ready (" + esc(p.chars) + " chars)"];
      case "export_done": {
        const x = p.stats || {};
        return [
          "ok",
          "Exported. Citations " +
            esc(x.resolved) +
            "/" +
            esc(x.total) +
            " resolved, " +
            esc((x.orphaned_stripped || 0) + (x.orphaned_rewritten || 0)) +
            " fixed",
        ];
      }
      case "control_applied":
        return ["control", "You: " + esc(p.type) + (p.payload ? " - " + esc(p.payload) : "")];
      case "session_paused":
        return ["control", "Paused"];
      case "session_resumed":
        return ["control", "Resumed"];
      case "session_stopped":
        return ["control", "Stopped. Writing a partial report"];
      case "error":
        return ["error", "Error: " + esc(p.message)];
      case "token_usage":
        return ["info", "Tokens used: " + esc(p.tokens) + " in " + esc(p.calls) + " calls"];
      default:
        return ["info", esc(ev.type) + " " + esc(JSON.stringify(p).slice(0, 120))];
    }
  }

  function addRow(ev, cls, html) {
    const feed = $("#feed");
    const near = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 80;
    const d = document.createElement("div");
    d.className = "row t-" + cls;
    const t = ev.ts ? new Date(ev.ts).toLocaleTimeString() : "";
    d.innerHTML =
      '<span class="seq">' +
      esc(ev.seq) +
      '</span><span class="msg">' +
      html +
      "</span><time>" +
      esc(t) +
      "</time>";
    feed.appendChild(d);
    while (feed.children.length > 200) feed.removeChild(feed.firstChild);
    if (near) feed.scrollTop = feed.scrollHeight;
  }

  function stage(name, done) {
    const i = STAGES.indexOf(name);
    STAGES.forEach((s, j) => {
      const li = $("#stage-" + s);
      if (!li) return;
      if (j < i) li.className = "done";
      else if (j === i) li.className = done ? "done" : "active";
      else if (!done) li.className = "";
    });
  }

  function setStatus(s) {
    st.status = s;
    $("#status").textContent = s.replace("_", " ");
    $("#status").className = "badge b-" + s;
    const t = TERMINAL.includes(s),
      p = s === "paused";
    $("#btn-pause").disabled = t || p;
    $("#btn-resume").disabled = !p;
    $("#btn-stop").disabled = t;
    $("#btn-instr").disabled = t;
    $("#instr").disabled = t;
  }

  function renderSources() {
    const known = new Set(st.sources.map((s) => s.id));
    const list = st.sources.map((s, i) => Object.assign({ n: i + 1 }, s));
    Object.keys(st.local).forEach((id) => {
      if (!known.has(id)) list.push(Object.assign({ n: "·" }, st.local[id]));
    });
    $("#sources").innerHTML = list
      .map((s) => {
        const blocked = st.blocked.has(s.id);
        return (
          '<li class="src' +
          (blocked ? " blocked" : "") +
          '"><span class="n">[' +
          esc(s.n) +
          ']</span> <a href="' +
          esc(s.url) +
          '" target="_blank" rel="noopener noreferrer">' +
          esc(trunc(s.title || s.url, 70)) +
          "</a> <small>" +
          esc(s.domain) +
          (s.fetch_status ? " · " + esc(s.fetch_status) : "") +
          '</small> <button class="btn tiny" data-block="' +
          esc(s.id) +
          '"' +
          (blocked ? " disabled" : "") +
          ' title="Exclude this domain from remaining searches">' +
          (blocked ? "Blocked" : "Block") +
          "</button></li>"
        );
      })
      .join("");
  }

  function renderQuestions() {
    $("#questions").innerHTML = st.questions
      .map((q) => '<li class="cov-' + esc(q.coverage || "pending") + '">' + esc(q.text) + "</li>")
      .join("");
  }
  function setQ(id, cov) {
    const q = st.questions.find((x) => x.id === id);
    if (q) {
      q.coverage = cov;
      renderQuestions();
    }
  }

  function side(ev) {
    const p = ev.payload || {};
    switch (ev.type) {
      case "plan_started":
        stage("plan");
        setStatus("planning");
        break;
      case "plan_ready":
        stage("plan", true);
        st.questions = (p.questions || []).map((t, i) => ({
          id: sid + "-q" + (i + 1),
          text: t,
          coverage: null,
        }));
        renderQuestions();
        break;
      case "iteration_started":
        stage("research");
        $("#iter").textContent = "Round " + p.iteration;
        setStatus("researching");
        break;
      case "fetch_started":
        st.local[p.source_id] = { id: p.source_id, url: p.url, domain: hostOf(p.url) };
        renderSources();
        break;
      case "source_found":
        st.local[p.source_id] = p;
        renderSources();
        break;
      case "source_blocked":
        st.blocked.add(p.source_id);
        renderSources();
        break;
      case "analyze_done":
        stage("analyze");
        setQ(p.question_id, p.coverage);
        break;
      case "coverage_decision":
        stage("coverage", true);
        break;
      case "write_started":
        stage("write");
        setStatus("writing");
        break;
      case "report_ready":
        stage("write", true);
        break;
      case "session_paused":
        setStatus("paused");
        break;
      case "session_resumed":
        setStatus("researching");
        break;
      case "session_stopped":
        setStatus("stopped");
        loadReport();
        break;
      case "export_done":
        stage("export", true);
        setStatus("completed");
        loadReport();
        break;
      case "token_usage":
        $("#usage").textContent = (p.tokens || 0) + " tokens";
        break;
    }
  }

  function handle(ev) {
    if (st.seen.has(ev.seq)) return;
    st.seen.add(ev.seq);
    st.last = Math.max(st.last, ev.seq);
    st.buf.push(ev);
    if (st.buf.length > 200) st.buf.shift();
    const d = describe(ev);
    addRow(ev, d[0], d[1]);
    side(ev);
  }

  const conn = (t) => {
    $("#conn").textContent = t;
  };
  function connect() {
    if (st.es) st.es.close();
    const es = new EventSource("/api/sessions/" + sid + "/events?after=" + st.last);
    st.es = es;
    es.onopen = () => conn("Live");
    es.onmessage = (m) => {
      try {
        handle(JSON.parse(m.data));
      } catch (e) {}
    };
    es.addEventListener("end", () => {
      es.close();
      st.es = null;
      conn("Finished");
      poll();
    });
    es.onerror = () => conn("Reconnecting…");
  }

  async function poll() {
    try {
      const r = await fetch("/api/sessions/" + sid);
      if (!r.ok) return;
      const s = await r.json();
      setStatus(s.status || st.status);
      if (s.iteration) $("#iter").textContent = "Round " + s.iteration;
      if (s.tokens_used)
        $("#usage").textContent =
          s.tokens_used + " tokens · " + (s.search_calls || 0) + " searches";
      st.sources = s.sources || [];
      renderSources();
      if (s.questions && s.questions.length) {
        st.questions = s.questions;
        renderQuestions();
      }
      if (["completed", "stopped"].includes(s.status)) loadReport();
    } catch (e) {}
  }

  async function loadReport() {
    if (st.shown) return;
    try {
      const r = await fetch("/api/sessions/" + sid + "/report");
      if (r.ok) {
        let t = await r.text();
        if ((r.headers.get("content-type") || "").includes("json")) {
          try {
            t = JSON.parse(t).markdown || "";
          } catch (e) {}
        }
        st.shown = true;
        await poll();
        const b = $("#report-body");
        b.className = "md";
        b.innerHTML = window.renderMarkdown(t, st.sources);
        const a = $("#pdf-link");
        a.href = "/api/sessions/" + sid + "/report.pdf";
        a.hidden = false;
        return;
      }
    } catch (e) {}
    if (++st.tries < 15) setTimeout(loadReport, 2000);
    else $("#report-body").textContent = "Report not available.";
  }

  async function ctl(type, payload) {
    try {
      const r = await fetch("/api/sessions/" + sid + "/controls", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ type, payload: payload || null }),
      });
      if (!r.ok) {
        $("#msg").textContent = "Control failed (" + r.status + ")";
        return false;
      }
      $("#msg").textContent = "";
      return true;
    } catch (e) {
      $("#msg").textContent = "Control failed: network";
      return false;
    }
  }

  $("#btn-pause").onclick = () => ctl("pause");
  $("#btn-stop").onclick = () => ctl("stop");
  $("#btn-resume").onclick = async () => {
    if ((await ctl("resume")) && !st.es) connect();
  };
  $("#instr-form").onsubmit = async (e) => {
    e.preventDefault();
    const v = $("#instr").value.trim();
    if (v && (await ctl("instruction", v))) $("#instr").value = "";
  };
  $("#sources").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-block]");
    if (!b) return;
    st.blocked.add(b.dataset.block);
    renderSources();
    if (!(await ctl("block", b.dataset.block))) {
      st.blocked.delete(b.dataset.block);
      renderSources();
    }
  });

  if (!sid) {
    $("#feed").textContent = "No session id in the URL.";
    return;
  }
  setStatus("created");
  poll().then(connect);
  setInterval(() => {
    if (!TERMINAL.includes(st.status)) poll();
  }, 3000);
})();
