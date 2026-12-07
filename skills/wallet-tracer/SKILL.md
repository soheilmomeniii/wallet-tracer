---
name: wallet-tracer
description: Find me this wallet. Take a post, screenshot, trader name or address, pin down the exact wallet with proof, and send it back with what it holds now, where its money came from, and what could not be checked.
---

# Wallet tracer

## When to use it

Use it when someone says "find me this wallet", "find this wallet and send it", "whose wallet is this", or sends a post, a tracker screenshot, a trader name or an address and wants the wallet behind it.

Do not use it for:
- a position card with no address at all: do step 2d, then the paced scan in `references/sources.md`, because the scan is a separate, slow job with its own progress file;
- top holders, unlock wallets or exchange flows of a token: that is a token check, not a wallet find;
- whale lists and daily scans: that is a scan job, not a one-wallet trace.

Public on-chain data only. Never name the person behind an unlabelled wallet, because a wrong name pins a real person on a guess. Never give any tool a private key or sign anything. Do every sum in code, because these numbers get forwarded.

## Steps

1. **Read the input yourself.** Open the post text and download every image and read it, because the screenshot, not the tweet text, holds the address and the numbers. If x.com will not load, fetch the post another way and say that x.com failed.

2. **Get the address, and say how sure you are.**
   - a. Full address shown: use it. Certain.
   - b. Shortened address (`0x1f25...f925`) and an account value: load the Hyperliquid leaderboard (`references/sources.md`) and keep rows whose address starts and ends with those characters. Ends plus account value matching is certain; ends alone is probable, because many addresses share short ends. No leaderboard row: try the address index and `globalAliases`.
   - c. Only a name: look it up in the label sources (step 6). If no source gives a verified address, stop and ask for one. Do not trace a remembered, ENS-lookalike or guessed address, because it may belong to someone else.
   - d. Only a position card (coin, side, entry, leverage, no address):
     1. Check it is a Hyperliquid position. A CEX card (`ZECUSDT Perp`, IM/MM columns) or a hand-drawn chart position has no wallet to find; say so and stop.
     2. Before any scan, send one short message: what you will scan, how many accounts, how long it will take, and ask for the size or account value and where the screenshot came from. Without a size the scan covers tens of thousands of accounts and takes 30 minutes or more.
     3. Never set a size floor the card does not support. Use about half the margin the position needs, and no upper cap.
     4. Run the paced scan from `references/sources.md` in the background, with a progress file. Speak again only on a match, a stall, or the end.

3. **Read the wallet now.** Hyperliquid `clearinghouseState` (repeat per builder dex) and `spotClearinghouseState`. A unified account keeps its balance in spot USDC, so a perp value of 0 next to spot USDC is normal. Add vaults, staking and sub-accounts when they are non-zero. For other chains or venues, use `references/sources.md` only when asked or when the address has balance there.

4. **Where the money came from.** Page `userNonFundingLedgerUpdates` in full from the last row's `time` (not `time + 1`) and drop duplicates by `hash`. In code, sum deposits, withdrawals and sends by counterparty. Compare net funding with any all-time P&L the screenshot shows: large deposits against a big loss mean recycled capital, not a fresh small account. `0x2000...0000` system transfers and the CCTP forwarder are not related wallets.

5. **Fills, when the ask needs volume, P&L or style.** Page `userFillsByTime` from the last fill's `time` and drop duplicates by `tid`, because fills that share a millisecond are real trades. Check total volume and net P&L against any figure the post states. A gap means rows are missing; fix it before reporting. Then compute the risk row in code (`references/sources.md`).

6. **Labels.** Run the address through the label sources in order and keep the source of each label. No label anywhere: write `unlabelled`. A guess from size or behaviour goes in a separate `likely` line.

7. **Reply.** In this order:
   - the full address in backticks, then a Hyperliquid trader link such as [Hyperdash](https://hyperdash.info/trader/<address>) (an explorer link for non-Hyperliquid chains);
   - match certainty and the evidence;
   - value now and open positions, with the data time;
   - funding summary;
   - risk row, if fills were read;
   - label and source;
   - gaps: what was not read or checked.
   Related wallets, CSV and other chains only when asked.

## Before you finish

- Every address in the reply has its trader or explorer link.
- The match certainty (certain, probable, possible) is stated with its evidence.
- Every number came from code, and the data time is stated.
- If fills were read and the source states volume or P&L, your totals match it, or you say they do not.
- No scan is still running without the user knowing; any scan you stopped is reported with how far it got.
- Gaps are listed.

## Mistakes to avoid

- 25 Nov 2026, a loan trace: a half-remembered address was someone else's wallet. Ask for a verified address instead.
- 27 Nov 2026, a public "small account that grew" post: the ledger showed far more deposited than the post claimed, and a large all-time loss. Read the funding ledger before repeating a post's story.
- 27 Nov 2026, a tracker post: the wallet went out without a trader link, and the user had to ask for it.
- 30 Nov 2026, a public post: paging fills from `time + 1` dropped same-millisecond fills and volume came out low. The totals check against the post caught it.
- 30 Nov 2026, a perp card: a size floor was picked with no evidence on the card, the scan stalled on rate limits, and per-candidate updates buried the answer.
- 1 Dec 2026, a chart screenshot: it was a hand-drawn position, yet a long scan ran and found nothing.
- 5 Dec 2026, a perp card: a large scan started without asking for size or source. The user stopped the wait, and "not found" came the next day.
