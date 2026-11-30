(function () {
  "use strict";

  var intent = null;
  var statusEl = document.getElementById("air-status");
  var logEl = document.getElementById("air-log");
  var reportEl = document.getElementById("air-report");
  var emptyEl = document.getElementById("air-report-empty");
  var msgEl = document.getElementById("air-message");
  var sportEl = document.getElementById("air-sport");

  function setStatus(text, cls) {
    if (!statusEl) return;
    statusEl.textContent = text || "";
    statusEl.className = "air-status" + (cls ? " " + cls : "");
  }

  function showLog(steps) {
    if (!logEl) return;
    if (!steps || !steps.length) {
      logEl.hidden = true;
      logEl.textContent = "";
      return;
    }
    logEl.hidden = false;
    logEl.textContent = steps
      .map(function (s, i) {
        return (
          (i + 1) +
          ". " +
          (s.tool || "?") +
          (s.ok ? " ok" : " FAIL") +
          (s.source ? " ← " + s.source : "") +
          (s.error ? " (" + s.error + ")" : "")
        );
      })
      .join("\n");
  }

  function pct(v) {
    if (v == null || v !== v) return "—";
    return Number(v).toFixed(1) + "%";
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderModels(models) {
    if (!models || !models.length) return "<p class='air-muted'>No saved model projections.</p>";
    return (
      '<div class="air-models">' +
      models
        .map(function (m) {
          return (
            '<div class="air-model"><b>' +
            esc(m.name) +
            '</b><div class="air-model-pct">' +
            pct(m.home_win_pct) +
            " home</div>" +
            (m.pick ? '<div class="air-model-pick">Pick: ' + esc(m.pick) + "</div>" : "") +
            "</div>"
          );
        })
        .join("") +
      "</div>"
    );
  }

  function renderReport(payload) {
    var report = payload.report || payload;
    if (!report) return;
    emptyEl.hidden = true;
    reportEl.hidden = false;

    var gamesHtml = (report.matchups || [])
      .map(function (g) {
        return (
          '<div class="air-game">' +
          "<h4>" +
          esc(g.matchup) +
          ' <span class="air-pill">' +
          esc(g.sport) +
          "</span></h4>" +
          '<div class="air-game-meta">Date: ' +
          esc(g.game_date || "—") +
          "</div>" +
          '<div class="air-game-meta">PL Sharp Consensus (home): ' +
          pct(g.prediction_lab_sharp_consensus_home_pct) +
          "</div>" +
          '<div class="air-game-meta">Sportsbook implied (home): ' +
          pct(g.sportsbook_implied_home_pct) +
          "</div>" +
          '<div class="air-game-meta">Kalshi implied (home): ' +
          pct(g.kalshi_implied_home_pct) +
          "</div>" +
          '<div class="air-game-meta">Agreement: ' +
          esc(g.agreement || "—") +
          (g.max_gap_pp != null ? " · core gap " + g.max_gap_pp + " pp" : "") +
          (g.efficiency_outlier ? " · Efficiency outlier" : "") +
          "</div>" +
          (g.agreement_note
            ? '<div class="air-game-meta air-muted">' + esc(g.agreement_note) + "</div>"
            : "") +
          renderModels(g.models) +
          "</div>"
        );
      })
      .join("");

    var findings = (report.findings || [])
      .filter(Boolean)
      .map(function (f) {
        return "<li>" + esc(f) + "</li>";
      })
      .join("");

    var sources = (report.data_sources || [])
      .map(function (s) {
        return (
          "<li>" +
          esc(s.tool) +
          " · " +
          esc(s.source) +
          " · " +
          esc(s.at) +
          (s.ok ? "" : " (failed)") +
          "</li>"
        );
      })
      .join("");

    var risks = (report.risks || [])
      .map(function (r) {
        return "<li>" + esc(r) + "</li>";
      })
      .join("");

    var perf = "";
    if (report.performance && report.performance.models) {
      perf =
        '<div class="air-report-block"><h3>Model performance</h3><ul>' +
        report.performance.models
          .map(function (m) {
            return (
              "<li>" +
              esc(m.model) +
              ": " +
              m.wins +
              "-" +
              m.losses +
              (m.hit_rate_pct != null ? " (" + m.hit_rate_pct + "%)" : "") +
              " — " +
              esc(m.sample_note) +
              "</li>"
            );
          })
          .join("") +
        "</ul><p class='air-muted'>" +
        esc(report.performance.caveat || "") +
        "</p></div>";
    }

    var siteHtml = "";
    var checker = report.site_checker || null;
    if (checker && checker.summary) {
      siteHtml =
        '<div class="air-report-block"><h3>Site checker (qa/site_checker.py)</h3>' +
        "<p><strong>" +
        esc(checker.overall) +
        "</strong> — " +
        esc(checker.summary) +
        " · mode " +
        esc(checker.mode) +
        " · " +
        esc(checker.base_url) +
        " · " +
        esc(checker.duration_sec) +
        "s</p>" +
        (checker.failures && checker.failures.length
          ? checker.failures
              .map(function (f) {
                return (
                  '<div class="air-site-err"><strong>[' +
                  esc(f.auditor) +
                  "] " +
                  esc(f.label) +
                  "</strong><br>" +
                  esc(f.message) +
                  (f.url ? "<br>" + esc(f.url) : "") +
                  "</div>"
                );
              })
              .join("")
          : '<div class="air-site-ok">No FAIL results.</div>') +
        "</div>";
    } else if (report.site_checks) {
      var sc = report.site_checks;
      var errs = sc.errors || [];
      siteHtml =
        '<div class="air-report-block"><h3>Site checks</h3>' +
        "<p>Base: " +
        esc(sc.base_url || "") +
        " · pages " +
        esc(sc.pages_checked) +
        " · with issues " +
        esc(sc.pages_with_issues) +
        "</p>" +
        (errs.length
          ? errs
              .map(function (e) {
                return (
                  '<div class="air-site-err"><strong>' +
                  esc(e.path) +
                  "</strong><br>" +
                  esc((e.issues || []).join("; ")) +
                  "</div>"
                );
              })
              .join("")
          : '<div class="air-site-ok">No issues on the scanned page set.</div>') +
        "</div>";
    }

    reportEl.innerHTML =
      "<div class='air-report-block'><h3>" +
      esc(report.title || "Report") +
      "</h3>" +
      "<p class='air-pre'>" +
      esc(report.narrative || "") +
      "</p></div>" +
      "<div class='air-report-block'><h3>Confidence (qualitative)</h3>" +
      "<p>" +
      esc(report.confidence || "") +
      "</p>" +
      "<p class='air-muted'>" +
      esc(report.confidence_note || "") +
      "</p></div>" +
      "<div class='air-report-block'><h3>Matchups</h3>" +
      (gamesHtml || "<p class='air-muted'>None</p>") +
      "</div>" +
      "<div class='air-report-block'><h3>Findings</h3><ul>" +
      (findings || "<li class='air-muted'>None</li>") +
      "</ul></div>" +
      perf +
      siteHtml +
      "<div class='air-report-block'><h3>Data sources & timestamps</h3><ul>" +
      (sources || "<li class='air-muted'>None</li>") +
      "</ul></div>" +
      "<div class='air-report-block'><h3>Risks & uncertainty</h3><ul>" +
      risks +
      "</ul></div>" +
      "<div class='air-warn'>Sportsbook implied and Kalshi implied are separate. " +
      "Kalshi volume is not directional buying pressure. " +
      "This agent cannot modify production models or place bets.</div>";
  }

  function pollJob(jobId, attempt) {
    attempt = attempt || 0;
    if (attempt > 90) {
      setStatus("Timed out waiting for research job.", "is-err");
      return;
    }
    fetch("/ai-research/api/status/" + encodeURIComponent(jobId), {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    })
      .then(function (r) {
        return r.json();
      })
      .then(function (data) {
        if (!data.ok) {
          setStatus(data.error || "Job error", "is-err");
          return;
        }
        if (data.status === "queued" || data.status === "running") {
          setStatus("Running… (" + data.status + ")", "is-busy");
          setTimeout(function () {
            pollJob(jobId, attempt + 1);
          }, 800);
          return;
        }
        if (data.status === "done" && data.result) {
          setStatus("Done in " + (data.result.elapsed_sec || "?") + "s");
          showLog(data.result.audit);
          renderReport(data.result);
          refreshHistory();
          return;
        }
        setStatus(data.error || "Research failed", "is-err");
        if (data.result) {
          showLog(data.result.audit);
          if (data.result.report) renderReport(data.result);
        }
      })
      .catch(function (err) {
        setStatus(String(err), "is-err");
      });
  }

  function runResearch(extraIntent, extraMessage) {
    var body = {
      async: true,
      message: extraMessage || (msgEl && msgEl.value) || "",
      intent: extraIntent || intent || null,
      sport: (sportEl && sportEl.value) || null,
    };
    // Matchup helper: if intent is matchup and message has @ or vs, keep message
    setStatus("Starting…", "is-busy");
    fetch("/ai-research/api/run", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(body),
    })
      .then(function (r) {
        return r.json().then(function (j) {
          return { status: r.status, body: j };
        });
      })
      .then(function (res) {
        if (res.status === 403) {
          setStatus("Admins only", "is-err");
          return;
        }
        if (!res.body.ok) {
          setStatus(res.body.error || "Failed", "is-err");
          return;
        }
        pollJob(res.body.job_id);
      })
      .catch(function (err) {
        setStatus(String(err), "is-err");
      });
  }

  function refreshHistory() {
    fetch("/ai-research/api/history?limit=20", {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    })
      .then(function (r) {
        return r.json();
      })
      .then(function (data) {
        var ul = document.getElementById("air-history");
        if (!ul || !data.ok) return;
        ul.innerHTML = (data.rows || [])
          .map(function (row) {
            return (
              "<li><button type='button' class='air-hist-btn' data-id='" +
              esc(row.id) +
              "'><span class='air-hist-title'>" +
              esc(row.title) +
              "</span><span class='air-hist-meta'>" +
              esc(row.created_at) +
              " · " +
              esc(row.intent) +
              (row.sport ? " · " + esc(row.sport) : "") +
              "</span></button></li>"
            );
          })
          .join("") || "<li class='air-muted'>No prior runs yet.</li>";
        bindHistory();
      })
      .catch(function () {});
  }

  function loadReport(id) {
    setStatus("Loading report…", "is-busy");
    fetch("/ai-research/api/report/" + encodeURIComponent(id), {
      credentials: "same-origin",
      headers: { Accept: "application/json" },
    })
      .then(function (r) {
        return r.json();
      })
      .then(function (data) {
        if (!data.ok) {
          setStatus(data.error || "Not found", "is-err");
          return;
        }
        setStatus("Loaded " + id);
        showLog(data.audit);
        renderReport(data);
      })
      .catch(function (err) {
        setStatus(String(err), "is-err");
      });
  }

  function bindHistory() {
    document.querySelectorAll(".air-hist-btn").forEach(function (btn) {
      btn.addEventListener("click", function () {
        loadReport(btn.getAttribute("data-id"));
      });
    });
  }

  document.querySelectorAll(".air-btn[data-intent]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      document.querySelectorAll(".air-btn[data-intent]").forEach(function (b) {
        b.classList.remove("is-active");
      });
      btn.classList.add("is-active");
      intent = btn.getAttribute("data-intent");
      if (intent === "matchup" && msgEl && !msgEl.value.trim()) {
        msgEl.placeholder = "Away @ Home  (and pick a sport)";
        msgEl.focus();
        setStatus("Enter a matchup like Away @ Home, then Run.");
        return;
      }
      if (intent === "site_checker" || intent === "site_checks") {
        setStatus("Site checker can take a few minutes…", "is-busy");
      }
      runResearch(intent, btn.getAttribute("data-message") || "");
    });
  });

  var runBtn = document.getElementById("air-run");
  if (runBtn) {
    runBtn.addEventListener("click", function () {
      runResearch(intent);
    });
  }

  bindHistory();
})();
