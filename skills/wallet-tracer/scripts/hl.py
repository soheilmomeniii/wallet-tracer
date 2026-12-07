"""Hyperliquid public-API client and the maths for wallet-tracer.

Standard library only. Every number the skill reports should come from here,
not from prose. Import it, or use the CLIs next to it (trace.py, find.py).
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request

INFO_URL = "https://api.hyperliquid.xyz/info"
LEADERBOARD_URL = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"
ALIASES_URL = "https://api.hypurrscan.io/globalAliases"
FILLSCOPE = "https://fillscope.vercel.app"
FILLSCOPE_KNOWN_URL = FILLSCOPE + "/app/known.json"  # {address: [name, x_handle]}


def fillscope_report_url(addr):
    """The Fillscope trade review for a wallet: habits score, tier, leak tags."""
    return f"{FILLSCOPE}/w/{addr.lower()}"

FILL_PAGE = 2000  # userFillsByTime returns at most this many rows per call
# The public API does not keep full fill history. The docs say "only the 10000
# most recent fills"; on 7 Dec 2026 a busy wallet returned 82,000 fills covering
# its last 9 days and nothing older. So the cut is measured per wallet (see
# fill_coverage), never assumed.

# Not related wallets: bridges and system addresses that every account touches.
INFRASTRUCTURE = {
    "0x2df1c51e09aecf9cacb7bc98cb1742757f163df7": "Hyperliquid bridge (Arbitrum)",
    "0xa95d9c1f655341597c94393fddc30cf3c08e4fce": "CCTP forwarder (Arbitrum)",
    "0x6b9e773128f453f5c2c60935ee2de2cbc5390a24": "CCTP forwarder (HL side)",
    "0xa822a9ceb6d6cb5b565bd10098abcfa9cf18d748": "Unit bridge account",
}
SYSTEM_PREFIX = "0x20000000000000000000000000000000"  # HL system/token addresses


def infrastructure_label(addr):
    a = (addr or "").lower()
    if a in INFRASTRUCTURE:
        return INFRASTRUCTURE[a]
    if a.startswith(SYSTEM_PREFIX):
        return "Hyperliquid system address"
    return None


# --------------------------------------------------------------------------- #
# Address detection
# --------------------------------------------------------------------------- #
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _b58decode(s):
    n = 0
    for ch in s:
        n = n * 58 + _B58.index(ch)
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return b"\x00" * (len(s) - len(s.lstrip("1"))) + raw


def detect_chain(addr):
    """Return 'evm', 'bitcoin', 'solana' or 'unknown'.

    Legacy Bitcoin addresses (1..., 3...) and Solana addresses are both
    Base58 and overlap in length, so Bitcoin is decided by its checksum,
    never by the first character.
    """
    a = addr.strip()
    if len(a) == 42 and a[:2].lower() == "0x":
        try:
            int(a[2:], 16)
            return "evm"
        except ValueError:
            return "unknown"
    if a.lower().startswith("bc1") and 14 <= len(a) <= 74:
        return "bitcoin"
    if a and all(c in _B58 for c in a):
        if 26 <= len(a) <= 35 and a[0] in "13":
            raw = _b58decode(a)
            if len(raw) == 25 and hashlib.sha256(
                hashlib.sha256(raw[:21]).digest()
            ).digest()[:4] == raw[21:]:
                return "bitcoin"
        if 32 <= len(a) <= 44 and len(_b58decode(a)) == 32:
            return "solana"
    return "unknown"


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
class RateLimiter:
    """At most `per_second` calls, shared across threads; pause() backs all off."""

    def __init__(self, per_second):
        self.gap = 1.0 / per_second
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next_at)
            self.next_at = at + self.gap
        if at > now:
            time.sleep(at - now)

    def pause(self, seconds):
        with self.lock:
            self.next_at = max(self.next_at, time.monotonic() + seconds)


class Client:
    """POST /info with retries and backoff. Pass `limiter` to pace a scan."""

    def __init__(self, limiter=None, retries=5, timeout=60, opener=None):
        self.limiter = limiter
        self.retries = retries
        self.timeout = timeout
        self._open = opener or urllib.request.urlopen
        self.calls = 0

    def post(self, body):
        data = json.dumps(body).encode()
        err = None
        for attempt in range(self.retries):
            if self.limiter:
                self.limiter.wait()
            req = urllib.request.Request(
                INFO_URL, data=data, headers={"Content-Type": "application/json"}
            )
            try:
                self.calls += 1
                with self._open(req, timeout=self.timeout) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                err = e
                if e.code not in (429, 500, 502, 503, 504):
                    raise
                wait = min(60, 2 ** attempt * (5 if e.code == 429 else 1))
            except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError) as e:
                err = e
                wait = min(30, 2 ** attempt)
            if self.limiter:
                self.limiter.pause(wait)
            else:
                time.sleep(wait)
        raise RuntimeError(f"Hyperliquid info call failed after {self.retries} tries: {err!r}")


def get_json(url, timeout=180):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read())


def cached_json(url, name, max_age=3600):
    """Fetch a large public file once per hour (the leaderboard is ~38 MB)."""
    path = os.path.join(tempfile.gettempdir(), f"wallet-tracer-{name}.json")
    if os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age:
        with open(path) as f:
            return json.load(f)
    data = get_json(url)
    tmp = path + ".part"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)
    return data


def leaderboard_rows():
    return cached_json(LEADERBOARD_URL, "leaderboard")["leaderboardRows"]


# --------------------------------------------------------------------------- #
# Paging
# --------------------------------------------------------------------------- #
def _page_all(fetch, key, full_page=None, max_pages=5000):
    """Page forward from the LAST ROW'S time (not time + 1).

    Rows that share a millisecond are real and separate, so the next page
    starts on the same millisecond and duplicates are dropped by `key`.
    Stops on an empty or short page. When a page adds nothing new the pager
    steps to time + 1; if that page was full and sat on one millisecond, rows
    on that millisecond may be missing, and the millisecond is returned.
    """
    rows, seen, start, suspect_ms = [], set(), 0, []
    for _ in range(max_pages):
        page = fetch(start) or []
        fresh = 0
        for row in page:
            k = key(row)
            if k not in seen:
                seen.add(k)
                rows.append(row)
                fresh += 1
        if not page or (full_page and len(page) < full_page):
            break
        last = max(r["time"] for r in page)
        if fresh == 0:
            if full_page and len(page) >= full_page and min(r["time"] for r in page) == last:
                suspect_ms.append(last)
            start = last + 1
        else:
            start = last
    rows.sort(key=lambda r: r["time"])  # stable: keeps API order inside a millisecond
    return rows, suspect_ms


def fetch_fills(client, addr):
    """All fills the API still has, oldest first. Returns (fills, meta)."""
    fills, skipped = _page_all(
        lambda t: client.post({"type": "userFillsByTime", "user": addr, "startTime": t}),
        key=lambda f: f["tid"],
        full_page=FILL_PAGE,
    )
    first_seen, mid = set(), []
    for f in fills:
        if f["coin"] not in first_seen and not is_spot(f["coin"]):
            first_seen.add(f["coin"])
            if abs(_f(f["startPosition"])) > 1e-9:
                mid.append(f["coin"])
    meta = {
        "count": len(fills),
        "first_time": fills[0]["time"] if fills else None,
        "last_time": fills[-1]["time"] if fills else None,
        # Coins whose first fill already had a position: older fills are gone.
        "starts_mid_position": mid,
        "possibly_missing_at_ms": skipped,
    }
    return fills, meta


def fill_coverage(client, addr, fills_volume):
    """Share of the wallet's all-time volume that the returned fills cover.

    `portfolio` reports all-time volume independently of fill history, so this
    measures how much history the fills endpoint has dropped.
    """
    try:
        pf = dict(client.post({"type": "portfolio", "user": addr}))
        all_time = _f(pf["allTime"]["vlm"])
    except Exception:
        return {"all_time_volume_usd": None, "coverage": None}
    return {"all_time_volume_usd": all_time,
            "coverage": fills_volume / all_time if all_time else None}


def fetch_ledger(client, addr):
    """Every deposit, withdrawal and transfer, oldest first."""
    rows, _ = _page_all(
        lambda t: client.post(
            {"type": "userNonFundingLedgerUpdates", "user": addr, "startTime": t}
        ),
        # One transaction hash can carry more than one ledger row.
        key=lambda r: (r["hash"], json.dumps(r["delta"], sort_keys=True)),
    )
    return rows


# --------------------------------------------------------------------------- #
# Wallet now
# --------------------------------------------------------------------------- #
def perp_dexes(client):
    return [""] + [d["name"] for d in client.post({"type": "perpDexs"}) if d]


def _f(x):
    return float(x) if x not in (None, "") else 0.0


def perp_state(client, addr, dex=""):
    body = {"type": "clearinghouseState", "user": addr}
    if dex:
        body["dex"] = dex
    st = client.post(body)
    positions = []
    for ap in st.get("assetPositions", []):
        p = ap["position"]
        szi = _f(p["szi"])
        if szi == 0:
            continue
        notional = _f(p["positionValue"])
        mark = notional / abs(szi)
        liq = _f(p.get("liquidationPx")) or None
        positions.append({
            "coin": p["coin"],
            "side": "long" if szi > 0 else "short",
            "size": abs(szi),
            "entry": _f(p["entryPx"]),
            "mark": mark,
            "notional": notional,
            "leverage": p["leverage"]["value"],
            "margin_mode": p["leverage"]["type"],
            "unrealized_pnl": _f(p["unrealizedPnl"]),
            "liquidation_px": liq,
            "liq_distance": abs(liq - mark) / mark if liq else None,
        })
    return {
        "dex": dex or "main",
        "account_value": _f(st["marginSummary"]["accountValue"]),
        "notional": _f(st["marginSummary"]["totalNtlPos"]),
        "positions": positions,
        "time": st.get("time"),
    }


def spot_state(client, addr):
    """Spot balances priced only from live USDC pairs; the rest are listed unpriced."""
    bal = client.post({"type": "spotClearinghouseState", "user": addr}).get("balances", [])
    bal = [b for b in bal if _f(b["total"]) != 0]
    prices = {0: 1.0}
    if any(b["token"] != 0 for b in bal):
        meta, ctxs = client.post({"type": "spotMetaAndAssetCtxs"})
        # Join by pair name: the two lists are not the same length or order.
        by_name = {c.get("coin"): c for c in ctxs}
        for pair in meta["universe"]:
            ctx = by_name.get(pair["name"])
            if not ctx:
                continue
            base, quote = pair["tokens"]
            # A dead pair shows a stale mark of 1.0, so require a mid and volume.
            if quote == 0 and ctx.get("midPx") and _f(ctx.get("dayNtlVlm")) > 0:
                prices[base] = _f(ctx["midPx"])
    out, unpriced = [], []
    for b in bal:
        px = prices.get(b["token"])
        if px is None:
            unpriced.append(b["coin"])
            continue
        out.append({"coin": b["coin"], "amount": _f(b["total"]), "usd": _f(b["total"]) * px})
    out.sort(key=lambda r: -r["usd"])
    return {"usd": sum(r["usd"] for r in out), "balances": out, "unpriced": unpriced}


SHARED_COLLATERAL_MODES = ("unifiedAccount", "portfolioMargin")


def wallet_now(client, addr, all_dexes=True):
    """Value and positions now.

    In a unified or portfolio-margin account the perp account value is a view
    of the same collateral that sits in spot, so the two must NOT be added:
    the account is worth its spot value. Only a standard account is perp + spot.
    The `portfolio` endpoint's own figure is returned as a cross-check.
    """
    dexes = perp_dexes(client) if all_dexes else [""]
    perps = [perp_state(client, addr, d) for d in dexes]
    perps = [p for p in perps if p["dex"] == "main" or p["account_value"] or p["positions"]]
    spot = spot_state(client, addr)
    mode = client.post({"type": "userAbstraction", "user": addr}) or "default"
    vaults = client.post({"type": "userVaultEquities", "user": addr}) or []
    vault_usd = sum(_f(v.get("equity")) for v in vaults)
    staking = client.post({"type": "delegatorSummary", "user": addr}) or {}
    subs = client.post({"type": "subAccounts", "user": addr}) or []
    perp_value = sum(p["account_value"] for p in perps)
    shared = mode in SHARED_COLLATERAL_MODES
    account_value = spot["usd"] if shared else perp_value + spot["usd"]
    reported = None
    try:
        hist = dict(client.post({"type": "portfolio", "user": addr}))["day"]["accountValueHistory"]
        reported = _f(hist[-1][1]) if hist else None
    except Exception:
        pass
    return {
        "address": addr,
        "data_time_ms": perps[0]["time"] or int(time.time() * 1000),
        "account_mode": mode,
        "perps": perps,
        "perp_account_value": perp_value,
        "spot": spot,
        "account_value_usd": account_value,
        "account_value_rule": "spot only (perp value is the same collateral)" if shared
                              else "perp + spot",
        "portfolio_endpoint_value_usd": reported,
        "vault_usd": vault_usd,
        "vaults": [{"vault": v.get("vaultAddress"), "usd": _f(v.get("equity"))} for v in vaults],
        "staking_hype": {k: _f(staking.get(k)) for k in
                         ("delegated", "undelegated", "totalPendingWithdrawal")},
        # Sub-accounts and staked HYPE are listed, not added: read and price them separately.
        "sub_accounts": [s.get("subAccountUser") for s in subs],
        "total_usd": account_value + vault_usd,
    }


# --------------------------------------------------------------------------- #
# Funding ledger
# --------------------------------------------------------------------------- #
def summarize_ledger(rows, addr):
    """Money in and out by counterparty. Internal moves are counted, not summed."""
    me = addr.lower()
    dep = wd = 0.0
    parties, other = {}, {}

    def party(a):
        a = a.lower()
        return parties.setdefault(a, {
            "address": a, "usd_in": 0.0, "usd_out": 0.0, "count": 0,
            "first_time": None, "last_time": None,
            "infrastructure": infrastructure_label(a),
        })

    for r in rows:
        d, t = r["delta"], r["time"]
        kind = d["type"]
        if kind == "deposit":
            dep += _f(d["usdc"])
        elif kind == "withdraw":
            wd += _f(d["usdc"]) + _f(d.get("fee"))
        elif kind in ("send", "spotTransfer", "internalTransfer"):
            src, dst = d.get("user", "").lower(), d.get("destination", "").lower()
            usd = _f(d.get("usdcValue", d.get("usdc")))
            if src == dst == me:           # perp <-> spot <-> dex, same wallet
                o = other.setdefault("self_transfer", {"count": 0, "usd": 0.0})
                o["count"] += 1
                o["usd"] += usd
                continue
            p = party(dst if src == me else src)
            p["usd_out" if src == me else "usd_in"] += usd
            p["count"] += 1
            p["first_time"] = t if p["first_time"] is None else min(p["first_time"], t)
            p["last_time"] = t if p["last_time"] is None else max(p["last_time"], t)
        else:
            o = other.setdefault(kind, {"count": 0, "usd": 0.0})
            o["count"] += 1
            o["usd"] += _f(d.get("usdc", d.get("usdcValue")))
    plist = sorted(parties.values(), key=lambda p: -(p["usd_in"] + p["usd_out"]))
    t_in = sum(p["usd_in"] for p in plist)
    t_out = sum(p["usd_out"] for p in plist)
    return {
        "rows": len(rows),
        "first_time": rows[0]["time"] if rows else None,
        "last_time": rows[-1]["time"] if rows else None,
        "deposits_usd": dep,
        "withdrawals_usd": wd,
        "transfers_in_usd": t_in,
        "transfers_out_usd": t_out,
        "net_funding_usd": dep + t_in - wd - t_out,
        "counterparties": plist,
        "other_rows": other,
    }


# --------------------------------------------------------------------------- #
# Fills
# --------------------------------------------------------------------------- #
def _fee_usd(f):
    fee = _f(f.get("fee"))
    # Spot buys pay the fee in the token bought; convert at the fill price.
    return fee if f.get("feeToken", "USDC") == "USDC" else fee * _f(f["px"])


def is_spot(coin):
    return coin.startswith("@") or "/" in coin


def summarize_fills(fills):
    vol = pnl = fees = 0.0
    by_coin = {}
    for f in fills:
        n = _f(f["px"]) * _f(f["sz"])
        vol += n
        pnl += _f(f.get("closedPnl"))
        fees += _fee_usd(f)
        c = by_coin.setdefault(f["coin"], {"coin": f["coin"], "volume": 0.0, "closed_pnl": 0.0, "fees": 0.0, "fills": 0})
        c["volume"] += n
        c["closed_pnl"] += _f(f.get("closedPnl"))
        c["fees"] += _fee_usd(f)
        c["fills"] += 1
    return {
        "volume_usd": vol,
        "closed_pnl_usd": pnl,
        "fees_usd": fees,
        "net_pnl_usd": pnl - fees,   # funding payments are NOT in fills
        "by_coin": sorted(by_coin.values(), key=lambda c: -c["volume"]),
    }


def episodes(fills, eps=1e-9):
    """Flat-to-flat perp episodes per coin, plus how the adds were made.

    An add "into loss" is an add at a price worse for the position than its
    running average entry has moved to (long below entry, short above):
    averaging down. An add "into profit" is the reverse: pyramiding.
    """
    closed, open_eps, state, last_after = [], [], {}, {}
    add_loss = add_profit = 0.0
    breaks = 0
    # Stable sort by time only: within one millisecond the API order is the
    # execution order, and tid is not monotonic.
    for f in sorted(fills, key=lambda x: x["time"]):
        coin = f["coin"]
        if is_spot(coin):
            continue
        sz, px = _f(f["sz"]), _f(f["px"])
        signed = sz if f["side"] == "B" else -sz
        start = _f(f["startPosition"])
        after = start + signed
        if coin in last_after and abs(last_after[coin] - start) > 1e-6 * max(1.0, abs(start)):
            breaks += 1  # a fill between these two is missing or out of order
        last_after[coin] = after
        ep = state.get(coin)
        if ep is None:
            ep = state[coin] = {
                "coin": coin, "start_time": f["time"], "pnl": 0.0, "fees": 0.0,
                "fills": 0, "peak_notional": 0.0, "avg": None,
                # History starts mid-position when the 10,000-fill cap cut it.
                "partial": abs(start) > eps,
            }
        ep["fills"] += 1
        ep["pnl"] += _f(f.get("closedPnl"))
        ep["fees"] += _fee_usd(f)
        increasing = abs(after) > abs(start) + eps and start * signed >= 0
        if increasing:
            if abs(start) > eps and ep["avg"] is not None:
                against = px < ep["avg"] if start > 0 else px > ep["avg"]
                if against:
                    add_loss += sz * px
                else:
                    add_profit += sz * px
            if ep["avg"] is None or abs(start) <= eps:
                ep["avg"] = px
            else:
                ep["avg"] = (ep["avg"] * abs(start) + px * sz) / (abs(start) + sz)
        ep["peak_notional"] = max(ep["peak_notional"], abs(after) * px, abs(start) * px)
        flipped = start * after < 0
        if abs(after) <= eps or flipped:
            ep["end_time"] = f["time"]
            ep["net"] = ep["pnl"] - ep["fees"]
            ep.pop("avg")
            closed.append(ep)
            del state[coin]
            if flipped:  # the remainder opens a new episode on the other side
                state[coin] = {
                    "coin": coin, "start_time": f["time"], "pnl": 0.0, "fees": 0.0,
                    "fills": 0, "peak_notional": abs(after) * px, "avg": px, "partial": False,
                }
    for ep in state.values():
        ep.pop("avg")
        ep["net"] = ep["pnl"] - ep["fees"]
        open_eps.append(ep)
    return closed, open_eps, {"into_loss_usd": add_loss, "into_profit_usd": add_profit,
                              "chain_breaks": breaks}


def risk_row(now, fills, fills_meta):
    """The risk row. A field is None when the data cannot support it."""
    positions = [p for d in now["perps"] for p in d["positions"]]
    notional = sum(p["notional"] for p in positions)
    equity = now["account_value_usd"]
    closed, open_eps, adds = episodes(fills)
    full = [e for e in closed if not e["partial"]]
    wins = [e["net"] for e in full if e["net"] > 0]
    losses = [-e["net"] for e in full if e["net"] < 0]
    realised = sum(e["net"] for e in full)
    top4 = sorted(full, key=lambda e: -e["net"])[:4]
    top4_sum = sum(e["net"] for e in top4)
    add_total = adds["into_loss_usd"] + adds["into_profit_usd"]
    return {
        "gross_leverage": notional / equity if equity > 0 else None,
        "liq_distance": [
            {"coin": p["coin"], "side": p["side"], "distance": p["liq_distance"],
             "flag": p["liq_distance"] is not None and p["liq_distance"] < 0.10}
            for p in positions
        ],
        "adds_into_loss_share": adds["into_loss_usd"] / add_total if add_total else None,
        "adds_into_loss_flag": bool(add_total) and adds["into_loss_usd"] / add_total > 0.25,
        "episodes_closed": len(full),
        "episodes_partial": len(closed) - len(full),
        "episodes_open": len(open_eps),
        "position_chain_breaks": adds["chain_breaks"],
        "win_rate": len(wins) / len(full) if full else None,
        # payoff = average win / average loss (above 1 means wins are bigger)
        "payoff": (sum(wins) / len(wins)) / (sum(losses) / len(losses)) if wins and losses else None,
        "avg_win_usd": sum(wins) / len(wins) if wins else None,
        "avg_loss_usd": sum(losses) / len(losses) if losses else None,
        "realised_net_usd": realised if full else None,
        "top4_share": top4_sum / realised if full and realised > 0 else None,
        "realised_without_top4_usd": realised - top4_sum if full else None,
        "peak_open_gain_usd": None,  # needs price history; not derivable from fills
        "fill_window": [fills_meta["first_time"], fills_meta["last_time"]],
        "history_capped": fills_meta.get("history_capped"),
    }


# --------------------------------------------------------------------------- #
# Labels
# --------------------------------------------------------------------------- #
def hl_labels(client, addr):
    a = addr.lower()
    out = []
    for r in leaderboard_rows():
        if r["ethAddress"].lower() == a and r.get("displayName"):
            out.append({"label": r["displayName"], "source": "Hyperliquid leaderboard displayName"})
            break
    try:
        aliases = cached_json(ALIASES_URL, "aliases")
        hit = next((v for k, v in aliases.items() if k.lower() == a), None)
        if hit:
            out.append({"label": hit, "source": "Hypurrscan globalAliases"})
    except Exception as e:  # a label source being down is a gap, not a failure
        out.append({"label": None, "source": f"Hypurrscan globalAliases unreachable: {e!r}"})
    try:
        known = cached_json(FILLSCOPE_KNOWN_URL, "fillscope-known")
        hit = next((v for k, v in known.items() if k.lower() == a), None)
        if hit:
            out.append({"label": hit[0], "x_handle": hit[1] or None,
                        "source": "Fillscope known traders (a third-party tag; open /top for its source)"})
    except Exception as e:
        out.append({"label": None, "source": f"Fillscope known traders unreachable: {e!r}"})
    try:
        v = client.post({"type": "vaultDetails", "vaultAddress": addr})
        if v and v.get("name"):
            out.append({"label": f"vault: {v['name']}", "source": "Hyperliquid vaultDetails"})
    except Exception:
        pass
    return out
