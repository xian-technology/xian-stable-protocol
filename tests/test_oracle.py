from decimal import Decimal

import pytest
from xian_runtime_types.time import Datetime


def test_oracle_governor_is_default_reporter(protocol):
    protocol.oracle.submit_price(asset="BTC", price=100_000, signer="governor")
    assert protocol.oracle.get_price(asset="BTC") == 100_000


def test_oracle_non_reporter_cannot_publish(protocol):
    with pytest.raises(AssertionError):
        protocol.oracle.submit_price(asset="BTC", price=90_000, signer="alice")


def test_oracle_uses_median_with_quorum(protocol):
    protocol.oracle.set_reporter(account="oracle_2", enabled=True, signer="governor")
    protocol.oracle.set_reporter(account="oracle_3", enabled=True, signer="governor")
    protocol.oracle.set_asset_config(
        asset="BTC",
        min_reporters_required=2,
        max_price_age_seconds=86400,
        signer="governor",
    )

    protocol.oracle.submit_price(asset="BTC", price=100_000, signer="governor")
    protocol.oracle.submit_price(asset="BTC", price=110_000, signer="oracle_2")
    protocol.oracle.submit_price(asset="BTC", price=130_000, signer="oracle_3")

    assert protocol.oracle.get_price(asset="BTC") == 110_000


def test_oracle_freshness_limit_is_enforced(protocol):
    start = {"now": Datetime(year=2026, month=1, day=1)}
    later = {"now": Datetime(year=2026, month=1, day=3)}

    protocol.oracle.set_reporter(account="oracle_2", enabled=True, signer="governor")
    protocol.oracle.set_asset_config(
        asset="COL",
        min_reporters_required=2,
        max_price_age_seconds=86400,
        signer="governor",
    )
    protocol.oracle.submit_price(
        asset="COL",
        price=2,
        signer="governor",
        environment=start,
    )
    protocol.oracle.submit_price(
        asset="COL",
        price=Decimal("2.2"),
        signer="oracle_2",
        environment=start,
    )

    with pytest.raises(AssertionError):
        protocol.oracle.get_price(asset="COL", environment=later)


def test_a_former_governor_no_longer_reports_prices(protocol):
    oracle = protocol.oracle
    oracle.start_governance_transfer(new_governor="dao", signer="governor")
    oracle.accept_governance(signer="dao")

    assert oracle.get_reporters() == ["dao"]
    with pytest.raises(AssertionError, match="Only reporter can call"):
        oracle.submit_price(asset="COL", price=10**12, signer="governor")
    oracle.set_reporter(account="governor", enabled=True, signer="dao")
    oracle.submit_price(asset="COL", price=3, signer="governor")
    assert oracle.get_price(asset="COL") == 3


def test_reporters_named_before_the_handover_keep_the_price_alive(protocol):
    oracle = protocol.oracle
    oracle.submit_price(asset="COL", price=2, signer="governor")
    for number, price in enumerate((3, 4, 5), start=1):
        reporter = f"oracle_{number}"
        oracle.set_reporter(account=reporter, enabled=True, signer="governor")
        oracle.submit_price(asset="COL", price=price, signer=reporter)
    oracle.set_asset_config(
        asset="COL", min_reporters_required=2, max_price_age_seconds=86400, signer="governor"
    )
    oracle.start_governance_transfer(new_governor="dao", signer="governor")
    assert oracle.get_price(asset="COL") == Decimal("3.5")
    oracle.accept_governance(signer="dao")
    assert oracle.get_price(asset="COL") == 4


def test_the_price_ends_with_the_handover_when_only_the_governor_reported(protocol):
    oracle = protocol.oracle
    oracle.submit_price(asset="COL", price=2, signer="governor")
    oracle.start_governance_transfer(new_governor="dao", signer="governor")
    oracle.accept_governance(signer="dao")
    with pytest.raises(AssertionError, match="Not enough fresh reports"):
        oracle.get_price(asset="COL")


def test_a_governor_that_accepts_its_own_transfer_keeps_reporting(protocol):
    protocol.oracle.start_governance_transfer(new_governor="governor", signer="governor")
    protocol.oracle.accept_governance(signer="governor")
    protocol.oracle.submit_price(asset="COL", price=2, signer="governor")
    assert protocol.oracle.get_reporters() == ["governor"]


@pytest.mark.parametrize(
    ("high", "low", "expected"),
    [
        (Decimal("9e60"), Decimal("6e60"), Decimal("7.5e60")),
        (15 * 10**60, Decimal(1), Decimal(str(75 * 10**59) + ".5")),
        (Decimal("3e-30"), Decimal("1e-30"), Decimal("2e-30")),
        (Decimal("2e-30"), Decimal("1e-30"), Decimal("1e-30")),
        (Decimal("2.000000000000000000000000000001"), 1, Decimal("1.5")),
    ],
)
def test_even_median_avoids_overflow_and_rounds_once(protocol, high, low, expected):
    oracle = protocol.oracle
    oracle.set_reporter(account="oracle_2", enabled=True, signer="governor")
    oracle.submit_price(asset="BTC", price=high, signer="governor")
    oracle.submit_price(asset="BTC", price=low, signer="oracle_2")

    assert oracle.get_price(asset="BTC") == expected
    assert oracle.price_info(asset="BTC")["price"] == expected
