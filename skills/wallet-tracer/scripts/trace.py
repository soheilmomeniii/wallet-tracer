#!/usr/bin/env python3
"""Read one Hyperliquid wallet: value now, funding, fills, risk row, labels.

    python3 trace.py now     <address>
    python3 trace.py ledger  <address>
    python3 trace.py fills   <address> [--claimed-volume N] [--claimed-pnl N]
    python3 trace.py risk    <address>
    python3 trace.py labels  <address>
    python3 trace.py all     <address>
    python3 trace.py chain   <address>      # evm / solana / bitcoin

Prints JSON. Add --out FILE to also save it, --raw DIR to keep the raw rows.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hl  # noqa: E402


def check_claim(name, got, claimed, tolerance):
    if claimed is None:
        return None
    gap = (got - claimed) / claimed if claimed else float("inf")
    return {"claimed": claimed, "computed": got, "gap": gap, "match": abs(gap) <= tolerance,
            "note": None if abs(gap) <= tolerance else
            f"{name} does not match the claim: rows may be missing or the history is capped"}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("job", choices=["now", "ledger", "fills", "risk", "labels", "all", "chain"])
    ap.add_argument("address")
    ap.add_argument("--claimed-volume", type=float, help="volume a post or screenshot states")
    ap.add_argument("--claimed-pnl", type=float, help="P&L a post or screenshot states")
    ap.add_argument("--tolerance", type=float, default=0.02, help="allowed gap vs a claim (default 2%%)")
    ap.add_argument("--main-dex-only", action="store_true", help="skip builder dexes")
    ap.add_argument("--out", help="also write the JSON here")
    ap.add_argument("--raw", help="directory to save raw ledger and fill rows")
    a = ap.parse_args(argv)

    chain = hl.detect_chain(a.address)
    if a.job == "chain":
        print(json.dumps({"address": a.address, "chain": chain}))
        return 0
    if chain != "evm":
        sys.exit(f"{a.address} looks like a {chain} address; these jobs read Hyperliquid (EVM) only. "
                 "See references/sources.md for other chains.")
    addr = a.address.lower()
    client = hl.Client()
    out = {"address": addr}

    def save_raw(name, rows):
        if a.raw:
            os.makedirs(a.raw, exist_ok=True)
            with open(os.path.join(a.raw, f"{addr}-{name}.json"), "w") as f:
                json.dump(rows, f)

    now = None
    if a.job in ("now", "risk", "all"):
        now = hl.wallet_now(client, addr, all_dexes=not a.main_dex_only)
        if a.job != "risk":
            out["now"] = now
    if a.job in ("ledger", "all"):
        rows = hl.fetch_ledger(client, addr)
        save_raw("ledger", rows)
        out["ledger"] = hl.summarize_ledger(rows, addr)
    if a.job in ("fills", "risk", "all"):
        fills, meta = hl.fetch_fills(client, addr)
        save_raw("fills", fills)
        summary = hl.summarize_fills(fills)
        cover = hl.fill_coverage(client, addr, summary["volume_usd"])
        cov = cover["coverage"]
        meta["history_capped"] = bool(meta["starts_mid_position"]) or (cov is not None and cov < 0.98)
        meta.update(cover)
        if a.job != "risk":
            out["fills"] = {**meta, **summary}
            out["fills"]["by_coin"] = summary["by_coin"][:15]
            checks = {
                "volume": check_claim("volume", summary["volume_usd"], a.claimed_volume, a.tolerance),
                "pnl": check_claim("net P&L", summary["net_pnl_usd"], a.claimed_pnl, a.tolerance),
            }
            out["fills"]["claim_checks"] = {k: v for k, v in checks.items() if v}
            if meta["history_capped"]:
                out["fills"]["warning"] = (
                    "The public API has dropped this wallet's older fills"
                    + (f" (the fills cover {cov:.0%} of all-time volume)" if cov is not None else "")
                    + ". Totals cover the fill window only; do not match them to an all-time claim.")
        if a.job in ("risk", "all"):
            out["risk"] = hl.risk_row(now, fills, meta)
            # Read the habits score and tier here before giving a wallet type tag.
            out["fillscope_report"] = hl.fillscope_report_url(addr)
    if a.job in ("labels", "all"):
        labels = hl.hl_labels(client, addr)
        out["labels"] = [x for x in labels if x["label"]] or "unlabelled"
        out["label_sources_down"] = [x["source"] for x in labels if not x["label"]]
    out["api_calls"] = client.calls

    text = json.dumps(out, indent=2)
    if a.out:
        with open(a.out, "w") as f:
            f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
