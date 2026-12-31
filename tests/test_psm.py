import pytest
from xian_runtime_types.decimal import ContractingDecimal


def test_psm_mint_and_redeem_apply_fees(protocol):
    protocol.reserve_token.approve(amount=100, to="con_psm", signer="alice")

    mint_quote = protocol.psm.mint_stable(reserve_amount=100, signer="alice")
    protocol.stable_token.approve(amount=50, to="con_psm", signer="alice")
    redeem_quote = protocol.psm.redeem_stable(stable_amount=50, signer="alice")

    assert mint_quote["stable_out"] == pytest.approx(99)
    assert mint_quote["fee"] == pytest.approx(1)
    assert redeem_quote["reserve_out"] == pytest.approx(49.75)
    assert redeem_quote["fee"] == pytest.approx(0.25)
    assert protocol.stable_token.balance_of(address="alice") == pytest.approx(49)
    assert protocol.reserve_token.balance_of(address="alice") == pytest.approx(949.75)
    assert protocol.reserve_token.balance_of(address="treasury") == pytest.approx(1.25)
    assert protocol.psm.get_state()["reserve_balance"] == pytest.approx(49)


def test_large_reserve_round_trip_preserves_backing_and_both_fees(protocol):
    reserve = ContractingDecimal("1e60")
    stable = ContractingDecimal("9.9e59")
    protocol.reserve_token.mint(amount=reserve, to="buyer", signer="governor")
    protocol.reserve_token.approve(amount=reserve, to="con_psm", signer="buyer")
    mint = protocol.psm.mint_stable(reserve_amount=reserve, signer="buyer")
    assert mint["fee"] == ContractingDecimal("1e58")
    assert protocol.stable_token.balance_of(address="buyer") == stable
    assert protocol.psm.get_state()["reserve_balance"] == stable

    protocol.stable_token.approve(amount=stable, to="con_psm", signer="buyer")
    redeem = protocol.psm.redeem_stable(stable_amount=stable, signer="buyer")
    assert redeem["fee"] == ContractingDecimal("4.95e57")
    assert protocol.psm.get_state()["reserve_balance"] == 0
    assert protocol.stable_token.balance_of(address="buyer") == 0
    assert protocol.reserve_token.balance_of(address="buyer") == ContractingDecimal("9.8505e59")
    assert protocol.reserve_token.balance_of(address="treasury") == ContractingDecimal("1.495e58")


def test_redeem_fee_is_exact_for_a_large_decimal_with_fractional_units(protocol):
    amount = ContractingDecimal("1" + "0" * 60 + "." + "0" * 27 + "201")
    quote = protocol.psm.quote_redeem(stable_amount=amount)
    assert quote["fee"] == ContractingDecimal("5" + "0" * 57 + "." + "0" * 29 + "1")
    assert quote["reserve_out"] + quote["fee"] == amount


@pytest.mark.parametrize(
    ("method", "field"), [("quote_mint", "reserve_amount"), ("quote_redeem", "stable_amount")]
)
def test_psm_checks_the_input_before_charging_fees(protocol, method, field):
    quote = getattr(protocol.psm, method)
    with pytest.raises(AssertionError, match=field + " must be numeric"):
        quote(**{field: "1"})
    with pytest.raises(AssertionError, match=field + " must be positive"):
        quote(**{field: 0})
    assert quote(**{field: ContractingDecimal("1e-30")})["fee"] == 0


def test_psm_pause_blocks_mint_and_redeem(protocol):
    protocol.psm.set_paused(value=True, signer="governor")
    protocol.reserve_token.approve(amount=10, to="con_psm", signer="alice")

    with pytest.raises(AssertionError):
        protocol.psm.mint_stable(reserve_amount=10, signer="alice")
