(function (root) {
  "use strict";

  // Paper perpetual. Mark and fill are the latest published performance index.
  // There is no order book, so the premium is zero and funding stays 0.
  // Maintenance margin is 0.5% of opening notional (size × entry) and does not
  // move with the mark. Isolated: a position cannot lose more than its margin.
  const STARTING_CASH = 10000;
  const MM_RATE = 0.005;
  const FUNDING_RATE = 0;
  const LEVERAGES = [1, 2, 5, 10];
  const MIN_SIZE = 0.01;
  const STORAGE_KEY = "pe-index-sim-perp-v1";
  const HISTORY_LIMIT = 100;

  function q2(n) {
    return Math.round(n * 100) / 100;
  }

  function q4(n) {
    return Math.round(n * 10000) / 10000;
  }

  function freshState() {
    return { v: 1, cash: STARTING_CASH, realized: 0, positions: {}, history: [] };
  }

  function cloneState(state) {
    return JSON.parse(JSON.stringify(state));
  }

  function notional(size, price) {
    return q4(size * price);
  }

  function initialMargin(size, entry, leverage) {
    return q4(size * entry / leverage);
  }

  function maintenanceMargin(pos) {
    return q4(MM_RATE * pos.size * pos.entry);
  }

  function unrealizedPnl(side, size, entry, mark) {
    const raw = side === "long" ? size * (mark - entry) : size * (entry - mark);
    return q4(raw);
  }

  function liquidationPrice(side, entry, leverage) {
    if (side === "long") return entry * (1 - 1 / leverage + MM_RATE);
    if (side === "short") return entry * (1 + 1 / leverage - MM_RATE);
    return NaN;
  }

  function shouldLiquidate(pos, mark) {
    if (!(mark > 0) || !Number.isFinite(mark)) return false;
    const liq = liquidationPrice(pos.side, pos.entry, pos.leverage);
    if (!Number.isFinite(liq)) return false;
    if (pos.side === "long") return mark <= liq;
    return mark >= liq;
  }

  function maxSize(cash, mark, leverage) {
    if (!(cash > 0) || !(mark > 0) || !LEVERAGES.includes(leverage)) return 0;
    const raw = cash * leverage / mark;
    const floored = Math.floor((raw + 1e-8) * 100) / 100;
    return floored + 1e-8 < MIN_SIZE ? 0 : floored;
  }

  function trimHistory(state) {
    if (state.history.length > HISTORY_LIMIT) {
      state.history.splice(0, state.history.length - HISTORY_LIMIT);
    }
  }

  function normalize(raw) {
    const state = freshState();
    if (!raw || typeof raw !== "object" || raw.v !== 1) return state;
    if (!Number.isFinite(raw.cash)) return state;
    state.cash = raw.cash;
    state.realized = Number.isFinite(raw.realized) ? raw.realized : 0;
    const positions = raw.positions && typeof raw.positions === "object" ? raw.positions : {};
    Object.keys(positions).forEach((id) => {
      const pos = positions[id];
      if (!pos || (pos.side !== "long" && pos.side !== "short")) return;
      if (!LEVERAGES.includes(pos.leverage)) return;
      if (!(pos.size >= MIN_SIZE) || !(pos.entry > 0) || !(pos.margin >= 0)) return;
      state.positions[id] = {
        marketId: id,
        side: pos.side,
        size: pos.size,
        entry: pos.entry,
        leverage: pos.leverage,
        margin: pos.margin,
        openedAt: typeof pos.openedAt === "string" ? pos.openedAt : "",
      };
    });
    if (Array.isArray(raw.history)) {
      state.history = raw.history.filter((row) => row && typeof row === "object").slice(-HISTORY_LIMIT);
    }
    return state;
  }

  function openPosition(state, order) {
    const next = cloneState(state);
    const side = order.side;
    const leverage = order.leverage;
    const mark = Number(order.mark);
    const marketId = order.marketId;
    if (side !== "long" && side !== "short") return { error: "方向只能是做多或做空。" };
    if (!LEVERAGES.includes(leverage)) return { error: "杠杆只能是 1、2、5、10 倍。" };
    if (!marketId) return { error: "没有这个标的。" };
    if (!(mark > 0) || !Number.isFinite(mark)) return { error: "标记价还没有发布。" };
    if (!Number.isFinite(order.size)) return { error: "请填写数量。" };
    const qty = q2(order.size);
    if (qty + 1e-8 < MIN_SIZE) return { error: "数量至少是 0.01 个指数点。" };
    if (next.positions[marketId]) return { error: "这个标的已有持仓，先平仓再开新仓。" };
    const margin = initialMargin(qty, mark, leverage);
    if (!(margin > 0)) return { error: "保证金要大于 0。" };
    if (margin > q4(next.cash) + 1e-8) {
      return { error: "可用余额不够支付保证金。" };
    }
    const at = order.at || new Date().toISOString();
    next.cash = q4(next.cash - margin);
    next.positions[marketId] = {
      marketId: marketId,
      side: side,
      size: qty,
      entry: mark,
      leverage: leverage,
      margin: margin,
      openedAt: at,
    };
    next.history.push({
      at: at,
      marketId: marketId,
      action: "open",
      side: side,
      size: qty,
      price: mark,
      entry: mark,
      leverage: leverage,
      pnl: 0,
      note: "开仓。成交价是当时发布的表现指数。",
    });
    trimHistory(next);
    return { state: next };
  }

  function closePosition(state, marketId, mark, reason, at) {
    const next = cloneState(state);
    const pos = next.positions[marketId];
    if (!pos) return { error: "没有这个持仓。" };
    const exit = Number(mark);
    if (!(exit > 0) || !Number.isFinite(exit)) return { error: "标记价还没有发布。" };
    let pnl = unrealizedPnl(pos.side, pos.size, pos.entry, exit);
    let note = reason === "liquidate"
      ? "强平。仓位权益落到维持保证金，按当时发布的指数结算。"
      : "平仓。盈亏记入模拟余额。";
    if (pnl < -pos.margin) {
      pnl = q4(-pos.margin);
      note = "强平。发布的指数跳过了强平价，这笔持仓最多亏掉自己的保证金。";
    }
    const stamp = at || new Date().toISOString();
    next.cash = q4(next.cash + pos.margin + pnl);
    next.realized = q4(next.realized + pnl);
    delete next.positions[marketId];
    next.history.push({
      at: stamp,
      marketId: marketId,
      action: reason === "liquidate" ? "liquidate" : "close",
      side: pos.side,
      size: pos.size,
      price: exit,
      entry: pos.entry,
      leverage: pos.leverage,
      pnl: pnl,
      note: note,
    });
    trimHistory(next);
    return { state: next, pnl: pnl };
  }

  function settle(state, marks) {
    let next = cloneState(state);
    const liquidations = [];
    Object.keys(next.positions).forEach((id) => {
      const mark = marks ? marks[id] : undefined;
      if (!(mark > 0) || !Number.isFinite(mark)) return;
      if (!shouldLiquidate(next.positions[id], mark)) return;
      const closed = closePosition(next, id, mark, "liquidate");
      if (closed.error) return;
      next = closed.state;
      liquidations.push({ marketId: id, pnl: closed.pnl, mark: mark });
    });
    return { state: next, liquidations: liquidations };
  }

  function accountSummary(state, marks) {
    let used = 0;
    let upnl = 0;
    Object.keys(state.positions).forEach((id) => {
      const pos = state.positions[id];
      used += pos.margin;
      const mark = marks && Number.isFinite(marks[id]) ? marks[id] : pos.entry;
      upnl += unrealizedPnl(pos.side, pos.size, pos.entry, mark);
    });
    used = q4(used);
    upnl = q4(upnl);
    return {
      cash: q4(state.cash),
      used: used,
      unrealized: upnl,
      realized: q4(state.realized),
      equity: q4(state.cash + used + upnl),
    };
  }

  const api = {
    STARTING_CASH: STARTING_CASH,
    MM_RATE: MM_RATE,
    FUNDING_RATE: FUNDING_RATE,
    LEVERAGES: LEVERAGES,
    MIN_SIZE: MIN_SIZE,
    STORAGE_KEY: STORAGE_KEY,
    q2: q2,
    q4: q4,
    freshState: freshState,
    normalize: normalize,
    notional: notional,
    initialMargin: initialMargin,
    maintenanceMargin: maintenanceMargin,
    unrealizedPnl: unrealizedPnl,
    liquidationPrice: liquidationPrice,
    shouldLiquidate: shouldLiquidate,
    maxSize: maxSize,
    openPosition: openPosition,
    closePosition: closePosition,
    settle: settle,
    accountSummary: accountSummary,
  };
  root.PE_PERP = api;

  if (typeof document === "undefined") return;

  const $ = (sel) => document.querySelector(sel);
  const fmt = (n, d) => Number(n).toLocaleString("zh-CN", {
    minimumFractionDigits: d,
    maximumFractionDigits: d,
  });
  const money = (n) => {
    const abs = Math.abs(Number(n));
    if (abs !== 0 && abs < 0.005) return fmt(n, 4);
    return fmt(n, 2);
  };
  const signed = (n) => {
    const cls = n > 0 ? "up" : n < 0 ? "down" : "flat";
    const text = (n > 0 ? "+" : "") + money(n);
    return `<span class="${cls}">${text}</span>`;
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (ch) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;",
  }[ch]));

  function when(iso) {
    const dt = new Date(iso);
    if (Number.isNaN(dt.getTime())) return "";
    const parts = new Intl.DateTimeFormat("zh-CN", {
      timeZone: "Asia/Shanghai",
      month: "numeric",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hourCycle: "h23",
    }).formatToParts(dt);
    const get = (t) => parts.find((p) => p.type === t).value;
    return `${get("month")}月${get("day")}日 ${get("hour")}:${get("minute")}:${get("second")}`;
  }

  function dataAsOfText(data) {
    if (data.cutoffAt) {
      const dt = new Date(data.cutoffAt);
      if (!Number.isNaN(dt.getTime())) {
        return new Intl.DateTimeFormat("sv-SE", {
          timeZone: "Asia/Shanghai",
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
          hourCycle: "h23",
        }).format(dt);
      }
    }
    return data.asOfTime || data.asOf || "";
  }

  function priceDigits(market, value) {
    if (market && market.digits === 0 && Number.isInteger(value)) return 0;
    if (market && market.digits === 0) return 2;
    return market ? market.digits : 2;
  }

  function formatPrice(market, value) {
    return fmt(value, priceDigits(market, value));
  }

  let memoryStore = null;
  let storageWarning = "";

  function storage() {
    try {
      const probe = "__pe_probe__";
      localStorage.setItem(probe, "1");
      localStorage.removeItem(probe);
      storageWarning = "";
      return localStorage;
    } catch (err) {
      if (!memoryStore) memoryStore = { value: null };
      storageWarning = "这台浏览器不让页面保存本地数据。模拟账户只留在这次打开期间，刷新会回到 10,000。";
      return {
        getItem: () => memoryStore.value,
        setItem: (key, value) => { memoryStore.value = value; },
      };
    }
  }

  function loadState() {
    const box = storage();
    try {
      const raw = box.getItem(STORAGE_KEY);
      if (!raw) return freshState();
      return normalize(JSON.parse(raw));
    } catch (err) {
      return freshState();
    }
  }

  function saveState(state) {
    storage().setItem(STORAGE_KEY, JSON.stringify(state));
  }

  function marksFrom(data) {
    const marks = {};
    (data.teams || []).forEach((team) => {
      if (Number.isFinite(Number(team.performance))) marks[team.id] = Number(team.performance);
    });
    return marks;
  }

  function marketsFrom(data) {
    const list = [];
    (data.teams || []).slice().sort((a, b) => a.rankPerf - b.rankPerf).forEach((team) => {
      list.push({
        id: team.id,
        nameZh: team.nameZh,
        nameEn: team.nameEn,
        digits: 0,
        mark: Number(team.performance),
        blurb: `${team.nameEn} · 起点 ${fmt(data.bases.performance, 0)}`,
      });
    });
    return list;
  }

  function marketById(markets, id) {
    return markets.find((item) => item.id === id) || null;
  }

  function displayMarket(markets, id) {
    const market = marketById(markets, id);
    if (market) return { market: market, name: market.nameZh, en: market.nameEn };
    if (id === "basket") return { market: null, name: "综合指数（已撤下）", en: "" };
    return { market: null, name: id, en: "" };
  }

  let pageLiquidations = [];
  let bound = false;

  function retireRemovedMarkets(state) {
    if (!state.positions.basket) return { state: state, retired: false };
    const pos = state.positions.basket;
    const closed = closePosition(state, "basket", pos.entry, "close");
    if (closed.error) return { state: state, retired: false };
    const last = closed.state.history[closed.state.history.length - 1];
    last.note = "综合指数已撤下，按开仓价平仓，不另算盈亏。";
    return { state: closed.state, retired: true };
  }

  function settleStored(data) {
    const box = storage();
    pageLiquidations = [];
    if (!box.getItem(STORAGE_KEY)) return;
    const retired = retireRemovedMarkets(loadState());
    const outcome = settle(retired.state, marksFrom(data));
    pageLiquidations = outcome.liquidations;
    if (retired.retired || outcome.liquidations.length) saveState(outcome.state);
  }

  function boot() {
    const data = root.INDEX_DATA;
    if (!data || !document.body) return;
    settleStored(data);
    if (document.body.dataset.page === "perp") renderPerp(data);
  }

  function renderPerp(data) {
    const app = $("#app");
    if (!app) return;
    const markets = marketsFrom(data);
    const asked = new URLSearchParams(location.search).get("id");
    const unknown = Boolean(asked) && !marketById(markets, asked);
    const selected = marketById(markets, asked) || markets[0];
    const state = loadState();
    const marks = marksFrom(data);
    const summary = accountSummary(state, marks);
    const y = window.scrollY;
    document.title = `${selected.nameZh} 永续 · pe index`;

    const options = markets.map((item) => {
      const price = formatPrice(item, item.mark);
      return `<option value="${esc(item.id)}"${item.id === selected.id ? " selected" : ""}>${esc(item.nameZh)} · ${price}</option>`;
    }).join("");

    const liqNote = pageLiquidations.length
      ? `<p class="sim-banner sim-liq" role="status">这次打开页面时，${pageLiquidations.length} 个持仓的权益落到了维持保证金，已按发布的指数强平。记录在下面的成交里。</p>`
      : "";
    const unknownNote = !unknown ? "" : asked === "basket"
      ? `<p class="sim-banner">综合指数已经撤下，下面改看排名第一的俱乐部。</p>`
      : `<p class="sim-banner">没有这支球队，下面改看排名第一的俱乐部。</p>`;
    const storeNote = storageWarning ? `<p class="sim-banner">${esc(storageWarning)}</p>` : "";

    app.innerHTML = `
      <p class="sim-banner">模拟交易，不是真实市场。没有钱包，没有真实资金，没有交易所。</p>
      ${storeNote}
      ${unknownNote}
      ${liqNote}
      <section class="account" aria-label="模拟账户">
        <article>
          <p>可用余额 · 模拟单位</p>
          <strong data-cash>${money(summary.cash)}</strong>
        </article>
        <article>
          <p>账户权益</p>
          <strong data-equity>${money(summary.equity)}</strong>
        </article>
        <article>
          <p>未实现盈亏</p>
          <strong data-upnl>${signed(summary.unrealized)}</strong>
        </article>
        <article>
          <p>已实现盈亏</p>
          <strong data-rpnl>${signed(summary.realized)}</strong>
        </article>
        <article>
          <p>占用保证金</p>
          <strong data-used>${money(summary.used)}</strong>
        </article>
      </section>
      <div class="reset-row">
        <p class="muted">初始 10,000 模拟单位。账户、持仓和成交记录保存在这台浏览器。</p>
        <button type="button" class="text-btn" id="reset-btn">重置账户</button>
        <p id="reset-confirm" class="reset-confirm" hidden>
          清空持仓和成交记录，余额回到 10,000？
          <button type="button" class="text-btn" id="reset-yes">确认重置</button>
          <button type="button" class="text-btn" id="reset-no">取消</button>
        </p>
      </div>
      <div class="trade-grid">
        <section class="panel quote-card">
          <label class="field-label" for="market">标的</label>
          <select id="market">${options}</select>
          <p class="quote-kicker">${esc(selected.blurb)} · 无到期</p>
          <p class="quote-label">标记价 · 最新发布的表现指数</p>
          <strong class="quote-mark" data-mark>${formatPrice(selected, selected.mark)}</strong>
          <p class="muted quote-asof">截止 ${esc(dataAsOfText(data))} 北京时间。指数大约每天 10:00 更新一次，标记价只在新的指数发布后才变。</p>
          <dl class="quote-facts">
            <div><dt>资金费率</dt><dd data-funding>0</dd></div>
            <div><dt>成交价</dt><dd>与标记价相同</dd></div>
          </dl>
          <p class="muted">资金费率是 0，因为模拟成交价就是已发布的指数，和标记价没有偏差。真实的永续合约会在成交价高于或低于指数时收取资金费。这里不另编一条成交价，也不做资金费的收付。</p>
          ${positionBlurb(state, selected)}
        </section>
        <form class="ticket" id="ticket">
          <h2>下单</h2>
          <div class="row-actions side-row" role="group" aria-label="方向">
            <button type="button" data-side="long" aria-pressed="true">做多</button>
            <button type="button" data-side="short" aria-pressed="false">做空</button>
          </div>
          <label class="field-label" for="size">数量（指数点）</label>
          <input id="size" type="number" inputmode="decimal" min="0.01" step="0.01" autocomplete="off" value="${defaultSize(selected, summary.cash).toFixed(2)}" required>
          <div class="row-actions size-chips">
            <button type="button" data-size="0.1">0.10</button>
            <button type="button" data-size="0.5">0.50</button>
            <button type="button" data-size="1">1</button>
            <button type="button" data-size="2">2</button>
          </div>
          <p class="muted field-help">1 个指数点：指数变动 1，盈亏 1 个模拟单位。名义价值 = 数量 × 成交价。</p>
          <p class="field-label">杠杆</p>
          <div class="row-actions lev-row" role="group" aria-label="杠杆">
            ${LEVERAGES.map((lev) => `<button type="button" data-lev="${lev}" aria-pressed="${lev === 1 ? "true" : "false"}">${lev}x</button>`).join("")}
          </div>
          <div id="preview" class="preview"></div>
          <p id="ticket-error" class="form-error" role="alert"></p>
          <button type="submit" class="submit" id="open-btn">开多</button>
          <button type="button" class="submit ghost" id="close-btn" hidden>平掉这个持仓</button>
        </form>
      </div>
      <section class="panel">
        <h2>持仓</h2>
        ${positionsTable(state, markets, marks)}
      </section>
      <section class="panel">
        <h2>成交记录</h2>
        ${historyTable(state, markets)}
      </section>
      <section class="panel rules">
        <h2>模拟规则</h2>
        <p>成交价和标记价都是最近一次发布的表现指数，没有单独的盘口。表现指数大约每个北京时间上午 10:00 更新一次，两次发布之间模拟标记价不变。</p>
        <p>保证金 = 名义价值 / 杠杆。维持保证金是开仓名义价值的 0.5%，开仓后按这个数不变。仓位权益 = 保证金 + 未实现盈亏，落到维持保证金就按当时发布的指数强平。做多强平价 = 开仓价 × (1 − 1/杠杆 + 0.5%)。做空强平价 = 开仓价 × (1 + 1/杠杆 − 0.5%)。每个标的同时只有一个持仓，逐仓，一笔最多亏掉自己的保证金。指数若一次跳过强平价，仍按发布的指数结算，亏损不超过这笔保证金。</p>
        <p>俱乐部表现指数从 ${fmt(data.bases.performance, 0)} 起。数量单位是指数点，下单前会算出保证金。初始资金 ${fmt(STARTING_CASH, 0)} 个模拟单位。</p>
      </section>`;
    window.scrollTo(0, y);
    paintPreview();
  }

  function defaultSize(market, cash) {
    const preferred = market.mark >= 2000 ? 0.1 : 1;
    const cap = maxSize(cash, market.mark, 1);
    if (!(cap > 0)) return MIN_SIZE;
    return Math.min(preferred, cap);
  }

  function positionBlurb(state, market) {
    const pos = state.positions[market.id];
    if (!pos) return `<p class="muted">这个标的还没有持仓。</p>`;
    const upnl = unrealizedPnl(pos.side, pos.size, pos.entry, market.mark);
    return `<p>当前持仓 ${pos.side === "long" ? "做多" : "做空"} ${fmt(pos.size, 2)} 个指数点，开仓价 ${formatPrice(market, pos.entry)}，未实现 ${signed(upnl)}。</p>`;
  }

  function positionsTable(state, markets, marks) {
    const ids = Object.keys(state.positions);
    if (!ids.length) return `<p data-positions="0">还没有持仓。</p>`;
    const cards = ids.map((id) => {
      const pos = state.positions[id];
      const named = displayMarket(markets, id);
      const market = named.market;
      const mark = Number.isFinite(marks[id]) ? marks[id] : null;
      const name = named.name;
      const en = named.en;
      const upnl = mark === null ? null : unrealizedPnl(pos.side, pos.size, pos.entry, mark);
      const liq = liquidationPrice(pos.side, pos.entry, pos.leverage);
      const sideName = pos.side === "long" ? "做多" : "做空";
      const facts = [
        ["数量", `${fmt(pos.size, 2)} 指数点`],
        ["开仓价", formatPrice(market, pos.entry)],
        ["标记价", mark === null ? "缺失" : formatPrice(market, mark)],
        ["杠杆", `${pos.leverage}x`],
        ["保证金", money(pos.margin)],
        ["未实现盈亏", upnl === null ? "缺失" : signed(upnl)],
        ["强平价", fmt(liq, 2)],
        ["资金费率", "0"],
      ];
      return `<article class="pos-card" data-position="${esc(id)}" data-side="${pos.side}" data-size="${pos.size}" data-entry="${pos.entry}" data-mark="${mark === null ? "" : mark}" data-lev="${pos.leverage}" data-margin="${pos.margin}" data-upnl="${upnl === null ? "" : upnl}" data-liq="${liq}" data-funding="0">
        <div class="pos-head">
          <h3>${esc(name)} <span class="muted">${esc(en)} · ${sideName}</span></h3>
          <button type="button" class="text-btn" data-close="${esc(id)}">平仓</button>
        </div>
        <dl class="pos-facts">${facts.map(([label, value]) => `<div><dt>${label}</dt><dd>${value}</dd></div>`).join("")}</dl>
      </article>`;
    }).join("");
    return `<div class="pos-list" data-positions="${ids.length}">${cards}</div>`;
  }

  function historyTable(state, markets) {
    const rows = state.history.slice().reverse();
    if (!rows.length) return `<p data-history="0">还没有成交。</p>`;
    const actionName = { open: "开仓", close: "平仓", liquidate: "强平" };
    const cards = rows.map((row) => {
      const named = displayMarket(markets, row.marketId);
      const market = named.market;
      const name = named.name;
      const action = actionName[row.action] || row.action;
      const sideName = row.side === "long" ? "做多" : "做空";
      const pnl = row.action === "open" ? `<span class="flat">—</span>` : signed(Number(row.pnl) || 0);
      return `<article class="hist-card">
        <div class="pos-head">
          <h3>${esc(action)} · ${sideName} <span class="muted">${esc(name)}</span></h3>
          <span class="muted">${esc(when(row.at))}</span>
        </div>
        <p>${fmt(row.size, 2)} 指数点 · ${row.leverage}x · 价格 ${formatPrice(market, row.price)} · 盈亏 ${pnl}</p>
        <p class="muted">${esc(row.note || "")}</p>
      </article>`;
    }).join("");
    return `<div class="hist-list" data-history="${rows.length}">${cards}</div>`;
  }

  function currentMarket(data) {
    const markets = marketsFrom(data);
    const asked = new URLSearchParams(location.search).get("id");
    return marketById(markets, asked) || markets[0];
  }

  function selectedSide() {
    const pressed = document.querySelector("button[data-side][aria-pressed='true']");
    return pressed ? pressed.dataset.side : "long";
  }

  function selectedLeverage() {
    const pressed = document.querySelector("button[data-lev][aria-pressed='true']");
    return pressed ? Number(pressed.dataset.lev) : 1;
  }

  function paintPreview() {
    const preview = $("#preview");
    const errorEl = $("#ticket-error");
    const openBtn = $("#open-btn");
    const closeBtn = $("#close-btn");
    const sizeInput = $("#size");
    if (!preview || !sizeInput) return;
    const data = root.INDEX_DATA;
    const market = currentMarket(data);
    const state = loadState();
    const pos = state.positions[market.id];
    const held = Boolean(pos);
    const form = $("#ticket");
    if (form) form.classList.toggle("is-locked", held);
    document.querySelectorAll("button[data-side], button[data-lev], button[data-size]").forEach((button) => {
      button.disabled = held;
    });
    sizeInput.disabled = held;
    if (closeBtn) closeBtn.hidden = !held;
    if (held) {
      setPressed("button[data-side]", (button) => button.dataset.side === pos.side);
      setPressed("button[data-lev]", (button) => Number(button.dataset.lev) === pos.leverage);
      sizeInput.value = Number(pos.size).toFixed(2);
      const upnl = unrealizedPnl(pos.side, pos.size, pos.entry, market.mark);
      const liq = liquidationPrice(pos.side, pos.entry, pos.leverage);
      if (openBtn) {
        openBtn.textContent = pos.side === "long" ? "开多" : "开空";
        openBtn.classList.toggle("is-short", pos.side === "short");
        openBtn.disabled = true;
      }
      preview.innerHTML = `
        <div><span>开仓价</span><b>${formatPrice(market, pos.entry)}</b></div>
        <div><span>标记价</span><b>${formatPrice(market, market.mark)}</b></div>
        <div><span>名义价值</span><b>${money(notional(pos.size, market.mark))}</b></div>
        <div><span>保证金</span><b>${money(pos.margin)}</b></div>
        <div><span>未实现盈亏</span>${signed(upnl)}</div>
        <div><span>强平价</span><b>${fmt(liq, 2)}</b></div>
        <div><span>资金费率</span><b>0</b></div>`;
      if (errorEl) errorEl.textContent = "这个标的已有持仓，先平仓再开新仓。";
      return;
    }
    const side = selectedSide();
    const leverage = selectedLeverage();
    const size = Number(sizeInput.value);
    const qty = Number.isFinite(size) ? q2(size) : NaN;
    if (openBtn) {
      openBtn.textContent = side === "long" ? "开多" : "开空";
      openBtn.classList.toggle("is-short", side === "short");
    }

    let error = "";
    let margin = null;
    let liq = null;
    let notion = null;
    if (!Number.isFinite(size) || sizeInput.value === "") error = "请填写数量。";
    else if (qty + 1e-8 < MIN_SIZE) error = "数量至少是 0.01 个指数点。";
    else if (!(market.mark > 0)) error = "标记价还没有发布。";
    else {
      notion = notional(qty, market.mark);
      margin = initialMargin(qty, market.mark, leverage);
      liq = liquidationPrice(side, market.mark, leverage);
      if (!(margin > 0)) error = "保证金要大于 0。";
      else if (margin > q4(state.cash) + 1e-8) error = `可用余额 ${money(state.cash)}，这笔保证金要 ${money(margin)}。`;
    }
    const cap = maxSize(state.cash, market.mark, leverage);
    const capText = cap > 0 ? `${fmt(cap, 2)} 个指数点` : "开不了";
    const marginHtml = margin === null
      ? "—"
      : `<b class="${error && margin > q4(state.cash) ? "down" : ""}">${money(margin)}</b>`;
    preview.innerHTML = `
      <div><span>成交价</span><b>${formatPrice(market, market.mark)}</b></div>
      <div><span>名义价值</span><b>${notion === null ? "—" : money(notion)}</b></div>
      <div><span>保证金</span>${marginHtml}</div>
      <div><span>预估强平价</span><b>${liq === null ? "—" : fmt(liq, 2)}</b></div>
      <div><span>资金费率</span><b>0</b></div>
      <div><span>这个杠杆最多</span><b>${capText}</b></div>`;
    const block = held ? "这个标的已有持仓，先平仓再开新仓。" : error;
    if (errorEl) errorEl.textContent = block;
    if (openBtn) openBtn.disabled = Boolean(block);
  }

  function setPressed(selector, match) {
    document.querySelectorAll(selector).forEach((button) => {
      button.setAttribute("aria-pressed", match(button) ? "true" : "false");
    });
  }

  function onClick(event) {
    const sideBtn = event.target.closest("button[data-side]");
    if (sideBtn) {
      setPressed("button[data-side]", (button) => button === sideBtn);
      paintPreview();
      return;
    }
    const levBtn = event.target.closest("button[data-lev]");
    if (levBtn) {
      setPressed("button[data-lev]", (button) => button === levBtn);
      paintPreview();
      return;
    }
    const sizeBtn = event.target.closest("button[data-size]");
    if (sizeBtn) {
      const input = $("#size");
      if (input) input.value = sizeBtn.dataset.size;
      paintPreview();
      return;
    }
    if (event.target.id === "reset-btn") {
      const box = $("#reset-confirm");
      if (box) box.hidden = false;
      return;
    }
    if (event.target.id === "reset-no") {
      const box = $("#reset-confirm");
      if (box) box.hidden = true;
      return;
    }
    if (event.target.id === "reset-yes") {
      saveState(freshState());
      pageLiquidations = [];
      renderPerp(root.INDEX_DATA);
      return;
    }
    const closeId = event.target.closest("[data-close]");
    if (closeId || event.target.id === "close-btn") {
      const data = root.INDEX_DATA;
      const id = closeId ? closeId.dataset.close : currentMarket(data).id;
      const marks = marksFrom(data);
      const closed = closePosition(loadState(), id, marks[id], "close");
      const errorEl = $("#ticket-error");
      if (closed.error) {
        if (errorEl) errorEl.textContent = closed.error;
        return;
      }
      saveState(closed.state);
      pageLiquidations = [];
      renderPerp(data);
    }
  }

  function onSubmit(event) {
    const form = event.target;
    if (!form || form.id !== "ticket") return;
    event.preventDefault();
    const data = root.INDEX_DATA;
    const market = currentMarket(data);
    const size = Number($("#size").value);
    const opened = openPosition(loadState(), {
      marketId: market.id,
      side: selectedSide(),
      leverage: selectedLeverage(),
      size: size,
      mark: market.mark,
    });
    if (opened.error) {
      const errorEl = $("#ticket-error");
      if (errorEl) errorEl.textContent = opened.error;
      return;
    }
    saveState(opened.state);
    pageLiquidations = [];
    renderPerp(data);
  }

  function onInput(event) {
    if (event.target && event.target.id === "size") paintPreview();
  }

  function onChange(event) {
    if (!event.target || event.target.id !== "market") return;
    const url = new URL(location.href);
    url.searchParams.set("id", event.target.value);
    history.replaceState(null, "", url);
    renderPerp(root.INDEX_DATA);
  }

  function bind() {
    if (bound) return;
    const app = $("#app");
    if (!app) return;
    app.addEventListener("click", onClick);
    app.addEventListener("input", onInput);
    app.addEventListener("submit", onSubmit);
    app.addEventListener("change", onChange);
    bound = true;
  }

  if (document.body && document.body.dataset.page === "perp") bind();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => {
      bind();
      boot();
    });
  } else {
    boot();
  }
})(typeof globalThis !== "undefined" ? globalThis : this);
