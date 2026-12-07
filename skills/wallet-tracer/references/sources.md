# Wallet tracer: calls and sources

(tested) = answered from the shell on 24 Nov 2026. (tested 7 Dec) = answered again on 7 Dec 2026, when the scripts were written and the calls in this file were run again (all except `userTwapSliceFills`). Endpoints change; when a call fails, say so and list it under gaps.

The Hyperliquid calls below are already coded in `scripts/hl.py`. This file is the reference for what they do and for everything the scripts do not cover.

## Detect the chain

Run `python3 scripts/trace.py chain <address>`.

- `0x` + 40 hex: EVM address. The same address is valid on Hyperliquid, Ethereum, Arbitrum, Base, BSC and HyperEVM. Read Hyperliquid first; read the others only when asked or when the funding ledger shows money going there.
- `bc1...`: Bitcoin.
- Base58 starting `1` or `3`, 26-35 chars, with a valid Base58Check checksum: Bitcoin (legacy). Check the checksum, because Solana addresses can also start with `1` or `3`.
- Other Base58 that decodes to 32 bytes: Solana.

## Hyperliquid

- Leaderboard: `GET https://stats-data.hyperliquid.xyz/Mainnet/leaderboard` (about 38 MB; `leaderboardRows[]` with `ethAddress`, `accountValue`, `windowPerformances`, `displayName`). (tested 7 Dec: 47,628 rows) It holds only part of all wallets. Its `accountValue` is the whole account, so it can be far above the perp value of a unified account.
- All reads: `POST https://api.hyperliquid.xyz/info`. Use Python `urllib`; `curl` sometimes returns `null` through a proxy. Retries with backoff and a long timeout. The public endpoint allows 1,200 weight per minute per IP and `clearinghouseState` costs 2, so 10 calls a second is the ceiling; `find.py` defaults to 6. Do not run two scans against it at once.
- Perps: `{"type":"clearinghouseState","user":addr}` (`marginSummary.accountValue`, positions). Builder markets (`xyz:AAPL` style): add `"dex":"<name>"`; list dexes with `{"type":"perpDexs"}`. (tested 7 Dec)
- Account mode: `{"type":"userAbstraction","user":addr}` returns `default`, `disabled`, `unifiedAccount`, `portfolioMargin` or `dexAbstraction`. (tested 7 Dec) In `unifiedAccount` and `portfolioMargin` the perp `accountValue` is a view of the collateral held in spot. Account value = spot value; do not add perp. In the other modes, account value = perp + spot. Checked on 10 accounts against `{"type":"portfolio","user":addr}` (latest `day` `accountValueHistory`), which matched to the dollar when every token had a price. `dexAbstraction` was not seen in the sample and is treated as perp + spot.
- Spot: `spotClearinghouseState` balances times mid from `spotMetaAndAssetCtxs` (USDC-quoted pairs with a live `midPx` and non-zero `dayNtlVlm` only; dead pairs show a stale mark of 1.0). Match each pair to its price by name (`universe[].name` = `ctx.coin`). The two lists differ in length (361 pairs, 1,201 contexts on 7 Dec), so joining them by position gives wrong prices. Tokens with no live USDC pair are listed as unpriced, not valued.
- Vault deposits `{"type":"userVaultEquities","user":addr}`; staking `{"type":"delegatorSummary","user":addr}`; sub-accounts `{"type":"subAccounts","user":addr}`. (all tested)
- Funding ledger: `{"type":"userNonFundingLedgerUpdates","user":addr,"startTime":0}`, paging from the last row's `time` until a page adds no new row. Do not rely on a page size: one call returned 830 rows on 7 Dec. Drop a row only when both its `hash` and its whole `delta` repeat, because one transaction can carry several rows. `send`, `spotTransfer` and `internalTransfer` carry `user` and `destination`; a `send` from the wallet to itself is a move between perp, spot and dexes, not funding.
- Fills: `userFillsByTime`, 2,000 rows per page, start at 0, next page from the last fill's `time`, drop duplicates by `tid`. Stop when a page returns under 2,000 rows. Keep the API's order inside one millisecond; `tid` is not in time order. Volume = sum of `px * sz`; net P&L = sum of `closedPnl` minus `fee`. Funding payments are not in fills. `fee` is taken to include `builderFee` (untested). A spot buy pays its fee in the token bought; convert it at the fill price.
- Fill history is not complete. The docs say only the 10,000 most recent fills are available. On 7 Dec a busy wallet returned 82,478 fills covering its last 9 days and nothing older, so the cut is not a fixed count. Measure it: `{"type":"portfolio","user":addr}` gives all-time volume (`allTime.vlm`); fills volume divided by that is the coverage. Under 98%, or a first fill with a non-zero `startPosition`, means history is capped. TWAP fills sit in `userTwapSliceFills` (2,000 most recent).
- Flat-to-flat episodes are the unit for win rate and payoff; say when a wallet is almost never flat. An episode whose first fill already had a position is partial and is left out of win rate and payoff.
- Names: leaderboard `displayName`; `https://api.hypurrscan.io/globalAliases` (one JSON map of address to name; tested); `{"type":"vaultDetails","vaultAddress":addr}` for vaults.
- Position search with no address: `scripts/find.py plan`, then `scan`. Candidates are three lists: leaderboard rows at or above the floor (largest first), every address in Hypurrscan `globalAliases`, and your own address file (`--addresses`, one address per line; keep one if you collect wallets). There is no public list of every Hyperliquid account, so a wallet in none of the three cannot be found. Floor = half the margin the position needs (size x entry / leverage / 2); no size on the card means no floor; never an upper cap. Match = coin, side, entry within the card's rounding, size within 1%, leverage if shown. The scan keeps a progress file, resumes from it, takes a lock so two scans cannot run at once, and stops at the first match unless `--all-matches`. On 7 Dec a size-known scan planned 19,380 accounts and 54 minutes at 6 calls a second.

## Risk row (Hyperliquid target)

`python3 scripts/trace.py risk <address>`. A field is empty when the data cannot support it:
1. gross leverage = total position notional / account value (the account value from the mode rule above);
2. distance to liquidation per position = |liquidation price - mark| / mark (flag under 10%);
3. adds into loss = share of add notional bought below the running average entry on a long, or sold above it on a short, that is, averaging down (flag over 25%);
4. payoff = average win / average loss over closed episodes (above 1 means the wins are bigger), plus win rate, never win rate alone;
5. share of realised P&L from the top 4 episodes, and the P&L without them (the share is empty when realised P&L is not positive);
6. peak open gain vs realised P&L: needs price history, so the script leaves it empty.
State the fill window and whether the history is capped.

### Wallet type tag: check Fillscope first

Do not tag a wallet from the risk row alone. Before any tag, check Fillscope (`https://fillscope.vercel.app`, tested 7 Dec), which reviews the same public fills over the last 180 days:

1. Known traders: `GET https://fillscope.vercel.app/app/known.json` (one JSON map of address to `[name, X handle]`; 159 wallets on 7 Dec). `trace.py labels` reads it. The page `/top` shows each name's source; some are unverified tracker tags, so treat a hit as a third-party label.
2. Report: open `https://fillscope.vercel.app/w/<address>` in a browser (`trace.py risk` prints the link). The page computes in the browser, so a plain fetch returns no numbers. Read the habits score (1-99), its tier (`Danger zone`, `Coin flip`, `Winner habits`), the six habits (typical size to account, turnover a day, fees per 30 days, limit-fill share, median hold, trades a week) and the leak tags. The score looks only at how the wallet trades, never at P&L. `/method` explains every range.
3. Quote the Fillscope score and tier next to the tag, with the date. No browser: say Fillscope was not read and tag `unknown`.

Tags, from that evidence only:
- `copyable-edge`: directional trades at public prices that a follower could have taken;
- `unrepeatable-seat`: the profit depends on something a follower cannot have, such as market-making rebates, an allocation, an airdrop, or size and speed;
- `infrastructure`: a bridge, vault, exchange or market-maker inventory account, not a trader;
- `unknown`: not enough evidence, or Fillscope not read. Use this by default.

When the wallet is tied to public posts, add words vs fills: dated claim, first fill and average entry, invalidation said vs used.

## Value on other chains

Prices: `https://coins.llama.fi/prices/current/<chain>:<token>,...` with chains `ethereum`, `arbitrum`, `base`, `bsc`, `solana`, and `coingecko:bitcoin` style ids (tested 7 Dec). Ignore tokens with no price or `confidence` under 0.9.

EVM RPCs (all five tested 7 Dec): Ethereum `https://ethereum-rpc.publicnode.com`, Arbitrum `https://arb1.arbitrum.io/rpc`, Base `https://mainnet.base.org`, BSC `https://bsc-dataseed.binance.org`, HyperEVM `https://rpc.hyperliquid.xyz/evm`.
1. Native + code + nonce in one JSON-RPC batch: `eth_getBalance`, `eth_getCode`, `eth_getTransactionCount`.
2. Tokens: Ethereum `https://api.ethplorer.io/getAddressInfo/<addr>?apiKey=freekey` (Ethplorer's public demo key; tested 7 Dec) or `https://eth.blockscout.com/api/v2/addresses/<addr>/tokens?type=ERC-20` (tested 7 Dec; it timed out on an exchange wallet with thousands of tokens, so use Ethplorer for those). The Arbitrum and Base Blockscout hosts returned 403 to the shell on 7 Dec; use the next line for those chains. Other chains: token contracts from the transfer history, `balanceOf` (`0x70a08231` + padded address) through the RPC, priced with DefiLlama. Drop tokens with no price and look-alike symbols; report the count dropped.
3. Aave V3: `eth_call` `getUserAccountData(address)` (`0xbf92857c` + padded address) on the Pool. Ethereum Pool `0x87870Bca3F3fD6335C3F4ce8392D69350B4fA4E2`, Arbitrum `0x794a61358D6845594F94dc1DB02A252b5b4814aD`, Base `0xA238Dd80C259a72e81d7e4664a9801593F98d1c5` (all three answered on 7 Dec). Subtract debt.
4. Other DeFi: a portfolio site in the browser for the few wallets that matter; otherwise say DeFi beyond Aave is not covered.

Solana: RPC `https://api.mainnet-beta.solana.com` (tested 7 Dec; rate-limited, so sleep a second between calls). `getBalance`; `getTokenAccountsByOwner` with `jsonParsed` for `TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA` and Token-2022 `TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`. Prices: `https://lite-api.jup.ag/price/v3?ids=<mints>` (tested 7 Dec) or DefiLlama.

Bitcoin: `https://mempool.space/api/address/<addr>` (tested 7 Dec; fallback `https://blockstream.info/api/address/<addr>`, also tested and equal). Balance in sats = `chain_stats.funded_txo_sum - chain_stats.spent_txo_sum`.

## Other perp and prediction venues (all tested 7 Dec; an empty list or "not found" = no account)

Lighter answers HTTP 400 `account not found` and BULK answers HTTP 404 `ACCOUNT_NOT_FOUND` for a wallet with no account: read those as "no account", not as a failed call.

| Venue | Address | Call |
|---|---|---|
| Aster | EVM | `POST https://tapi.asterdex.com/info` `{"id":1,"jsonrpc":"2.0","method":"aster_getBalance","params":["<addr>","latest"]}` |
| Lighter | EVM | `GET https://mainnet.zklighter.elliot.ai/api/v1/accountsByL1Address?l1_address=<addr>`, then `/api/v1/account?by=index&value=<n>` |
| GMX v2 (Arbitrum) | EVM | GraphQL `POST https://gmx.squids.live/gmx-synthetics-arbitrum:prod/api/graphql`, `{positions(limit:50,where:{account_eq:"<addr>"}){id sizeInUsd isLong}}` (the `limit` is required; without it the call fails with "response might exceed the size limit") |
| Jupiter Perps | Solana | `GET https://perps-api.jup.ag/v1/positions?walletAddress=<addr>` |
| Phoenix Perps | Solana | `GET https://perp-api.phoenix.trade/trader/<authority>/state` |
| BULK | Solana | `POST https://exchange-api.bulk.trade/api/v1/account` `{"type":"fullAccount","user":"<pubkey>"}` |
| Pacifica | Solana | `GET https://api.pacifica.fi/api/v1/positions?account=<addr>` |
| Polymarket | EVM | `GET https://data-api.polymarket.com/v2/positions?user=<addr>` (v1 is retired and answers 410) |

Not readable by wallet: Variational (report Arbitrum deposits instead), centralized exchanges (deposits and withdrawals only). Derive: explorer `https://explorer.derive.xyz/api/v2/addresses/<addr>` for balances; positions need login. When a venue cannot be read, report the amount deposited to it.

## Labels, in order

1. Your own label file, if you keep one.
2. Hyperliquid: leaderboard `displayName`, `globalAliases`, Fillscope known traders (`https://fillscope.vercel.app/app/known.json`), `vaultDetails`. `trace.py labels` runs all four.
3. EVM: `https://metadata.services.blockscout.com/api/v1/metadata?addresses=<addr>&chainId=<id>&tagsLimit=5` (tested 7 Dec).
4. Bitcoin: `https://www.walletexplorer.com/api/1/address-lookup?address=<addr>&caller=wallet-tracer` (tested 7 Dec).
5. Browser, for the few addresses that matter: Arkham, Etherscan, DeBank, Solscan, Hyperdash pages.

## Related wallets (only when asked)

Default 2 layers; 3 only when asked. Layer 1 = every counterparty (USD in, USD out, count, first and last date). Classify: contract (has code), exchange (nonce over about 40,000 or labelled), bridge, wallet. Expand only through wallets, top 15 by USD with at least $1,000, plus any with a same-owner signal. Keep the path (target -> A -> B).

Same-owner signals, strongest first: round amount to a fresh wallet that then opens the same trade; gas funded on several chains the same day; a tiny test transfer back; Bitcoin common-input ownership; same exchange deposit address.

Count only native coin or priced-token transfers, to drop spam and address-poisoning dust.

Known infrastructure (also in `scripts/hl.py`, which marks these in the ledger): Hyperliquid bridge (Arbitrum) `0x2df1c51e09aecf9cacb7bc98cb1742757f163df7`; CCTP forwarder `0xa95d9c1f655341597c94393fddc30cf3c08e4fce` (Arbitrum) and `0x6b9e773128f453f5c2c60935ee2de2cbc5390a24` (HL side); Unit bridge account `0xa822a9ceb6d6cb5b565bd10098abcfa9cf18d748`; Binance 14 `0x28c6c06298d514db089934071355e5743bf21d60`.

CSV when asked: one row per address with layer, path, chain(s), label, label source, type, wallet_type, links, value now, DeFi debt, USD in and out, transfers, first and last date, same-owner signal.
