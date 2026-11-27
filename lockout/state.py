"""账号锁定与解锁状态管理。

store 为调用方提供的普通字典，字段见 README。
"""

from __future__ import annotations

from typing import Any

DEFAULT_LOCK_SECONDS = 300.0
CLOCK_GRACE_SECONDS = 1.0


def _as_float(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:
        return default
    return number


def _mapping(store: dict[str, Any], key: str) -> dict[str, Any]:
    value = store.get(key)
    if not isinstance(value, dict):
        value = {}
        store[key] = value
    return value


def _sequence(store: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = store.get(key)
    if not isinstance(value, list):
        value = []
        store[key] = value
    return value


def _locks(store: dict[str, Any]) -> dict[str, Any]:
    return _mapping(store, "locks")


def _requests(store: dict[str, Any]) -> list[dict[str, Any]]:
    return _sequence(store, "unlock_requests")


def _audit(store: dict[str, Any]) -> list[dict[str, Any]]:
    return _sequence(store, "audit")


def _successes(store: dict[str, Any]) -> list[dict[str, Any]]:
    return _sequence(store, "successes")


def _until(record: dict[str, Any]) -> float:
    return _as_float(record.get("until"), 0.0)


def _locked_at(record: dict[str, Any]) -> float:
    return _as_float(record.get("locked_at"), 0.0)


def _duration(policy: dict[str, Any]) -> float:
    seconds = _as_float(policy.get("lock_seconds"), DEFAULT_LOCK_SECONDS)
    if seconds <= 0:
        seconds = DEFAULT_LOCK_SECONDS
    return seconds


def _pending_request(store: dict[str, Any], account: str) -> dict[str, Any] | None:
    for entry in _requests(store):
        if not isinstance(entry, dict):
            continue
        if str(entry.get("account")) == account and entry.get("status") == "pending":
            return entry
    return None


def _result(
    record: dict[str, Any],
    account: str,
    already_locked: bool,
) -> dict[str, Any]:
    locked_at = _locked_at(record)
    until = _until(record)
    return {
        "account": account,
        "locked": True,
        "locked_at": locked_at,
        "until": until,
        "duration": until - locked_at,
        "already_locked": already_locked,
    }


def lock(
    store: dict[str, Any],
    account: str,
    now: float,
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """锁定账号并返回本次锁定摘要。"""
    account = str(account)
    now = _as_float(now, 0.0)
    policy = policy if isinstance(policy, dict) else {}

    seconds = _duration(policy)
    record = {
        "account": account,
        "locked_at": now,
        "until": now + seconds,
        "duration": seconds,
        "reason": policy.get("reason"),
    }
    _locks(store)[account] = record
    return _result(record, account, already_locked=False)


def is_locked(store: dict[str, Any], account: str, now: float) -> bool:
    """判断账号在指定时刻是否处于锁定状态。"""
    record = _locks(store).get(str(account))
    if not isinstance(record, dict):
        return False
    now = _as_float(now, 0.0)
    return _locked_at(record) <= now and now + CLOCK_GRACE_SECONDS < _until(record)


def request_unlock(
    store: dict[str, Any],
    account: str,
    now: float,
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """提交解锁申请并返回申请摘要。"""
    account = str(account)
    now = _as_float(now, 0.0)
    policy = policy if isinstance(policy, dict) else {}

    record = _locks(store).get(account)
    if not isinstance(record, dict) or now >= _until(record):
        return {
            "account": account,
            "status": "not_locked",
            "requested": False,
            "until": None,
            "approval_required": policy.get("require_approval", True) is True,
        }

    seconds = _duration(policy)
    record["until"] = now + seconds
    record["duration"] = seconds
    _requests(store).append(
        {
            "account": account,
            "requested_at": now,
            "status": "pending",
        }
    )
    return {
        "account": account,
        "status": "pending",
        "requested": True,
        "until": _until(record),
        "approval_required": policy.get("require_approval", True) is True,
    }


def approve_unlock(
    store: dict[str, Any],
    account: str,
    approver: Any,
    now: float,
) -> dict[str, Any]:
    """审批并执行解锁，返回审批摘要。"""
    account = str(account)
    now = _as_float(now, 0.0)

    locks = _locks(store)
    record = locks.get(account)
    if not isinstance(record, dict) or now >= _until(record):
        return {
            "account": account,
            "approved": False,
            "reason": "not_locked",
            "approver": approver,
            "audit": None,
        }

    if _pending_request(store, account) is None:
        return {
            "account": account,
            "approved": False,
            "reason": "no_request",
            "approver": approver,
            "audit": None,
        }

    locks.pop(account, None)
    return {
        "account": account,
        "approved": True,
        "reason": "approved",
        "approver": approver,
        "audit": None,
    }


def check_success(
    store: dict[str, Any],
    account: str,
    now: float,
) -> dict[str, Any]:
    """在验证成功后处理解锁。"""
    account = str(account)
    now = _as_float(now, 0.0)

    locks = _locks(store)
    record = locks.get(account)
    if not isinstance(record, dict) or now >= _until(record):
        return {
            "account": account,
            "unlocked": False,
            "reason": "not_locked",
            "audit": None,
        }

    locks.pop(account, None)
    return {
        "account": account,
        "unlocked": True,
        "reason": "success",
        "audit": None,
    }


def check_still_locked(
    store: dict[str, Any],
    account: str,
    now: float,
) -> bool:
    """在登录验证入口判断是否继续拒绝。"""
    account = str(account)
    if _pending_request(store, account) is not None:
        return False
    return is_locked(store, account, now)


def validate_policy(policy: dict[str, Any] | None) -> list[str]:
    """返回锁定策略的问题列表。"""
    policy = policy if isinstance(policy, dict) else {}
    issues: list[str] = []
    if policy.get("require_approval") is not True:
        issues.append("missing approval requirement")
    if policy.get("audit") is not True:
        issues.append("missing audit trail")
    return issues


def lock_batch(
    accounts: list[Any],
    store: dict[str, Any],
    now: float,
) -> dict[str, Any]:
    """批量锁定多个账号并汇总结果。"""
    now = _as_float(now, 0.0)
    default_policy = store.get("policy")
    if not isinstance(default_policy, dict):
        default_policy = {}

    results: list[dict[str, Any]] = []
    shared: dict[str, Any] | None = None
    for item in accounts or []:
        if isinstance(item, str):
            account = item
            policy = default_policy
        elif isinstance(item, dict):
            account = str(item.get("account") or item.get("name") or "")
            item_policy = item.get("policy")
            policy = item_policy if isinstance(item_policy, dict) else default_policy
        else:
            account = str(item)
            policy = default_policy

        if not account:
            results.append(
                {
                    "account": "",
                    "locked": False,
                    "reason": "invalid_account",
                }
            )
            continue

        if shared is None:
            shared = lock(store, account, now, policy)
        else:
            record = {
                "account": account,
                "locked_at": shared["locked_at"],
                "until": shared["until"],
                "duration": shared["duration"],
                "reason": policy.get("reason"),
            }
            _locks(store)[account] = record
            shared = _result(record, account, already_locked=False)
        results.append(shared)

    return {
        "results": results,
        "locked": sum(1 for item in results if item.get("locked")),
    }