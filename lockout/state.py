"""账号锁定与解锁状态管理。

store 为调用方提供的普通字典，字段见 README。

安全不变量：

* 锁定至少持续 ``min_lock_seconds``；
* 解锁申请只登记到独立通道，绝不改写锁定到期时间；
* 审批解锁与成功登录解锁都会留下审计记录；
* 锁定区间内任何登录验证都必须被拒绝，待审批申请不能绕过锁定。
"""

from __future__ import annotations

from typing import Any

DEFAULT_LOCK_SECONDS = 300.0


def _as_float(value: Any, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number:  # NaN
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


def _lock_seconds(policy: dict[str, Any]) -> float:
    """实际锁定时长：请求时长与最短时长取较大者，且必须为正数。"""
    requested = _as_float(policy.get("lock_seconds"), DEFAULT_LOCK_SECONDS)
    if requested <= 0:
        requested = DEFAULT_LOCK_SECONDS
    minimum = _as_float(policy.get("min_lock_seconds"), 0.0)
    if minimum < 0:
        minimum = 0.0
    return max(requested, minimum)


def _in_lock_window(record: dict[str, Any], now: float) -> bool:
    """锁定区间为左闭右开：``locked_at <= now < until``。"""
    return _locked_at(record) <= now < _until(record)


def _pending_request(store: dict[str, Any], account: str) -> dict[str, Any] | None:
    for entry in _requests(store):
        if not isinstance(entry, dict):
            continue
        if str(entry.get("account")) == account and entry.get("status") == "pending":
            return entry
    return None


def _has_success(
    store: dict[str, Any],
    account: str,
    locked_at: float,
    now: float,
) -> bool:
    """是否存在可信通道写入的、发生在本次锁定开始之后的成功登录事件。"""
    for entry in _successes(store):
        if not isinstance(entry, dict):
            continue
        if str(entry.get("account")) != account:
            continue
        if entry.get("ok") is not True:
            continue
        if "at" in entry:
            at = _as_float(entry.get("at"), locked_at)
            if at < locked_at or at > now:
                continue
        return True
    return False


def _approver_valid(store: dict[str, Any], approver: Any) -> bool:
    if approver is None:
        return False
    if isinstance(approver, str) and not approver.strip():
        return False
    allowed = store.get("approvers")
    if allowed:
        try:
            return approver in allowed
        except TypeError:
            return False
    return True


def _append_audit(
    store: dict[str, Any],
    account: str,
    approver: Any,
    now: float,
) -> dict[str, Any]:
    entry = {
        "action": "unlock",
        "account": account,
        "approver": approver,
        "at": now,
    }
    _audit(store).append(entry)
    return entry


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
    """锁定账号并返回本次锁定摘要。

    账号已在锁定期内时重复调用不会延长或重置既有到期时间。
    """
    account = str(account)
    now = _as_float(now, 0.0)
    policy = policy if isinstance(policy, dict) else {}

    existing = _locks(store).get(account)
    if isinstance(existing, dict) and _in_lock_window(existing, now):
        return _result(existing, account, already_locked=True)

    seconds = _lock_seconds(policy)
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
    """判断账号在指定时刻是否处于锁定区间内（左闭右开）。"""
    record = _locks(store).get(str(account))
    if not isinstance(record, dict):
        return False
    now = _as_float(now, 0.0)
    return _in_lock_window(record, now)


def request_unlock(
    store: dict[str, Any],
    account: str,
    now: float,
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """在独立通道登记一条待审批的解锁申请。

    申请只写入 ``unlock_requests``，绝不调整 ``locks`` 中的到期时间。
    """
    account = str(account)
    now = _as_float(now, 0.0)
    policy = policy if isinstance(policy, dict) else {}

    record = _locks(store).get(account)
    if not isinstance(record, dict) or not _in_lock_window(record, now):
        return {
            "account": account,
            "status": "not_locked",
            "requested": False,
            "until": None,
            "approval_required": policy.get("require_approval", True) is True,
        }

    # 同一时刻只保留一条待审批申请；重复申请既不重置锁定时长，也不制造重复记录。
    if _pending_request(store, account) is None:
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
    """审批并执行解锁，成功时写入审计记录。"""
    account = str(account)
    now = _as_float(now, 0.0)

    locks = _locks(store)
    record = locks.get(account)
    if not isinstance(record, dict) or not _in_lock_window(record, now):
        return {
            "account": account,
            "approved": False,
            "reason": "not_locked",
            "approver": approver,
            "audit": None,
        }

    if not _approver_valid(store, approver):
        return {
            "account": account,
            "approved": False,
            "reason": "invalid_approver",
            "approver": approver,
            "audit": None,
        }

    pending = _pending_request(store, account)
    if pending is None:
        return {
            "account": account,
            "approved": False,
            "reason": "no_request",
            "approver": approver,
            "audit": None,
        }

    pending["status"] = "approved"
    locks.pop(account, None)
    _append_audit(store, account, approver, now)
    return {
        "account": account,
        "approved": True,
        "reason": "approved",
        "approver": approver,
        "audit": True,
    }


def check_success(
    store: dict[str, Any],
    account: str,
    now: float,
) -> dict[str, Any]:
    """可信验证通道确认成功登录后解除锁定并写入审计记录。"""
    account = str(account)
    now = _as_float(now, 0.0)

    locks = _locks(store)
    record = locks.get(account)
    if not isinstance(record, dict) or not _in_lock_window(record, now):
        return {
            "account": account,
            "unlocked": False,
            "reason": "not_locked",
            "audit": None,
        }

    if not _has_success(store, account, _locked_at(record), now):
        return {
            "account": account,
            "unlocked": False,
            "reason": "no_success",
            "audit": None,
        }

    locks.pop(account, None)
    _append_audit(store, account, "success", now)
    return {
        "account": account,
        "unlocked": True,
        "reason": "success",
        "audit": True,
    }


def check_still_locked(
    store: dict[str, Any],
    account: str,
    now: float,
) -> bool:
    """登录验证入口使用：锁定区间内一律拒绝，待审批申请不能绕过。"""
    return is_locked(store, account, now)


def validate_policy(policy: dict[str, Any] | None) -> list[str]:
    """返回锁定策略的问题列表，覆盖最短时长、审批、审计三类配置。"""
    policy = policy if isinstance(policy, dict) else {}
    issues: list[str] = []

    minimum = _as_float(policy.get("min_lock_seconds"), 0.0)
    if minimum <= 0:
        issues.append("missing minimum lock duration")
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
    """批量锁定多个账号，每个账号按自己的策略独立计算锁定时长。"""
    now = _as_float(now, 0.0)
    default_policy = store.get("policy")
    if not isinstance(default_policy, dict):
        default_policy = {}

    results: list[dict[str, Any]] = []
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

        results.append(lock(store, account, now, policy))

    return {
        "results": results,
        "locked": sum(1 for item in results if item.get("locked")),
    }
