/**
 * 对指定工程根跑真实的知识层自检（`hooks/shared/knowledge.mjs > activeKnowledge`），有几处知识就核几处。
 *
 * **调用真实模块**，不在测试侧重实现——重实现出来的是「测试对测试」，判据一改两边就分叉。
 * 夹具是一个自带 `framework.config.json`（`paths.extension_dir: "."`）的迷你扩展根，
 * 把它当工程根传进来即可。
 *
 * 执行器是消费工程里装好的扩展（开发源不在任何工程里，它的 YAML 读取原地跑不起来）。
 *
 * 用法：node test/scripts/run_self_check.mjs <projectRoot> <执行器扩展目录>
 * 输出：stdout 每行一个问题。退出码：0 无问题；1 有问题；2 知识派生失败（清单读不出，或一处清单都没有）。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { pathToFileURL } from 'node:url';

if (process.argv.length < 4) {
  console.error('用法：node run_self_check.mjs <projectRoot> <执行器扩展目录>');
  process.exit(2);
}
const projectRoot = path.resolve(process.argv[2]);
const extArg = path.resolve(process.argv[3]);
const devopsBaseCandidate = path.join(extArg, 'devops', 'base', 'hooks', 'shared', 'knowledge.mjs');
const baseCandidate = path.join(extArg, 'base', 'hooks', 'shared', 'knowledge.mjs');
const modulePath = fs.existsSync(devopsBaseCandidate)
  ? devopsBaseCandidate
  : (fs.existsSync(baseCandidate) ? baseCandidate : path.join(extArg, 'hooks', 'shared', 'knowledge.mjs'));

const { activeKnowledge, KNOWLEDGE_SOURCES, knowledgeManifestPath } = await import(pathToFileURL(modulePath).href);

const problems = [];
let read = 0;
for (const source of Object.keys(KNOWLEDGE_SOURCES)) {
  if (!fs.existsSync(knowledgeManifestPath(projectRoot, source))) continue;
  const knowledge = activeKnowledge(projectRoot, source);
  if (!knowledge.manifest) {
    console.error(`派生失败：${knowledge.problems.join('；')}`);
    process.exit(2);
  }
  read += 1;
  problems.push(...knowledge.problems);
}
if (!read) {
  console.error('派生失败：企业与项目两处都没有知识清单');
  process.exit(2);
}
for (const p of problems) console.log(p);
process.exit(problems.length ? 1 : 0);
