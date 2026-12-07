"""Offline tests: no network. Run with  python3 -m unittest discover tests"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "skills", "wallet-tracer", "scripts"))
import find  # noqa: E402
import hl  # noqa: E402

ME = "0x" + "a" * 40
FRIEND = "0x" + "b" * 40


class FakeClient:
    """Answers /info from a table; pages by startTime like the real API."""

    def __init__(self, fills=(), ledger=(), page=hl.FILL_PAGE, extra=None):
        self.fills, self.ledger, self.page, self.extra = list(fills), list(ledger), page, extra or {}
        self.calls = 0

    def post(self, body):
        self.calls += 1
        t = body["type"]
        if t == "userFillsByTime":
            return [f for f in self.fills if f["time"] >= body["startTime"]][: self.page]
        if t == "userNonFundingLedgerUpdates":
            return [r for r in self.ledger if r["time"] >= body["startTime"]][: self.page]
        return self.extra[t](body) if callable(self.extra.get(t)) else self.extra.get(t)


def fill(tid, time, coin="BTC", side="B", sz=1.0, px=100.0, start=0.0, pnl=0.0, fee=0.0):
    return {"tid": tid, "oid": tid, "time": time, "coin": coin, "side": side, "sz": str(sz),
            "px": str(px), "startPosition": str(start), "closedPnl": str(pnl), "fee": str(fee),
            "feeToken": "USDC", "dir": ""}


class Paging(unittest.TestCase):
    def test_same_millisecond_fills_survive_a_page_boundary(self):
        # 5 fills, pages of 2, three of them on the same millisecond straddling a boundary.
        fills = [fill(1, 10), fill(2, 20), fill(3, 20), fill(4, 20), fill(5, 30)]
        orig, hl.FILL_PAGE = hl.FILL_PAGE, 2
        try:
            got, meta = hl.fetch_fills(FakeClient(fills, page=2), ME)
        finally:
            hl.FILL_PAGE = orig
        # 3 fills share a millisecond but a page holds 2, so one page is all one
        # millisecond: the pager must say so rather than loop or drop silently.
        self.assertEqual([f["tid"] for f in got][:3], [1, 2, 3])
        self.assertEqual(meta["possibly_missing_at_ms"], [20])

    def test_time_plus_one_would_lose_fills_and_we_do_not(self):
        fills = [fill(1, 10), fill(2, 20), fill(3, 20), fill(4, 30)]
        orig, hl.FILL_PAGE = hl.FILL_PAGE, 3
        try:
            got, meta = hl.fetch_fills(FakeClient(fills, page=3), ME)
        finally:
            hl.FILL_PAGE = orig
        self.assertEqual([f["tid"] for f in got], [1, 2, 3, 4])
        self.assertEqual(meta["possibly_missing_at_ms"], [])
        self.assertEqual(hl.summarize_fills(got)["volume_usd"], 400.0)

    def test_mid_position_start_is_flagged(self):
        got, meta = hl.fetch_fills(FakeClient([fill(1, 10, start=5.0)]), ME)
        self.assertEqual(meta["starts_mid_position"], ["BTC"])

    def test_ledger_rows_sharing_a_hash_are_both_kept(self):
        rows = [
            {"time": 1, "hash": "0x1", "delta": {"type": "deposit", "usdc": "100"}},
            {"time": 1, "hash": "0x1", "delta": {"type": "deposit", "usdc": "50"}},
            {"time": 2, "hash": "0x2", "delta": {"type": "withdraw", "usdc": "30", "fee": "1"}},
        ]
        got = hl.fetch_ledger(FakeClient(ledger=rows, page=2), ME)
        self.assertEqual(len(got), 3)


class Ledger(unittest.TestCase):
    def test_summary(self):
        cctp = "0x6b9e773128f453f5c2c60935ee2de2cbc5390a24"
        rows = [
            {"time": 1, "hash": "a", "delta": {"type": "deposit", "usdc": "1000"}},
            {"time": 2, "hash": "b", "delta": {"type": "send", "user": FRIEND, "destination": ME, "usdcValue": "500"}},
            {"time": 3, "hash": "c", "delta": {"type": "send", "user": ME, "destination": FRIEND, "usdcValue": "200"}},
            {"time": 4, "hash": "d", "delta": {"type": "send", "user": ME, "destination": ME, "usdcValue": "999"}},
            {"time": 5, "hash": "e", "delta": {"type": "send", "user": cctp, "destination": ME, "usdcValue": "50"}},
            {"time": 6, "hash": "f", "delta": {"type": "withdraw", "usdc": "99", "fee": "1"}},
            {"time": 7, "hash": "g", "delta": {"type": "accountClassTransfer", "usdc": "10", "toPerp": True}},
        ]
        s = hl.summarize_ledger(rows, ME.upper().replace("0X", "0x"))
        self.assertEqual(s["deposits_usd"], 1000)
        self.assertEqual(s["withdrawals_usd"], 100)
        self.assertEqual(s["transfers_in_usd"], 550)
        self.assertEqual(s["transfers_out_usd"], 200)
        self.assertEqual(s["net_funding_usd"], 1250)
        self.assertEqual(s["other_rows"]["self_transfer"]["count"], 1)
        by = {p["address"]: p for p in s["counterparties"]}
        self.assertEqual(by[FRIEND]["count"], 2)
        self.assertIsNone(by[FRIEND]["infrastructure"])
        self.assertIn("CCTP", by[cctp]["infrastructure"])
        self.assertIsNotNone(hl.infrastructure_label("0x2000000000000000000000000000000000000abc"))


class Episodes(unittest.TestCase):
    def test_flat_to_flat_flip_and_adds(self):
        fills = [
            fill(1, 1, side="B", sz=1, px=100, start=0),            # open long
            fill(2, 2, side="B", sz=1, px=90, start=1),             # add below entry: into loss
            fill(3, 3, side="B", sz=1, px=110, start=2),            # add above entry: into profit
            fill(4, 4, side="A", sz=3, px=120, start=3, pnl=60, fee=1),   # flat, win
            fill(5, 5, side="A", sz=2, px=100, start=0),            # open short
            fill(6, 6, side="B", sz=3, px=110, start=-2, pnl=-20),  # flip to long 1: loss closes
            fill(7, 7, coin="ETH", side="A", sz=1, px=50, start=4),  # history starts mid-position
            fill(8, 8, coin="ETH", side="A", sz=3, px=50, start=3, pnl=5),
            fill(9, 9, coin="PURR/USDC", side="B", sz=1, px=1, start=0),  # spot: ignored
        ]
        closed, open_eps, adds = hl.episodes(fills)
        self.assertEqual([round(e["net"], 6) for e in closed], [59.0, -20.0, 5.0])
        self.assertEqual([e["partial"] for e in closed], [False, False, True])
        self.assertEqual([e["coin"] for e in open_eps], ["BTC"])
        self.assertEqual(adds["into_loss_usd"], 90)
        self.assertEqual(adds["into_profit_usd"], 110)
        self.assertEqual(adds["chain_breaks"], 0)

    def test_risk_row(self):
        fills = [
            fill(1, 1, sz=1, px=100), fill(2, 2, side="A", sz=1, px=130, start=1, pnl=30),
            fill(3, 3, sz=1, px=100), fill(4, 4, side="A", sz=1, px=90, start=1, pnl=-10),
            fill(5, 5, sz=1, px=100), fill(6, 6, side="A", sz=1, px=90, start=1, pnl=-10),
        ]
        now = {"account_value_usd": 1000.0, "perps": [{"positions": [
            {"coin": "BTC", "side": "long", "notional": 3000.0, "liq_distance": 0.05}]}]}
        r = hl.risk_row(now, fills, {"first_time": 1, "last_time": 6, "history_capped": False})
        self.assertEqual(r["gross_leverage"], 3.0)
        self.assertTrue(r["liq_distance"][0]["flag"])
        self.assertAlmostEqual(r["win_rate"], 1 / 3)
        self.assertEqual(r["payoff"], 3.0)          # avg win 30 / avg loss 10
        self.assertEqual(r["realised_net_usd"], 10.0)
        self.assertEqual(r["realised_without_top4_usd"], 0.0)
        self.assertIsNone(r["adds_into_loss_share"])

    def test_empty_history_leaves_fields_empty(self):
        now = {"account_value_usd": 0.0, "perps": []}
        r = hl.risk_row(now, [], {"first_time": None, "last_time": None})
        for k in ("gross_leverage", "win_rate", "payoff", "top4_share", "realised_net_usd"):
            self.assertIsNone(r[k])


class AccountValue(unittest.TestCase):
    def client(self, mode):
        return FakeClient(extra={
            "perpDexs": [None],
            "clearinghouseState": {"marginSummary": {"accountValue": "400", "totalNtlPos": "0"},
                                   "assetPositions": [], "time": 123},
            "spotClearinghouseState": {"balances": [{"coin": "USDC", "token": 0, "total": "1000"},
                                                    {"coin": "DEAD", "token": 9, "total": "5"}]},
            "spotMetaAndAssetCtxs": [
                {"universe": [{"name": "@9", "tokens": [9, 0]}]},
                # unrelated row first: the join must be by name, not by position
                [{"coin": "@1", "midPx": "7", "dayNtlVlm": "9"}, {"coin": "@9", "midPx": "1.0", "dayNtlVlm": "0.0"}],
            ],
            "userAbstraction": mode, "userVaultEquities": [], "delegatorSummary": {}, "subAccounts": [],
            "portfolio": [["day", {"accountValueHistory": [[1, "1000"]]}]],
        })

    def test_unified_account_is_not_perp_plus_spot(self):
        now = hl.wallet_now(self.client("unifiedAccount"), ME)
        self.assertEqual(now["account_value_usd"], 1000)
        self.assertEqual(now["spot"]["unpriced"], ["DEAD"])   # dead pair: no price, not $5

    def test_standard_account_is_perp_plus_spot(self):
        self.assertEqual(hl.wallet_now(self.client("default"), ME)["account_value_usd"], 1400)


class Labels(unittest.TestCase):
    def test_fillscope_known_traders_is_a_label_source(self):
        orig_rows, orig_cached = hl.leaderboard_rows, hl.cached_json
        hl.leaderboard_rows = lambda: [{"ethAddress": ME, "displayName": None}]
        hl.cached_json = lambda url, name, max_age=3600: (
            {ME.upper().replace("0X", "0x"): ["Some Trader", "handle"]} if "fillscope" in url else {})
        try:
            got = hl.hl_labels(FakeClient(extra={"vaultDetails": None}), ME)
        finally:
            hl.leaderboard_rows, hl.cached_json = orig_rows, orig_cached
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["label"], got[0]["x_handle"]), ("Some Trader", "handle"))
        self.assertIn("Fillscope", got[0]["source"])
        self.assertEqual(hl.fillscope_report_url(ME.upper()), "https://fillscope.vercel.app/w/" + ME)


class Detect(unittest.TestCase):
    def test_chains(self):
        self.assertEqual(hl.detect_chain(ME), "evm")
        self.assertEqual(hl.detect_chain("bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh"), "bitcoin")
        self.assertEqual(hl.detect_chain("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"), "bitcoin")
        self.assertEqual(hl.detect_chain("3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy"), "bitcoin")
        # Solana addresses that begin with 1 or 3 must not be read as Bitcoin.
        self.assertEqual(hl.detect_chain("11111111111111111111111111111111"), "solana")
        self.assertEqual(hl.detect_chain("TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"), "solana")
        self.assertEqual(hl.detect_chain("0x123"), "unknown")


class Find(unittest.TestCase):
    ROWS = [
        {"ethAddress": "0x1f25" + "0" * 32 + "f925", "accountValue": "1000000", "displayName": None},
        {"ethAddress": "0x1f25" + "1" * 32 + "f925", "accountValue": "50", "displayName": "x"},
        {"ethAddress": "0xabcd" + "2" * 32 + "0001", "accountValue": "9000", "displayName": None},
    ]

    def test_short_match_certainty(self):
        hits = find.short_match(self.ROWS, "0x1f25", "f925", account_value=1_010_000)
        self.assertEqual([h["certainty"] for h in hits], ["certain", "possible"])
        only = find.short_match(self.ROWS, "abcd", "0001")
        self.assertEqual(only[0]["certainty"], "probable")   # ends alone are never certain

    def test_floor_is_half_the_margin_and_there_is_no_cap(self):
        self.assertEqual(find.margin_floor(10, 100, 5), 100)
        self.assertEqual(find.margin_floor(None, 100, 5), 0)   # no size on the card: no floor
        got = find.candidates(self.ROWS, 100, extra=[FRIEND, "not-an-address", self.ROWS[2]["ethAddress"]])
        self.assertEqual(got, [self.ROWS[0]["ethAddress"], self.ROWS[2]["ethAddress"], FRIEND])

    def test_position_match_allows_screen_rounding_only(self):
        pos = {"coin": "BTC", "side": "short", "size": 138.35241, "entry": 48355.4, "leverage": 40}
        want = {"coin": "btc", "side": "short", "entry": 48355.4, "entry_decimals": 1, "size": 138.35, "leverage": 40}
        self.assertTrue(find.position_matches(pos, want))
        self.assertFalse(find.position_matches(pos, {**want, "side": "long"}))
        self.assertFalse(find.position_matches(pos, {**want, "entry": 48500.0}))
        self.assertFalse(find.position_matches(pos, {**want, "size": 150}))
        self.assertFalse(find.position_matches(pos, {**want, "leverage": 20}))

    def test_scan_finds_resumes_and_refuses_a_different_search(self):
        addrs = ["0x" + f"{i:040x}" for i in range(1, 40)]
        target = addrs[30]

        def state(body):
            hit = body["user"] == target
            return {"marginSummary": {"accountValue": "10", "totalNtlPos": "0"}, "time": 1,
                    "assetPositions": [{"position": {
                        "coin": "BTC", "szi": "-2", "entryPx": "100", "positionValue": "200",
                        "leverage": {"type": "cross", "value": 10}, "unrealizedPnl": "0",
                        "liquidationPx": "150"}}] if hit else []}

        want = {"coin": "BTC", "side": "short", "entry": 100.0, "entry_decimals": 0, "size": 2.0}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.json")
            client = FakeClient(extra={"clearinghouseState": state})
            # first run: interrupted after 10 accounts
            p1 = find.Progress(path, want, len(addrs))
            find.run_scan(addrs[:10], want, p1, client, workers=1)
            first_calls = client.calls
            self.assertEqual(first_calls, 10)
            # second run resumes: the 10 done accounts are not asked again
            p2 = find.Progress(path, want, len(addrs))
            out = find.run_scan(addrs, want, p2, client, workers=1)
            self.assertEqual(out["matches"][0]["address"], target)
            self.assertEqual(client.calls - first_calls, 21)      # accounts 11..31, then it stops
            with open(path) as f:
                self.assertTrue(json.load(f)["finished"])
            with self.assertRaises(SystemExit):
                find.Progress(path, {**want, "coin": "ETH"}, len(addrs))

    def test_lock_blocks_a_second_scan_and_clears_a_stale_one(self):
        with tempfile.TemporaryDirectory() as d:
            lock = os.path.join(d, "p.json.lock")
            find.take_lock(lock)
            with self.assertRaises(SystemExit):
                find.take_lock(lock)          # our own pid is alive
            with open(lock, "w") as f:
                f.write("999999999")          # dead pid
            find.take_lock(lock)


if __name__ == "__main__":
    unittest.main()
