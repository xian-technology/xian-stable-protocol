# Protocol Rules

The exact rules for debt, liquidation, savings, fees and time. [ARCHITECTURE.md](ARCHITECTURE.md)
explains the components and the reasons for the design; [DEPLOYMENT.md](DEPLOYMENT.md)
covers installation.

## Accounts and Custody

Token and savings-share destinations that are 64-character hexadecimal account
keys must use lowercase. Transfers, minting, approvals and authority changes
reject uppercase letters or surrounding whitespace in keys before changing
balances. Named contract destinations retain their exact spelling.

Collateral and PSM reserve deposits must debit the depositor and credit
protocol custody by exactly the requested amount. The contracts verify both
balance changes before crediting collateral or minting stable tokens. A fee
charged to either side or a transfer that moves nothing rolls back the deposit.
Reserve payouts, including fees, and collateral releases must debit custody
and credit the recipient by exactly the quoted amount. If either balance
differs, the whole transaction reverts.

## Vaults and Liquidation

A fully repaid vault can be closed after all collateral has been withdrawn.

Governance can update active and inactive vault types. An unknown type ID
rejects the update before any settings are written.

Liquidation auctions have a reserve: the opening bid must repay the vault's
debt, or, when the collateral is worth less, at least the oracle value of the
collateral minus the liquidation bonus. The discounted value and the increased
minimum after each bid round up to the next payable unit (10⁻³⁰) whenever
there is a remainder. `get_auction` quotes the same minimum that `bid`
enforces. An auction that ends without bids can
be restarted by anyone with `restart_auction(vault_id)`; it keeps the debt
snapshot and runs for another `auction_duration_seconds`.

`get_liquidation_quote(vault_id)` reports `partial_possible` only when
`liquidate_fast` would succeed: the protocol is not paused, the vault is below its
liquidation ratio and the remaining debt stays at or above `min_debt`. If only the
last condition fails, `liquidate` still accepts a repayment of the whole debt.
The required repayment rounds up to the nearest 30-decimal unit. An exact
repayment can leave the vault at `min_debt` and still meet the target ratio.

Recapitalization accepts only existing vault types. Inactive types can still
receive recapitalization so disabling new borrowing does not prevent recovery.

## Savings

The savings vault prices shares with a small virtual share/asset offset
(ERC-4626 style), so direct donations cannot inflate the share price against
the next depositor. Deposit and redemption previews use exact integer units
and round down once at 30 decimal places. A first deposit into an empty vault
mints one share per asset, including the smallest fixed-decimal unit.

New savings income unlocks linearly over 7 days (`VESTING_SECONDS`, a
contract constant). Shares are priced on unlocked assets only
(`total_assets()`; the rest is `locked_assets()`), so the share price rises
smoothly and a deposit placed just before a fee payment earns only the part
released while it stays. Income arriving during an unlock is added to the
locked remainder; the new unlock time is the amount-weighted mean of the time
left and a full period, so small payments cannot postpone a large unlock.
`con_vaults` calls `record_income()` when it pays fees or sweeps surplus into
savings; income sent any other way starts unlocking at the next deposit,
withdrawal or `record_income()` call (anyone may call it) and counts as
locked until then. While no shares exist, everything the vault holds is
locked again and unlocks to the next savers. Locked amounts round up, so the
vault never pays out more than it holds.

Vault fee income and swept surplus go to `con_savings`
only while it has depositors; otherwise they go to the treasury (or the
governor). `set_savings_contract` accepts only contracts that export
`total_supply` and `record_income`.

## Clocks

New draws, fee-policy changes, auction openings/restarts, and qualifying bid
extensions request an immutable successor-height clock from the chain's
`time_checkpoints` contract. This prevents a stale first header after an idle
period from consuming a newly created interest period or auction window.
The node processes at most 32 requests before paid transactions in each block.
If the queue is busy, the clock remains pending until a later block serves it.

A new draw is immediately minted and owed in full, including for collateral
ratios, debt ceilings, repayment and liquidation. It earns no interest before
its anchor. Each vault type has one unresolved draw group; same-height draws
coalesce. A later-height draw waits if that group's anchor is still pending.
Existing debt continues earning the old fee until a fee change's anchor; then
the captured new fee applies. Same-height fee changes coalesce to the last
requested rate. Pure views project ready anchors without requiring a write.

An auction's `auction_opened_at` and `auction_end_time` are `None` while its
opening clock is pending. A pending extension also makes the end time `None`.
Bids preserve their normal amounts, refunds and permissions, while settlement
requires a resolved deadline. Opening/restart captures the configured duration.
Each qualifying bid captures its extension; same-height additive extensions
are retained even when governance changes the policy. The final deadline is
at least the successor clock plus the full newly promised extension interval.
If an earlier extension is still pending, a later-height qualifying bid waits
rather than overwriting it.

## Debt Accounting

Native fixed decimals have 30 fractional digits. Live debt consists of normalized
shares plus an explicitly owned normalization remainder (`debt_carry`). A draw
smaller than one share remains fully owed and cannot block the vault type.
Sub-share carry does not separately earn unrepresentable interest until it is
folded into shares on a vault write. Archived groups can contain signed
allocation components; an actual vault write normalizes its full owed debt into
floor shares and a nonnegative carry. Type totals change only by exact owner
deltas, and never independently normalize aggregate carry. Positive debt is
never silently forgiven as dust. Full repayment removes all shares, carry and
principal, and only principal repayment burns tokens.
