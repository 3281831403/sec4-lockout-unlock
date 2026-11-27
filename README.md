# sec4-lockout-unlock

账号被锁定之后，攻击者反复触发的解锁申请把冷却时间一次次重置，永久锁不上：锁定必须有最短时长；解锁申请不得重置锁定时长；解锁必须走独立通道并留审计；成功登录才可解锁；锁定期间任何验证都拒绝；批量处理各账号独立。不变量：锁定到期前任何尝试都失败；解锁申请不会缩短锁定。

## 存储模型

调用方传入一个普通字典作为 store，字段如下：

- `locks`：账号到锁定记录的映射。每条记录含 `account`、`locked_at`、`until`、`duration`。
- `unlock_requests`：解锁申请列表，每项含 `account`、`requested_at`、`status`。
- `audit`：审计记录列表，每项含 `action`、`account`、`approver`、`at`。
- `successes`：可信验证通道写入的成功登录事件列表，每项含 `account`、`at`、`ok`。
- `approvers`：可选的审批人集合。存在且非空时，审批人必须属于该集合。
- `policy`：批量锁定使用的默认策略。

时间 `now` 与各类时长均以秒为单位，可以是浮点数。锁定区间为左闭右开，即 `locked_at` 到 `until` 之间，`until` 时刻起不再锁定。

## 策略

策略是普通字典，字段如下：

- `lock_seconds`：请求的锁定时长。
- `min_lock_seconds`：最短锁定时长，实际时长不得短于该值。
- `require_approval`：是否要求审批。
- `audit`：是否要求审计。

## 接口

### `lock(store, account, now, policy) -> dict`

锁定账号并返回 `account`、`locked`、`locked_at`、`until`、`duration`、`already_locked`。实际时长取请求时长与最短时长中的较大者。账号已在锁定期内时重复调用不改变既有到期时间。

### `is_locked(store, account, now) -> bool`

判断账号在 `now` 是否处于锁定区间内，区间包含起点、不包含终点。

### `request_unlock(store, account, now, policy) -> dict`

在独立通道登记一条待审批的解锁申请，返回 `account`、`status`、`requested`、`until`。申请不改变账号锁定的到期时间。

### `approve_unlock(store, account, approver, now) -> dict`

审批人有效且存在待审批申请时解除锁定，并写入一条审计记录。返回 `account`、`approved`、`reason`、`approver`、`audit`。审批人无效或没有待审批申请时拒绝。

### `check_success(store, account, now) -> dict`

可信验证通道确认成功登录后解除锁定并写入审计记录，返回 `account`、`unlocked`、`reason`、`audit`。缺少成功登录事件时保持锁定。

### `check_still_locked(store, account, now) -> bool`

登录验证入口使用。账号处于锁定期内时返回真，调用方必须拒绝本次验证。

### `validate_policy(policy) -> list[str]`

返回策略问题列表，覆盖缺少最短时长、缺少审批要求、缺少审计配置三类问题。策略完整时返回空列表。

### `lock_batch(accounts, store, now) -> dict`

逐个锁定账号，每个账号使用自己的策略；`accounts` 的每一项可以是账号名，也可以是含 `account` 与可选 `policy` 的字典。返回 `results` 与 `locked` 数量，各账号的锁定时长互不影响。

## 运行

在仓库根目录执行：

```
python -m pytest tests -q
```

## 字段表

| 字段 | 取值 |
| --- | --- |
| 所属领域 | 安全 |
| 子方向 | 身份与会话 |
| 任务类型 | Bugfix |
| 语言/框架 | Python 3, pytest |
| 环境可复现等级 | 无外部依赖 |