from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).absolute().parents[1]


def _load_bootstrap_module():
    path = ROOT / "scripts" / "bootstrap_protocol.py"
    spec = importlib.util.spec_from_file_location("bootstrap_protocol", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class FakeClient:
    def __init__(self, *, existing_source: str | None = None):
        self.existing_source = existing_source
        self.deployed: dict | None = None
        self.contracts: list[str] = []

    def get_contract_source(self, name: str) -> str | None:
        return self.existing_source

    def deploy_contract(
        self,
        *,
        name: str,
        source: str,
        args: dict,
        chi: int,
        mode: str,
        wait_for_tx: bool,
    ):
        self.deployed = {
            "name": name,
            "source": source,
            "args": args,
            "chi": chi,
            "mode": mode,
            "wait_for_tx": wait_for_tx,
        }
        return SimpleNamespace(
            submitted=True,
            admission="unknown",
            finalized=True,
            receipt=SimpleNamespace(success=True, tx_hash="ABC123", message=None),
            message=None,
            tx_hash="ABC123",
        )

    def submit_contract(self, *args, **kwargs):
        raise AssertionError("bootstrap should use deploy_contract with current xian-py")

    def contract(self, name: str):
        self.contracts.append(name)
        return {"contract": name}


def test_deploy_contract_uses_current_xian_py_deploy_api():
    bootstrap = _load_bootstrap_module()
    client = FakeClient()

    contract, deployed = bootstrap._deploy_contract(
        client,
        name="con_bootstrap_smoke",
        source=(ROOT / "contracts/con_stable_token.s.py").read_text(),
        args={"token_name": "Smoke", "token_symbol": "SMK"},
        chi=12345,
    )

    assert deployed is True
    assert contract == {"contract": "con_bootstrap_smoke"}
    assert client.deployed is not None
    assert client.deployed["name"] == "con_bootstrap_smoke"
    assert "def seed(" in client.deployed["source"]
    assert client.deployed["args"] == {"token_name": "Smoke", "token_symbol": "SMK"}
    assert client.deployed["chi"] == 12345
    assert client.deployed["mode"] == "checktx"
    assert client.deployed["wait_for_tx"] is True


def test_deploy_contract_skips_existing_contract():
    bootstrap = _load_bootstrap_module()
    client = FakeClient(existing_source="already deployed")

    contract, deployed = bootstrap._deploy_contract(
        client,
        name="con_existing",
        source=(ROOT / "contracts/con_stable_token.s.py").read_text(),
        args={},
        chi=12345,
    )

    assert deployed is False
    assert contract == {"contract": "con_existing"}
    assert client.deployed is None


def test_governance_handoff_skips_a_transfer_already_proposed_to_the_target(monkeypatch):
    bootstrap = _load_bootstrap_module()
    config = bootstrap._load_config(SimpleNamespace(public_key="a" * 64))
    target = config.governance_contract_name
    oracle_name = config.oracle_contract_name
    savings_name = config.savings_contract_name
    state = {
        (oracle_name, "governor"): config.operator_address,
        (oracle_name, "proposed_governor"): target,
        (savings_name, "governor"): config.operator_address,
    }
    client = SimpleNamespace(get_state=lambda contract, field: state.get((contract, field)))
    sent = []

    def send(contract, function, action, **kwargs):
        sent.append((contract, function, kwargs["new_governor"]))
        return "confirmed"

    monkeypatch.setattr(bootstrap, "_send", send)
    assert bootstrap._maybe_start_governance_handoff(
        client, {oracle_name: "oracle", savings_name: "savings"}, config
    ) == ["confirmed"]
    assert sent == [("savings", "start_governance_transfer", target)]


@pytest.fixture
def bundle_copy(tmp_path):
    shutil.copy(ROOT / "contract-bundle.json", tmp_path / "contract-bundle.json")
    shutil.copytree(ROOT / "contracts", tmp_path / "contracts")
    return tmp_path / "contract-bundle.json"


def test_plan_uses_bundle_sources_order_and_simulated_chi(bundle_copy, monkeypatch):
    bootstrap = _load_bootstrap_module()
    monkeypatch.delenv("XIAN_STABLE_DEPLOY_CHI", raising=False)
    config = bootstrap._load_config(SimpleNamespace(public_key="a" * 64))
    manifest = json.loads(bundle_copy.read_text())
    manifest["contracts"][1]["deploy_order"] = 1
    manifest["contracts"][1]["default_chi"] = 123456
    bundle_copy.write_text(json.dumps(manifest))
    plan = bootstrap._build_deployment_plan(bundle_copy, config, skip_sample_tokens=True)
    assert plan[0]["name"] == config.oracle_contract_name
    # default_chi is manifest information: without XIAN_STABLE_DEPLOY_CHI the
    # deployment supplies its simulated chi (a fixed budget pays half its unused chi).
    assert plan[0]["chi"] is None
    assert len(plan) == 5
    assert plan[0]["source"] == (bundle_copy.parent / manifest["contracts"][1]["path"]).read_text()
    full = bootstrap._build_deployment_plan(bundle_copy, config, skip_sample_tokens=False)
    assert len(full) == 7
    sample = next(item for item in full if item["name"] == config.collateral_contract_name)
    assert sample["args"]["initial_supply"] == config.sample_token_supply
    override = bootstrap._build_deployment_plan(
        bundle_copy, replace(config, deploy_chi=999), skip_sample_tokens=True
    )
    assert all(item["chi"] == 999 for item in override)


@pytest.mark.parametrize("damage", ["hash", "missing_role"])
def test_invalid_bundle_fails_before_client_creation(bundle_copy, monkeypatch, damage):
    bootstrap = _load_bootstrap_module()
    manifest = json.loads(bundle_copy.read_text())
    if damage == "hash":
        source = bundle_copy.parent / manifest["contracts"][-1]["path"]
        source.write_text(source.read_text() + "\n# changed\n")
    else:
        manifest["contracts"].pop()
        bundle_copy.write_text(json.dumps(manifest))
    monkeypatch.setattr(bootstrap, "_require_wallet", lambda: SimpleNamespace(public_key="a" * 64))

    def forbidden_client(*args, **kwargs):
        pytest.fail("must validate all sources before connecting")

    monkeypatch.setattr(bootstrap, "Xian", forbidden_client)
    with pytest.raises(ValueError, match="sha256 mismatch|missing roles"):
        bootstrap.main(["--bundle", str(bundle_copy)])


@pytest.mark.parametrize(
    ("variable", "name", "args"),
    [
        ("XIAN_STABLE_SAVINGS_CONTRACT", "con_vaults", []),
        ("XIAN_STABLE_RESERVE_CONTRACT", "con_psm", []),
        ("XIAN_STABLE_COLLATERAL_CONTRACT", "con_stable_token", ["--skip-sample-tokens"]),
        ("XIAN_STABLE_RESERVE_CONTRACT", "con_collateral_token", []),
    ],
)
def test_colliding_deployment_names_fail_before_connecting(monkeypatch, variable, name, args):
    bootstrap = _load_bootstrap_module()
    monkeypatch.setattr(bootstrap, "_require_wallet", lambda: SimpleNamespace(public_key="a" * 64))
    monkeypatch.setenv(variable, name)

    def forbidden_client(*args, **kwargs):
        pytest.fail("must reject contract name collisions before connecting")

    monkeypatch.setattr(bootstrap, "Xian", forbidden_client)
    with pytest.raises(RuntimeError, match=f"duplicate.*{name}"):
        bootstrap.main(args)


def test_one_existing_token_can_back_both_collateral_and_reserve(monkeypatch):
    bootstrap = _load_bootstrap_module()
    monkeypatch.setattr(bootstrap, "_require_wallet", lambda: SimpleNamespace(public_key="a" * 64))
    monkeypatch.setenv("XIAN_STABLE_COLLATERAL_CONTRACT", "currency")
    monkeypatch.setenv("XIAN_STABLE_RESERVE_CONTRACT", "currency")
    args = bootstrap._build_parser().parse_args(["--skip-sample-tokens"])

    _, config, plan = bootstrap._prepare_bootstrap(args)

    assert config.collateral_contract_name == config.reserve_contract_name == "currency"
    assert len(plan) == 5


def test_plan_keeps_exact_validated_source(bundle_copy):
    bootstrap = _load_bootstrap_module()
    config = bootstrap._load_config(SimpleNamespace(public_key="a" * 64))
    plan = bootstrap._build_deployment_plan(bundle_copy, config, skip_sample_tokens=True)
    source = bundle_copy.parent / "contracts/con_stable_token.s.py"
    source.write_text("modified after planning")
    client = FakeClient()
    bootstrap._deploy_contract(client, **plan[0])
    assert client.deployed["source"] == plan[0]["source"]
    assert "def seed(" in client.deployed["source"]


# A paid-metered chain caps each transaction at 200,000 chi by default; a deploy
# budget above that is refused at CheckTx before the contract can run.
DEFAULT_MAX_TX_CHI = 200_000


def test_bundle_deploy_budgets_fit_the_default_chain_tx_cap():
    bundle = json.loads((ROOT / "contract-bundle.json").read_text())
    over_cap = {
        contract["name"]: contract["default_chi"]
        for contract in bundle["contracts"]
        if (contract.get("default_chi") or 0) > DEFAULT_MAX_TX_CHI
    }
    assert over_cap == {}


def test_configuration_writes_supply_simulated_chi_unless_a_budget_is_set(monkeypatch):
    # A fixed per-write budget pays half of what it leaves unused and fills the
    # block cap (counted by supplied chi); xian-py's simulated chi does neither.
    bootstrap = _load_bootstrap_module()
    monkeypatch.delenv("XIAN_STABLE_TX_CHI", raising=False)
    assert bootstrap._load_config(SimpleNamespace(public_key="a" * 64)).tx_chi is None

    monkeypatch.setenv("XIAN_STABLE_TX_CHI", "9000")
    assert bootstrap._load_config(SimpleNamespace(public_key="a" * 64)).tx_chi == 9000


def test_hybrid_bootstrap_preserves_original_owner(tmp_path, monkeypatch):
    from xian_py.hybrid import AccountTransitionDraft
    from xian_py.wallet import Wallet

    legacy = Wallet()
    draft = AccountTransitionDraft("local-test", legacy.public_key, 0)
    path = tmp_path / "active.json"
    path.write_text(draft.export_backup("active", "backup test password"))
    monkeypatch.setenv("XIAN_ACTIVE_BACKUP_FILE", str(path))
    monkeypatch.setenv("XIAN_BACKUP_PASSWORD", "backup test password")
    monkeypatch.setenv("XIAN_CHAIN_ID", "local-test")
    monkeypatch.delenv("XIAN_WALLET_PRIVATE_KEY", raising=False)
    assert _load_bootstrap_module()._require_wallet().public_key == legacy.public_key
    monkeypatch.setenv("XIAN_WALLET_PRIVATE_KEY", legacy.private_key)
    with pytest.raises(ValueError, match="exactly one"):
        _load_bootstrap_module()._require_wallet()
