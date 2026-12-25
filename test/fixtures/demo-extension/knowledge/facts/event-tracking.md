---
name: event-tracking
kind: facts
form: facets
applies_when: 本工程要新增或修改统计、定位或运营上报时：现有封装怎么用、哪些登记和字段还没有依据
---

# 本工程的事件上报

渠道分工、五项取值、结果分类和编号结构按企业的 `facts/event-protocol.md`，这里只写本工程的实情。源码在 `05-SystemBase/CommFunc/src/main/ets/shared/ha/`，经 `CommFunc/src/main/ets/index.ets` 导出。

## 1. 封装入口与去向

| 调用 | 实际效果 |
|---|---|
| `WalletHAManager.chartBuilder(eventID, funcID, subFuncID)`，链式设字段后 `.report()` | 写一条 Chart。`hiAppEvent.write` 的 `name` 是 `eventID`，参数 `WalletEventID` 为 `FuncID_SubFuncID`（如 `001_002`，不含 `eventID` 前缀），平台类型 STATISTIC。不写本地日志 |
| `WalletHAManager.vocBuilder(walletEventID, walletEventDesc).report()` | 写一条 VOC。事件名固定 `Wallet_COMMON`，类型 BEHAVIOR，`FuncID` 默认 `VOC` |
| `logAndReport` / `logErrorAndReport` / `logDebugAndReport` | 先写本地日志，**再自动写一条 VOC**。Chart 点位要本地日志时直接用 `Logger`，否则会多一条 VOC |

- **事件现在只写在本机。** 全仓没有 `addProcessor` 或 `addWatcher`，运维和定位人员都收不到，成功率也统计不出来。需求要求可统计时，把上传列为建设差距：写明缺它时验收只能核到本机事件，上传方案找运维确认。
- `chartBuilder` 只带三级身份。描述、结果分类、内码、外码都要另调 setter，漏设也照样写出，没有校验；setter 见 `WalletHAReportBaseCBuilder.ets`。
- 封装不做脱敏，个人数据与凭据在传入前处理掉。
- 写事件不阻塞业务，失败只记本地日志，**不做业务去重**：重复回调要由业务方法自己挡住。

## 2. 登记与取号

- 模板枚举 `WalletHAEventID.ets` 只有 `Wallet_COMMON`。流程、步骤、内码都没有登记，业务代码里也没有 Chart 或 VOC 调用；BI 与交互自动记录没有实现，需要时写成建设差距。
- 工程没有统一的登记文件，也没有记载谁负责分配正式号。新增时在特性的 shared 层建 `<特性>ChartCodes`（命名为拟定），取号前先搜全仓已有的 `*ChartCodes` 核冲突，未经分配的号一律标“候选”，并在设计里写明要向运维确认归谁分配。
- 候选号的取法（本工程拟定）：都按升序取未用号。流程号在同一模板内全仓不重复，从 `001` 起；步骤号在所属流程内取，从 `001` 起；内码的业务模块段全仓不重复，同一模块沿用同一个号，其余各段在上一级范围内取，都从 `01` 起。步骤 `000`、节点 `00` 表示流程整体，子节点 `00` 表示未细分。结果 `00` 成功，`10` 用户主动取消，其余为失败，从 `01` 起取，跳过 `10`。

## 3. 没有依据的字段

`setChannel`、`setSource`、`setIssueID`、`setOperationType`、`setSrcPassType`、`setOrderNumber`、`setTransactionId` 等业务扩展字段在仓内没有含义说明，也没有调用示例。用之前先找字段负责人确认；`setReportParam` 只放标准字段之外的维度。
