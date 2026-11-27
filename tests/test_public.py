from lockout.state import (
    approve_unlock,
    is_locked,
    lock,
    lock_batch,
    request_unlock,
)


def test_lock_honours_minimum_duration(store, policy):
    policy = dict(policy, lock_seconds=10.0, min_lock_seconds=60.0)

    result = lock(store, "alice", 100.0, policy)

    assert result["until"] >= 160.0
    assert is_locked(store, "alice", 130.0) is True


def test_lock_expires_at_until_boundary(store, policy):
    result = lock(store, "bob", 100.0, policy)
    until = result["until"]

    assert is_locked(store, "bob", until - 0.5) is True
    assert is_locked(store, "bob", until) is False


def test_unlock_request_does_not_reset_lock(store, policy):
    lock(store, "carol", 100.0, policy)

    request_unlock(store, "carol", 200.0, policy)

    assert store["locks"]["carol"]["until"] == 700.0
    assert is_locked(store, "carol", 700.0) is False


def test_approve_unlock_is_audited(store, policy):
    lock(store, "dave", 100.0, policy)
    request_unlock(store, "dave", 200.0, policy)

    result = approve_unlock(store, "dave", "ops", 300.0)

    assert result["approved"] is True
    assert is_locked(store, "dave", 301.0) is False
    assert store["audit"]
    assert store["audit"][-1]["account"] == "dave"


def test_batch_keeps_accounts_independent(store):
    accounts = [
        {
            "account": "erin",
            "policy": {
                "lock_seconds": 100.0,
                "min_lock_seconds": 10.0,
                "require_approval": True,
                "audit": True,
            },
        },
        {
            "account": "frank",
            "policy": {
                "lock_seconds": 500.0,
                "min_lock_seconds": 10.0,
                "require_approval": True,
                "audit": True,
            },
        },
    ]

    result = lock_batch(accounts, store, 100.0)

    assert len(result["results"]) == 2
    assert is_locked(store, "erin", 250.0) is False
    assert is_locked(store, "frank", 250.0) is True