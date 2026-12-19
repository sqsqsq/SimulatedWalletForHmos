# 项目知识

选型前从工程根运行 `node doc/extensions/devops/base/hooks/shared/knowledge-task.mjs`。按返回的路径打开启用原件。没有脚本权限时，工程根的 `doc/extensions/devops/knowledge/manifest.yaml` 列出可用来源。只打开 enabled 为 true 的文件，路径相对清单目录。按 kind、form 和 applies_when 确定读什么，读完适用段及末尾例外。工具截断时按标题续读。禁用项不采用。缺件和坏头部按报告的路径核对，说明哪项决定缺依据，其他原件继续用。

- facts 给接口、能力和真实用法。回工程核调用与实际返回。
- constraints 给条件、例外和验法。结合本次数据去向判断对哪个结果有约束。
- patterns 给协作角色。核触发前提、职责分配、交接和不适用情形。

设计时把改变选择的依据传到具体责任对象和相应验收。直接改动时在实现与验证中兑现。看不到关键原件时保留缺口，不用列表或摘要代替。
