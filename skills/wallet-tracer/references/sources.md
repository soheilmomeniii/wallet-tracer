# Wallet tracer: calls and sources

(tested) = answered from the shell on 24 Nov 2026.

## Detect the chain

- `0x` + 40 hex: EVM address. The same address is valid on Hyperliquid, Ethereum, Arbitrum, Base, BSC and HyperEVM; check all.
- Base58, 32-44 chars: Solana.
- `bc1...`, `1...` or `3...`: Bitcoin.

## Hyperliquid

- Leaderboard: `GET https://stats-data.hyperliquid.xyz/Mainnet/leaderboard` (about 38 MB; `leaderboardRows[]` with `ethAddress`, `accountValue`, `windowPerformances`, `displayName`). (tested) It holds only part of all wallets.
- All reads: `POST https://api.hyperliquid.xyz/info`. Use Python `urllib`; `curl` sometimes returns `null` through a proxy. Retries with backoff and a long timeout; the public endpoint rate-limits, so do not run two scans against it at once.
- Perps: `{"type":"clearinghouseState","user":addr}` (`marginSummary.accountValue`, positions). Builder markets (`xyz:AAPL` style): add `"dex":"<name>"`; list dexes with `{"type":"perpDexs"}`. (tested)
- Spot: `spotClearinghouseState` balances times mid from `spotMetaAndAssetCtxs` (USDC-quoted pairs with a live `midPx` and non-zero `dayNtlVlm` only; dead pairs show a stale mark of 1.0).
- Vault deposits `{"type":"userVaultEquities","user":addr}`; staking `{"type":"delegatorSummary","user":addr}`; sub-accounts `{"type":"subAccounts","user":addr}`. (all tested)
- Funding ledger: `{"type":"userNonFundingLedgerUpdates","user":addr,"startTime":0}`, paging from the last row's `time` while 500 rows return, dropping duplicates by `hash` or `nonce`. `send` and `spotTransfer` carry `user` and `destination`.
- Fills: `userFillsByTime`, 2,000 rows per page, start at 0, next page from the last fill's `time`, drop duplicates by `tid` (key `tid`, `oid`, `time`, `sz`, `px`). Stop when a page returns under 2,000 rows or adds no new fills. Volume = sum of `px * sz`; net P&L = sum of `closedPnl` minus `fee`. Flat-to-flat episodes are the unit for win rate and payoff; say when a wallet is almost never flat.
- Names: leaderboard `displayName`; `https://api.hypurrscan.io/globalAliases` (one JSON map of address to name; tested); `{"type":"vaultDetails","vaultAddress":addr}` for vaults.
- Position search with no address: a paced scan of the address index plus the leaderboard, with a progress file. Do not run two scans at once.

## Risk row (Hyperliquid target)

Compute in code from `clearinghouseState` and paged fills; leave a field empty when data is missing:
1. gross leverage = total position notional / account value;
2. distance to liquidation per position = |liquidation price - mark| / mark (flag under 10%);
3. share of adds made at a worse price than the running average entry (flag over 25% of add notional);
4. average loss / average win over closed episodes (payoff), plus win rate, never win rate alone;
5. share of realised P&L from the top 4 episodes, and the P&L without them;
6. peak open gain vs realised P&L if fills allow.
State the fill window and whether the history is capped. Wallet type tag, from evidence only: `copyable-edge`, `unrepeatable-seat`, `infrastructure`, `unknown`. When the wallet is tied to public posts, add words vs fills: dated claim, first fill and average entry, invalidation said vs used.

## Value on other chains

Prices: `https://coins.llama.fi/prices/current/<chain>:<token>,...` with chains `ethereum`, `arbitrum`, `base`, `bsc`, `solana`, and `coingecko:bitcoin` style ids (tested). Ignore tokens with no price or `confidence` under 0.9.

EVM RPCs (tested): Ethereum `https://ethereum-rpc.publicnode.com`, Arbitrum `https://arb1.arbitrum.io/rpc`, Base `https://mainnet.base.org`, BSC `https://bsc-dataseed.binance.org`, HyperEVM `https://rpc.hyperliquid.xyz/evm`.
1. Native + code + nonce in one JSON-RPC batch: `eth_getBalance`, `eth_getCode`, `eth_getTransactionCount`.
2. Tokens: Ethereum `https://api.ethplorer.io/getAddressInfo/<addr>?apiKey=freekey` (Ethplorer's public demo key; tested) or `https://eth.blockscout.com/api/v2/addresses/<addr>/tokens?type=ERC-20` (tested; Arbitrum and Base Blockscout hosts can block a shell). Other chains: token contracts from the transfer history, `balanceOf` (`0x70a08231` + padded address) through the RPC, priced with DefiLlama. Drop tokens with no price and look-alike symbols; report the count dropped.
3. Aave V3: `eth_call` `getUserAccountData(address)` (`0xbf92857c` + padded address) on the Pool. Ethereum Pool `0x87870Bca3F3fD6335C3F4ce8392D69350B4fA4E2` (tested). Arbitrum `0x794a61358D6845594F94dc1DB02A252b5b4814aD`, Base `0xA238Dd80C259a72e81d7e4664a9801593F98d1c5` (untested). Subtract debt.
4. Other DeFi: a portfolio site in the browser for the few wallets that matter; otherwise say DeFi beyond Aave is not covered.

Solana: RPC `https://api.mainnet-beta.solana.com` (tested; rate-limited). `getBalance`; `getTokenAccountsByOwner` with `jsonParsed` for `TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA` and Token-2022 `TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb`. Prices: `https://lite-api.jup.ag/price/v3?ids=<mints>` (tested) or DefiLlama.

Bitcoin: `https://mempool.space/api/address/<addr>` (tested; fallback `https://blockstream.info/api/address/<addr>`). Balance in sats = `chain_stats.funded_txo_sum - chain_stats.spent_txo_sum`.

## Other perp and prediction venues (all tested; empty or "not found" = no account)

| Venue | Address | Call |
|---|---|---|
| Aster | EVM | `POST https://tapi.asterdex.com/info` `{"id":1,"jsonrpc":"2.0","method":"aster_getBalance","params":["<addr>","latest"]}` |
| Lighter | EVM | `GET https://mainnet.zklighter.elliot.ai/api/v1/accountsByL1Address?l1_address=<addr>`, then `/api/v1/account?by=index&value=<n>` |
| GMX v2 (Arbitrum) | EVM | GraphQL `POST https://gmx.squids.live/gmx-synthetics-arbitrum:prod/api/graphql`, `{positions(where:{account_eq:"<addr>"}){id sizeInUsd isLong}}` |
| Jupiter Perps | Solana | `GET https://perps-api.jup.ag/v1/positions?walletAddress=<addr>` |
| Phoenix Perps | Solana | `GET https://perp-api.phoenix.trade/trader/<authority>/state` |
| BULK | Solana | `POST https://exchange-api.bulk.trade/api/v1/account` `{"type":"fullAccount","user":"<pubkey>"}` |
| Pacifica | Solana | `GET https://api.pacifica.fi/api/v1/positions?account=<addr>` |
| Polymarket | EVM | `GET https://data-api.polymarket.com/v2/positions?user=<addr>` |

Not readable by wallet: Variational (report Arbitrum deposits instead), centralized exchanges (deposits and withdrawals only). Derive: explorer `https://explorer.derive.xyz/api/v2/addresses/<addr>` for balances; positions need login. When a venue cannot be read, report the amount deposited to it.

## Labels, in order

1. Your own label file, if you keep one.
2. Hyperliquid: leaderboard `displayName`, `globalAliases`, `vaultDetails`.
3. EVM: `https://metadata.services.blockscout.com/api/v1/metadata?addresses=<addr>&chainId=<id>&tagsLimit=5` (tested).
4. Bitcoin: `https://www.walletexplorer.com/api/1/address-lookup?address=<addr>&caller=wallet-tracer` (tested).
5. Browser, for the few addresses that matter: Arkham, Etherscan, DeBank, Solscan, Hyperdash pages.

## Related wallets (only when asked)

Default 2 layers; 3 only when asked. Layer 1 = every counterparty (USD in, USD out, count, first and last date). Classify: contract (has code), exchange (nonce over about 40,000 or labelled), bridge, wallet. Expand only through wallets, top 15 by USD with at least $1,000, plus any with a same-owner signal. Keep the path (target -> A -> B).

Same-owner signals, strongest first: round amount to a fresh wallet that then opens the same trade; gas funded on several chains the same day; a tiny test transfer back; Bitcoin common-input ownership; same exchange deposit address.

Count only native coin or priced-token transfers, to drop spam and address-poisoning dust.

Known infrastructure: Hyperliquid bridge (Arbitrum) `0x2df1c51e09aecf9cacb7bc98cb1742757f163df7`; CCTP forwarder `0xa95d9c1f655341597c94393fddc30cf3c08e4fce` (Arbitrum) and `0x6b9e773128f453f5c2c60935ee2de2cbc5390a24` (HL side); Unit bridge account `0xa822a9ceb6d6cb5b565bd10098abcfa9cf18d748`; Binance 14 `0x28c6c06298d514db089934071355e5743bf21d60`.

CSV when asked: one row per address with layer, path, chain(s), label, label source, type, wallet_type, links, value now, DeFi debt, USD in and out, transfers, first and last date, same-owner signal.
