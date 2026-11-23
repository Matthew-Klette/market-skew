import io
import json
import sqlite3
import urllib.error

import pytest

from market_skew import broker

PICK = {"symbol": "PAYC", "entry": 241.64, "stop": 215.5, "target": 293.93, "until": "2026-12-18"}
QUIET = dict(log=lambda *_: None, sleep=lambda *_: None, rate=17.5)


def test_plan_buys_fractional_shares_with_a_limit_one_percent_above():
    out = broker.plan([PICK], set(), set(), value=400, spendable=400, date="2026-11-20", share=0.20)
    order = out[0]["order"]
    assert out[0]["qty"] == 0.3277  # $80 / $244.06, rounded down to 4 places
    assert order == {"symbol": "PAYC", "qty": "0.3277", "side": "buy", "type": "limit", "limit_price": "244.06",
                     "time_in_force": "day", "client_order_id": "skew-2026-11-20-PAYC"}


def test_plan_skips_held_and_waiting_and_runs_out_of_money():
    picks = [PICK, {**PICK, "symbol": "VLO"}, {**PICK, "symbol": "ACN"}]
    assert [o["symbol"] for o in broker.plan(picks, {"PAYC"}, {"VLO"}, 400, 400, "d")] == ["ACN"]
    assert "skip" in broker.plan([PICK], set(), set(), 400, 0.5, "d")[0]
    assert "skip" in broker.plan([{**PICK, "stop": 250.0}], set(), set(), 400, 400, "d")[0]


def test_fund_is_the_budget_plus_its_own_gains_capped_by_cash():
    f = broker.fund(budget_usd=400, start_equity=100_000, equity=100_020, invested=150, waiting=50, cash=99_000)
    assert f == {"value": 420, "spendable": 220}
    assert broker.fund(400, 100_000, 100_000, 0, 0, cash=10)["spendable"] == 10


def test_exit_reason():
    t = {"stop": 215.5, "target": 293.93, "until": "2026-12-18"}
    assert broker.exit_reason(t, 294, "2026-11-25") == "hit the target"
    assert broker.exit_reason(t, 215, "2026-11-25") == "fell to the stop"
    assert broker.exit_reason(t, 250, "2026-12-18") == "28 days are up"
    assert broker.exit_reason(t, 250, "2026-11-25") is None


def test_paper_url_is_fixed():
    assert broker.PAPER_URL == "https://paper-api.alpaca.markets"


class FakeApi:
    def __init__(self, account="PA123"):
        self.acct = {"account_number": account, "equity": "100000", "cash": "100000", "last_equity": "100000", "long_market_value": "0"}
        self.sent, self.cancelled, self.closed, self.held, self.listed = [], [], [], [], []
        self.status, self.open, self.lookup = {}, [], {}

    def account(self):
        if not self.acct["account_number"].startswith("PA"):
            raise broker.BrokerError("not paper")
        return self.acct

    def positions(self):
        return self.held

    def orders(self, status="all", limit=500):
        return self.listed

    def open_for(self, symbol):
        return [o for o in self.open if o["symbol"] == symbol]

    def order(self, oid):
        return self.status.get(oid, {"status": "canceled" if oid in self.cancelled else "new"})

    def by_client_id(self, cid):
        if cid in self.lookup:
            return self.lookup[cid]
        raise broker.BrokerError("404")

    def submit(self, order):
        self.sent.append(order)
        return {"id": f"{order['side']}-{order['symbol']}-{len(self.sent)}"}

    def cancel(self, oid):
        self.cancelled.append(oid)

    def close_position(self, symbol):
        self.closed.append(symbol)
        return {"id": f"exit-{symbol}"}

    def last_trade(self, symbol):
        return 600.0


def _bought(conn, api):
    broker.sync(conn, [PICK], "2026-11-20", api=api, today="2026-11-22", **QUIET)
    buy = api.sent[0]
    api.status["buy-PAYC-1"] = {"status": "filled", "filled_qty": buy["qty"], "filled_avg_price": "242"}
    api.held = [{"symbol": "PAYC", "qty": buy["qty"], "current_price": "250"}]


def test_first_sync_sets_the_rand_budget_and_buys():
    conn, api = sqlite3.connect(":memory:"), FakeApi()
    out = broker.sync(conn, [PICK], "2026-11-20", api=api, today="2026-11-22", **QUIET)
    first = broker.start(conn)
    assert (first["budget_zar"], round(first["budget_usd"], 2)) == (7000, 400.0)
    assert [o["symbol"] for o in api.sent] == ["PAYC"] and float(api.sent[0]["qty"]) * 244.06 <= 80.01
    assert out["bought"] == 1
    broker.sync(conn, [PICK], "2026-11-20", api=api, today="2026-11-22", **QUIET)
    assert len(api.sent) == 1  # still waiting: not sent twice


def test_a_filled_buy_is_held_with_a_stop_order_for_the_next_session():
    conn, api = sqlite3.connect(":memory:"), FakeApi()
    _bought(conn, api)
    out = broker.sync(conn, [], "2026-11-23", api=api, today="2026-11-23", **QUIET)
    stop = api.sent[-1]
    assert (stop["side"], stop["type"], stop["stop_price"], stop["time_in_force"]) == ("sell", "stop", "215.50", "day")
    assert broker.trades(conn)[0]["state"] == "filled" and any(l.startswith("hold PAYC") for l in out["lines"])


def test_target_and_give_up_date_sell_at_the_next_open():
    conn, api = sqlite3.connect(":memory:"), FakeApi()
    _bought(conn, api)
    api.held[0]["current_price"] = "300"
    broker.sync(conn, [], "2026-11-24", api=api, today="2026-11-24", **QUIET)
    assert api.closed == ["PAYC"] and broker.trades(conn)[0]["state"] == "selling"
    api.status["exit-PAYC"] = {"status": "filled", "filled_avg_price": "301", "filled_at": "2026-11-25T14:30:00Z"}
    broker.sync(conn, [], "2026-11-25", api=api, today="2026-11-25", **QUIET)
    row = broker.trades(conn)[0]
    assert (row["state"], row["exit_price"], row["exit_date"]) == ("closed", 301.0, "2026-11-25")

    conn, api = sqlite3.connect(":memory:"), FakeApi()
    _bought(conn, api)
    broker.sync(conn, [], "2026-12-18", api=api, today="2026-12-18", **QUIET)
    assert api.closed == ["PAYC"] and broker.trades(conn)[0]["note"] == "28 days are up"


def test_a_stop_filled_during_the_day_closes_the_trade():
    conn, api = sqlite3.connect(":memory:"), FakeApi()
    _bought(conn, api)
    broker.sync(conn, [], "2026-11-23", api=api, today="2026-11-23", **QUIET)
    stop_id = broker.trades(conn)[0]["stop_id"]
    api.status[stop_id] = {"status": "filled", "filled_avg_price": "215.4", "filled_at": "2026-11-24T15:00:00Z"}
    api.held = []
    broker.sync(conn, [], "2026-11-24", api=api, today="2026-11-24", **QUIET)
    row = broker.trades(conn)[0]
    assert row["state"] == "closed" and "hit the stop" in row["note"]


def test_an_expired_buy_is_not_bought_and_a_partial_fill_is_kept():
    conn, api = sqlite3.connect(":memory:"), FakeApi()
    broker.sync(conn, [PICK], "2026-11-20", api=api, today="2026-11-22", **QUIET)
    api.status["buy-PAYC-1"] = {"status": "expired", "filled_qty": "0"}
    broker.sync(conn, [], "2026-11-23", api=api, today="2026-11-23", **QUIET)
    assert broker.trades(conn)[0]["state"] == "cancelled"

    conn, api = sqlite3.connect(":memory:"), FakeApi()
    broker.sync(conn, [PICK], "2026-11-20", api=api, today="2026-11-22", **QUIET)
    api.status["buy-PAYC-1"] = {"status": "expired", "filled_qty": "0.1", "filled_avg_price": "243"}
    api.held = [{"symbol": "PAYC", "qty": "0.1", "current_price": "245"}]
    broker.sync(conn, [], "2026-11-23", api=api, today="2026-11-23", **QUIET)
    row = broker.trades(conn)[0]
    assert (row["state"], row["qty"]) == ("filled", 0.1)


def test_an_order_alpaca_has_but_this_mac_lost_is_adopted_not_bought_again():
    conn, api = sqlite3.connect(":memory:"), FakeApi()
    api.listed = [{"client_order_id": "skew-2026-11-20-PAYC", "status": "new", "id": "x", "qty": "0.3", "limit_price": "244.06",
                   "symbol": "PAYC", "side": "buy"}]
    broker.sync(conn, [PICK], "2026-11-21", api=api, today="2026-11-22", **QUIET)
    assert api.sent == []
    row = broker.trades(conn)[0]
    assert (row["symbol"], row["state"], row["stop"], row["until"]) == ("PAYC", "waiting", 215.5, "2026-12-18")


def test_a_timed_out_submit_that_alpaca_kept_is_recorded():
    conn, api = sqlite3.connect(":memory:"), FakeApi()
    api.submit = lambda order: (_ for _ in ()).throw(broker.BrokerError("Could not reach Alpaca: timed out"))
    api.lookup = {"skew-2026-11-20-PAYC": {"id": "kept"}}
    broker.sync(conn, [PICK], "2026-11-20", api=api, today="2026-11-22", **QUIET)
    assert broker.trades(conn)[0]["order_id"] == "kept"


def test_waiting_buys_and_holdings_count_against_the_fund():
    conn, api = sqlite3.connect(":memory:"), FakeApi()
    picks = [{**PICK, "symbol": s} for s in ("A", "B", "C", "D", "E", "F")]
    broker.sync(conn, picks, "2026-11-20", api=api, today="2026-11-22", **QUIET)
    assert len(api.sent) == 5  # 20% each: the sixth finds the fund spent


def test_sync_refuses_a_live_account():
    with pytest.raises(broker.BrokerError):
        broker.sync(sqlite3.connect(":memory:"), [PICK], "d", api=FakeApi(account="LIVE1"), today="2026-11-22", **QUIET)


def test_no_rand_rate_means_no_start():
    with pytest.raises(broker.BrokerError, match="rand rate"):
        broker.sync(sqlite3.connect(":memory:"), [PICK], "d", api=FakeApi(), today="2026-11-22", log=lambda *_: None, rate=None)


def test_client_only_calls_the_paper_server_and_checks_the_account():
    seen = []

    def opener(req, timeout):
        seen.append(req.full_url)
        return io.BytesIO(json.dumps({"account_number": "PA9", "equity": "1"}).encode())

    assert broker.Client("k", "s", opener=opener).account()["account_number"] == "PA9"
    assert seen == ["https://paper-api.alpaca.markets/v2/account"]


def test_client_turns_http_errors_into_broker_errors():
    def opener(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 403, "no", {}, io.BytesIO(b"forbidden"))

    with pytest.raises(broker.BrokerError, match="403"):
        broker.Client("k", "s", opener=opener).positions()


def test_safe_sync_does_nothing_without_keys(monkeypatch):
    monkeypatch.delenv(broker.KEY_ENV, raising=False)
    broker.safe_sync(None, {"swing": [PICK]}, "d")


def test_a_second_update_the_same_day_keeps_tonights_stop():
    conn, api = sqlite3.connect(":memory:"), FakeApi()
    _bought(conn, api)
    broker.sync(conn, [], "2026-11-23", api=api, today="2026-11-23", **QUIET)
    stop = api.sent[-1]
    api.open = [{"id": "s1", "symbol": "PAYC", "client_order_id": stop["client_order_id"]}]
    sent = len(api.sent)
    broker.sync(conn, [], "2026-11-23", api=api, today="2026-11-23", **QUIET)
    assert len(api.sent) == sent and "s1" not in api.cancelled
    assert broker.synced_for(conn) == "2026-11-23"
