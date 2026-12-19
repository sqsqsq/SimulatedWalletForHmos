# 发现与设计

先按原请求和实际补充逐件核范围、出处与版本。保留会议更正、表格限定和原型邻文。原型未送达时，指出缺图及依赖的行为，先处理可核部分。已经取得的原件直接使用。

选型前从工程根运行 `node doc/extensions/devops/base/hooks/shared/knowledge-task.mjs`。无脚本权限时直接打开 `doc/extensions/devops/knowledge/manifest.yaml`。按启用项的用途打开原件，读到适用段末尾的例外。缺件指出路径和受影响的选择，继续有据的工作。

沿现有调用核接口、返回值、权限、数据接收者和冲突。外方承担后续建设时，仍将本端触发条件、回传和失败责任落在本端对象。业务口径冲突或工程缺前置时，先核代码和原件，把仍改变结果的决定合并交给有权方，注明可继续部分。

完整设计按来源登记 discovery.inputs.current_scope_items，用 discovery.requirement_traceability 对应设计目标。将使用条件、交接接口与真实文件放在 design_views 的责任节点或 runtime_data_flows 的 contracts 中。把可观察的结果、相反条件和验法落到 acceptance 的 criteria、boundaries 以及适用的 use_cases。各方协作写明调用次序、状态归属和恢复。

多个可独立交付结果沿正式 change-unit.yaml 的 design_refs、target_predicates 和 verification_refs 分配验收。共同效果保留整单验证。单一结果直接使用相关节点和运行流，按实际规模落稿。
