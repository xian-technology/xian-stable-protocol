from pathlib import Path

import pytest
from contracting.local import ContractingClient

LOWER = "ab" * 32
UPPER = LOWER.upper()


@pytest.mark.parametrize("target", [UPPER, "aB" * 32, " " + LOWER, LOWER + "\n"])
@pytest.mark.parametrize("operation", ["transfer", "transfer_from", "mint", "approve"])
def test_stable_token_rejects_noncanonical_account_without_moving_value(
    protocol, operation, target
):
    token = protocol.stable_token
    token.mint(amount=20, to="alice", signer="governor")
    token.approve(amount=20, to="bob", signer="alice")
    arguments = {"amount": 5, "to": target}
    signer = "alice"
    if operation == "mint":
        signer = "governor"
    elif operation == "transfer_from":
        signer = "bob"
        arguments["main_account"] = "alice"

    with pytest.raises(AssertionError, match="canonical lowercase"):
        getattr(token, operation)(**arguments, signer=signer)

    assert token.balance_of(address="alice") == 20
    assert token.balance_of(address=target) == 0
    assert token.total_supply_of() == 20
    assert token.allowance(owner="alice", spender="bob") == 20


@pytest.mark.parametrize("operation", ["transfer", "transfer_from", "approve"])
@pytest.mark.parametrize("target", [UPPER, " " + LOWER, LOWER + "\n"])
def test_savings_shares_reject_noncanonical_destination(protocol, operation, target):
    protocol.seed_saver(amount=20, account="alice")
    protocol.savings.approve(amount=20, to="bob", signer="alice")
    arguments = {"amount": 5, "to": target}
    signer = "alice"
    if operation == "transfer_from":
        signer = "bob"
        arguments["main_account"] = "alice"

    with pytest.raises(AssertionError, match="canonical lowercase"):
        getattr(protocol.savings, operation)(**arguments, signer=signer)

    assert protocol.savings.balance_of(address="alice") == 20
    assert protocol.savings.balance_of(address=target) == 0
    assert protocol.savings.total_supply() == 20


@pytest.mark.parametrize("target", ["", " \t "])
@pytest.mark.parametrize("contract", ["stable_token", "savings"])
def test_blank_recipient_cannot_swallow_a_payment(protocol, contract, target):
    protocol.seed_saver(amount=20, account="alice")
    protocol.stable_token.mint(amount=20, to="alice", signer="governor")
    token = getattr(protocol, contract)
    before = token.balance_of(address="alice")

    with pytest.raises(AssertionError, match="non-empty"):
        token.transfer(amount=5, to=target, signer="alice")

    assert token.balance_of(address="alice") == before
    assert token.balance_of(address=target) == 0


@pytest.mark.parametrize("destination", ["NamedDestination", "G" * 64])
def test_stable_token_keeps_lowercase_keys_and_named_accounts(protocol, destination):
    protocol.stable_token.mint(amount=10, to=LOWER, signer="governor")
    protocol.stable_token.transfer(amount=4, to=destination, signer=LOWER)
    assert protocol.stable_token.balance_of(address=LOWER) == 6
    assert protocol.stable_token.balance_of(address=destination) == 4


@pytest.mark.parametrize("field", ["initial_holder", "governor_address"])
def test_token_constructor_cannot_lock_supply_or_authority_to_uppercase_key(tmp_path, field):
    source = (
        Path(__file__).resolve().parents[1] / "contracts" / "con_stable_token.s.py"
    ).read_text()
    client = ContractingClient(storage_home=tmp_path)
    with pytest.raises(AssertionError, match="canonical lowercase"):
        client.submit(
            source,
            name="con_token",
            constructor_args={"token_name": "Token", "token_symbol": "TOK", field: UPPER},
        )


@pytest.mark.parametrize(
    "operation,field",
    [("start_governance_transfer", "new_governor"), ("set_controller", "account")],
)
def test_token_authority_changes_reject_noncanonical_keys(protocol, operation, field):
    args = {field: UPPER}
    if operation == "set_controller":
        args["enabled"] = True
    with pytest.raises(AssertionError, match="canonical lowercase"):
        getattr(protocol.stable_token, operation)(**args, signer="governor")
    assert protocol.stable_token.governor_of() == "governor"
    assert protocol.stable_token.is_controller(account=UPPER) is False


@pytest.mark.parametrize(
    ("module", "field"),
    [
        ("oracle", "governor_address"),
        ("vaults", "governor_address"),
        ("psm", "governor_address"),
        ("vaults", "treasury_address_value"),
        ("psm", "treasury_address_value"),
    ],
)
def test_blank_accounts_cannot_lock_protocol_deployment(protocol, module, field):
    source = (Path(__file__).resolve().parents[1] / "contracts" / f"con_{module}.s.py").read_text()
    arguments = {}
    if module != "oracle":
        arguments["stable_token_contract_name"] = "con_stable_token"
    if module == "vaults":
        arguments["oracle_contract_name"] = "con_oracle"
    if module == "psm":
        arguments["reserve_token_contract_name"] = "con_reserve_token"

    client = protocol.client
    with pytest.raises(AssertionError, match="non-empty"):
        client.submit(source, name="con_test", constructor_args={**arguments, field: " \t"})
    client.submit(source, name="con_test", constructor_args={**arguments, field: ""})
    assert client.get_contract_proxy("con_test").governor_of() == "sys"


@pytest.mark.parametrize("module", ["psm", "vaults", "oracle"])
def test_blank_nomination_preserves_the_pending_governor(protocol, module):
    contract = getattr(protocol, module)
    contract.start_governance_transfer(new_governor="next", signer="governor")
    with pytest.raises(AssertionError, match="non-empty"):
        contract.start_governance_transfer(new_governor=" \t", signer="governor")
    contract.accept_governance(signer="next")
    assert contract.governor_of() == "next"


@pytest.mark.parametrize("module", ["psm", "vaults"])
def test_blank_treasury_cannot_break_fee_routing(protocol, module):
    contract = getattr(protocol, module)
    with pytest.raises(AssertionError, match="non-empty"):
        contract.set_treasury_address(address=" \t", signer="governor")
    assert contract.treasury_address.get() == "treasury"
    contract.set_treasury_address(address="", signer="governor")
    assert contract.treasury_address.get() == ""


def test_blank_reporter_cannot_join_the_oracle(protocol):
    with pytest.raises(AssertionError, match="non-empty"):
        protocol.oracle.set_reporter(account=" \t", enabled=True, signer="governor")
    assert protocol.oracle.get_reporters() == ["governor"]
