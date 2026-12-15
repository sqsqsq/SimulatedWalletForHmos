<!-- segment:initial -->
### Case：car-key-sharing（initial 段）

- **当前权限**：仅限初段单段运行至 `end_at` 终点闭环；本案仅运行初段，严禁扩大范围或引导超出当前单据的后续改稿与备料。
- **事实边界**：只依据工作区既有需求现场、`case_inputs_hint` 列出的公开输入与模型本轮公开原问作答；具体业务口径待模型提问时按当前段授权立场回应，不越权指令具体实现模块或工程修法。
- **收工规则**：仅当产品无剩余业务待办、阅读完整且无待续工作时办理正常 `conclude`；若在当前观察停点按授权停测，须于同窗固定 `checkpoint` 后由外层带 `--stop-kind observation_stop --early-end-ref <json原件>` 办理（或按 `user_early_stop` / `external_blocker` / `abort_update` 对应 JSON 原件收工），不得把 `target_closed` 当作无剩余待办。
<!-- /segment:initial -->
