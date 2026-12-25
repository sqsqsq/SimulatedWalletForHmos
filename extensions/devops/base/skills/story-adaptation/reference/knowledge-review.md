# 知识的独立审查

由没有参与写知识的人审。作者自查、在同一上下文里复读都不算。派不出独立审查时，保留已写内容，交回“未审”，不登记完成。

## 交给审查者

工程根、待审清单、项目和企业两处知识的摘要（状态回件里的 `knowledge.digest` 和 `knowledge.enterprise_digest`）、已确认的范围、企业清单位置、对应的代码和规范，以及一项正常需求和一个条件不同的邻近需求。不附作者的走查结论。

## 审查者怎么做

1. **先自己作一次决定。** 直接打开代码和规范：谁决定结果，哪个能力可复用，什么条件会改变做法，依据在哪里。
2. **再用作者的知识作同一个决定。** 看它会不会让人选错对象、用错能力、漏掉条件，或相信一个没人用过的模式。
3. **逐份核四项。**
   - `granularity`：按业务结果归并。首次每份不超过三项影响最大的内容，也没有把独立义务硬并在一起。
   - `fact_use`：写清有什么、在哪里、怎么用、什么时候不能用，照着能作对决定。
   - `duplication`：同一事实没有重复写，也没有抄写企业原件。说法不同、意思相同也算重复。
   - `coding_boundary`：没有把语言写法、命名和格式规则当成知识。
4. **找没写出来的。** 作者完全没提、却会改变做法或验收的，写进 `blocking`。

指错依赖或归属、虚构权限、改变对接方的约定、断言没有采用证据的模式、漏掉会改变验收或处置的条件，都判 `FAIL` 并写入 `blocking`。措辞和扩充建议只记 `WARN`。没有 `FAIL`，且 `blocking` 和 `unreviewed` 都为空，才算通过。

## 交回

结论原样写入本插件目录的 `.adapt/knowledge-review.md`，其中恰好有一个下面的块。作者只转录，不改结论。

```yaml
knowledge_review:
  digest: <审查时状态回件给的 knowledge.digest>
  enterprise_digest: <审查时状态回件给的 knowledge.enterprise_digest，没有企业知识写 null>
  executor: <宿主返回的独立执行引用>
  files:                       # 清单里每份一项，空清单写 files: []
    - path: devops/knowledge/<类>/<文件>.md
      granularity: {verdict: PASS, evidence: <核过什么、证据位置>}
      fact_use: {verdict: PASS, evidence: …}
      duplication: {verdict: PASS, evidence: …}
      coding_boundary: {verdict: PASS, evidence: …}
  blocking: []                 # 实质错漏或整套缺项，没有写空列表
  unreviewed: []               # 没核到的知识或维度及原因
```

两个摘要写开审时的值，说明审的是哪一版。交回前再看一次状态回件，有一个变了，就把变的部分对照完再交，不能只换上新摘要。

以前登记过、这次企业内容又变了，块里再加一项 `enterprise_impact`，写对照了哪些企业条目、适用范围有没有变大、哪些项目条目受影响、有没有新增而没人落实的要求，以及结论。适用范围变大的条目要对照全部项目知识。项目知识本身没变时，`files` 只列受影响的项目文件，没有就写空列表。

知识改过后，受影响的文件按新摘要重审。这里审的是项目知识，不代表企业制度已经核实。
