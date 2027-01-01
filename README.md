# xian-stable-protocol

[![CI](https://github.com/xian-technology/xian-stable-protocol/actions/workflows/tests.yml/badge.svg)](https://github.com/xian-technology/xian-stable-protocol/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

`xian-stable-protocol` issues a stable token on Xian against collateral. Users lock
collateral in a vault and mint the token, savers earn the protocol's fees, and a reserve
module swaps the token against another asset to hold its price.

It is a Xian-native redesign of the `rubixdao` stablecoin prototype. The
[product page](https://docs.xian.technology/products/stable-protocol) introduces it for
users; this README is for people who deploy it or work on it.

## Overview

```mermaid
flowchart LR
  Collateral["Collateral token"] --> Vaults["con_vaults"]
  Vaults --> Stable["con_stable_token"]
  Oracle["con_oracle"] --> Vaults
  Stable --> Savings["con_savings"]
  Stable --> PSM["con_psm"]
  Reserve["Reserve token"] --> PSM
  Vaults --> Treasury["Treasury or savings route"]
  PSM --> Treasury
  Governance["governance"] --> Vaults
  Governance --> Oracle
  Governance --> Savings
  Governance --> PSM
```

| Contract | Role |
| --- | --- |
| `con_stable_token` | the stable token; only approved controllers can mint it |
| `con_vaults` | vaults, borrowing, stability fee, liquidation, auctions and bad debt |
| `con_oracle` | prices from several reporters, with freshness and quorum rules |
| `con_savings` | savings vault whose share price rises as fees unlock over 7 days |
| `con_psm` | peg-stability module: mints and redeems against a reserve token for a fee |

- Every vault holds more collateral than it owes, and its debt accrues a stability fee.
- For an even number of fresh price reports, the oracle averages the middle two
  prices and rounds down once at 30 decimal places. Only the average needs to fit
  the decimal range.
- An unsafe vault is liquidated in part when that makes it safe, or auctioned.
- The auction quotes its minimum bid rounded up to 30 decimal places. Governance
  can change auction settings and other parameters only for existing vault types.
- A surplus buffer and recapitalization keep losses visible instead of hiding them.
- Changes go through Xian's `validators` and `governance` contracts, with a delay.

[docs/PROTOCOL.md](docs/PROTOCOL.md) has the exact rules for debt, liquidation, savings
and time.

## Status

A strong reference implementation that deploys on a real Xian network. It is **not** a
fully automated production protocol. [docs/ROADMAP.md](docs/ROADMAP.md) tracks the
remaining hardening.

Production needs a stronger oracle protocol that is accepted, implemented and validated.
The [Oracle Authorization V2 acceptance
gates](https://github.com/xian-technology/xian-meta/blob/main/docs/ORACLE_AUTHORIZATION_V2.md#acceptance-gates)
are requirements for such a design, not an available feature, and the tests here do not
validate it.

## Quick Start

You need Python 3.14, [`uv`](https://docs.astral.sh/uv/), and sibling checkouts of
[`xian-contracting`](https://github.com/xian-technology/xian-contracting),
[`xian-configs`](https://github.com/xian-technology/xian-configs),
[`xian-py`](https://github.com/xian-technology/xian-py),
[`xian-cli`](https://github.com/xian-technology/xian-cli) and
[`xian-abci`](https://github.com/xian-technology/xian-abci).

```bash
uv sync --locked --group dev --group deploy
uv run --group deploy pytest -q
```

Deploy to a [local network](docs/DEPLOYMENT.md#recommended-local-flow), with sample
collateral and reserve tokens:

```bash
export XIAN_NODE_URL=http://127.0.0.1:37000
export XIAN_WALLET_PRIVATE_KEY=...   # funded; must match the initial governor
uv run --group deploy python scripts/bootstrap_protocol.py --no-start-governance-handoff
```

## Deployment

`scripts/bootstrap_protocol.py` installs the protocol on a network that already runs. It:

1. validates `contract-bundle.json` and loads its sources before it connects
2. checks that the chain has the `time_checkpoints` contract, protocol 1, with an active
   node keeper
3. deploys the five contracts that are missing, and sample tokens unless you pass
   `--skip-sample-tokens`
4. makes `con_vaults` and `con_psm` controllers of the stable token
5. sets oracle reporters and a first price, fee destinations, and a default vault type if
   none exists
6. starts the handover to chain governance, unless you pass
   `--no-start-governance-handoff`

It leaves existing contracts in place, so you can run it again. Every write is simulated
and pays the measured chi plus the SDK margin, and must succeed before the next one.

The handover only *starts* here. It is complete when the chain's `governance` contract has
called `accept_governance()` on each protocol contract, through ordinary proposals. From
then on, changes go through governance.

With that call on `con_oracle` the first governor also loses the right to report prices.
Name at least three other reporters before, or there is no price until governance names
some: [Keep prices coming](docs/DEPLOYMENT.md#keep-prices-coming).

[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) covers remote networks, every environment
variable, hybrid accounts and the checks to make afterwards.

### Required Wiring

The protocol works as intended only with these relationships. The bootstrap script sets
them:

```python
con_stable_token.set_controller(account='con_vaults', enabled=True)
con_stable_token.set_controller(account='con_psm',    enabled=True)

con_vaults.set_savings_contract(target_contract='con_savings')
con_vaults.set_treasury_address(address='treasury')
con_psm.set_treasury_address(address='treasury')
```

Use nonblank accounts for governors, reporters and treasury addresses. At deployment
an omitted or empty governor selects the deployer. An empty treasury address sends
fees to the governor when there is no savings vault with depositors. Whitespace
alone is rejected and never selects a default.

### Running It

These calls matter after the deployment:

- `con_vaults.set_vault_type_auction_config(...)`
- `con_vaults.set_vault_type_surplus_buffer_bps(...)`
- `con_vaults.set_savings_contract(...)`, `con_vaults.set_treasury_address(...)`
- `con_vaults.claim_refund(...)`, `con_vaults.liquidate_fast(...)`
- `con_psm.set_treasury_address(...)`, `con_psm.get_state()`

### Contract Names

Names of contracts that users deploy must start with `con_`. `validators` and `governance`
belong to the chain. `con_collateral_token` and `con_reserve_token` are samples for local
and staging networks.

## Principles

- **Governance is explicit and delayed.** There is no owner with a back door.
- **Debt is honest.** Each vault type tracks debt as shares of a growing total, and an
  auction that cannot cover a debt records the loss.
- **Only received tokens count.** Deposits and payouts must move exactly the quoted
  amount, so tokens that charge a transfer fee are rejected.
- **Liquidation leaves room to recover.** It supports partial repayment, cancelled
  auctions and a cure by the owner.
- **Everything is observable.** Contracts emit structured `LogEvent`s for indexers and
  explorers, and approvals live in their own `approvals` hash.
- **This repo owns its deployment.** Network manifests stay in `xian-configs`. `xian-cli`
  validates the bundle and submits source, but does not install products.

## Key Directories

- `contracts/` — the five protocol contracts, and `members_harness.s.py` and
  `governance_harness.s.py` for tests
- `contract-bundle.json` — hash-pinned deployment bundle
- `scripts/` — `bootstrap_protocol.py`
- `tests/` — contract and bootstrap tests
- `docs/` — protocol rules, architecture, deployment and roadmap

## Validation

```bash
uv sync --locked --group dev --group deploy
uv run --group deploy pytest -q
```

The tests run the contracts on the V2 VM from the sibling `xian-contracting` checkout, with
the real `time_checkpoints` contract from `xian-configs`. Set `XIAN_CONFIGS_DIR` when that
checkout is elsewhere. They cover:

- controllers, allowances and weighted governance
- oracle reporters, quorum, median and freshness
- savings shares, the 7-day unlock and protection against donation attacks
- vault creation, fees, withdrawals and debt shares, including fee changes
- partial liquidation, auctions with a reserve, restarts, bid extensions, refunds, bad debt
  and recapitalization
- minting and redeeming through the reserve module

## Related Docs

- [AGENTS.md](AGENTS.md) — guidance for AI agents and contributors
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — exact rules for debt, liquidation, savings and clocks
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — components and design decisions
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — operator deployment guide
- [docs/ROADMAP.md](docs/ROADMAP.md) — production hardening
- [Stable protocol on the docs site](https://docs.xian.technology/products/stable-protocol) — product guide

## License

MIT, see [LICENSE](LICENSE).
