<!-- 报告模板：按下面的结构写，数字只取 facts.json；注释不进报告。 -->

# AI 框架使用情况统计报告

- **项目：** <facts.project>
- **统计时间：** <facts.collected_at>
- **依据：** `<facts.record>` 摘要 <facts.usage_sha256 前 12 位>；Git HEAD <facts.head 前 12 位，没有写「无提交」>

## 1. 汇总

| 指标 | 结果 |
|---|---|
| 使用框架的需求数 | <summary.requirements> |
| 开发人（提交人去重） | <summary.developers 的人数> |
| 关联提交数（去重） | <summary.commits> |
| 关联提交新增 / 删除行数（按提交去重，仅计可核行数） | +<summary.added> / −<summary.deleted> |

按 summary.steps 逐步列出完成记录覆盖的需求数 completed、有计时的需求数 timed、可证累计 spent_total（时:分:秒）。按以下顺序解释。

- completed 为零时写“无可见完成记录”，耗时未知。
- completed 大于零而 timed 为零时写“已记录完成，耗时未知”。空集合求和得到的零不作实测。
- timed 大于零才列已知累计，包括明确记录的 0 秒。若 timed 小于 completed，同时说明只覆盖其中多少个需求。

独立更新另列 rounds_total。timed 数的是有计时的需求，不能据此确定其中每一轮都计时。只给合计时不拆分各轮，轮次覆盖不明就注明。按 summary.identities 和 summary.versions 分组报告，空值写未知。

## 2. 逐需求明细

每个需求一小节，标题写「<number>（启动于 <stamp>）」，节点键 key 写在标题下一行。依次写：
提交人、agent / 模型、Extension / Framework 版本；做完过的步骤与各自耗时（时:分:秒；有 rounds 的写轮数，没有 spent 的写「耗时未知」，没有行的步骤只表示无可见记录，不归因）；
关联提交逐笔一行（短 SHA、提交人、时间、+/− 行数，`mixed` 为真的标「混合提交，不能跨需求相加」）与合计；`gaps` 非空时逐项写出。

## 3. 统计口径

- 步骤行仅证明账本记有完成（合同允许 `design`、`story`、`story update`、`spec`、`plan`、`coding`、`review`、`ut`、`testing`）。受管与直接请求的耗时取自 Maison 已采信的工作时段，缺起止时保留完成记录，耗时写未知；独立更新按原完成时点归属身份和版本，`spent` 只累计有据的起止间隔，含等待与中断。不能当作纯模型耗时或跨步骤相加。
- 提交归属看 `doc/usage.json` 的变更：新增或改动某个需求节点的提交算这个需求的；一笔提交带几个需求就各计整笔并标混合提交；项目汇总按哈希只计一次。
- 缺证见 `evidence_gaps`，逐项列提交和原因。不可分摊的合并只列独有节点，行数未知写未证。
- 需求以编号与启动身份区分，不取名称；agent 与模型取自当时的执行记录，独立操作取自当次登记，没有记录写身份未知。
