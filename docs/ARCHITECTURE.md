# Architecture

## Goal

The protocol issues a stable asset against overcollateralized positions, offers
direct reserve-backed mint and redeem flows, and routes protocol fee income
into both a savings pool and an explicit surplus buffer.

## Components

### `validators` / `governance`

- production ownership is meant to live with Xian's current chain-level
  `validators` and `governance` contracts
- `validators` supplies the weighted membership interface
- `governance` executes protocol contract calls once proposals reach threshold
- the repo includes local harness contracts for standalone tests, but the target
  runtime is the real chain governance system

### `con_stable_token`

- standard fungible token
- governor-managed controller allowlist
- intended controllers: `con_vaults` and `con_psm`
- users can burn their own balance

### `con_oracle`

- governor-managed reporter allowlist
- per-asset quorum and freshness configuration
- medianized price selection across fresh reports
- still a committee-governed oracle, not a trustless feed

### `con_psm`

- peg stability module for reserve-backed mint and redeem flows
- symmetric 1:1 style conversions with configurable mint and redeem fees
- reserve fees route directly to treasury
- live-chain deployments typically use a reserve asset such as
  `con_reserve_token`
- provides a clean redeem path without touching CDP collateral

### `con_vaults`

- vault type registry
- user vault lifecycle
- debt-share accounting with per-type rate accumulators
- partial liquidation when a vault can be restored safely
- auction liquidation when partial cure cannot restore the vault
- auction cure and auction cancellation when the vault becomes safe again
- auction reserve bids (debt, or discounted collateral value when underwater)
  and restart of auctions that ended without bids
- fee routing to `con_savings` while it has depositors, otherwise `treasury`
  or `governor`
- live-chain deployments typically use a collateral asset such as
  `con_collateral_token`
- explicit surplus buffer, bad debt accounting, and recapitalization hooks

### `con_savings`

- share-based vault for the protocol stable asset
- deposits mint shares against current asset/share ratio, including a small
  virtual share/asset offset that defeats donation inflation
- routed protocol fees unlock linearly over 7 days (`VESTING_SECONDS`) and
  raise assets per share as they unlock; shares are priced on unlocked
  assets only, so depositing just before a fee payment earns nothing extra
- `con_vaults` calls `record_income()` when it pays fees or sweeps surplus in;
  other inflows start unlocking at the next deposit, withdrawal or
  `record_income()` call
- no rebasing; users hold transferable shares

## Major Redesign Decisions

### 1. Governance is explicit and chain-native

The old project called itself a DAO but the contracts were really operator-owned.
This redesign makes governance an explicit chain integration point. Bootstrap
still starts from a human governor, but production ownership is meant to move to
Xian's `governance` contract backed by `validators`, not to an isolated
protocol DAO.

### 2. Debt is tracked as shares, not stored debt snapshots

The old prototype mixed stored debt and rate assumptions at the vault level.
This redesign keeps per-type rate accumulators and per-vault debt shares. That
gives cleaner fee accrual, cleaner accounting around auctions, and safer vault
introspection.

### 3. Honest bad debt accounting and surplus handling

The protocol records bad debt explicitly when auctions do not clear the full
vault debt. Fee income can accumulate partly in a surplus buffer, that buffer
can cover bad debt directly, and external recapitalizers can inject stable
assets without mutating protocol state by hand.

### 4. Share-based savings instead of bespoke stake math

The old staking logic was a custom interest-bearing token with ad hoc pricing.
This version uses a standard share vault: deposits mint shares and fee inflows
raise the share price as they unlock. Fees reach savings in lumps (on repay,
close, liquidation or auction settlement), so unlocking them over 7 days, as
Yearn's locked profit does, stops a deposit timed around a lump from taking
income earned by long-term savers.

### 5. The peg layer is a separate module

The PSM is not merged into `vaults`. That keeps CDP risk and reserve-backed peg
operations separate, which makes both the accounting and governance boundary
cleaner.

## Limitations

- oracle security is still committee-governed reporter based
- governance still depends on the current Xian governance surface and its contract-call model, so future chain-governance changes need to be tracked
- auctions are English auctions and still need better keeper ergonomics
- there is no native collateral redemption path across vault types
- deterministic operation-sequence, fee-accrual matrix, and seeded auction
  settlement invariants run against the local Contracting VM; live-network
  invariant testing is still pending
- there are no live-network integration tests yet
