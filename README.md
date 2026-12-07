# wallet-tracer

An agent skill that finds one wallet and shows what it holds.

Give it a post, a screenshot, a trader name, or an address. It pins the exact wallet, says how sure the match is, reads what the wallet holds now, and checks where the money came from. Public data only.

It does not name the person behind an unlabelled wallet, and it does not take a private key.

## What it covers

| | Find a wallet | Read a known address |
|---|---|---|
| Hyperliquid | yes: from a shortened address or a position card | yes: scripts for value, funding, fills, risk and labels |
| EVM chains, Solana, Bitcoin | no | balances and labels, from the calls in `references/sources.md` |

Limits you should know before you rely on it:

- A position-card search covers the Hyperliquid leaderboard, Hypurrscan's named addresses and your own address file. There is no public list of every account, so "not found" means "not in those lists".
- Hyperliquid's public API drops old fills. The scripts measure how much is missing and say so; they cannot recover it.
- DeFi positions beyond Aave V3 are not read.

## Install

```
npx skills add soheilmomeniii/wallet-tracer
```

Or copy the folder:

```
cp -r skills/wallet-tracer ~/.agents/skills/wallet-tracer
```

Needs Python 3.9 or later (standard library only) and network access to `api.hyperliquid.xyz`, `stats-data.hyperliquid.xyz`, `api.hypurrscan.io` and `fillscope.vercel.app`. No API key.

## Use the scripts directly

```
cd skills/wallet-tracer
python3 scripts/trace.py all 0x<address> --out trace.json
python3 scripts/find.py short 0x1f25 f925 --account-value 1250000
python3 scripts/find.py plan --coin BTC --side short --entry 48355.4 --size 138.35 --leverage 40
```

`trace.py all` prints JSON with these parts (shape only, values shortened):

```
{
  "now":    { "account_mode": "unifiedAccount", "account_value_usd": ..., "perps": [...], "spot": {...} },
  "ledger": { "deposits_usd": ..., "withdrawals_usd": ..., "net_funding_usd": ..., "counterparties": [...] },
  "fills":  { "count": ..., "volume_usd": ..., "net_pnl_usd": ..., "coverage": ..., "history_capped": true },
  "risk":   { "gross_leverage": ..., "win_rate": ..., "payoff": ..., "adds_into_loss_share": ... },
  "labels": "unlabelled"
}
```

## What is in it

```
skills/wallet-tracer/
  SKILL.md                 the steps the agent follows
  references/sources.md    every public call, what it returns, and when it was last tested
  scripts/hl.py            Hyperliquid client, paging and the maths
  scripts/trace.py         read one wallet
  scripts/find.py          find a wallet from a shortened address or a position card
tests/
  test_wallet_tracer.py    offline tests, no network
```

## Tests

```
python3 -m unittest discover tests
```
