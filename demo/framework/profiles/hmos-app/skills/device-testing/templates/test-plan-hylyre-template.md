# 测试计划（派生执行格式） — {module-name}

> 具名测试通过 `--test-plan` 或 `inputs.test_plan` 选用该文件。步骤列使用裸 JSON，多个步骤用分号隔开。
> 推荐原生键，例如 `{"touch":{"by_text":"…","match":"exact"}}`。`by_text` 显式选择 `exact` 或 `contains`。应用由 harness 启动。
> 每例先注明所需起始状态和数据，再通过原生断言核对预期。需要截图作证时用例结束在要核对的状态。
> 有实际蓝图验收时在「关联 AC」记录本例操作和断言能覆盖的条目。

## 测试用例清单

<!-- ⚠️ 上方标题节为解析锚点，禁止删改层级语义 -->
<!-- ⚠️ 表头 7 列固定顺序；「测试步骤」列单行 JSON + `;` 分隔；禁用 `<br/>` -->

| 用例编号 | 用例名称 | 前置条件 | 测试步骤 | 预期结果 | 优先级 | 关联 AC |
|----------|---------|---------|---------|---------|--------|---------|
| TC-001 | 查看详情 | 已启动测试应用 | {"touch":{"by_id":"open_details"}} ; {"wait_for":{"by_id":"details_heading","timeout":5}} | 详情标题出现 | P1 | AC-001 |
| TC-002 | 返回列表 | 列表可以进入详情 | {"touch":{"by_id":"open_details"}} ; {"wait_for":{"by_id":"details_heading","timeout":5}} ; {"back":{}} ; {"wait_for":{"by_id":"items_heading","timeout":5}} | 回到列表，显示列表标题 | P2 | AC-002 |
