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

  function esc(s) {
    return String(s ?? "").replace(/[&<>"]/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
    }[ch]));
  }

  function shanghaiDay(iso) {
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return "";
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Shanghai",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(dt);
  }

  function quantize(value, digits) {
    return Number(Number(value).toFixed(digits));
  }

  function kNum(n, digits) {
    return digits === 0 ? int(n) : fmt(n, digits);
  }

  function kCls(n) {
    if (n > 0) return "k-up";
    if (n < 0) return "k-down";
    return "k-flat";
  }

  // One candle per Beijing calendar day that actually moves this index.
  // Open is the level at the start of the day (previous close, or the season
  // start for the first day). Close is the level after the last recorded
  // point that day. High and low are the recorded levels that day, including
  // the open. Days with no change are omitted: a flat print would look like
  // a session that did not happen. History stores one post-match level, so
  // a single match cannot grow a wick beyond the open and the close.
  function buildCandles(history, field, digits) {
    const round = (v) => quantize(v, digits);
    let prev = round(history[0][field]);
    const groups = [];
    const byDay = new Map();
    for (let i = 1; i < history.length; i++) {
      const point = history[i];
      const day = shanghaiDay(point.kickoff);
      if (!day) continue;
      let bucket = byDay.get(day);
      if (!bucket) {
        bucket = [];
        byDay.set(day, bucket);
        groups.push({ day, points: bucket });
      }
      bucket.push(point);
    }
    const candles = [];
    let skipped = 0;
    for (const group of groups) {
      const levels = group.points.map((p) => round(p[field]));
      const open = prev;
      const close = levels[levels.length - 1];
      const high = Math.max(open, ...levels);
      const low = Math.min(open, ...levels);
      prev = close;
      if (open === high && high === low && low === close) {
        skipped += 1;
        continue;
      }
      candles.push({
        day: group.day,
        open, high, low, close,
        change: round(close - open),
        labels: group.points.map((p) => p.label).filter(Boolean),
      });
    }
    return { candles, skipped };
  }

  function niceDomain(min, max, digits) {
    if (!(max > min)) {
      const pad = digits === 0 ? 1 : 0.1;
      min -= pad;
      max += pad;
    }
    const raw = (max - min) / 4;
    const mag = 10 ** Math.floor(Math.log10(raw));
    const norm = raw / mag;
    const step = (norm >= 5 ? 5 : norm >= 2 ? 2 : 1) * mag;
    let niceMin = Math.floor(min / step) * step;
    let niceMax = Math.ceil(max / step) * step;
    if (Math.abs(min - niceMin) < step * 0.05) niceMin -= step;
    if (Math.abs(max - niceMax) < step * 0.05) niceMax += step;
    const count = Math.max(1, Math.round((niceMax - niceMin) / step));
    const ticks = [];
    for (let i = 0; i <= count; i++) {
      ticks.push(Number((niceMin + i * step).toFixed(Math.max(digits, 6))));
    }
    return {
      min: ticks[0],
      max: ticks[ticks.length - 1],
      ticks,
    };
  }

  function klineQuote(pack, index, latest) {
    const c = pack.candles[index];
    const d = pack.digits;
    const cls = kCls(c.change);
    const bits = [
      ["开", c.open, ""],
      ["高", c.high, ""],
      ["低", c.low, ""],
      ["收", c.close, cls],
    ].map(([name, value, klass]) =>
      `<span>${name} <b class="${klass}">${kNum(value, d)}</b></span>`
    ).join("");
    const change = `${c.change > 0 ? "+" : ""}${kNum(c.change, d)}`;
    const tag = latest ? `<span class="kline-tag">最新</span>` : "";
    return `<div class="kline-quote">
      <div class="kline-quote-main">
        ${tag}
        <span class="kline-date">${esc(c.day)}</span>
        ${bits}
        <span class="${cls} kline-change">${change}</span>
      </div>
      <div class="muted kline-quote-sub">${esc(c.labels.join(" · "))}</div>
    </div>`;
  }

  function klineSvg(pack) {
    const candles = pack.candles;
    const w = 960;
    const h = 380;
    const padL = 74;
    const padR = 16;
    const padT = 16;
    const padB = 36;
    const lows = candles.map((c) => c.low);
    const highs = candles.map((c) => c.high);
    const domain = niceDomain(Math.min(...lows), Math.max(...highs), pack.digits);
    const plotW = w - padL - padR;
    const plotH = h - padT - padB;
    const y = (v) => padT + ((domain.max - v) / (domain.max - domain.min)) * plotH;
    const slot = plotW / candles.length;
    const bodyW = Math.max(4, Math.min(18, slot * 0.58));
    const labelStep = Math.max(1, Math.ceil(candles.length / 8));
    const labeled = new Set([candles.length - 1]);
    for (let i = 0; i < candles.length; i += labelStep) labeled.add(i);
    const labelAt = new Set();
    let previous = -labelStep;
    [...labeled].sort((a, b) => a - b).forEach((i) => {
      if (i - previous < labelStep && labelAt.size) {
        const lastKept = [...labelAt].pop();
        if (lastKept !== 0) labelAt.delete(lastKept);
      }
      labelAt.add(i);
      previous = i;
    });
    const axisLabel = (v) => {
      const rounded = quantize(v, pack.digits);
      const digits = pack.digits > 0 && Number.isInteger(rounded) ? 0 : pack.digits;
      return kNum(rounded, digits);
    };
    const grids = domain.ticks.map((v) => {
      const yy = y(v).toFixed(1);
      return `<line x1="${padL}" y1="${yy}" x2="${w - padR}" y2="${yy}" stroke="#d9ceb8"/>
        <text x="${padL - 8}" y="${yy}" dominant-baseline="middle" text-anchor="end" font-size="12" fill="#5c564c">${axisLabel(v)}</text>`;
    }).join("");
    const cols = candles.map((c, i) => {
      const cx = padL + slot * i + slot / 2;
      const up = c.close > c.open;
      const down = c.close < c.open;
      const color = up ? "#d6453d" : down ? "#0c6b45" : "#5c564c";
      const yOpen = y(c.open);
      const yClose = y(c.close);
      const rawH = Math.abs(yClose - yOpen);
      const bodyH = Math.max(rawH, 3);
      const top = Math.min(yOpen, yClose) - (bodyH - rawH) / 2;
      const showLabel = labelAt.has(i);
      const label = showLabel
        ? `<text x="${cx.toFixed(1)}" y="${h - 12}" text-anchor="middle" font-size="12" fill="#5c564c">${c.day.slice(5)}</text>`
        : "";
      return `<g data-i="${i}">
        <rect class="shade" x="${(padL + slot * i).toFixed(1)}" y="${padT}" width="${slot.toFixed(1)}" height="${plotH}" fill="transparent"/>
        <line x1="${cx.toFixed(1)}" y1="${y(c.high).toFixed(1)}" x2="${cx.toFixed(1)}" y2="${y(c.low).toFixed(1)}" stroke="${color}" stroke-width="1.4"/>
        <rect class="body" x="${(cx - bodyW / 2).toFixed(1)}" y="${top.toFixed(1)}" width="${bodyW.toFixed(1)}" height="${bodyH.toFixed(1)}" fill="${color}"/>
        ${label}
      </g>`;
    }).join("");
    const last = candles[candles.length - 1];
    const aria = `${pack.label}日K，最新${last.day}，开${kNum(last.open, pack.digits)}，高${kNum(last.high, pack.digits)}，低${kNum(last.low, pack.digits)}，收${kNum(last.close, pack.digits)}`;
    return `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(aria)}">
      ${grids}
      ${cols}
    </svg>`;
  }

  function klineTable(pack) {
    const d = pack.digits;
    const rows = pack.candles.map((c) => `<tr data-day="${esc(c.day)}" data-o="${c.open}" data-h="${c.high}" data-l="${c.low}" data-c="${c.close}">
      <td>${esc(c.day)}</td>
      <td>${kNum(c.open, d)}</td>
      <td>${kNum(c.high, d)}</td>
      <td>${kNum(c.low, d)}</td>
      <td class="${kCls(c.change)}">${kNum(c.close, d)}</td>
      <td class="${kCls(c.change)}">${c.change > 0 ? "+" : ""}${kNum(c.change, d)}</td>
      <td>${esc(c.labels.join(" · "))}</td>
    </tr>`).join("");
    return `<table class="kline-table">
      <thead><tr>
        <th>日期</th><th>开盘</th><th>最高</th><th>最低</th><th>收盘</th><th>涨跌</th><th>当日记录</th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table>`;
  }

  function bindKline(team) {
    const specs = {
      performance: { field: "performance", label: "表现指数", digits: 0 },
      expectation: { field: "expectation", label: "预期指数", digits: 2 },
    };
    const built = {};
    Object.entries(specs).forEach(([key, spec]) => {
      built[key] = Object.assign({}, spec, buildCandles(team.history, spec.field, spec.digits));
    });
    const mount = document.getElementById("kline-mount");
    const buttons = document.querySelectorAll("#kline [data-series]");

    function render(key) {
      buttons.forEach((btn) => btn.setAttribute("aria-pressed", btn.dataset.series === key ? "true" : "false"));
      const pack = built[key];
      if (!pack.candles.length) {
        mount.innerHTML = `<p>这条指数还没有变动。</p>`;
        return;
      }
      const skipped = pack.skipped
        ? `另有 ${pack.skipped} 个北京时间日期有比赛记录，但这条指数没有变化，已略过。`
        : "每个有记录的日期都改变了这条指数。";
      mount.innerHTML = `${klineQuote(pack, pack.candles.length - 1, true)}
        ${klineSvg(pack)}
        <p class="muted kline-count">${pack.label} ${pack.candles.length} 根。${skipped}</p>
        <div class="kline-scroll">${klineTable(pack)}</div>`;
      const svg = mount.querySelector("svg");
      const show = (i) => {
        const quote = mount.querySelector(".kline-quote");
        const html = klineQuote(pack, i, i === pack.candles.length - 1);
        quote.insertAdjacentHTML("afterend", html);
        quote.remove();
        svg.querySelectorAll("[data-i]").forEach((g) => {
          g.classList.toggle("is-hot", Number(g.dataset.i) === i);
        });
      };
      svg.querySelectorAll("[data-i]").forEach((g) => {
        g.addEventListener("pointerenter", () => show(Number(g.dataset.i)));
      });
      svg.addEventListener("pointerleave", () => show(pack.candles.length - 1));
    }

    buttons.forEach((btn) => btn.addEventListener("click", () => render(btn.dataset.series)));
    render("performance");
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

  function perfSpark(team) {
    const ys = team.history.map((p) => Number(p.performance));
    const w = 84;
    const h = 28;
    const pad = 3;
    let min = Math.min(...ys);
    let max = Math.max(...ys);
    if (min === max) { min -= 1; max += 1; }
    const x = (i) => pad + (i / Math.max(ys.length - 1, 1)) * (w - pad * 2);
    const y = (v) => h - pad - ((v - min) / (max - min)) * (h - pad * 2);
    const d = ys.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    const last = ys[ys.length - 1];
    const first = ys[0];
    const color = last > first ? "#d6453d" : last < first ? "#0c6b45" : "#5c564c";
    const end = ys.length - 1;
    return `<a class="spark" href="${teamLink(team)}#kline" aria-label="${esc(team.nameZh)}表现指数走势">
      <svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" aria-hidden="true">
        <path d="${d}" fill="none" stroke="${color}" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"/>
        <circle cx="${x(end).toFixed(1)}" cy="${y(last).toFixed(1)}" r="1.7" fill="${color}"/>
      </svg>
    </a>`;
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
      <p class="muted">俱乐部旁边的小图是表现指数走势，点开可看日K，可切换表现指数和预期指数。</p>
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
          <td><div class="club-line"><a class="club" href="${teamLink(t)}"><b>${t.nameZh}</b><span>${t.nameEn}</span></a>${perfSpark(t)}</div></td>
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
      <section class="panel kline-card" id="kline">
        <div class="kline-head">
          <h2>K线</h2>
          <div class="kline-controls">
            <p class="k-legend">
              <span><i class="k-swatch up" aria-hidden="true"></i>涨</span>
              <span><i class="k-swatch down" aria-hidden="true"></i>跌</span>
            </p>
            <div class="row-actions" role="group" aria-label="切换指数">
              <button type="button" data-series="performance" aria-pressed="true">表现指数</button>
              <button type="button" data-series="expectation" aria-pressed="false">预期指数</button>
            </div>
          </div>
        </div>
        <div id="kline-mount"></div>
        <p class="muted kline-note">按北京时间的日期，把已经记在历史上的指数收成日K。开盘是当天开始时的水平（上一根的收盘；第一根用赛季起点，表现 ${int(data.bases.performance)}，预期 ${fmt(data.bases.expectation, 2)}）。收盘是当天最后一条记录之后的水平。最高和最低包含当天记下的每一个水平，也包含开盘。指数没有变化的日期不画，也不补平盘。每场比赛只留一个结算后的点，一天只有一场时最高和最低就是开盘和收盘，没有影线。同一天有多场时，影线只反映这些结算点。比赛进行中的价格没有记录，这里不编。横轴每根等宽，空白的日子被抽掉。红涨，绿跌。</p>
      </section>
      <section>${matches.map(renderMatch).join("")}</section>`;
    bindKline(team);
    if (location.hash === "#kline") {
      document.getElementById("kline").scrollIntoView({ block: "start" });
    }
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
