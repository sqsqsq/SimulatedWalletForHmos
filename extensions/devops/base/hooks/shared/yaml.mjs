/**
 * YAML 读取与受控序列化 —— 与 framework 同一解析器。
 *
 * 在实际工程根读取现有 framework/harness 声明的 `yaml` 依赖；
 * 缺依赖（category: 'environment'）、无效 YAML 语法（category: 'syntax'）与合法空配置（返回 `{}`）分别处理，
 * 绝不吞错返回空对象。
 */
import * as fs from 'node:fs';
import { createRequire } from 'node:module';
import * as path from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const yamlCache = new Map();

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

function resolveYamlForRoot(projectRootHint = null) {
  const root = projectRootHint
    ? (fs.existsSync(path.join(path.resolve(projectRootHint), 'framework.config.json'))
      ? path.resolve(projectRootHint)
      : findProjectRoot(projectRootHint))
    : findProjectRoot(HERE);
  if (!root) {
    throw Object.assign(
      new Error(`YAML 读取器不可用（环境依赖问题，不是文件内容写错，产物不用改）：从 ${projectRootHint || HERE} 向上找不到含 framework.config.json 的工程根——扩展要装在接入了 framework 的工程里`),
      { category: 'environment' },
    );
  }
  if (yamlCache.has(root)) return yamlCache.get(root);
  const harness = path.join(root, 'framework', 'harness');
  const pkg = path.join(harness, 'package.json');
  if (!fs.existsSync(pkg)) {
    throw Object.assign(
      new Error(`YAML 读取器不可用（环境依赖问题，不是文件内容写错，产物不用改）：工程根 ${root} 缺少 framework/harness/package.json`),
      { category: 'environment' },
    );
  }
  try {
    const mod = createRequire(pkg)('yaml');
    yamlCache.set(root, mod);
    return mod;
  } catch (e) {
    throw Object.assign(
      new Error(`YAML 读取器不可用（环境依赖问题，不是文件内容写错，产物不用改）：framework 的 yaml 包不可用（${e?.code ?? e?.message ?? e}）：先装 harness 的依赖——\n  cd ${path.relative(process.cwd(), harness) || harness} && npm install`),
      { category: 'environment' },
    );
  }
}

/**
 * 解析 YAML 文本。
 * @param {string} text
 * @param {{ filePath?: string, projectRoot?: string }} [options]
 * @throws 读取器不可用（category: 'environment'）或语法不可解析（category: 'syntax'）时抛错；合法空配置返回 `{}`。
 */
export function parseYaml(text, options = null) {
  const yaml = resolveYamlForRoot(options?.projectRoot ?? null);
  const raw = String(text ?? '');
  if (!raw.trim()) return {};
  try {
    const parsed = yaml.parse(raw);
    return parsed == null ? {} : parsed;
  } catch (e) {
    const msg = options?.filePath ? `${options.filePath} YAML 解析失败：${e?.message ?? e}` : String(e?.message ?? e);
    throw Object.assign(new Error(msg), { category: 'syntax' });
  }
}
