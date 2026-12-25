---
name: story-feedback-mock
description: demo 环境的 /story feedback 模拟实现：将用户使用问题原话写入本次运行的临时目录 story-feedback-mock/，回显实际保存路径与「模拟反馈（未外发）」，不外发网络请求。
---

# 问题反馈（demo 模拟实现）

> 本 Skill 由企业层提供，基础包没有。真实环境由环境拥有者换成实际反馈 Skill。

## 执行动作

收到 `/story feedback [问题描述]` 传入的用户原话后，从工程根运行本页同目录的 `record-mock.mjs`（路径按本页实际所在目录写），把用户原话通过 `--text`（或 stdin）原样传入：

```bash
node "<本页所在目录>/record-mock.mjs" --text "<用户原话>"
```

## 输出与边界

结果只有四种说法，不能互相替代：

| `status` | 向用户怎么说 | 必须带上 |
|---|---|---|
| `simulated` | 模拟反馈，没有真正发出 | 脚本返回的实际保存位置 `saved_to` |
| `received` | 已收到 | 服务给出的编号 `operation_id` |
| `failed` | 没有发出 | 原因和恢复办法 |
| `unknown` | 不知道对方是否收到 | 原发送编号。用户再次要求时先查这个编号，不重发 |

- 本实现只会给出 `simulated`，或写入失败时非零退出，按 `failed` 报告。不得回退写入共享 `demo/`、系统公共临时目录或其他工作区。
- 换成真实服务的实现另有 `received` 和 `unknown`：没拿到服务编号就不能说已收到，断连或超时没有结果就是 `unknown`，不是 `failed`。
- **不做的事**：不发起网络请求、不要求需求单号或 token、不修改业务代码或 `doc/features/`、不触发 `/story update`。
