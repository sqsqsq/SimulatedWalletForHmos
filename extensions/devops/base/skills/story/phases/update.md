# 更新已有单

已有单收到新材料或业务意见，用 /story update 同步。只拉材料用 /story init。文稿独审和工程独核的退修沿原调用处理。

从工程根执行 `node <ext>/devops/base/skills/story/scripts/core/story-cli.mjs update --feature <原单> --update-id <本轮编号> --action <动作>`。下列动作的 `--data` 接 JSON 或文件路径。续办先用 status 读原轮。

1. 纯改词以现稿为准，不派工程任务。收到新材料先按本次委托取到新批次，打开实际可读件和图片。外来批注找齐被评底稿、原话、位置和版本。改变行为、范围或安全口径时交原请求与设计责任方决定。
2. 改前用 inputs 加 `--request "<原话>"`。data 中 sources 列工程相对原件路径，base 指被评稿，targets 列需求目录内本次会改的全部实物，默认仅 AR/story.md。显式受权才列增强图及其依赖。意见 opinions 逐项保留 text、anchor、kind（wording 或 behavior）、涉及的 targets。外来意见写 external 为 true 和被评版 version（正文 SHA256）。原件、备份、材料登记和设计不在改写范围。
3. prepare 只读比较。按 inspect 逐处核同一前提涉及的条件、图面、异常、验收与不变项。缺底稿或同段冲突保住双方，先处理独立部分。意见用 feedback 交 index、outcome（accepted 采纳、equivalent 已等价、retained 留原决定、pending 未决）和 reason。涉及行为或冲突的决定还要用 authority 引用原责任方的有效决定，核其身份和适用范围。新来稿和提交意见本身不能证明采纳。
4. 只改本轮获准位置。逐件读回，close 的 data 用目标相对路径为键，值给本轮刚写出的 sha256，未改附 kept 和依据，获准删除给 null 摘要和 deleted 为 true。人改不得冒领。逐项报告已改、保留和未决，缺任何一项不收整轮。关闭不授权施工或上传。

仅当用户要撤回这轮本地改动时，用原编号执行 restore。先核 status 中本轮写后版和人改，冲突时按报告位置对照 record.json 保留的原件处理，不覆盖双方。核实际保留的引用、图源、显示与依赖。需要验证编辑切换时在获权副本上切换后打开。远端正文恢复另走 /story restore。

知道本次实际执行者和模型时，在 inputs 的 data.actor 给 agent 和 model。未知保持空缺。close 返回业务结果和 usage，账本失败只修原因、按同一编号再 close，不能重做更新。未接通的受管活动不计作已结算。
