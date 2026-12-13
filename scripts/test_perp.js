#!/usr/bin/env node
"use strict";

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const file = path.join(__dirname, "..", "assets", "perp.js");
const sandbox = { console, Intl, Date, Math, Number, JSON, URL, URLSearchParams };
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(file, "utf8"), sandbox);
const P = sandbox.PE_PERP;

let passed = 0;
function assert(cond, message) {
  if (!cond) {
    console.error("FAIL:", message);
    process.exit(1);
  }
  passed += 1;
}

function approx(a, b, eps) {
  return Math.abs(a - b) <= (eps || 1e-6);
}

assert(P.FUNDING_RATE === 0, "funding rate is zero");
assert(P.STARTING_CASH === 10000, "starting cash");
assert(P.MM_RATE === 0.005, "maintenance rate");
assert(JSON.stringify(P.LEVERAGES) === JSON.stringify([1, 2, 5, 10]), "leverages");

const entry = 7941;
const size = 0.1;
assert(P.notional(size, entry) === 794.1, "notional = size × price");
assert(P.initialMargin(size, entry, 10) === 79.41, "margin = notional / leverage");
assert(P.unrealizedPnl("long", size, entry, entry + 10) === 1, "long pnl");
assert(P.unrealizedPnl("short", size, entry, entry + 10) === -1, "short pnl");
assert(P.unrealizedPnl("short", 1, 1010.46, 1000.46) === 10, "basket short pnl");

const liqLong = entry * (1 - 0.1 + 0.005);
const liqShort = entry * (1 + 0.1 - 0.005);
assert(approx(P.liquidationPrice("long", entry, 10), liqLong), "long liq formula");
assert(approx(P.liquidationPrice("short", entry, 10), liqShort), "short liq formula");
assert(approx(P.liquidationPrice("long", entry, 1), entry * 0.005), "1x long liq");

const posLong = {
  side: "long",
  size: size,
  entry: entry,
  leverage: 10,
  margin: P.initialMargin(size, entry, 10),
};
assert(P.shouldLiquidate(posLong, liqLong), "long liquidates at liq");
assert(!P.shouldLiquidate(posLong, liqLong + 0.01), "long holds just above liq");
const equityAtLiq = posLong.margin + P.unrealizedPnl("long", size, entry, liqLong);
assert(approx(equityAtLiq, P.maintenanceMargin(posLong), 0.02), "equity meets maintenance at liq");

const posShort = {
  side: "short",
  size: 1,
  entry: 1010.46,
  leverage: 5,
  margin: P.initialMargin(1, 1010.46, 5),
};
const shortLiq = P.liquidationPrice("short", 1010.46, 5);
assert(approx(shortLiq, 1010.46 * (1 + 1 / 5 - 0.005)), "basket short liq");
assert(P.shouldLiquidate(posShort, shortLiq), "short liquidates at liq");
assert(!P.shouldLiquidate(posShort, shortLiq - 0.01), "short holds just below liq");

let state = P.freshState();
const opened = P.openPosition(state, {
  marketId: "ARS",
  side: "long",
  leverage: 10,
  size: 0.1,
  mark: entry,
  at: "2026-12-13T02:00:00Z",
});
assert(!opened.error, "open long");
state = opened.state;
assert(approx(state.cash, 10000 - 79.41), "cash after margin");
assert(state.positions.ARS.entry === entry, "fill is the published index");
assert(state.history.length === 1 && state.history[0].pnl === 0, "open books no pnl");

const again = P.openPosition(state, {
  marketId: "ARS",
  side: "long",
  leverage: 10,
  size: 0.1,
  mark: entry,
});
assert(again.error, "one position per market");

const broke = P.openPosition(state, {
  marketId: "basket",
  side: "short",
  leverage: 1,
  size: 20,
  mark: 1010.46,
});
assert(broke.error, "rejects margin above cash");

const badLev = P.openPosition(state, {
  marketId: "basket",
  side: "short",
  leverage: 3,
  size: 0.1,
  mark: 1010.46,
});
assert(badLev.error, "rejects leverage outside 1, 2, 5, 10");

const shorted = P.openPosition(state, {
  marketId: "basket",
  side: "short",
  leverage: 2,
  size: 1,
  mark: 1010.46,
});
assert(!shorted.error, "open short on basket");
state = shorted.state;
assert(state.positions.basket.side === "short", "short stored");
assert(approx(state.positions.basket.margin, 505.23), "basket margin");

const summary = P.accountSummary(state, { ARS: entry, basket: 1010.46 });
assert(approx(summary.unrealized, 0), "flat pnl when mark equals entry");
assert(approx(summary.equity, 10000), "equity unchanged at entry");

const marked = P.accountSummary(state, { ARS: entry + 20, basket: 1010.46 });
assert(approx(marked.unrealized, 2), "mark move hits the long only");

const closed = P.closePosition(state, "ARS", entry + 20, "close");
assert(!closed.error && approx(closed.pnl, 2), "close realizes long pnl");
state = closed.state;
assert(!state.positions.ARS, "long removed");
assert(approx(state.realized, 2), "realized account pnl");

const still = P.settle(state, { basket: 1010.46 });
assert(still.liquidations.length === 0, "healthy short is not liquidated");

const gapped = P.settle(state, { basket: 5000 });
assert(gapped.liquidations.length === 1, "gapped short liquidates");
state = gapped.state;
assert(!state.positions.basket, "short removed");
assert(state.cash >= -1e-6, "cash not negative after gap");
const loss = 10000 + 2 - state.cash;
assert(approx(loss, 505.23), "gap loss capped at the isolated margin");
assert(state.history[state.history.length - 1].action === "liquidate", "history records liquidation");
assert(!state.history.some((row) => row.action === "funding"), "no funding payments");

const roundTrip = P.openPosition(P.freshState(), {
  marketId: "MCI",
  side: "short",
  leverage: 5,
  size: 0.5,
  mark: 7800,
});
const flat = P.closePosition(roundTrip.state, "MCI", 7800, "close");
assert(approx(flat.state.cash, 10000), "round trip at the same index returns the balance");
assert(flat.state.realized === 0, "no invented pnl");

const reset = P.freshState();
assert(reset.cash === 10000 && Object.keys(reset.positions).length === 0 && reset.history.length === 0, "reset state");

const junk = P.normalize({ v: 1, cash: 50, positions: { ARS: { side: "long", size: 0.001, entry: 1, leverage: 10, margin: 1 } }, history: [] });
assert(!junk.positions.ARS, "drops a position below the size minimum");

const kept = P.normalize({
  v: 2,
  cash: 1,
  positions: {},
  history: [],
});
assert(kept.cash === 10000, "unknown version starts over");

assert(P.maxSize(10000, 7941, 1) === 1.25, "max size floors to 0.01");
assert(P.maxSize(10, 7941, 1) === 0, "max size zero when a minimum lot does not fit");

console.log(`perp math ok (${passed} checks)`);
