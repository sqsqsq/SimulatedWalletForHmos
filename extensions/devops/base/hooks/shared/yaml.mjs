/**
 * YAML 读取与受控序列化 —— 与 framework 同一解析器。
 *
 * framework 的 `spec-loader.ts` / `check-plan.ts` 用 `yaml` 包读 contracts 与 acceptance。扩展自己再造
 * 一份读取器，两边对同一份文件的合法性判断就会分叉：作者按 framework 合法的写法写（流式映射、
 * 锚点、中文键），反被扩展判成写错，只能改掉一句合法的 YAML 去迁就读取器。所以这里不解析，
 * 只借 framework 在 `framework/harness/package.json` 里声明的 `yaml` 依赖。
 *
 * **解析失败必须响亮**：抛 `yaml` 包的原始错误（带行列与可选路径），调用方不得把异常吞成空对象——
 * 空集会让一切「集合包含」判据恒真。空文档读成空映射，与调用方对「文件在但没内容」的处理一致。
 */
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));

/** 从给定目录向上找工程根：含 `framework.config.json` 的第一个目录。 */
function findProjectRoot(fromDir = HERE) {
  let dir = path.resolve(fromDir);
  for (;;) {
    if (fs.existsSync(path.join(dir, 'framework.config.json'))) return dir;
    const up = path.dirname(dir);
    if (up === dir) return null;
    dir = up;
  }
}

let YAML = null;
let unavailable = null;

function load(projectRootHint = null) {
  if (YAML) return;
  const root = (projectRootHint && findProjectRoot(projectRootHint)) || findProjectRoot(HERE);
  if (!root) {
    unavailable = `从 ${projectRootHint || HERE} 向上找不到含 framework.config.json 的工程根——扩展要装在接入了 framework 的工程里`;
    return;
  }
  const harness = path.join(root, 'framework', 'harness');
  try {
    YAML = createRequire(path.join(harness, 'package.json'))('yaml');
    unavailable = null;
  } catch (e) {
    unavailable = `framework 的 yaml 包不可用（${e?.code ?? e?.message ?? e}）：先装 harness 的依赖——`
      + `\n  cd ${path.relative(process.cwd(), harness) || harness} && npm install`;
  }
}

function ensureYaml(projectRootHint = null) {
  load(projectRootHint);
  if (!YAML) {
    throw Object.assign(new Error(`YAML 读取器不可用（环境依赖问题，不是文件内容写错，产物不用改）：${unavailable}`),
      { category: 'environment' });
  }
  return YAML;
}

/**
 * 解析 YAML 文本。
 * @param {string} text
 * @param {{ filePath?: string, projectRoot?: string }} [options]
 * @throws 读取器不可用、或语法不可解析时抛错（**不返回空对象**）
 */
export function parseYaml(text, options = null) {
  const yaml = ensureYaml(options?.projectRoot ?? null);
  try {
    return yaml.parse(String(text ?? '')) ?? {};
  } catch (e) {
    if (options?.filePath) {
      throw new Error(`${options.filePath} YAML 解析失败：${e?.message ?? e}`);
    }
    throw e;
  }
}

/** 受控 YAML 序列化（复用同一 `yaml` 依赖）。 */
export function stringifyYaml(value, options = null) {
  return ensureYaml(options?.projectRoot ?? null).stringify(value);
}
