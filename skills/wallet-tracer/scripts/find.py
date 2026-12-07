#!/usr/bin/env python3
"""Find a Hyperliquid wallet from a shortened address or a position card.

    # shortened address from a screenshot (0x1f25...f925), optional account value
    python3 find.py short 0x1f25 f925 --account-value 1250000

    # position card: say what would be scanned and how long, without scanning
    python3 find.py plan --coin BTC --side short --entry 48355.4 --size 138.35 --leverage 40

    # run it (resumable; one scan at a time)
    python3 find.py scan --coin BTC --side short --entry 48355.4 --size 138.35 --leverage 40 \\
        --progress scan-btc.json

Candidates = the Hyperliquid leaderboard, plus Hypurrscan's named addresses,
plus your own address file (--addresses, one address per line). A wallet in
none of the three cannot be found: there is no public list of every account.
"""
import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hl  # noqa: E402

# clearinghouseState costs weight 2 of 1,200 per minute per IP: 10 calls/s is
# the ceiling. 6 leaves room for retries and for reading a match afterwards.
DEFAULT_RATE = 6.0


def short_match(rows, prefix, suffix, account_value=None, tolerance=0.05):
    """Leaderboard rows whose address starts and ends with the shown characters."""
    pre, suf = prefix.lower(), suffix.lower()
    if not pre.startswith("0x"):
        pre = "0x" + pre
    hits = []
    for r in rows:
        a = r["ethAddress"].lower()
        if a.startswith(pre) and a.endswith(suf):
            av = float(r["accountValue"])
            value_ok = None
            if account_value:
                value_ok = abs(av - account_value) <= tolerance * account_value
            hits.append({"address": a, "account_value": av,
                         "display_name": r.get("displayName"), "value_matches": value_ok})
    for h in hits:
        if h["value_matches"]:
            h["certainty"] = "certain"       # ends and account value both match
        elif len(hits) == 1 and len(pre) - 2 + len(suf) >= 8:
            h["certainty"] = "probable"      # ends alone; many addresses share short ends
        else:
            h["certainty"] = "possible"
    return hits


def margin_floor(size, entry, leverage):
    """Half the margin the position needs. No floor when the card gives no size."""
    if not size or not entry:
        return 0.0
    return size * entry / (leverage or 50) / 2  # unknown leverage: assume the 50x maximum


def candidates(rows, floor, extra=()):
    """Leaderboard accounts at or above the floor (largest first), then extras. No upper cap."""
    seen, out = set(), []
    for r in sorted(rows, key=lambda r: -float(r["accountValue"])):
        a = r["ethAddress"].lower()
        if float(r["accountValue"]) >= floor and a not in seen:
            seen.add(a)
            out.append(a)
    for a in extra:  # value unknown, so they are always scanned
        a = a.strip().lower()
        if hl.detect_chain(a) == "evm" and a not in seen:
            seen.add(a)
            out.append(a)
    return out


def position_matches(pos, want):
    """pos: one row from hl.perp_state()['positions']; want: the card."""
    if pos["coin"].upper() != want["coin"].upper() or pos["side"] != want["side"]:
        return False
    if want.get("entry"):
        # Screens round the entry; allow the rounding step or 0.05%, whichever is larger.
        step = 10 ** -want.get("entry_decimals", 2) / 2
        if abs(pos["entry"] - want["entry"]) > max(step, want["entry"] * 5e-4):
            return False
    if want.get("size") and abs(pos["size"] - want["size"]) > want["size"] * want.get("size_tolerance", 0.01):
        return False
    if want.get("leverage") and pos["leverage"] != want["leverage"]:
        return False
    return True


class Progress:
    """Progress file: what was asked, what is done, what matched. Safe to resume."""

    def __init__(self, path, want, total):
        self.path, self.lock = path, threading.Lock()
        self.state = {"want": want, "total": total, "done": [], "matches": [],
                      "errors": [], "started": time.time(), "updated": time.time(),
                      "finished": False}
        if os.path.exists(path):
            with open(path) as f:
                old = json.load(f)
            if old.get("want") != want:
                sys.exit(f"{path} belongs to a different search. Use another --progress file.")
            self.state.update(old)
            self.state["total"] = total
        self.done = set(self.state["done"])
        self._since_save = 0

    def record(self, addr, match=None, error=None):
        with self.lock:
            if error:
                self.state["errors"].append({"address": addr, "error": error})
            else:
                self.done.add(addr)
            if match:
                self.state["matches"].append(match)
            self._since_save += 1
            if match or self._since_save >= 100:
                self.save()

    def save(self, finished=False):
        self.state.update(done=sorted(self.done), updated=time.time(),
                          finished=finished or self.state["finished"])
        tmp = self.path + ".part"
        with open(tmp, "w") as f:
            json.dump(self.state, f)
        os.replace(tmp, self.path)
        self._since_save = 0


def take_lock(path):
    """One scan at a time: a second one would trip the shared rate limit."""
    if os.path.exists(path):
        try:
            with open(path) as f:
                pid = int(f.read().strip())
            os.kill(pid, 0)
            sys.exit(f"Another scan is running (pid {pid}). Wait for it or stop it first.")
        except (ValueError, ProcessLookupError, PermissionError, OSError):
            os.remove(path)  # stale lock from a dead scan
    with open(path, "w") as f:
        f.write(str(os.getpid()))


def run_scan(addrs, want, progress, client, dex="", workers=8, stop_on_match=True, log=None):
    stop = threading.Event()

    def work(addr):
        if stop.is_set():
            return
        try:
            st = hl.perp_state(client, addr, dex)
        except Exception as e:
            progress.record(addr, error=repr(e)[:200])
            return
        hit = next((p for p in st["positions"] if position_matches(p, want)), None)
        match = None
        if hit:
            match = {"address": addr, "perp_account_value": st["account_value"], "position": hit}
            if stop_on_match:
                stop.set()
        progress.record(addr, match=match)
        if log and (match or len(progress.done) % 500 == 0):
            log(match)

    todo = [a for a in addrs if a not in progress.done]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(work, todo))
    progress.save(finished=not stop.is_set() or bool(progress.state["matches"]))
    return progress.state


def want_from_args(a):
    entry_decimals = len(str(a.entry).split(".")[1]) if a.entry and "." in str(a.entry) else 0
    want = {"coin": a.coin, "side": a.side, "entry": a.entry, "entry_decimals": entry_decimals,
            "size": a.size, "leverage": a.leverage}
    return {k: v for k, v in want.items() if v is not None}


def load_candidates(a):
    rows = hl.leaderboard_rows()
    floor = a.min_account_value if a.min_account_value is not None else margin_floor(a.size, a.entry, a.leverage)
    extra = []
    if not a.no_aliases:
        try:
            extra += list(hl.cached_json(hl.ALIASES_URL, "aliases").keys())
        except Exception:
            pass
    if a.addresses:
        with open(a.addresses) as f:
            extra += [line.split(",")[0] for line in f if line.strip()]
    return candidates(rows, floor, extra), floor, len(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="job", required=True)
    s = sub.add_parser("short", help="match a shortened address on the leaderboard")
    s.add_argument("prefix")
    s.add_argument("suffix")
    s.add_argument("--account-value", type=float)
    for name in ("plan", "scan"):
        p = sub.add_parser(name)
        p.add_argument("--coin", required=True, help="BTC, or xyz:NVDA with --dex xyz")
        p.add_argument("--side", required=True, choices=["long", "short"])
        p.add_argument("--entry", type=float, help="entry price as shown on the card")
        p.add_argument("--size", type=float, help="position size in coins, if the card shows it")
        p.add_argument("--leverage", type=int)
        p.add_argument("--dex", default="", help="builder dex name; empty = main dex")
        p.add_argument("--min-account-value", type=float,
                       help="override the floor (default: half the margin the position needs)")
        p.add_argument("--addresses", help="your own address file, one per line")
        p.add_argument("--no-aliases", action="store_true", help="skip Hypurrscan named addresses")
        p.add_argument("--rate", type=float, default=DEFAULT_RATE, help="calls per second")
        p.add_argument("--limit", type=int, help="scan only the first N candidates")
        p.add_argument("--all-matches", action="store_true", help="keep going after the first match")
        p.add_argument("--progress", default="wallet-scan-progress.json")
    a = ap.parse_args(argv)

    if a.job == "short":
        hits = short_match(hl.leaderboard_rows(), a.prefix, a.suffix, a.account_value)
        print(json.dumps({"matches": hits, "note": None if hits else
                          "No leaderboard row. Try Hypurrscan globalAliases or your own address file; "
                          "the leaderboard holds only part of all wallets."}, indent=2))
        return 0

    if not a.entry and not a.size:
        sys.exit("A card needs at least an entry price or a size to match on.")
    addrs, floor, lb_total = load_candidates(a)
    if a.limit:
        addrs = addrs[:a.limit]
    want = want_from_args(a)
    eta_min = len(addrs) / a.rate / 60
    plan = {"want": want, "dex": a.dex or "main", "leaderboard_accounts": lb_total,
            "account_value_floor": round(floor, 2), "accounts_to_scan": len(addrs),
            "calls_per_second": a.rate, "estimated_minutes": round(eta_min, 1),
            "floor_basis": "override" if a.min_account_value is not None else
            ("half the margin the position needs" if floor else "no size on the card: no floor"),
            "limits": "Only leaderboard, Hypurrscan-named and your own listed addresses are scanned."}
    if a.job == "plan":
        print(json.dumps(plan, indent=2))
        return 0

    lock = a.progress + ".lock"
    take_lock(lock)
    try:
        progress = Progress(a.progress, want, len(addrs))
        client = hl.Client(limiter=hl.RateLimiter(a.rate), retries=6)
        started = time.time()

        def log(match):
            done = len(progress.done)
            if match:
                print(f"MATCH {match['address']} perp value {match["perp_account_value"]:.0f}", file=sys.stderr)
            else:
                print(f"{done}/{len(addrs)} scanned, {time.time() - started:.0f}s", file=sys.stderr)

        state = run_scan(addrs, want, progress, client, a.dex, stop_on_match=not a.all_matches, log=log)
    finally:
        if os.path.exists(lock):
            os.remove(lock)
    print(json.dumps({"plan": plan, "scanned": len(state["done"]), "matches": state["matches"],
                      "errors": len(state["errors"]), "finished": state["finished"],
                      "result": "found" if state["matches"] else
                      "not found among the scanned accounts (the wallet may be outside the three lists)"},
                     indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
