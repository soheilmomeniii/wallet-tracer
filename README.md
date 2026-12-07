# wallet-tracer

An agent skill that finds one wallet and shows what it holds.

Give it a post, a screenshot, a trader name, or an address. It pins the exact wallet, says how sure the match is, reads what the wallet holds now, and checks where the money came from. It covers Hyperliquid, EVM chains, Solana, and Bitcoin, using public data only.

It does not name the person behind an unlabelled wallet, and it does not take a private key.

## Install

```
npx skills add soheilmomeniii/wallet-tracer
```

Or copy the folder:

```
cp -r skills/wallet-tracer ~/.agents/skills/wallet-tracer
```

## What is in it

```
skills/wallet-tracer/
  SKILL.md
  references/sources.md    the public calls, in order
```
