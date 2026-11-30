from datetime import timedelta

import pytest

from floormesh.auth.passwords import (
    WeakPasswordError,
    check_password_policy,
    hash_password,
    needs_rehash,
    verify_password,
)
from floormesh.auth.throttle import SWEEP_ABOVE, LoginThrottle, LoginThrottledError
from tests.support import FakeClock


class TestPasswords:
    def test_hash_and_verify(self) -> None:
        stored = hash_password("correct horse")

        assert stored.startswith("$argon2id$")
        assert verify_password(stored, "correct horse")
        assert not verify_password(stored, "wrong horse")
        assert not needs_rehash(stored)

    def test_missing_or_garbage_hashes_never_match(self) -> None:
        assert not verify_password(None, "floormesh-timing-equalizer")
        assert not verify_password("not-a-hash", "anything")

    @pytest.mark.parametrize("password", ["short", "       ", ""])
    def test_policy_rejects_weak_passwords(self, password: str) -> None:
        with pytest.raises(WeakPasswordError):
            check_password_policy(password)

    def test_policy_accepts_eight_characters(self) -> None:
        check_password_policy("12345678")


class TestThrottle:
    def test_locks_a_key_after_too_many_failures(self, clock: FakeClock) -> None:
        throttle = LoginThrottle(max_failures=3, window=timedelta(minutes=1), clock=clock)
        for _ in range(3):
            throttle.check(["account:ada"])
            throttle.failed(["account:ada", "client:1.2.3.4"])

        with pytest.raises(LoginThrottledError) as caught:
            throttle.check(["account:ada"])
        assert caught.value.retry_after == timedelta(minutes=1)
        with pytest.raises(LoginThrottledError):
            throttle.check(["account:bob", "client:1.2.3.4"])  # same client, other account
        throttle.check(["account:bob"])

    def test_failures_expire_after_the_window(self, clock: FakeClock) -> None:
        throttle = LoginThrottle(max_failures=2, window=timedelta(minutes=1), clock=clock)
        throttle.failed(["k"])
        throttle.failed(["k"])

        clock.advance(61)

        throttle.check(["k"])
        assert throttle.tracked == 0

    def test_success_clears_the_account(self, clock: FakeClock) -> None:
        throttle = LoginThrottle(max_failures=2, clock=clock)
        throttle.failed(["account:ada"])

        throttle.succeeded("account:ada")

        assert throttle.tracked == 0

    def test_checking_does_not_track_new_keys(self, clock: FakeClock) -> None:
        throttle = LoginThrottle(clock=clock)

        throttle.check([f"account:{i}" for i in range(100)])

        assert throttle.tracked == 0

    def test_memory_stays_bounded_under_spraying(self, clock: FakeClock) -> None:
        throttle = LoginThrottle(window=timedelta(seconds=10), clock=clock)
        for i in range(SWEEP_ABOVE):
            throttle.failed([f"account:{i}"])
        clock.advance(11)

        throttle.failed(["account:last"])

        assert throttle.tracked == 1
