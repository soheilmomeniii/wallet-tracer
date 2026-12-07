---
name: wallet-tracer
description: Finds one crypto wallet and reports what it holds. Use for "find this wallet", "whose wallet is this", "what is this wallet worth", or a post, tracker screenshot, position card, trader name or address on Hyperliquid, with balance reads on EVM chains, Solana and Bitcoin. Returns the address with proof, value now, where the money came from, and what could not be checked.
---

# Wallet tracer

## When to use it

Use it when someone says "find me this wallet", "find this wallet and send it", "whose wallet is this", or sends a post, a tracker screenshot, a position card, a trader name or an address and wants the wallet behind it.

Finding a wallet works on Hyperliquid only. On EVM chains, Solana and Bitcoin the skill reads a known address; it does not find one.

Do not use it for:
- top holders, unlock wallets or exchange flows of a token: that is a token check, not a wallet find;
- whale lists and daily scans: that is a scan job, not a one-wallet trace.

Public on-chain data only. Never name the person behind an unlabelled wallet, because a wrong name pins a real person on a guess. Never give any tool a private key or sign anything. Do every sum with the scripts in `scripts/`, because these numbers get forwarded.

## Scripts

Python 3.9+, standard library only. Run them from the skill folder.

| Job | Command |
|---|---|
| Which chain is this address | `python3 scripts/trace.py chain <address>` |
| Shortened address to full address | `python3 scripts/find.py short 0x1f25 f925 --account-value 1250000` |
| What a card scan would cost | `python3 scripts/find.py plan --coin BTC --side short --entry 48355.4 --size 138.35 --leverage 40` |
| Run the card scan | `python3 scripts/find.py scan ...same flags... --progress scan.json` |
| Value and positions now | `python3 scripts/trace.py now <address>` |
| Where the money came from | `python3 scripts/trace.py ledger <address>` |
| Fills, volume, P&L | `python3 scripts/trace.py fills <address> --claimed-volume N --claimed-pnl N` |
| Risk row | `python3 scripts/trace.py risk <address>` |
| Labels | `python3 scripts/trace.py labels <address>` |
| All of the above | `python3 scripts/trace.py all <address> --out trace.json` |

Each prints JSON. Report from that JSON; do not retype or re-add the numbers.

## Steps

1. **Read the input yourself.** Open the post text and download every image and read it, because the screenshot, not the tweet text, holds the address and the numbers. If x.com will not load, fetch the post another way and say that x.com failed.

2. **Get the address, and say how sure you are.**
   - a. Full address shown: use it. Certain.
   - b. Shortened address (`0x1f25...f925`) and an account value: run `find.py short`. It keeps leaderboard rows whose address starts and ends with those characters. Ends plus account value matching is certain; ends alone is probable at best, because many addresses share short ends. No row: look the ends up in `globalAliases` (`references/sources.md`).
   - c. Only a name: look it up in the label sources (step 6). If no source gives a verified address, stop and ask for one. Do not trace a remembered, ENS-lookalike or guessed address, because it may belong to someone else.
   - d. Only a position card (coin, side, entry, leverage, no address):
     1. Check it is a Hyperliquid position. A CEX card (`ZECUSDT Perp`, IM/MM columns) or a hand-drawn chart position has no wallet to find; say so and stop.
     2. Run `find.py plan`. Before any scan, send one short message with its numbers: how many accounts, how many minutes, and which lists are covered. Ask for the size or account value and where the screenshot came from. Without a size there is no floor and the scan covers every listed account.
     3. Never set a size floor the card does not support. The script uses half the margin the position needs, and no upper cap; do not override it without evidence.
     4. Run `find.py scan` in the background. It writes a progress file, resumes from it, and refuses to start while another scan runs. Speak again only on a match, a stall, or the end.
     5. The scan covers three lists only: the Hyperliquid leaderboard, Hypurrscan's named addresses, and your own address file if you pass one. There is no public list of every account. "Not found" means "not in those lists"; say it that way.

3. **Read the wallet now.** `trace.py now`. It reads every perp dex, spot, vaults, staking and sub-accounts, and the account mode. In a unified or portfolio-margin account the perp value and the spot balance are the same money: the script reports the spot value as the account value and does not add them. Use its `account_value_usd`, never perp plus spot by hand. Other chains and venues: only when asked, or when the funding ledger shows money going there (`references/sources.md`).

4. **Where the money came from.** `trace.py ledger`. It pages the full ledger from the last row's `time` (not `time + 1`), drops exact duplicate rows, and sums deposits, withdrawals and transfers by counterparty. Compare `net_funding_usd` with any all-time P&L the screenshot shows: large deposits against a big loss mean recycled capital, not a fresh small account. Counterparties marked `infrastructure` (bridges, the CCTP forwarder, `0x2000...` system addresses) are not related wallets.

5. **Fills, when the ask needs volume, P&L or style.** `trace.py fills`, with `--claimed-volume` and `--claimed-pnl` when the post states them. It pages from the last fill's `time` and drops duplicates by `tid`, because fills that share a millisecond are real trades.
   - The public API drops old fills. The script measures this as `coverage` (fills volume against the wallet's all-time volume). When `history_capped` is true, the totals cover the fill window only: state the window and do not compare them with an all-time claim.
   - When history is complete and a claim check fails, rows are missing; fix it before reporting.
   - Then run `trace.py risk` for the risk row (`references/sources.md`).
   - Before giving a wallet type tag, check Fillscope: open the `fillscope_report` link from the risk output and read the habits score and tier. No browser: tag `unknown` and say Fillscope was not read.

6. **Labels.** `trace.py labels` for Hyperliquid (leaderboard name, Hypurrscan, Fillscope known traders, vaults), then the other label sources in order, keeping the source of each label. No label anywhere: write `unlabelled`. A guess from size or behaviour goes in a separate `likely` line.

7. **Reply.** In this order:
   - the full address in backticks, then a Hyperliquid trader link such as [Hyperdash](https://hyperdash.info/trader/<address>) (an explorer link for non-Hyperliquid chains);
   - match certainty and the evidence;
   - value now and open positions, with the data time;
   - funding summary;
   - risk row, if fills were read, with the fill window;
   - label and source;
   - gaps: what was not read or checked.
   Related wallets, CSV and other chains only when asked.

## Before you finish

- Every address in the reply has its trader or explorer link.
- The match certainty (certain, probable, possible) is stated with its evidence.
- Every number came from the scripts, and the data time is stated.
- The account value is the script's `account_value_usd`, not perp plus spot.
- If fills were read and the source states volume or P&L, your totals match it, or you say they do not and why (missing rows, or history capped).
- No scan is still running without the user knowing; any scan you stopped is reported with how far it got.
- Any wallet type tag has the Fillscope score and tier beside it, or the tag is `unknown`.
- Gaps are listed.

## Mistakes to avoid

- 25 Nov 2026, a loan trace: a half-remembered address was someone else's wallet. Ask for a verified address instead.
- 27 Nov 2026, a public "small account that grew" post: the ledger showed far more deposited than the post claimed, and a large all-time loss. Read the funding ledger before repeating a post's story.
- 27 Nov 2026, a tracker post: the wallet went out without a trader link, and the user had to ask for it.
- 30 Nov 2026, a public post: paging fills from `time + 1` dropped same-millisecond fills and volume came out low. The totals check against the post caught it.
- 30 Nov 2026, a perp card: a size floor was picked with no evidence on the card, the scan stalled on rate limits, and per-candidate updates buried the answer.
- 1 Dec 2026, a chart screenshot: it was a hand-drawn position, yet a long scan ran and found nothing.
- 5 Dec 2026, a perp card: a large scan started without asking for size or source. The user stopped the wait, and "not found" came the next day.
- 7 Dec 2026, a review of this skill: perp value plus spot USDC on a unified account gave $1.7M for a $1.0M wallet, and pricing spot tokens by list position valued a dust balance at $164M. Use the script's account value and its name-matched prices.
