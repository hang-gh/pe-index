(function () {
  const data = window.INDEX_DATA;
  const page = document.body.dataset.page;
  if (!data) {
    const app = document.getElementById("app");
    if (app) app.textContent = "指数数据没有加载。";
    return;
  }

  const $ = (sel) => document.querySelector(sel);
  const fmt = (n, d) => Number(n).toLocaleString("zh-CN", {
    minimumFractionDigits: d,
    maximumFractionDigits: d,
  });
  const int = (n) => Math.round(n).toLocaleString("zh-CN");
  const sign = (n, d) => {
    if (n === null || n === undefined || Number.isNaN(n)) return '<span class="miss">缺失</span>';
    const cls = n > 0 ? "up" : n < 0 ? "down" : "flat";
    const text = (n > 0 ? "+" : "") + (d === 0 ? int(n) : fmt(n, d));
    return `<span class="${cls}">${text}</span>`;
  };
  const pct = (p) => fmt(p * 100, 1) + "%";
  const when = (iso) => {
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return iso || "";
    const parts = new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai",
      month: "numeric",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(dt);
    const get = (t) => parts.find((p) => p.type === t).value;
    return `${get("month")}月${get("day")}日 ${get("hour")}:${get("minute")}`;
  };

  function dataAsOfText() {
    if (data.cutoffAt) {
      const dt = new Date(data.cutoffAt);
      if (!Number.isNaN(dt.getTime())) {
        const fmt = new Intl.DateTimeFormat("sv-SE", {
          timeZone: "Asia/Shanghai",
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
          hourCycle: "h23",
        });
        return fmt.format(dt);
      }
    }
    return data.asOfTime || data.asOf || "";
  }

  function applyAsOf() {
    const label = `2026-27 · 截止 ${dataAsOfText()} 北京时间`;
    document.querySelectorAll("[data-asof]").forEach((el) => {
      el.textContent = label;
    });
  }

  function lineChart(points, accessor, color) {
    const w = 640, h = 220, pad = 28;
    const ys = points.map(accessor);
    let min = Math.min(...ys), max = Math.max(...ys);
    if (min === max) { min -= 1; max += 1; }
    const x = (i) => pad + (i / Math.max(points.length - 1, 1)) * (w - pad * 2);
    const y = (v) => h - pad - ((v - min) / (max - min)) * (h - pad * 2);
    const d = ys.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    const last = ys[ys.length - 1];
    return `<svg viewBox="0 0 ${w} ${h}" role="img">
      <line x1="${pad}" y1="${y(min)}" x2="${w - pad}" y2="${y(min)}" stroke="#d9ceb8"/>
      <line x1="${pad}" y1="${y(max)}" x2="${w - pad}" y2="${y(max)}" stroke="#d9ceb8"/>
      <path d="${d}" fill="none" stroke="${color}" stroke-width="2.2"/>
      <circle cx="${x(ys.length - 1)}" cy="${y(last)}" r="3.5" fill="${color}"/>
      <text x="${pad}" y="${y(max) - 6}" font-size="11" fill="#5c564c">${fmt(max, max > 2000 ? 0 : 1)}</text>
      <text x="${pad}" y="${h - 8}" font-size="11" fill="#5c564c">${fmt(min, min > 2000 ? 0 : 1)}</text>
    </svg>`;
  }

  function dualChart(points, a, b) {
    const w = 640, h = 260, pad = 36;
    const series = [
      { get: a.get, color: a.color },
      { get: b.get, color: b.color },
    ];
    // Independent scales, drawn as percent of each series' own start so both fit.
    const norm = series.map((s) => {
      const ys = points.map(s.get);
      const base = ys[0] || 1;
      return ys.map((v) => (v / base) * 100);
    });
    const all = norm.flat();
    let min = Math.min(...all), max = Math.max(...all);
    if (min === max) { min -= 1; max += 1; }
    const x = (i) => pad + (i / Math.max(points.length - 1, 1)) * (w - pad * 2);
    const y = (v) => h - pad - ((v - min) / (max - min)) * (h - pad * 2);
    const paths = norm.map((ys, si) => {
      const d = ys.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
      return `<path d="${d}" fill="none" stroke="${series[si].color}" stroke-width="2.2"/>`;
    }).join("");
    return `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="两条指数相对赛季起点的走势">
      <line x1="${pad}" y1="${y(100)}" x2="${w - pad}" y2="${y(100)}" stroke="#1b1914" stroke-dasharray="3 4"/>
      ${paths}
      <text x="${pad}" y="16" font-size="11" fill="#5c564c">相对起点 100</text>
    </svg>`;
  }

  function teamLink(team) {
    return `team.html?id=${encodeURIComponent(team.id)}`;
  }

  function renderHome() {
    const perf = data.baskets.performance;
    const exp = data.baskets.expectation;
    const n = (data.divisor && data.divisor.value) || data.constituents || (data.teams || []).length;
    const later = Number((data.verification || {}).laterMatches || 0);
    const laterText = later > 0
      ? `此后已结束的英超比赛另有 ${later} 场，已经计入指数。`
      : "此后踢完的英超比赛会继续计入指数。";
    const app = $("#app");
    app.innerHTML = `
      <section class="baskets">
        <article class="basket">
          <p>表现综合指数 · 等权 ${n} 队 · 基数 1,000</p>
          <strong>${fmt(perf.current, 2)}</strong>
          ${lineChart(perf.history, (p) => p.value, "#0c6b45")}
        </article>
        <article class="basket">
          <p>预期综合指数 · 等权 ${n} 队 · 基数 1,000</p>
          <strong>${fmt(exp.current, 2)}</strong>
          ${lineChart(exp.history, (p) => p.value, "#8d6b2f")}
        </article>
      </section>
      <p class="muted">两条综合指数都从赛季初的 1,000 起步。表现指数跟踪进球、结果和红牌；预期指数跟踪实际积分相对开赛前概率的偏差。成分股是 2026-27 赛季的 ${n} 支英超球队，除数是 ${n}。以后换队用新除数 = 旧除数 × 换后市值 / 换前市值，换人本身不推动指数。</p>
      <div class="row-actions">
        <button type="button" data-sort="performance" aria-pressed="true">按表现指数</button>
        <button type="button" data-sort="expectation" aria-pressed="false">按预期指数</button>
      </div>
      <div id="board"></div>
      <section class="panel">
        <h2>数据说明</h2>
        <p>赛季 ${data.season || "2026-27"}，只计入已经踢完、并且开球早于采集时点的正式比赛。这一期截止北京时间 ${dataAsOfText()}。友谊赛不算。进行中和尚未开赛的比赛不计入。采集时间 ${data.collectedAt || "—"}（UTC）。</p>
        <p>20 支英超球队在 2026-12-07 00:00 UTC 之前的联赛胜平负和进失球，已与 2026-12-06 的英超积分榜核对一致，当时每队 14 场。${laterText}红牌来自 ESPN 事件表；社区盾的红牌来自 Sky Sports。</p>
        <p id="quality-note"></p>
        <ul class="quality" id="quality"></ul>
      </section>`;
    const fallback = data.quality.filter((q) => q.issue.indexOf("Kalshi") >= 0);
    const missing = data.quality.filter((q) => q.issue.indexOf("Kalshi") < 0);
    $("#quality-note").textContent = `Polymarket 开赛前价格覆盖大部分比赛。${fallback.length} 场没有找到 Polymarket 市场，改用 Kalshi 开球前胜平负价格并归一化。${missing.length} 场 Polymarket 和 Kalshi 都没有可用赛前价，预期指数对那场不变。`;
    $("#quality").innerHTML = data.quality.map((q) =>
      `<li>${when(q.kickoff)} ${q.competition} ${q.fixture} — ${q.issue}</li>`
    ).join("");
    const draw = (key) => {
      const rows = data.teams.slice().sort((a, b) => key === "expectation"
        ? a.rankExp - b.rankExp
        : a.rankPerf - b.rankPerf);
      $("#board").innerHTML = `<table class="board">
        <thead><tr>
          <th>排名</th><th>俱乐部</th><th>表现指数</th><th>上一场</th><th>赛季</th>
          <th>预期指数</th><th>上一场</th><th>赛季</th><th>场次</th>
        </tr></thead>
        <tbody>${rows.map((t) => `<tr>
          <td>${key === "expectation" ? t.rankExp : t.rankPerf}</td>
          <td><a class="club" href="${teamLink(t)}"><b>${t.nameZh}</b><span>${t.nameEn}</span></a></td>
          <td>${int(t.performance)}</td>
          <td>${sign(t.perfChangeLast, 0)}</td>
          <td>${sign(t.perfChangeSeason, 0)}</td>
          <td>${fmt(t.expectation, 2)}</td>
          <td>${sign(t.expChangeLast, 2)}</td>
          <td>${sign(t.expChangeSeason, 2)}</td>
          <td>${t.played}</td>
        </tr>`).join("")}</tbody></table>`;
    };
    draw("performance");
    document.querySelectorAll(".row-actions button").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".row-actions button").forEach((b) => b.setAttribute("aria-pressed", "false"));
        btn.setAttribute("aria-pressed", "true");
        draw(btn.dataset.sort);
      });
    });
  }

  function renderTeam() {
    const id = new URLSearchParams(location.search).get("id");
    const team = data.teams.find((t) => t.id === id);
    const app = $("#app");
    if (!team) {
      app.innerHTML = `<p>没有这支球队。<a href="index.html">返回排行</a></p>`;
      return;
    }
    document.title = `${team.nameZh} ${team.nameEn} · pe index`;
    const rec = team.resultRecord;
    const matches = team.matches.slice().reverse();
    app.innerHTML = `
      <p class="muted"><a href="index.html">排行</a> · 表现第 ${team.rankPerf} · 预期第 ${team.rankExp}</p>
      <h2 class="section-title">${team.nameZh} <span class="muted">${team.nameEn}</span></h2>
      <section class="baskets">
        <article class="basket">
          <p>表现指数 · 起点 7,500</p>
          <strong>${int(team.performance)}</strong>
          <p>上一场 ${sign(team.perfChangeLast, 0)} · 赛季 ${sign(team.perfChangeSeason, 0)}</p>
        </article>
        <article class="basket">
          <p>预期指数 · 起点 1,000</p>
          <strong>${fmt(team.expectation, 2)}</strong>
          <p>上一场 ${sign(team.expChangeLast, 2)} · 赛季 ${sign(team.expChangeSeason, 2)}</p>
        </article>
      </section>
      <p class="muted">${team.played} 场，${rec.w} 胜 ${rec.d} 平 ${rec.l} 负。红牌缺失 ${team.redsMissing} 场，预期价格缺失 ${team.expMissing} 场，Kalshi 回退 ${team.expFallback} 场。</p>
      <section class="panel chart-card">
        <div class="legend">
          <span><i class="swatch" style="background:#0c6b45"></i>表现指数</span>
          <span><i class="swatch" style="background:#8d6b2f"></i>预期指数</span>
        </div>
        ${dualChart(team.history, { get: (p) => p.performance, color: "#0c6b45" }, { get: (p) => p.expectation, color: "#8d6b2f" })}
        <p class="muted">图上两条线都按各自赛季起点折成 100，方便放在同一张图里。具体点位写在每场比赛下面。</p>
      </section>
      <section>${matches.map(renderMatch).join("")}</section>`;
  }

  function renderMatch(m) {
    const c = m.components;
    const red = c.redCardsMissing ? "红牌 缺失" : `红牌 ${c.redCards}`;
    const bits = [
      `结果 ${c.result > 0 ? "+" : ""}${c.result}`,
      `进球 ${c.goalsFor > 0 ? "+" : ""}${c.goalsFor}`,
      `失球 ${c.goalsAgainst}`,
      `零封 ${c.cleanSheet > 0 ? "+" : ""}${c.cleanSheet}`,
      `未进球 ${c.failedToScore}`,
      red,
      `晋级 ${c.knockout > 0 ? "+" : ""}${c.knockout}`,
    ];
    const exp = m.expectation;
    let expHtml;
    if (exp.status !== "ok") {
      expHtml = `<div class="calc">预期：${exp.reason || "价格缺失"} 本场预期指数不变。</div>`;
    } else {
      const who = exp.source === "polymarket" ? "Polymarket" : (exp.source === "kalshi" ? "Kalshi" : (exp.provider || "其他来源"));
      expHtml = `<div class="calc">
        预期：胜 ${pct(exp.pWin)} · 平 ${pct(exp.pDraw)} · 负 ${pct(exp.pLoss)}
        · EP ${fmt(exp.ep, 2)} · 实际 ${exp.actualPoints} 分 · Δ ${sign(exp.delta, 2)}
        <span class="src">${who}${exp.pricedAt ? " · 报价 " + when(exp.pricedAt) : ""}。${exp.sourceLabel || ""}${exp.venueNote ? " " + exp.venueNote : ""}</span>
      </div>`;
    }
    const pens = m.decidedByPenalties ? ` · 点球 ${m.pensFor}-${m.pensAgainst}` : "";
    const venue = m.home ? "主场" : "客场";
    return `<article class="match">
      <header>
        <div>
          <h3>${venue} ${m.opponentZh} <span class="muted">${m.opponentEn}</span></h3>
          <div class="meta">${when(m.kickoff)} · ${m.competitionZh} ${m.competitionEn} · <a href="${m.scoreSource}">${m.scoreSourceName}</a></div>
        </div>
        <div class="score">${m.goalsFor}-${m.goalsAgainst}${pens}</div>
      </header>
      <div class="bits">${bits.map((b) => `<span class="bit">${b}</span>`).join("")}</div>
      <div class="calc">表现合计 ${sign(c.total, 0)}，指数到 ${int(m.performance)}。${c.knockoutNote || ""}${c.redCardsMissing ? " " + (m.redsNote || "红牌数缺失，没有按 0 计算。") : ""}</div>
      ${expHtml}
    </article>`;
  }

  applyAsOf();
  if (page === "home") renderHome();
  if (page === "team") renderTeam();
  if (page === "method") {
    const slot = $("#asof");
    if (slot) slot.textContent = `${dataAsOfText()}（北京时间）`;
    const baskets = $("#method-baskets");
    if (baskets) {
      baskets.textContent = `表现综合指数 ${fmt(data.baskets.performance.current, 2)}，预期综合指数 ${fmt(data.baskets.expectation.current, 2)}。`;
    }
  }
})();
