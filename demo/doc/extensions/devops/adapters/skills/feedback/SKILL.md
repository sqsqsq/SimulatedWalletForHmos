---
name: story-feedback-mock
description: demo 环境的 /story feedback 模拟实现：将用户使用问题原话写入本 Case 私有临时目录 story-feedback-mock/，回显实际保存路径与「模拟反馈（未外发）」，不外发网络请求。
---

# 问题反馈（demo 模拟实现）

> 本 Skill 归 demo 环境所有（不随外网通用 `base/` 包发布）。真实内网环境由环境拥有者提供实际反馈 Skill 替换。

## 执行动作

收到 `/story feedback [问题描述]` 传入的用户原话后，直接运行同目录的模拟收件脚本，把用户原话通过 `--text`（或 stdin）原样传入：

```bash
node doc/extensions/devops/adapters/skills/feedback/record-mock.mjs --text "<用户原话>"
```

## 输出与边界

- **成功**：必须原样向用户展示脚本返回的**实际保存路径**与 **「模拟反馈（未外发）」** 标识，不宣称已提交至真实平台。
- **失败**：写入失败或隔离 Case 临时目录异常时，如实向用户报告脚本返回的失败原因并停止，**不得报成功**，不得回退写入共享 `demo/`、系统公共临时目录或其他 Case 工作区。
- **不做的事**：不发起网络请求、不要求需求单号或 token、不修改业务代码或 `doc/features/`、不触发 `/story update`。
