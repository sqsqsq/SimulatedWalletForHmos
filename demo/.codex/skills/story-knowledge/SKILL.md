---
# agent-maison:instance-extension-bridge {"kind":"skill_stub","bridgeId":"story-knowledge","pluginId":"devops","skillId":"story-knowledge","sourceRel":"doc/extensions/devops/base/skills/story-knowledge/SKILL.md"}
name: story-knowledge
description: 实例扩展 Skill：story-knowledge
---

# /story-knowledge 实例扩展

从项目根执行准备命令。

~~~shell
npm --prefix "framework/harness" run extension -- prepare-skill --plugin devops --skill story-knowledge
~~~

仅在命令成功后，完整读取 [doc/extensions/devops/base/skills/story-knowledge/SKILL.md](<../../../doc/extensions/devops/base/skills/story-knowledge/SKILL.md>) 并按其步骤执行。准备失败时报告命令输出并停止调用此 Skill。
