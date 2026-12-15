<!-- segment:initial -->
### Case：car-key-sharing（initial 段）

- **当前权限**：仅限初段单段运行至 `end_at` 终点闭环；本案仅运行初段，严禁扩大范围或引导超出当前单据的后续改稿与备料。
- **事实边界**：只依据工作区既有需求现场、`case_inputs_hint` 列出的公开输入与模型本轮公开原问作答；具体业务口径待模型提问时按当前段授权立场回应，不越权指令具体实现模块或工程修法。
- **收工规则**：满足 `target_closed` 与当前段自然停轮窗口后，经检查点保全与正常 `conclude`（产品无剩余待办且证据完整）或外层 `--reason observation_stop --early-end-ref <原件>` 收工。
<!-- /segment:initial -->
