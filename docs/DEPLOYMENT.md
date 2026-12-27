# Deployment

## Purpose

This repository is the canonical bootstrap entrypoint for the Stable Protocol
product.

The Xian stack integration is split cleanly:

- `xian-configs` owns network manifests and system contract bundles
- `xian-cli` exposes network setup, contract bundle validation, and generic
  deployment helpers
- `xian-deploy` documents the recommended remote operator posture
- this repository owns the stable-protocol contract bundle and performs the
  actual protocol bootstrap and wiring

## Recommended Local Flow

From the `xian-cli` checkout:

```bash
uv run xian network localnet init --home ../stable-protocol-local --nodes 1 --chain-id stable-protocol-local-1
uv run xian network localnet start --home ../stable-protocol-local
uv run xian network localnet status --home ../stable-protocol-local
```

`status` lists the RPC URL, by default `http://127.0.0.1:37000`. The funded
development key is in `founder.key` in that home. The
[localnet guide](https://docs.xian.technology/node/malachite-localnet) covers
prerequisites, ports and logs.

From this repository:

```bash
export XIAN_NODE_URL=http://127.0.0.1:37000
export XIAN_WALLET_PRIVATE_KEY="$(cat ../stable-protocol-local/founder.key)"

uv sync --group dev --group deploy
uv run --group deploy pytest -q
uv run --group deploy python scripts/bootstrap_protocol.py --no-start-governance-handoff
```

The target chain must include the canonical immutable `time_checkpoints`
contract, protocol version 1, and the node keeper must have processed a real
block (`keeper_ready=True`). Bootstrap verifies these before any deployment
or configuration write. It does not deploy or impersonate the reserved keeper.

The `deploy` group expects the standard Xian workspace layout, including the
sibling `xian-py`, `xian-contracting`, `xian-cli`, and `xian-abci` checkouts.

By default the bootstrap script also deploys sample
`con_collateral_token` and `con_reserve_token` contracts so the local
environment is immediately usable for:

- opening a vault
- minting the stable asset
- depositing into savings
- minting and redeeming through the PSM

## Recommended Remote Flow

From this repository, validate the repo-owned bundle:

```bash
uv run --project ../xian-cli xian contract bundle validate contract-bundle.json
```

After the network is deployed and healthy, run this repository against the
remote RPC:

```bash
export XIAN_NODE_URL=http://<rpc-host>:26657
export XIAN_CHAIN_ID=<remote-chain-id>
export XIAN_WALLET_PRIVATE_KEY=<bootstrap-wallet>

uv sync --group dev --group deploy
uv run --group deploy python scripts/bootstrap_protocol.py --skip-sample-tokens
```

Use `--skip-sample-tokens` when the collateral and reserve token contracts
already exist and you only want to deploy the protocol core.
Use distinct names for the five protocol contracts and any sample tokens the
script deploys. The protocol deployment names must also differ from the chain
governance, membership, and any pre-existing token contracts used for bootstrap.

## Hybrid Xian Accounts

The deployment owner can be loaded from an encrypted Xian active credential. Set
`XIAN_ACTIVE_BACKUP_FILE`, `XIAN_BACKUP_PASSWORD` and the intended `XIAN_CHAIN_ID`, and
clear `XIAN_WALLET_PRIVATE_KEY`. The bootstrap uses this same owner for each transaction
in the bundle.

For a historical credential without a wire-policy marker, set
`XIAN_ACCOUNT_POLICY_VERSION` to the confirmed chain policy (`1` or `2`). A native
credential generated for policy 2 carries its own marker. Keep the offline master and
recovery material separate from the active signer.

## Bootstrap Script Behavior

`scripts/bootstrap_protocol.py` is intentionally idempotent within a normal
operator workflow:

- existing protocol contracts are left in place
- controller allowlist entries are only added when missing
- the default vault type is only created when vault type `1` does not exist
- fee-routing targets on `con_vaults` and `con_psm` are re-applied explicitly
- oracle asset configuration is re-applied explicitly
- an existing pending handoff to the chain governance contract is left in place

Each write requires a successful finalized receipt before the bootstrap continues.
Check the receipt of an unresolved transaction before you run it again.

The script does **not** try to mutate an existing vault type in place. If
vault type `1` already exists, the script reports that and leaves it unchanged.

## Environment Variables

Required:

- `XIAN_WALLET_PRIVATE_KEY`: bootstrap operator key
- `XIAN_NODE_URL`: defaults to `http://127.0.0.1:26657`
- `XIAN_CHAIN_ID`: optional for local flows, usually required for remote flows

Common overrides:

- `XIAN_STABLE_GOVERNOR`: initial governor address for protocol contracts
- `XIAN_STABLE_TREASURY`: treasury address used by `con_vaults` and `con_psm`
- `XIAN_STABLE_TOKEN_CONTRACT`
- `XIAN_STABLE_ORACLE_CONTRACT`
- `XIAN_STABLE_SAVINGS_CONTRACT`
- `XIAN_STABLE_VAULTS_CONTRACT`
- `XIAN_STABLE_PSM_CONTRACT`
- `XIAN_STABLE_COLLATERAL_CONTRACT`
- `XIAN_STABLE_RESERVE_CONTRACT`
- `XIAN_STABLE_ORACLE_REPORTERS`: comma-separated reporter accounts
- `XIAN_STABLE_ASSET_KEY`
- `XIAN_STABLE_ASSET_PRICE`
- `XIAN_STABLE_MIN_REPORTERS_REQUIRED`
- `XIAN_STABLE_MAX_PRICE_AGE_SECONDS`
- `XIAN_STABLE_DEBT_CEILING`
- `XIAN_STABLE_MIN_DEBT`
- `XIAN_STABLE_STABILITY_FEE_BPS`
- `XIAN_STABLE_PSM_MINT_FEE_BPS`
- `XIAN_STABLE_PSM_REDEEM_FEE_BPS`
- `XIAN_STABLE_DEPLOY_CHI`
- `XIAN_STABLE_TX_CHI`

The defaults are aimed at a usable local/staging protocol, not final production
risk settings.

For the protocol core, current Xian submission rules require user-deployed
contract names to start with `con_`. The bootstrap defaults already use:

- `con_stable_token`
- `con_oracle`
- `con_savings`
- `con_vaults`
- `con_psm`

When sample assets are enabled, the default local/staging token names are:

- `con_collateral_token`
- `con_reserve_token`

During bootstrap, `XIAN_STABLE_GOVERNOR` should match the wallet you are using
to run the script. The script starts handoff to the chain `governance`
contract by default after deployment and wiring are complete. Use
`--no-start-governance-handoff` only for disposable local testing.

The bootstrap validates and loads all bundle sources before connecting. Its
`--bundle` option defaults to `contract-bundle.json`. Deployment order comes
from that bundle; its `default_chi` values are manifest information. Every
deployment and configuration write supplies its simulated chi plus the SDK
margin. `XIAN_STABLE_DEPLOY_CHI` and `XIAN_STABLE_TX_CHI` set explicit budgets
for profiles without readonly simulation; keep them close to what the
transactions use, since a paid transaction pays half of the chi it leaves
unused and a block admits transactions by the chi they supply.

## Governance Handoff

The bootstrap script starts governance transfer by default. Re-run it later
without `--no-start-governance-handoff` if you explicitly skipped that step:

```bash
uv run --group deploy python scripts/bootstrap_protocol.py
```

That sends `start_governance_transfer(new_governor='governance')` to:

- `con_stable_token`
- `con_oracle`
- `con_savings`
- `con_vaults`
- `con_psm`

It does not complete the transfer. The chain `governance` contract must still
call `accept_governance()` on each target through ordinary governance
proposals.

### Keep prices coming

When `governance` accepts `con_oracle`, the former governor may no longer report
prices, and its last price stops counting at once, even if you listed it as a reporter.
`governance` gets a reporter seat but sends no prices. With the default bootstrap, where
the operator is the only reporter, there is **no price after the handover** until a
governance vote names reporters and they report. Until then nobody can open a vault,
borrow, take collateral out of a vault with debt or liquidate. Repaying and closing a
vault keep working.

To avoid the gap, do this in order while you are still the governor:

1. Run the bootstrap with `--no-start-governance-handoff`, with at least three
   independent accounts in `XIAN_STABLE_ORACLE_REPORTERS` and with
   `XIAN_STABLE_MIN_REPORTERS_REQUIRED=2`. The first governor does not count, its seat
   ends.
2. Let every one of them report with `con_oracle.submit_price(...)`. Check that
   `con_oracle.get_reports('<asset-key>')` shows a fresh price of each.
3. Run the bootstrap again with the same variables and without the option. It starts the
   handover. With other variables it would write the oracle settings anew.
4. Let `governance` accept `con_oracle`, and check that `con_oracle.price_info('<asset-key>')`
   still returns a price.

If the gap is already there, governance has to pass proposals that call
`con_oracle.set_reporter(account, True)` for the new reporters, who then report.

## Required Post-Bootstrap Checks

Verify at minimum:

- `con_stable_token.is_controller('con_vaults')` is `True`
- `con_stable_token.is_controller('con_psm')` is `True`
- `con_oracle.price_info('<asset-key>')` returns a live price with enough fresh
  reports
- `con_oracle.get_reporters()` lists only accounts that should set prices, plus the
  current governor. A key you forget here can move the price, mint unbacked
  stablecoins and liquidate vaults.
- at least three reporters set prices, and `min_reporters` is two or more. With
  two reports the price is their average, so one reporter alone can set it.
- `con_vaults.get_vault_type(1)` returns the expected collateral and effective fee
  settings, with any pending fee/debt checkpoint fields visible
- `con_vaults.get_auction(id)` has a resolved deadline before settlement;
  pending clock dates are `None` and must not be replaced with creation time
- `con_psm.get_state()` reports the intended reserve token, fee settings, and
  treasury address

## Notes

- Production ownership is expected to move to the current chain
  `validators` / `governance` pair, not to stay with a human bootstrap key.
- The local harness contracts in this repository are only for standalone unit
  tests.
- Fee routing is part of correct deployment, not an optional polish step.

## Clock and accounting integration

Use `get_vault_type`, `get_vault` and `get_auction` for current projections.
Raw storage may still hold the prior fee/rate until a write materializes a
ready anchor. New debt and principal remain fully owed during that interval.
Pending dates become ordinary VM datetimes when the immutable anchor is ready;
clients must show the pending state and keep settlement disabled until then.
For a paused or idle network, resume the node keeper before retrying an action
that reports an earlier pending checkpoint. Do not supply an operator-created
clock or overwrite the chain's immutable registry.

[PROTOCOL.md](PROTOCOL.md#debt-accounting) specifies the debt representation and the
30-digit normalization remainder policy. Restoring a cancelled auction preserves
both its full unpaid debt and its separate principal component; it creates no
new tokens. Positive residual debt below `min_debt` makes a partial repayment
fail atomically; repay the full quoted debt to close the position.
