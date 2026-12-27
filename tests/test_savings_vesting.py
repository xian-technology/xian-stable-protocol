"""New savings income unlocks linearly, so a deposit only earns what is released while it stays."""

from decimal import Decimal

import pytest
from xian_runtime_types.time import Datetime, Timedelta

DAY = Timedelta(days=1)
VESTING = Timedelta(days=7)
T0 = Datetime(2026, 1, 1)


def fund(p, account, amount, spender="con_savings"):
    p.stable_token.mint(amount=amount, to=account, signer="governor")
    p.stable_token.approve(amount=amount, to=spender, signer=account)


def deposit(p, account, amount, when):
    fund(p, account, amount)
    return p.savings.deposit(assets=amount, signer=account, environment={"now": when})


def donate(p, amount):
    """Income that arrives as a plain transfer, without telling the vault."""
    p.stable_token.mint(amount=amount, to="con_savings", signer="governor")


def income(p, amount, when):
    """Income that starts unlocking now, as vault fee routing does."""
    donate(p, amount)
    p.savings.record_income(environment={"now": when})


def redeemable(p, account, when):
    p.client.environment.update({"now": when})
    return p.savings.preview_redeem(shares=p.savings.balance_of(address=account))


def close_with_fee(p, jit):
    """Alice repays a year-old 500 debt; 20 of the 25 fee goes to savings.

    With ``jit`` Bob borrows 1,300 in the closing block (no fee accrues over
    zero seconds), parks it in savings around Alice's close and leaves.
    """
    start = p.step(10, T0)
    p.seed_saver(amount=100, account="carol")
    vault = p.vaults.create_vault(
        vault_type_id=p.vault_type_id,
        collateral_amount=1000,
        debt_amount=500,
        signer="alice",
        environment=start,
    )
    p.step(11, start["now"])
    end = p.step(1000, Datetime(2027, 1, 1))
    fund(p, "alice", 100, spender="con_vaults")
    p.stable_token.approve(amount=10_000, to="con_vaults", signer="alice")
    bob_gain = 0
    if jit:
        p.vaults.create_vault(
            vault_type_id=p.vault_type_id,
            collateral_amount=1000,
            debt_amount=1300,
            signer="bob",
            environment=end,
        )
        p.stable_token.approve(amount=1300, to="con_savings", signer="bob")
        bob_shares = p.savings.deposit(assets=1300, signer="bob", environment=end)
    p.vaults.close_vault(vault_id=vault, signer="alice", environment=end)
    if jit:
        bob_gain = p.savings.withdraw(shares=bob_shares, signer="bob", environment=end) - 1300
    return end["now"], bob_gain


def test_just_in_time_deposit_earns_nothing_from_a_fee_lump(protocol):
    closed, bob_gain = close_with_fee(protocol, jit=True)

    assert 0 <= bob_gain < Decimal("0.000000001")
    assert redeemable(protocol, "carol", closed + VESTING) == pytest.approx(120, abs=1e-9)


def test_long_term_saver_receives_the_fee_linearly_over_the_vesting_period(protocol):
    closed, _ = close_with_fee(protocol, jit=False)

    assert redeemable(protocol, "carol", closed) == pytest.approx(100, abs=1e-9)
    assert redeemable(protocol, "carol", closed + Timedelta(hours=84)) == pytest.approx(
        110, abs=1e-9
    )
    assert redeemable(protocol, "carol", closed + VESTING) == pytest.approx(120, abs=1e-9)
    assert redeemable(protocol, "carol", closed + Timedelta(days=14)) == pytest.approx(
        120, abs=1e-9
    )


def test_deposit_before_a_lump_earns_only_the_slice_released_while_it_stays(protocol):
    p = protocol
    deposit(p, "carol", 100, T0)
    bob_shares = deposit(p, "bob", 100, T0)
    income(p, 14, T0)

    bob_assets = p.savings.withdraw(shares=bob_shares, signer="bob", environment={"now": T0 + DAY})

    assert bob_assets == pytest.approx(101, abs=1e-9)  # half of one seventh of 14
    assert redeemable(p, "carol", T0 + VESTING) == pytest.approx(113, abs=1e-9)
    assert p.savings.withdraw(
        shares=p.savings.balance_of(address="carol"),
        signer="carol",
        environment={"now": T0 + VESTING},
    ) == pytest.approx(113, abs=1e-9)
    assert p.stable_token.balance_of(address="con_savings") >= 0


def test_a_second_lump_relocks_the_remainder_with_a_weighted_unlock_time(protocol):
    p = protocol
    deposit(p, "carol", 100, T0)
    income(p, 14, T0)
    halfway = T0 + Timedelta(hours=84)
    donate(p, 7)

    # 7 still locked (3.5 days left) + 7 new (7 days): 14 over 5.25 days.
    assert redeemable(p, "carol", halfway) == pytest.approx(107, rel=1e-9)
    p.savings.record_income(environment={"now": halfway})
    assert p.savings.locked_assets() == pytest.approx(14, abs=1e-9)
    assert p.savings.locked_assets() == pytest.approx(
        p.stable_token.balance_of(address="con_savings") - p.savings.total_assets(), abs=1e-27
    )
    p.client.environment.update({"now": halfway + Timedelta(hours=126)})
    assert p.savings.locked_assets() == 0
    assert redeemable(p, "carol", halfway + Timedelta(hours=126)) == pytest.approx(121, rel=1e-9)


def test_dust_income_barely_delays_the_unlock(protocol):
    p = protocol
    deposit(p, "carol", 100, T0)
    income(p, 14, T0)
    income(p, Decimal("0.000001"), T0 + Timedelta(days=6))

    p.client.environment.update({"now": T0 + VESTING})
    assert p.savings.locked_assets() < Decimal("0.000001")


def test_frequent_income_does_not_shorten_the_unlock(protocol):
    p = protocol
    deposit(p, "carol", 100, T0)
    income(p, 14, T0)
    # Fees arrive in blocks 1.9 seconds apart.
    for block in range(1, 101):
        minutes, tenths = divmod(19 * block, 600)
        when = Datetime(2026, 1, 1, 0, minutes, tenths // 10, tenths % 10 * 100_000)
        income(p, Decimal("0.000000001"), when)

    locked = p.savings.locked_assets(environment={"now": when})
    assert float(locked) == pytest.approx(14 * (1 - 190 / VESTING.seconds), abs=1e-5)


def test_previews_count_income_that_no_deposit_or_withdraw_recorded_yet(protocol):
    p = protocol
    shares = deposit(p, "carol", 100, T0)
    donate(p, 14)
    later = T0 + Timedelta(days=2)

    previewed = redeemable(p, "carol", later)
    paid = p.savings.withdraw(shares=shares, signer="carol", environment={"now": later})

    assert previewed == paid == 100  # unrecorded income starts unlocking when first seen


def test_income_left_by_the_last_saver_vests_to_the_next_savers(protocol):
    p = protocol
    carol_shares = deposit(p, "carol", 100, T0)
    income(p, 14, T0)
    p.savings.withdraw(shares=carol_shares, signer="carol", environment={"now": T0 + DAY})
    assert p.savings.total_supply() == 0

    # Nothing vests while no shares exist; the next deposit prices at one.
    later = T0 + Timedelta(days=30)
    dave_shares = deposit(p, "dave", 50, later)
    assert dave_shares == 50
    assert redeemable(p, "dave", later) == 50
    assert redeemable(p, "dave", later + VESTING) == pytest.approx(62, abs=1e-9)


def test_unlocking_does_not_reopen_the_donation_inflation_attack(protocol):
    from xian_runtime_types.decimal import ContractingDecimal

    p = protocol
    deposit(p, "alice", ContractingDecimal("0.000000000000000001"), T0)
    income(p, 1000, T0)
    unlocked = T0 + VESTING
    victim_shares = deposit(p, "bob", 1500, unlocked)

    assert victim_shares > 0
    paid = p.savings.withdraw(shares=victim_shares, signer="bob", environment={"now": unlocked})
    assert paid == pytest.approx(1500, abs=1e-9)


def test_a_record_just_before_the_unlock_ends_leaves_nothing_locked(protocol):
    p = protocol
    deposit(p, "carol", 100, T0)
    income(p, 14, T0)
    almost = Datetime(2026, 1, 7, 23, 59, 59, 500000)  # half a second before the unlock ends

    p.savings.record_income(environment={"now": almost})
    deposit(p, "dave", 1, almost)

    assert redeemable(p, "carol", almost) == pytest.approx(114, abs=1e-9)


def test_huge_income_during_vesting_keeps_exact_arithmetic(protocol):
    p = protocol
    huge = 10**59
    deposit(p, "carol", 1, T0)
    income(p, huge, T0)
    halfway = T0 + Timedelta(hours=84)
    income(p, huge, halfway)

    p.client.environment.update({"now": halfway})
    assert p.savings.locked_assets() == pytest.approx(huge * 3 // 2, rel=1e-20)
    assert redeemable(p, "carol", T0 + Timedelta(days=30)) == pytest.approx(
        2 * huge, rel=1e-11
    )  # virtual shares own 1e-12


def test_random_activity_never_pays_more_than_it_holds_and_jit_never_gains(protocol):
    import random

    p = protocol
    rng = random.Random(7)
    accounts = ["acct%d" % i for i in range(4)]
    when = T0
    paid_in = Decimal(0)
    paid_out = Decimal(0)
    for _ in range(80):
        when = when + Timedelta(seconds=rng.choice([0, 1, 3600, 86400, 3 * 86400]))
        action = rng.choice(["deposit", "withdraw", "income", "jit"])
        account = rng.choice(accounts)
        if action == "deposit":
            amount = Decimal(rng.randint(1, 10**6)) / 1000
            deposit(p, account, amount, when)
            paid_in += amount
        elif action == "withdraw" and p.savings.balance_of(address=account) > 0:
            shares = p.savings.balance_of(address=account)
            paid_out += Decimal(
                str(p.savings.withdraw(shares=shares, signer=account, environment={"now": when}))
            )
        elif action == "income":
            amount = Decimal(rng.randint(1, 10**5)) / 100
            income(p, amount, when)
            paid_in += amount
        elif action == "jit":
            shares = deposit(p, "jit", 10_000, when)
            amount = Decimal(rng.randint(1, 10**5)) / 100
            income(p, amount, when)
            back = p.savings.withdraw(shares=shares, signer="jit", environment={"now": when})
            assert back <= 10_000
            paid_in += amount + 10_000 - Decimal(str(back))
        held = p.stable_token.balance_of(address="con_savings")
        p.client.environment.update({"now": when})
        assert 0 <= p.savings.locked_assets() <= held
        assert p.savings.total_assets() >= 0
    end = when + Timedelta(days=30)
    for account in accounts:
        shares = p.savings.balance_of(address=account)
        if shares > 0:
            paid_out += Decimal(
                str(p.savings.withdraw(shares=shares, signer=account, environment={"now": end}))
            )
    assert p.savings.total_supply() == 0
    assert p.stable_token.balance_of(address="con_savings") >= 0
    assert paid_out <= paid_in
