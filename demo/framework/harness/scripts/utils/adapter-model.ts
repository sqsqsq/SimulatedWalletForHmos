import { adapterModelBinding } from './types';
import * as fs from 'fs';
import * as path from 'path';
import * as os from 'os';
import * as YAML from 'yaml';
import crossSpawn from 'cross-spawn';
import { isDeepStrictEqual, parseEnv } from 'node:util';
import { createHash } from 'crypto';
import { pathToFileURL } from 'node:url';
import { resolveHeadlessBinary } from './headless-binary-resolve';
import { normalizeAdapterModelPin, type AdapterModelPin } from './goal-manifest';

/** Value projection used by dispatch, native sessions, env and capability evidence. */
export { adapterModelBinding } from './types';

export function parseAdapterModelBinding(adapter: string, binding?: string): AdapterModelPin | undefined {
  if (!binding) return undefined;
  return normalizeAdapterModelPin(binding.startsWith('{') ? { ...JSON.parse(binding), adapter } : { adapter, value: binding });
}

export function modelSelectionWait(reason: string): Error {
  return new Error(`模型选择尚未确定或不能准确回放：${reason}。已保留成果；请前台 agent 对照实际模型清单校对正式 ID、provider 及推理设置，再经原授权入口继续；未启动模型请求。`);
}

function readNativeModelMetadata(binary: string, args: string[], env: NodeJS.ProcessEnv, cwd: string, deadline = Infinity): string {
  if (Date.now() >= deadline) throw modelSelectionWait('配置检查的原截止已到');
  const result = crossSpawn.sync(binary, args, { cwd, env, encoding: 'utf8', timeout: Math.max(1, Math.min(30_000, deadline - Date.now())), maxBuffer: 16 * 1024 * 1024, windowsHide: true });
  if (result.error && ['ENOENT', 'EACCES', 'ENOEXEC'].includes((result.error as NodeJS.ErrnoException).code ?? '')) {
    throw Object.assign(new Error('原生配置子进程无法启动'), { spawn_error: { code: (result.error as NodeJS.ErrnoException).code, message: result.error.message } });
  }
  if (result.status !== 0 || result.error) throw modelSelectionWait('原生模型配置或清单读取失败/超时');
  return result.stdout;
}

/** Read-only native control protocols; no user message or model prompt is ever submitted. */
export async function verifyNativeModelCatalogue(binary: string, pin: AdapterModelPin, env: NodeJS.ProcessEnv, cwd: string, deadline: number, signal?: AbortSignal): Promise<string | undefined> {
  if (pin.adapter === 'cursor') {
    const raw = readNativeModelMetadata(binary, ['--list-models'], env, cwd, deadline).replace(/\x1b\[[0-9;]*m/g, '');
    const candidates = raw.split(/\r?\n/).map(line => line.trim().split(/\s+/)[0]).filter(Boolean);
    return candidates.includes(pin.value) ? undefined : `正式 ID 未精确匹配；候选：${candidates.join(', ')}。未启动模型请求`;
  }
  const codex = pin.adapter === 'codex';
  const args = codex ? ['-c', `model_provider=${JSON.stringify(pin.provider)}`, 'app-server']
    : ['-p', '--safe-mode', '--no-session-persistence', '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose'];
  const models = await new Promise<any[]>((resolve, reject) => {
    const child = crossSpawn(binary, args, { cwd, env, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
    const lifecycle = (require('./agent-invoke') as typeof import('./agent-invoke')).createChildSettleWaiter(child);
    let buffer = '', result: any[] | undefined, failure: Error | undefined, settled = false;
    const send = (value: unknown): void => { if (!child.stdin?.destroyed) child.stdin?.write(JSON.stringify(value) + '\n'); };
    const stop = (): void => {
      child.stdin?.end();
      lifecycle.armForceSettleAfterKill();
      if (child.pid) void (require('./agent-invoke') as typeof import('./agent-invoke')).killProcessTree(child.pid);
    };
    const timeout = setTimeout(() => { failure = modelSelectionWait('原生正式模型清单读取超时'); stop(); }, Math.max(1, Math.min(30_000, deadline - Date.now())));
    const abort = (): void => { failure = modelSelectionWait('模型目录读取已取消'); stop(); };
    signal?.addEventListener('abort', abort, { once: true });
    const finish = (): void => {
      if (settled) return; settled = true;
      clearTimeout(timeout); signal?.removeEventListener('abort', abort);
      if (result && !failure) resolve(result); else reject(failure ?? modelSelectionWait('原生正式模型清单不可读取'));
    };
    child.on('error', error => { failure = error; }); void lifecycle.promise.then(finish);
    child.stderr?.resume(); child.stdout?.setEncoding('utf8');
    child.stdout?.on('data', (chunk: string) => {
      buffer += chunk;
      if (buffer.length > 16 * 1024 * 1024) { failure = modelSelectionWait('原生模型目录输出不可解析'); stop(); return; }
      let end: number;
      while ((end = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, end); buffer = buffer.slice(end + 1);
        let row: any; try { row = JSON.parse(line); } catch { continue; }
        if (codex && row.id === 0) {
          if (row.error) { failure = modelSelectionWait('原生模型目录初始化失败'); stop(); return; }
          send({ method: 'initialized', params: {} }); send({ id: 1, method: 'model/list', params: { includeHidden: true } });
        } else if (codex && row.id === 1) {
          result = row.result?.data; child.stdin?.end();
        } else if (!codex && row.type === 'control_response' && row.response?.request_id === 'models') {
          result = row.response.response?.models; child.stdin?.end();
        }
      }
    });
    if (codex) send({ id: 0, method: 'initialize', params: { clientInfo: { name: 'maison-model-catalogue', version: '1' } } });
    else send({ type: 'control_request', request_id: 'models', request: { subtype: 'initialize' } });
    if (signal?.aborted) abort();
  });
  const candidates = [...new Set(models.map(model => codex ? model.model : model.resolvedModel).filter((id): id is string => typeof id === 'string' && !!id))];
  const model = models.find(model => (codex ? model.model : model.resolvedModel) === pin.value);
  if (!model) return `正式 ID 未精确匹配；候选：${candidates.join(', ')}。原生别名或附加上下文标签须由前台先校对，不能移除设置后试发模型请求`;
  const efforts = codex ? model.supportedReasoningEfforts?.map((item: any) => item.reasoningEffort) : model.supportedEffortLevels;
  if (pin.reasoning_effort && Array.isArray(efforts) && !efforts.includes(pin.reasoning_effort)) return `推理设置未精确匹配；候选：${efforts.join(', ')}。未启动模型请求`;
  return undefined;
}

const customTags: YAML.ScalarTag[] = [{ tag: 'tag:yaml.org,2002:js', resolve: (value: string) => ({ __jsExpr: value }) }];
const dshNative = require('../../../agents/shared/dsh-native-session.cjs');
/** DSH persistence is a sequence of independent Zstandard frames, not one frame. */
export function decodeDshSession(bytes: Buffer, allowIncompleteTail = false): string {
  return dshNative.decodeDshSession(bytes, allowIncompleteTail);
}
export function parseDshConfiguration(text: string): any[] {
  const document = YAML.parseDocument(text, { customTags });
  const value = document.errors.length || document.warnings.length ? undefined : document.toJS();
  if (!Array.isArray(value)) throw modelSelectionWait('DSH 配置不是原生 entry list');
  return value;
}
export function dshEntries(entries: any[], activeOnly = false): any[] {
  return entries.flatMap(entry => activeOnly && entry.disabled === true ? [] : [
    entry, ...(entry.group && Array.isArray(entry.config) ? dshEntries(entry.config, activeOnly) : []),
  ]);
}
/** Rows as the native loader sees them: a repeated ID in one list keeps its first position and last content; a group's `disabled` covers its children. */
function mountedDshEntries(entries: any[]): any[] {
  return [...new Map(entries.map(row => [row.id ?? Symbol(), row])).values()].flatMap(row => [row,
    ...(row.group && Array.isArray(row.config) ? mountedDshEntries(row.config.map((child: any) => ({ ...child, disabled: child.disabled || row.disabled }))) : [])]);
}
export function dshModelSource(pin: AdapterModelPin, env: NodeJS.ProcessEnv = process.env): string {
  if (pin.config_source) return pin.config_source;
  if (env.DSH_PROFILE_DIR) return path.join(env.DSH_PROFILE_DIR, 'cordis.patch.yml');
  throw modelSelectionWait('缺少前台实际 DSH_PROFILE_DIR 或明确的原生配置来源');
}
export function dshModelHome(pin: AdapterModelPin): string {
  const file = pin.config_source;
  const comparable = process.platform === 'win32' ? file?.toLowerCase() : file;
  if (!file || !comparable || path.basename(comparable) !== 'cordis.patch.yml' || path.basename(path.dirname(path.dirname(comparable))) !== 'profiles') {
    throw modelSelectionWait('DSH 来源须指向前台原生 DSH_HOME/profiles/<profile>/cordis.patch.yml，才能保留同一凭据来源');
  }
  return path.dirname(path.dirname(path.dirname(file)));
}

function dshModelSourceIsHeadless(pin: AdapterModelPin): boolean {
  const source = dshModelSource(pin);
  const headless = path.join(dshModelHome(pin), 'profiles', 'headless', 'cordis.patch.yml');
  if (nativeRequest.samePath(source, headless)) return true;
  try {
    const left = fs.statSync(source, { bigint: true }), right = fs.statSync(headless, { bigint: true });
    return left.ino !== 0n && left.ino === right.ino && left.dev === right.dev;
  } catch {
    return false;
  }
}
export function openCodeModelHome(pin: AdapterModelPin): string {
  const dir = pin.config_source;
  if (!dir || path.basename(dir) !== 'opencode' || path.basename(path.dirname(dir)) !== '.config') {
    throw modelSelectionWait('OpenCode 来源须为前台原生 <home>/.config/opencode 配置目录；其它来源组合尚不能准确回放');
  }
  return path.dirname(path.dirname(dir));
}

/** Native metadata commands make no inference requests. Never print their complete config. */
export function verifyOpenCodeModelConfig(binary: string, pin: AdapterModelPin, env: NodeJS.ProcessEnv, cwd: string, deadline = Infinity): string | undefined {
  const config = readNativeModelMetadata(binary, ['debug', 'config'], env, cwd, deadline);
  try { JSON.parse(config); } catch { return 'OpenCode 最终配置无法读取；未启动模型请求'; }
  const raw = readNativeModelMetadata(binary, ['models', pin.provider!, '--verbose'], env, cwd, deadline).replace(/\x1b\[[0-9;]*m/g, '');
  const models = (raw.match(/(?:^|\n)\{[\s\S]*?\n\}/g) ?? []).flatMap(text => { try { return [JSON.parse(text)]; } catch { return []; } });
  const candidate = models.find(model => model.providerID === pin.provider && `${model.providerID}/${model.id}` === pin.value);
  if (!candidate) return `OpenCode 正式 ID 未精确匹配；候选：${models.map(model => `${model.providerID}/${model.id}`).join(', ')}。未启动模型请求`;
  if (pin.reasoning_effort && !Object.prototype.hasOwnProperty.call(candidate.variants ?? {}, pin.reasoning_effort)) {
    return `OpenCode variant 未精确匹配；候选：${Object.keys(candidate.variants ?? {}).join(', ')}。未启动模型请求`;
  }
  return undefined;
}

const ANTHROPIC_ENDPOINT = 'https://api.anthropic.com';

function claudeSettings(configSource: string, cwd: string, adapter = 'claude'): any[] {
  const projectConfig = path.join(cwd, adapter === 'codeagent' ? '.cac' : '.claude');
  return [configSource, path.join(projectConfig, 'settings.json'), path.join(projectConfig, 'settings.local.json')]
    .filter(file => fs.existsSync(file)).map(file => readNativeJson(file));
}

/** Only route metadata is used; credential values stay in their original sources. */
function claudeModelRoute(settings: any[], env: NodeJS.ProcessEnv): string {
  const routes = new Set<string>();
  for (const values of [env, ...settings.map(setting => setting.env ?? {})]) {
    for (const [key, value] of Object.entries(values)) {
      if (/^CLAUDE_CODE_USE_(BEDROCK|VERTEX|FOUNDRY)$/i.test(key) && value && value !== '0' && value !== 'false') {
        throw modelSelectionWait('当前云 provider 的精确回放契约尚未验证');
      }
      if (key.toUpperCase() !== 'ANTHROPIC_BASE_URL' || typeof value !== 'string' || !value) continue;
      let endpoint: URL;
      try { endpoint = new URL(value); }
      catch { throw modelSelectionWait('Claude 配置没有可核对的 API endpoint'); }
      if (!['https:', 'http:'].includes(endpoint.protocol) || endpoint.username || endpoint.password || endpoint.search || endpoint.hash) {
        throw modelSelectionWait('Claude API endpoint 含无法安全记录的参数');
      }
      routes.add(value);
    }
  }
  if (routes.size > 1) throw modelSelectionWait('Claude 前台配置包含互相冲突的 provider');
  const endpoint = [...routes][0] ?? ANTHROPIC_ENDPOINT;
  return endpoint === ANTHROPIC_ENDPOINT ? 'anthropic' : endpoint;
}

/** Compare only non-secret route metadata; credentials remain native and are never inspected. */
export function assertClaudeModelRoute(pin: AdapterModelPin, cwd: string, env: NodeJS.ProcessEnv): void {
  const provider = claudeModelRoute(claudeSettings(pin.config_source!, cwd, pin.adapter), env);
  if ((pin.provider === ANTHROPIC_ENDPOINT ? 'anthropic' : pin.provider) !== provider) {
    throw modelSelectionWait('Claude 前台配置来源与冻结 provider 不一致，不能将现有凭据改投另一 endpoint');
  }
}
const DSH_PROVIDER_ADAPTER = '@deepseek-ai/dsh-llm-pi-ai';
const DSH_PROVIDER_ROW = `${DSH_PROVIDER_ADAPTER}/provider`;
/** Native base rows that carry model routes; user layers override them or insert provider rows. */
const DSH_MODEL_ROWS = [
  { id: 'llm-pi-ai', name: DSH_PROVIDER_ADAPTER },
  { id: 'llm-deepseek', name: '@deepseek-ai/dsh-llm-deepseek-api-key' },
  { id: 'llm-deepseek-account', name: '@deepseek-ai/dsh-llm-deepseek-account' },
];

/** `detail` is fixed wording, so managed callers may return it without candidates, paths or parser output. */
function dshSourceWait(detail: string, context = ''): Error {
  return Object.assign(modelSelectionWait(`DSH ${detail}${context}`), { dshSourceDetail: detail });
}

const dshHomeLayer = (pin: AdapterModelPin): string => path.join(dshModelHome(pin), 'cordis.patch.yml');

/** Native lookup order: the foreground profile layer, then the optional higher-priority home layer. */
function dshModelLayers(pin: AdapterModelPin): { profile?: any[]; home?: any[] } {
  const read = (file: string, label: string): any[] | undefined => {
    let text: string;
    try { text = fs.readFileSync(file, 'utf8'); }
    catch (error) {
      // Both native files are optional; an unknown profile directory is still a wrong source.
      if ((error as NodeJS.ErrnoException).code === 'ENOENT' && fs.existsSync(path.dirname(file))) return undefined;
      throw dshSourceWait(`${label}配置文件无法读取`);
    }
    try { return parseDshConfiguration(text); }
    catch { throw dshSourceWait(`${label}配置无法解析为原生 entry list`); }
  };
  return { profile: read(dshModelSource(pin), 'profile 级'), home: read(dshHomeLayer(pin), 'home 级') };
}

/** The native patch rules, applied only to the rows that carry model routes. */
function composeDshModelRows(...layers: any[][]): any[] {
  const data: any[] = structuredClone(DSH_MODEL_ROWS);
  const rows = new Map<string, any>();
  const mount = (list: any[]) => { for (const row of dshEntries(list)) if (row.id) rows.set(row.id, row); };
  mount(data);
  for (const { id, insert, name, ...fields } of structuredClone(layers.flat())) {
    const target = rows.get(id);
    if (insert) {
      if (id && !target?.group) continue;
      if (target && !Array.isArray(target.config)) target.config = [];
      (target ? target.config : data).push(...insert);
      mount(insert);
    } else if (target && (!name || name === target.name)) {
      if ('config' in fields) for (const row of dshEntries([target]).slice(1)) rows.delete(row.id);
      Object.assign(target, fields);
      if ('config' in fields) mount(dshEntries([target]).slice(1));
    }
  }
  return data;
}

/** `config` is the builtin row's own settings; `repeated` means several rows declare the route and the last one wins. */
interface DshModelDeclaration { provider?: any; model?: any; candidates: string[]; builtin?: boolean; config?: any; repeated?: boolean; problem?: string }

/** Effective declaration in a composed entry list; used for both the source layers and the native dump. */
function dshDeclaredModel(entries: any[], pin: AdapterModelPin): DshModelDeclaration {
  const expression = (value: any): boolean => !!value && typeof value === 'object' && '__jsExpr' in value;
  const dynamic = (value: any): boolean => expression(value) || !!value && typeof value === 'object' && Object.values(value).some(dynamic);
  const rows = mountedDshEntries(entries);
  const dynamicSource = '模型来源含尚未求值的动态表达式，无法证明最终有效路由、认证和输入声明';
  // Loader IDs are unique per tree, so the same ID in two groups has no defined content.
  const unusable = (row: any): string | undefined => row?.id && rows.filter(other => other.id === row.id).length > 1 ? '模型来源组件的 ID 在不同分组中重复，原生装载结果不确定'
    : row?.disabled === true ? '该模型来源组件已被禁用' : [row?.disabled, row?.config].some(expression) ? dynamicSource : undefined;
  const adapter = rows.find(row => row.id === 'llm-pi-ai');
  const routes = new Map<unknown, { profile: any; row?: any }>();
  let unknown = expression(adapter?.config?.providers), repeated = false;
  const declare = (id: unknown, route: { profile: any; row?: any }) => { repeated ||= id === pin.provider && routes.has(id); routes.set(id, route); };
  // Native routing takes the last declaration in list order; the dictionary sits at its adapter row.
  for (const row of adapter ? rows : []) {
    if (row === adapter) for (const [id, profile] of Object.entries(row.config?.providers ?? {})) declare(id, { profile });
    if (row.name !== DSH_PROVIDER_ROW || row.disabled === true) continue;
    if (expression(row.config) || expression(row.config?.provider)) unknown = true;
    else declare(row.config?.provider, { profile: row.config, row });
  }
  const candidates = [...routes].flatMap(([id, { profile }]) => Array.isArray(profile?.models) ? profile.models.map((model: any) => `${id}: ${model?.id}`) : []);
  const route = routes.get(pin.provider);
  if (!route && ['deepseek-official', 'deepseek-account'].includes(pin.provider ?? '')) {
    const row = rows.find(row => row.id === (pin.provider === 'deepseek-account' ? 'llm-deepseek-account' : 'llm-deepseek'));
    return { candidates, builtin: true, config: row?.config, problem: unusable(row) ?? ([row?.config?.baseURL, row?.config?.apiKeyEnv].some(expression) ? dynamicSource : undefined) };
  }
  const provider = route?.profile;
  const model = Array.isArray(provider?.models) ? provider.models.find((row: any) => row?.id === pin.value) : undefined;
  const problem = unusable(adapter) ?? unusable(route?.row) ?? (unknown || [provider, provider?.models].some(expression)
    || [provider?.api, provider?.baseURL, provider?.apiKeyEnv, provider?.headers, model?.contextWindow, model?.input].some(dynamic) ? dynamicSource
    : !provider ? '未声明该 provider' : !model ? '已声明该 provider，但其中没有该模型' : undefined);
  return { provider, model, candidates, repeated, problem };
}

/**
 * Names of the fields in which the background declaration departs from the foreground's. Compared in memory
 * right before launch: headers and fields unknown to Maison may hold credentials, so values never leave here.
 */
function dshDeclarationDifference(source: DshModelDeclaration, final: DshModelDeclaration): string | undefined {
  const fields = ({ builtin, config, provider, model }: DshModelDeclaration): Record<string, unknown> => {
    if (builtin) return config ?? {};
    const { provider: _route, models: _others, ...declared } = provider;
    return { ...declared, contextWindow: model.contextWindow, input: model.input, model };
  };
  const [expected, actual] = [fields(source), fields(final)];
  const different = Object.keys({ ...expected, ...actual }).filter(key => !isDeepStrictEqual(expected[key], actual[key]));
  const named = ['api', 'baseURL', 'apiKeyEnv', 'headers', 'contextWindow', 'input'].filter(key => different.includes(key));
  return different.length ? named.join('、') || '其他声明' : undefined;
}

/** The foreground's effective declaration: profile layer overridden by the home layer, as DSH composes them. */
export function dshSourceMetadata(pin: AdapterModelPin): DshModelDeclaration {
  const { profile, home } = dshModelLayers(pin);
  const declared = dshDeclaredModel(composeDshModelRows(profile ?? [], home ?? []), pin);
  if (!declared.problem) return declared;
  const own = dshDeclaredModel(composeDshModelRows(profile ?? []), pin);
  const overridden = home && !own.problem && (!own.builtin || own.config);
  const absent = (layer?: any[]) => layer ? '' : '（无此文件）';
  throw dshSourceWait(`已读取 profile 级${absent(profile)}与 home 级${absent(home)}配置，${overridden ? 'profile 级声明已被 home 级覆盖（同名项整体替换），' : ''}${declared.problem}`,
    `；正式 ID 未精确匹配 ${pin.provider ?? '(缺 provider)'}/${pin.value}；候选：${declared.candidates.join(', ')}`);
}

/**
 * Foreground layer for a `--profile headless` launch. The launcher already loads headless and home, so a
 * re-added profile would override home. Where that changes a model row, published patches put a placeholder
 * with the same ID in a group just before the profile, so its older declaration lands there, and empty that
 * group right after it: the final tree keeps home's row and no repeated ID.
 * `split`: one layer adds a provider row that the other overrides, and home came first. A home layer made only
 * of overrides is applied again, which restores the foreground order; an insert would mount its rows twice.
 */
function dshForegroundLayer(pin: AdapterModelPin): { args: string[]; split?: boolean } {
  if (dshModelSourceIsHeadless(pin)) return { args: [] };
  const { profile, home = [] } = dshModelLayers(pin);
  if (!profile) return { args: [] };
  const [foreground, background] = [[profile, home], [home, profile]].map(layers => mountedDshEntries(composeDshModelRows(...layers)));
  const differs = (id: string) => !isDeepStrictEqual(foreground.find(row => row.id === id), background.find(row => row.id === id));
  const source = ['--patch', dshModelSource(pin)];
  const split = [...foreground, ...background].some(row => row.name === DSH_PROVIDER_ROW && row.id && differs(row.id));
  if (split && !home.some(row => row.insert)) return { args: [...source, '--patch', dshHomeLayer(pin)] };
  const patch = (name: string) => ['--patch', path.resolve(__dirname, `../../../agents/deepseek-harness/home-priority-${name}-patch.yaml`)];
  const shields = DSH_MODEL_ROWS.filter(({ id }) => differs(id)).flatMap(({ id }) => patch(id));
  return { args: [...shields, ...source, ...(shields.length ? patch('end') : [])], split };
}
export function dshForegroundPatchArgs(pin: AdapterModelPin): string[] {
  try { return dshForegroundLayer(pin).args; }
  catch { return ['--patch', dshModelSource(pin)]; } // The replay check before launch reports why the source is unusable.
}

/** Freeze only non-secret provider/model declarations inside the existing pin; of the headers, only their names. */
export function dshRouteIdentity(provider: any, model: any): string {
  return createHash('sha256').update(JSON.stringify({ api: provider?.api, baseURL: provider?.baseURL,
    apiKeyEnv: provider?.apiKeyEnv, contextWindow: model?.contextWindow, input: model?.input,
    headers: provider?.headers ? Object.keys(provider.headers).sort() : undefined })).digest('hex');
}
function builtinEndpoint(configured: unknown, env: NodeJS.ProcessEnv, cwd: string, home: string): string {
  let value = configured ?? env.DEEPSEEK_BASE_URL;
  for (const dir of [cwd, home]) {
    if (value != null) break;
    const file = path.join(dir, '.env');
    if (fs.existsSync(file)) value = parseEnv(fs.readFileSync(file, 'utf8')).DEEPSEEK_BASE_URL;
  }
  const raw = value ?? 'https://api.deepseek.com/anthropic';
  try {
    if (typeof raw !== 'string') throw new Error();
    const url = new URL(raw);
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password || url.search || url.hash) throw new Error();
    const base = url.href.replace(/\/+$/, '');
    return base.endsWith('/v1') ? base : base + '/v1';
  } catch { throw modelSelectionWait('无法确认 DSH 内置 provider 的非秘密 endpoint'); }
}

function dshBuiltinRouteIdentity(pin: AdapterModelPin, config: any, binary?: string, env = process.env, cwd = process.cwd(), deadline = Infinity): string {
  const executable = binary ?? resolveHeadlessBinary(['dsh'])?.path;
  if (!executable) throw modelSelectionWait('DSH 内置路由缺少可核实的 CLI 版本');
  const version = readNativeModelMetadata(executable, ['--version'], env, cwd, deadline).trim();
  return createHash('sha256').update(JSON.stringify({ version, provider: pin.provider, model: pin.value, endpoint: builtinEndpoint(config?.baseURL, env, cwd, dshModelHome(pin)), apiKeyEnv: config?.apiKeyEnv })).digest('hex');
}
export function freezeModelPin(pin: AdapterModelPin | undefined, cwd = process.cwd(), env = process.env, deadline = Infinity): AdapterModelPin | undefined {
  if (!pin || pin.adapter !== 'deepseek-harness' || pin.route_identity) return pin;
  const config_source = dshModelSource(pin);
  const { provider, model, builtin, config } = dshSourceMetadata({ ...pin, config_source });
  const route_identity = builtin ? dshBuiltinRouteIdentity({ ...pin, config_source }, config, undefined, env, cwd, deadline) : dshRouteIdentity(provider, model);
  return { ...pin, config_source, route_identity };
}

function nativeSessionMetadata(record: any): any {
  return record?.data?.header ?? record?.data ?? record?.payload ?? record;
}

const nativeRequest = require('../../../agents/shared/native-request.cjs');

function readNativeJson(file: string): any {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); }
  catch { throw modelSelectionWait('原生配置或会话原件无法读取'); }
}

function readJsonl(file: string): any[] {
  const text = fs.readFileSync(file, 'utf8');
  const lines = text.trimEnd().split(/\r?\n/);
  return lines.flatMap((line, index) => {
    if (!line.trim()) return [];
    try { return [JSON.parse(line)]; }
    catch {
      if (index === lines.length - 1 && !text.endsWith('\n')) return [];
      throw modelSelectionWait('原生会话原件无法解析');
    }
  });
}

function openCodeFrontendPin(native: any, input: { projectRoot: string; sessionId: string; requestId?: string; configSource?: string }, callId?: string): AdapterModelPin {
  if (native.info?.id !== input.sessionId || native.info.parentID || typeof native.info.directory !== 'string'
    || !nativeRequest.samePath(native.info.directory, input.projectRoot)) throw modelSelectionWait('前台原件不属于准确主 session / 项目');
  let requestId = input.requestId;
  if (callId) {
    const messages = native.messages?.filter((row: any) => row.info?.role === 'assistant' && row.info.summary !== true
      && row.parts?.some((part: any) => part.type === 'tool' && part.callID === callId));
    if (messages?.length !== 1 || typeof messages[0].info.parentID !== 'string') throw modelSelectionWait('OpenCode 当前工具调用缺少准确的主消息');
    requestId = messages[0].info.parentID;
  }
  const matches = native.messages?.filter((row: any) => row.info?.id === requestId
    && ['user', 'assistant'].includes(row.info.role) && row.info.summary !== true
    && !row.parts?.some((part: any) => part.type === 'compaction'));
  const message = matches?.length === 1 ? matches[0].info : undefined;
  const provider = message?.providerID ?? message?.model?.providerID, model = message?.modelID ?? message?.model?.modelID;
  if (!provider || !model || !input.configSource) throw modelSelectionWait('OpenCode 准确消息的模型身份或前台原生配置目录缺失');
  return normalizeAdapterModelPin({ adapter: 'opencode', provider, value: `${provider}/${model}`, source: 'frontend',
    config_source: path.resolve(input.projectRoot, input.configSource), reasoning_effort: (message.model?.variant ?? message.variant) || undefined })!;
}

/** Reads one explicitly located native request, never lastUsed or a recent session. */
export function readFrontendModelRequest(input: { adapter: string; projectRoot: string; file: string; sessionId: string; requestId?: string; configSource?: string }): AdapterModelPin {
  if (input.adapter === 'opencode') {
    return openCodeFrontendPin(readNativeJson(input.file), input);
  }
  let rows: any[];
  if (input.adapter === 'deepseek-harness') {
    rows = dshNative.readDshSession(input.file, { sessionId: input.sessionId, projectRoot: input.projectRoot, allowIncompleteTail: true }).rows;
  } else {
    rows = readJsonl(input.file);
  }
  const header = rows.find(row => row.type === 'session' || row.type === 'session/header' || row.type === 'session_meta');
  const meta = nativeSessionMetadata(header);
  if ((meta?.id ?? meta?.sessionId ?? meta?.session_id) !== input.sessionId || typeof meta?.cwd !== 'string' || !meta.cwd
    || !nativeRequest.samePath(meta.cwd, input.projectRoot)
    || input.adapter === 'codex' && (meta.parent_thread_id || meta.thread_source === 'subagent' || meta.source?.subagent)) {
    throw modelSelectionWait('前台原件不属于准确 session / 项目');
  }
  let config: any;
  if (input.adapter === 'deepseek-harness') {
    const headers = rows.filter(row => row.type === 'request/header' && Number.isInteger(row.seq) && row.seq >= 0);
    const request = input.requestId === undefined ? headers.at(-1) : headers.find(row => String(row.seq) === input.requestId);
    config = request?.data?.header?.config;
  } else if (input.adapter === 'codex') {
    const turns = rows.filter(row => row.type === 'turn_context' && row.payload?.turn_id === input.requestId);
    if (turns.length) {
      const snapshots = turns.map(row => ({ model: row.payload.model, provider: row.payload.provider ?? row.payload.model_provider ?? meta.model_provider,
        effort: row.payload.reasoningEffort ?? row.payload.effort ?? row.payload.reasoning_effort }));
      if (new Set(snapshots.map(snapshot => JSON.stringify(snapshot))).size !== 1) throw modelSelectionWait('Codex 本轮记录中的模型选择冲突');
      config = snapshots[0];
    }
  } else throw modelSelectionWait(`${input.adapter} 尚无可核实的启动轮原生请求读取契约，请明确指定模型`);
  if (!config?.model || !(config.provider ?? config.model_provider)) throw modelSelectionWait('准确启动轮缺少完整模型路由');
  return normalizeAdapterModelPin({ adapter: input.adapter, value: config.model, provider: config.provider ?? config.model_provider,
    ...((config.reasoningEffort ?? config.effort ?? config.reasoning_effort) ? { reasoning_effort: config.reasoningEffort ?? config.effort ?? config.reasoning_effort } : {}),
    ...(input.configSource ? { config_source: path.resolve(input.projectRoot, input.configSource) }
      : input.adapter === 'deepseek-harness' ? { config_source: dshModelSource({ adapter: input.adapter, value: config.model }) }
      : input.adapter === 'codex' ? { config_source: path.join(process.env.CODEX_HOME ?? path.join(os.homedir(), '.codex'), 'config.toml') } : {}), source: 'frontend' })!;
}

/** Reuse the manifest conversion and existing request/report lifecycle for task-authorized changes. */
export function rebindTaskModel<T extends import('./goal-manifest').GoalRunManifest>(manifest: T, pin: AdapterModelPin | undefined,
  projectRoot: string, override: boolean): T {
  const choose = (current: T) => {
    const model = pin && !(pin.source === 'frontend' && current.adapter_model_pin) ? pin : current.adapter_model_pin;
    const fields: string[] = [];
    if (adapterModelBinding(model) !== adapterModelBinding(current.adapter_model_pin)) {
      if (current.adapter_model_pin && !override) throw modelSelectionWait('任务模型改选需要 --override-manifest 授权');
      if (model?.adapter !== current.adapter) throw modelSelectionWait('模型绑定 adapter 与原任务不同');
      fields.push('adapter_model_pin');
    }
    return { model, fields };
  };
  if (!choose(manifest).fields.length) return manifest;
  const runDir = path.resolve(projectRoot, manifest.report_dir);
  const lock = require('./goal-run-lock') as typeof import('./goal-run-lock');
  const record = lock.readLockRecord(path.join(runDir, '.runner.lock'));
  if (record && !lock.isLockStale(record)) throw modelSelectionWait('原调用仍受现有 owner 控制，先观察或结清原调用');
  const acquired = lock.tryAcquireLock(path.join(runDir, '.runner.lock'), { run_id: manifest.run_id, run_mode: 'authoritative', report_dir: manifest.report_dir });
  if (!acquired) throw modelSelectionWait('原任务正在转换模型绑定，稍后沿原入口继续');
  try {
  const contract = require('./goal-manifest') as typeof import('./goal-manifest');
  const current = contract.loadGoalRunManifestFromRun(projectRoot, manifest.run_id, { feature: manifest.feature });
  const priorEvents = (require('./goal-runner-phase') as typeof import('./goal-runner-phase')).loadAuthoritativeEvents(path.join(runDir, 'events.jsonl'));
  const baseline = (require('../goal-phase-runtime') as typeof import('../goal-phase-runtime')).resolveManifestIdentityBaseline(priorEvents);
  const drift = baseline ? contract.diffManifestIdentityFields(baseline, contract.computeManifestIdentityFields(current)) : [];
  if (drift.length) throw modelSelectionWait(`原 manifest 存在尚未处理的身份漂移 ${drift.join(', ')}；模型补绑不能授权其它字段`);
  manifest = current as T;
  const selected = choose(manifest);
  if (!selected.fields.length) return manifest;
  const model = selected.fields.includes('adapter_model_pin') ? freezeModelPin(selected.model, projectRoot) : manifest.adapter_model_pin;
  const handoff = require('./session-execution-handoff') as typeof import('./session-execution-handoff');
  let issued = handoff.readSessionExecution(runDir);
  const emit = (event: Record<string, unknown>) => fs.appendFileSync(path.join(runDir, 'events.jsonl'), JSON.stringify({ ...event, ts: new Date().toISOString() }) + '\n');
  if (issued && !handoff.acceptedSessionReport(runDir, issued)) {
    const directory = path.resolve(runDir, path.dirname(issued.reference.path));
    const events = handoff.sessionEvents(runDir);
    const oldInvokeId = issued.request.invoke_id;
    if (events.some(event => event.type === 'agent_process_bound' && event.invoke_id === oldInvokeId)
      || ['agent-events.jsonl', 'agent-output.log'].some(name => fs.existsSync(path.join(directory, name)))) {
      throw modelSelectionWait('旧绑定调用已经启动，先按现有 owner 观察或结清，保留其真实结果');
    }
    const owners = require('./goal-run-control') as typeof import('./goal-run-control');
    const control = owners.readRunControl(runDir, manifest.run_id);
    if (control?.owner?.state === 'released') {
      const acquired = owners.casAcquireRunOwner(runDir, manifest.run_id, control.current_epoch,
        { kind: 'session', owner_id: require('crypto').randomUUID(), lease_ms: 60_000 });
      if (!acquired.ok) throw modelSelectionWait('原请求 owner 已改变，先观察当前窗口');
      issued = handoff.resignSessionExecution(runDir, issued, acquired.token, emit);
    } else owners.resumeIssuedSessionOwner(runDir, issued.request.context.owner);
    handoff.acceptSessionExecution({ runDir, issued, report: { status: 'waiting', phase: issued.request.context.phase,
      details: '任务模型已授权变更；此旧绑定请求尚未执行，保留事实后按新绑定重新签发。' }, emit });
    owners.releaseRunOwner(runDir, issued.request.context.owner);
  }
  const result = { ...manifest, adapter_model_pin: model };
  contract.writeGoalManifest(result, projectRoot);
  emit({ type: 'manifest_identity_rebase', to_fields: contract.computeManifestIdentityFields(result), changed_fields: selected.fields, authorized_by: override ? '--override-manifest' : 'task_model_selection' });
  return result;
  } finally { lock.releaseLock(path.join(runDir, '.runner.lock'), acquired.ownerId); }
}

/** Explicit input is already proofread by the foreground agent. No fuzzy matching here. */
export function launchModelPin(argv: Record<string, any>, adapter: string, projectRoot: string, frozen?: AdapterModelPin): AdapterModelPin | undefined {
  if (argv['captured-model-pin'] !== undefined) {
    const captured = normalizeAdapterModelPin(JSON.parse(argv['captured-model-pin']));
    if (!captured || captured.adapter !== adapter) throw modelSelectionWait('捕获的模型绑定与执行 adapter 不一致');
    return captured;
  }
  const explicit = ['adapter-model', 'adapter-provider', 'adapter-reasoning'].some(key => argv[key] !== undefined);
  if (explicit && argv['adapter-model'] === undefined && !frozen) throw modelSelectionWait('显式路由或推理改选须提供正式模型 ID，不能借前台 UI 选择替换任务模型');
  let foreground: AdapterModelPin | undefined;
  if (argv['frontend-request-file']) {
    if (!argv['frontend-session-id'] || !argv['frontend-request-id']) throw modelSelectionWait('缺少启动轮 session/request ID');
    foreground = readFrontendModelRequest({ adapter, projectRoot, file: path.resolve(projectRoot, argv['frontend-request-file']),
      sessionId: argv['frontend-session-id'], requestId: argv['frontend-request-id'], configSource: argv['adapter-model-config'] });
  } else if (adapter === 'deepseek-harness' && !frozen && process.env.DSH_SESSION_ID) {
    try {
    const sessionId = process.env.DSH_SESSION_ID;
    if (!/^session-[a-zA-Z0-9-]+$/.test(sessionId) || !process.env.DSH_HOME || !process.env.DSH_PROFILE_DIR) throw modelSelectionWait('DSH 前台 shell 的 session/home/profile 环境不完整');
    const located = dshNative.locateDshSession(sessionId, process.env);
    foreground = readFrontendModelRequest({ adapter, projectRoot, file: located.file, sessionId,
      configSource: path.join(process.env.DSH_PROFILE_DIR, 'cordis.patch.yml') });
    } catch (error) {
      if (!(argv['adapter-model'] !== undefined && argv['adapter-provider'] !== undefined && argv['adapter-model-config'] !== undefined)) throw error;
    }
  }
  if (!explicit) return foreground;
  const base = frozen?.adapter === adapter ? { ...foreground, ...frozen } : foreground;
  const value = argv['adapter-model'] ?? base?.value;
  if (!value) throw modelSelectionWait('显式路由或推理改选缺少可沿用的正式模型 ID');
  const config = argv['adapter-model-config'] !== undefined ? path.resolve(projectRoot, argv['adapter-model-config']) : base?.config_source
    ?? (adapter === 'deepseek-harness' ? dshModelSource({ adapter, value: argv['adapter-model'] })
      : adapter === 'codex' ? path.join(process.env.CODEX_HOME ?? path.join(os.homedir(), '.codex'), 'config.toml')
      : adapter === 'opencode' ? path.join(process.env.XDG_CONFIG_HOME ?? path.join(os.homedir(), '.config'), 'opencode')
      : ['claude', 'codeagent'].includes(adapter) ? path.join(process.env.CLAUDE_CONFIG_DIR ?? path.join(os.homedir(), '.claude'), 'settings.json') : undefined);
  return freezeModelPin(normalizeAdapterModelPin({ ...base, source: undefined, route_identity: undefined, adapter, value,
    provider: argv['adapter-provider'] ?? base?.provider ?? (adapter === 'cursor' ? 'cursor' : adapter === 'opencode' && String(argv['adapter-model']).includes('/') ? String(argv['adapter-model']).split('/')[0] : undefined), reasoning_effort: argv['adapter-reasoning'] ?? base?.reasoning_effort,
    ...(config ? { config_source: config } : {}) }), projectRoot);
}

function claudeModelConfig(adapter: string, env: NodeJS.ProcessEnv): string {
  const home = adapter === 'codeagent' ? env.CODEAGENT3_CONFIG_DIR ?? path.join(os.homedir(), '.cac')
    : env.CLAUDE_CONFIG_DIR ?? path.join(os.homedir(), '.claude');
  return path.join(home, 'settings.json');
}

type PublicationInvocation = { blueprintId: string; requestFile: string };

function claudeStageFrontendPin(argv: Record<string, any>, projectRoot: string, env: NodeJS.ProcessEnv,
  publication?: PublicationInvocation): AdapterModelPin | undefined {
  const sessionId = argv['frontend-session-id'] ?? env.CLAUDE_CODE_SESSION_ID;
  if (!sessionId) return undefined;
  if (env.CLAUDE_CODE_SESSION_ID && env.CLAUDE_CODE_SESSION_ID !== sessionId) throw modelSelectionWait('Claude 工具 shell 与前台 session ID 冲突');
  const located = nativeRequest.claudeSession(sessionId, env);
  const file = located.file;
  if (!file || argv['frontend-request-file'] && !nativeRequest.samePath(path.resolve(projectRoot, argv['frontend-request-file']), file)) {
    throw modelSelectionWait('Claude 当前主会话缺少可读原件');
  }
  const rows = readJsonl(file);
  const root = rows.find(row => row.sessionId === sessionId && typeof row.cwd === 'string' && !row.isSidechain && !row.agentId)?.cwd;
  if (!root || !nativeRequest.samePath(root, projectRoot)) throw modelSelectionWait('Claude 前台原件不属于准确主 session / 项目');
  const target = (command: unknown): boolean => {
    if (typeof command !== 'string') return false;
    const flag = (key: string) => {
      const match = new RegExp(`(?:^|\\s)--${key}(?:\\s+|=)(?:"([^"]*)"|'([^']*)'|([^\\s"';&|]+))`).exec(command);
      return match?.[1] ?? match?.[2] ?? match?.[3];
    };
    if (!publication) return /(?:^|\s)--execute-verifier(?:\s|$)/.test(command) && flag('phase') === argv.phase && flag('feature') === argv.feature;
    const request = flag('request-file');
    return /(?:^|\s)(?:check:component-blueprint|(?:[^\s]*[\\/])?check-component-blueprint\.ts)(?:\s|$)/.test(command)
      && /(?:^|\s)--deliver-publication(?:\s|$)/.test(command) && flag('blueprint') === publication.blueprintId
      && !!request && nativeRequest.samePath(path.resolve(projectRoot, request), publication.requestFile);
  };
  const requested = argv['frontend-request-id'];
  const calls = new Map<string, any>();
  for (const row of rows) {
    if (row.sessionId !== sessionId || row.isSidechain || row.agentId) continue;
    const parts = Array.isArray(row.message?.content) ? row.message.content : [];
    if (row.type === 'user') {
      const results = parts.filter((part: any) => part.type === 'tool_result');
      if (results.length) for (const part of results) calls.delete(part.tool_use_id);
      else if (!row.isMeta && (typeof row.message?.content === 'string' || parts.some((part: any) => part.type === 'text'))) calls.clear();
    }
    if (row.type !== 'assistant' || row.message?.role !== 'assistant') continue;
    for (const part of parts) {
      if (part.type === 'tool_use' && ['Bash', 'PowerShell'].includes(part.name) && target(part.input?.command)
        && (!requested || requested === part.id || requested === row.uuid)) calls.set(part.id, row.message);
    }
  }
  const models = new Map([...calls.values()].map(message => [JSON.stringify([message.model, message.effort ?? message.reasoning_effort]), message]));
  if (models.size !== 1) throw modelSelectionWait('Claude 当前阶段命令缺少唯一可核对的原生主模型回合');
  const message = models.values().next().value;
  if (typeof message.model !== 'string' || message.model.startsWith('<')) throw modelSelectionWait('Claude 当前模型回合没有正式 ID');
  const config = path.resolve(projectRoot, argv['adapter-model-config'] ?? claudeModelConfig('claude', env));
  const settings = claudeSettings(config, projectRoot);
  const effectiveEffort = env.CLAUDE_CODE_EFFORT_LEVEL ?? message.effort ?? message.reasoning_effort
    ?? settings.slice().reverse().map(setting => setting.modelSettings?.[message.model]?.effortLevel ?? setting.effortLevel).find(Boolean);
  return normalizeAdapterModelPin({ adapter: 'claude', source: 'frontend', value: message.model, provider: claudeModelRoute(settings, env),
    config_source: config, reasoning_effort: ['auto', 'unset'].includes(effectiveEffort) ? undefined : effectiveEffort })!;
}

function codexStageFrontendPin(argv: Record<string, any>, projectRoot: string, env: NodeJS.ProcessEnv): AdapterModelPin | undefined {
  const sessionId = argv['frontend-session-id'] ?? env.CODEX_THREAD_ID ?? env.CODEX_SESSION_ID;
  if (!sessionId) return undefined;
  if (env.CODEX_THREAD_ID && env.CODEX_THREAD_ID !== sessionId) throw modelSelectionWait('Codex 工具 shell 与前台 thread ID 冲突');
  const file = nativeRequest.codexSession(sessionId, env).file ?? nativeCodexSessionFile(sessionId, env);
  if (!file) throw modelSelectionWait('Codex 当前线程缺少可读原件');
  let turnId = argv['frontend-request-id'];
  if (!turnId) {
    const active = new Set<string>();
    let callTurn: string | undefined;
    let current: string | undefined;
    for (const row of readJsonl(file)) {
      const data = row.payload;
      if (row.type === 'event_msg' && typeof data?.turn_id === 'string') {
        if (['task_started', 'turn_started'].includes(data.type)) {
          active.add(data.turn_id);
          current = data.turn_id;
        }
        if (['task_complete', 'turn_complete', 'turn_aborted'].includes(data.type)) {
          active.delete(data.turn_id);
          if (current === data.turn_id) current = undefined;
        }
      }
      if (row.type === 'response_item' && ['function_call', 'custom_tool_call'].includes(data?.type)
        && env.CODEX_TOOL_CALL_ID && data.call_id === env.CODEX_TOOL_CALL_ID) callTurn = data.turn_id ?? current;
    }
    // A shell can launch before its call item is flushed. The one active turn still owns this shell.
    turnId = callTurn ?? (active.size === 1 ? active.values().next().value : undefined);
  }
  if (!turnId) throw modelSelectionWait('Codex 当前线程缺少唯一活动 turn');
  return readFrontendModelRequest({ adapter: 'codex', projectRoot, file, sessionId, requestId: turnId,
    configSource: argv['adapter-model-config'] ?? path.join(env.CODEX_HOME ?? path.join(os.homedir(), '.codex'), 'config.toml') });
}

function openCodeStageFrontendPin(argv: Record<string, any>, projectRoot: string, env: NodeJS.ProcessEnv): AdapterModelPin | undefined {
  const sessionId = env.MAISON_OPENCODE_SESSION_ID;
  const callId = env.MAISON_OPENCODE_CALL_ID;
  if (!sessionId || !callId) return undefined;
  if (!/^ses_[a-zA-Z0-9]+$/.test(sessionId)) throw modelSelectionWait('OpenCode 当前 shell 的 session ID 无效');
  const executable = resolveHeadlessBinary(['opencode'])?.path;
  if (!executable) throw modelSelectionWait('OpenCode 原生 session export 命令不可用');
  const raw = readNativeModelMetadata(executable, ['export', sessionId], env, projectRoot);
  const configSource = argv['adapter-model-config'] ?? path.join(env.XDG_CONFIG_HOME ?? path.join(os.homedir(), '.config'), 'opencode');
  let native: any;
  try { native = JSON.parse(raw); } catch { throw modelSelectionWait('OpenCode 当前 session export 无法解析'); }
  const pin = openCodeFrontendPin(native, { projectRoot, sessionId, configSource }, callId);
  if (['OPENCODE_CONFIG', 'OPENCODE_CONFIG_CONTENT', 'OPENCODE_CONFIG_DIR'].some(key => env[key])) {
    throw modelSelectionWait('OpenCode 前台存在不能准确回放的额外配置层');
  }
  return pin;
}

/** Resolve only a first dispatch. A previous invocation's binding remains authoritative. */
function launchStandaloneModelPin(argv: Record<string, any>, adapter: string, projectRoot: string, frozen?: AdapterModelPin,
  publication?: PublicationInvocation): AdapterModelPin | undefined {
  if (frozen) {
    if (frozen.adapter !== adapter) throw modelSelectionWait('已冻结模型的 adapter 与本阶段执行者不一致');
    return frozen;
  }
  const env = process.env;
  const explicit = argv['adapter-model'] !== undefined;
  const supplied = ['adapter-provider', 'adapter-reasoning'].some(key => argv[key] !== undefined);
  if (supplied && !explicit) throw modelSelectionWait('显式路由或推理改选须提供正式模型 ID');
  if (adapter === 'claude' && !explicit) return claudeStageFrontendPin(argv, projectRoot, env, publication);
  if (['claude', 'codeagent'].includes(adapter) && explicit) {
    const config = path.resolve(projectRoot, argv['adapter-model-config'] ?? claudeModelConfig(adapter, env));
    return launchModelPin({ ...argv, 'frontend-request-file': undefined, 'adapter-model-config': config,
      'adapter-provider': argv['adapter-provider'] ?? claudeModelRoute(claudeSettings(config, projectRoot, adapter), env) }, adapter, projectRoot);
  }
  if (!argv['frontend-request-file']) {
    if (adapter === 'codex' && (!explicit || argv['adapter-provider'] === undefined) && (env.CODEX_THREAD_ID || env.CODEX_SESSION_ID || argv['frontend-session-id'])) {
      const frontend = codexStageFrontendPin(argv, projectRoot, env);
      if (!explicit) return frontend;
      return launchModelPin(argv, adapter, projectRoot, frontend);
    }
    if (adapter === 'opencode' && !explicit) return openCodeStageFrontendPin(argv, projectRoot, env);
  }
  return freezeModelPin(launchModelPin(argv, adapter, projectRoot), projectRoot);
}

export function launchStageVerifierModelPin(argv: Record<string, any>, adapter: string, projectRoot: string, frozen?: AdapterModelPin): AdapterModelPin | undefined {
  return launchStandaloneModelPin(argv, adapter, projectRoot, frozen);
}

/** An issued independent context retains its route across resume and local config changes. */
export function independentVerifierSelection(projectRoot: string,
  manifest: Pick<import('./goal-manifest').GoalRunManifest, 'adapter' | 'adapter_model_pin' | 'user_deadline_at'>,
  prior?: { adapter: string; adapterModel?: string }): { adapter: string; pin?: AdapterModelPin } {
  if (prior) return { adapter: prior.adapter, pin: parseAdapterModelBinding(prior.adapter, prior.adapterModel) };
  const { loadLocalConfig } = require('./framework-local-config') as typeof import('./framework-local-config');
  const configured = loadLocalConfig(projectRoot)?.independent_verifier;
  if (!configured) return { adapter: manifest.adapter ?? 'generic', pin: manifest.adapter_model_pin };
  const pin = freezeModelPin(normalizeAdapterModelPin(configured), projectRoot);
  if (!pin) throw modelSelectionWait('独立核验配置缺少真实模型身份');
  assertModelReplay(pin, projectRoot, process.env, manifest.user_deadline_at ? Date.parse(manifest.user_deadline_at) : Infinity);
  return { adapter: pin.adapter, pin: launchStageVerifierModelPin({}, pin.adapter, projectRoot, pin) };
}

export function launchDesignPublicationModelPin(argv: Record<string, any>, adapter: string, projectRoot: string,
  publication: PublicationInvocation, frozen?: AdapterModelPin): AdapterModelPin | undefined {
  return launchStandaloneModelPin(argv, adapter, projectRoot, frozen, publication);
}

export function assertModelReplay(pin?: AdapterModelPin, cwd = process.cwd(), env = process.env, deadline = Infinity): asserts pin is AdapterModelPin {
  if (!pin || /^(auto|default)$/i.test(pin.value) || pin.source === 'approved_alternative') throw modelSelectionWait('缺少任务授权的明确模型绑定');
  if (['codex', 'claude', 'codeagent'].includes(pin.adapter) && !pin.provider) throw modelSelectionWait(`${pin.adapter} 缺少 provider 路由；旧 pin 需要先补齐路由`);
  if (['claude', 'codeagent'].includes(pin.adapter) && pin.provider !== 'anthropic' && !/^https?:\/\//.test(pin.provider!)) throw modelSelectionWait('Claude provider 须为 anthropic 或前台配置中的准确 API endpoint');
  if (pin.adapter === 'cursor' && pin.reasoning_effort) throw modelSelectionWait('当前 Cursor CLI 没有已验证的独立推理设置回放参数');
  if (pin.adapter === 'cursor' && pin.provider && pin.provider !== 'cursor') throw modelSelectionWait('Cursor 只支持其原生托管路由，不能单独改选 provider');
  if (pin.config_source && !['deepseek-harness', 'codex', 'claude', 'codeagent', 'opencode'].includes(pin.adapter)) throw modelSelectionWait(`${pin.adapter} 尚无额外模型配置文件回放契约`);
  if (pin.adapter === 'codex' && pin.config_source && path.basename(pin.config_source) !== 'config.toml') throw modelSelectionWait('Codex 模型来源须为原生 CODEX_HOME/config.toml');
  if (['codex', 'claude', 'codeagent'].includes(pin.adapter) && !pin.config_source) throw modelSelectionWait('旧 pin 缺少前台原生配置来源，需要先补齐');
  if (['claude', 'codeagent'].includes(pin.adapter) && path.basename(pin.config_source!) !== 'settings.json') throw modelSelectionWait('Claude 模型来源须为原生 CLAUDE_CONFIG_DIR/settings.json');
  if (['chrys', 'generic'].includes(pin.adapter)) throw modelSelectionWait(`${pin.adapter} 尚无精确模型回放契约`);
  if (pin.adapter === 'deepseek-harness') {
    if (!pin.provider) throw modelSelectionWait('DSH provider 缺失，完整模型 ID 不可拆分');
    if (!pin.config_source) throw modelSelectionWait('DSH 前台模型来源配置层缺失');
    dshModelHome(pin);
    if (!pin.route_identity || freezeModelPin({ ...pin, route_identity: undefined }, cwd, env, deadline)!.route_identity !== pin.route_identity) throw modelSelectionWait('DSH 模型来源路由未冻结或已变化，需要按原授权入口明确补齐/改选');
  }
  if (pin.adapter === 'opencode' && (!pin.provider || !pin.value.startsWith(`${pin.provider}/`))) throw modelSelectionWait('OpenCode 需要 provider/model 原生完整 ID 与对应 provider');
  if (pin.adapter === 'opencode') openCodeModelHome(pin);
}

/** Only native main-request/config fields are comparable; auxiliary response models are excluded. */
export function observedMainModel(adapter: string, record: any): { value?: string; provider?: string; reasoning_effort?: string } | undefined {
  if (record.parent_tool_use_id) return undefined;
  if (['claude', 'codeagent', 'cursor'].includes(adapter) && record.type === 'system' && record.subtype === 'init' && typeof record.model === 'string') return { value: record.model };
  const event = record.type === 'session_event' ? record.event : record;
  const config = adapter === 'deepseek-harness' && event?.type === 'request/header' ? event.data?.header?.config
    : adapter === 'deepseek-harness' && event?.type === 'request/context' ? event.data
    : adapter === 'codex' && record.type === 'turn_context' ? record.payload : undefined;
  if (typeof config?.model !== 'string') return undefined;
  const effort = config.reasoningEffort ?? config.effort ?? config.reasoning_effort;
  return { value: config.model, ...((config.provider ?? config.model_provider) ? { provider: config.provider ?? config.model_provider } : {}),
    ...(effort !== undefined ? { reasoning_effort: effort } : {}) };
}

/** Exact SID lookup; no unrelated session contents or 'latest session' heuristic. */
export function nativeDshModelMismatch(pin: AdapterModelPin, sessionId: string, cwd: string, env: NodeJS.ProcessEnv, turn?: unknown, seen = new Map<string, string>()): string | undefined {
  if (!/^session-[a-zA-Z0-9-]+$/.test(sessionId) || turn === undefined) return undefined;
  let located: { file: string };
  try { located = dshNative.locateDshSession(sessionId, env, seen.get('file')); }
  catch (error) {
    if (/未定位到唯一|不属于准确 session|ENOENT/.test((error as Error).message)) return undefined;
    throw error;
  }
  const { file } = located;
  const stat = fs.statSync(file), version = `${stat.size}:${stat.mtimeMs}:${String(turn)}`;
  if (seen.get(file) === version) return undefined;
  let rows: any[];
  try { rows = dshNative.readDshSession(file, { sessionId, projectRoot: cwd, allowIncompleteTail: true }).rows; }
  catch (error) {
    if (/不属于准确 session/.test((error as Error).message)) return undefined;
    throw error;
  }
  seen.set(file, version);
  seen.set('file', file);
  const start = rows.findIndex(row => row.type === 'turn/start' && row.data?.turn === turn);
  if (start < 0) return undefined;
  for (const row of rows.slice(start)) {
    const mismatch = modelMismatch(pin, observedMainModel('deepseek-harness', row));
    if (mismatch) return mismatch;
  }
  return undefined;
}

export function nativeCodexSessionFile(sessionId: string, env: NodeJS.ProcessEnv): string | undefined {
  const root = path.join(env.CODEX_HOME ?? path.join(os.homedir(), '.codex'), 'sessions');
  if (!/^[a-zA-Z0-9-]+$/.test(sessionId) || !fs.existsSync(root)) return undefined;
  const files: string[] = [];
  const visit = (dir: string): void => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const file = path.join(dir, entry.name);
      if (entry.isDirectory()) visit(file);
      else if (entry.name.endsWith(`${sessionId}.jsonl`)) files.push(file);
    }
  };
  visit(root);
  return files.length === 1 ? files[0] : undefined;
}

export function nativeCodexModelMismatch(pin: AdapterModelPin, sessionId: string, cwd: string, env: NodeJS.ProcessEnv, afterBytes: number, seen: Map<string, string>): string | undefined {
  const file = seen.get('file') ?? nativeCodexSessionFile(sessionId, env);
  if (!file) return undefined;
  const stat = fs.statSync(file), version = `${stat.size}:${stat.mtimeMs}`;
  if (seen.get(file) === version) return undefined;
  seen.set(file, version);
  const bytes = fs.readFileSync(file);
  const header = JSON.parse(bytes.toString('utf8').split('\n')[0]).payload;
  if (header?.id !== sessionId || typeof header.cwd !== 'string' || path.resolve(header.cwd) !== path.resolve(cwd)) return undefined;
  seen.set('file', file);
  const providerMismatch = typeof header.model_provider === 'string' ? modelMismatch(pin, { provider: header.model_provider }) : undefined;
  return providerMismatch ?? modelMismatchInEvents('codex', adapterModelBinding(pin), bytes.subarray(afterBytes).toString('utf8'));
}

export function nativeOpenCodeModelMismatch(pin: AdapterModelPin, sessionId: string, cwd: string, startedAt: number, seen: Map<string, string>): string | undefined {
  const native = require('../../../agents/shared/opencode-native-session.cjs');
  const file = native.openCodeDatabase({}, openCodeModelHome(pin));
  if (!fs.existsSync(file)) return undefined;
  const wal = fs.existsSync(`${file}-wal`) ? `${file}-wal` : file;
  const stat = fs.statSync(wal), version = `${stat.size}:${stat.mtimeMs}`;
  if (seen.get(wal) === version) return undefined;
  seen.set(wal, version); seen.set('file', wal);
  return native.withOpenCodeSession(file, sessionId, cwd, (db: any) => {
    const rows = db.prepare(`SELECT coalesce(json_extract(data,'$.providerID'),json_extract(data,'$.model.providerID')) AS provider,
      coalesce(json_extract(data,'$.modelID'),json_extract(data,'$.model.modelID')) AS model,
      CASE WHEN json_extract(data,'$.role')='user' THEN coalesce(json_extract(data,'$.model.variant'),json_extract(data,'$.variant')) ELSE json_extract(data,'$.variant') END AS variant
      FROM message WHERE session_id=? AND time_created>=? AND coalesce(json_type(data,'$.summary'),'null')<>'true'
      AND json_extract(data,'$.role') IN ('user','assistant') ORDER BY time_created`).all(sessionId, startedAt);
    for (const row of rows) {
      if (typeof row.provider !== 'string' || typeof row.model !== 'string') continue;
      const mismatch = modelMismatch(pin, { provider: row.provider, value: `${row.provider}/${row.model}`,
        ...(typeof row.variant === 'string' ? { reasoning_effort: row.variant } : {}) });
      if (mismatch) return mismatch;
    }
    return undefined;
  });
}
export function modelMismatch(pin: AdapterModelPin, observed: ReturnType<typeof observedMainModel>): string | undefined {
  if (!observed) return undefined;
  const keys = ['value', 'provider', 'reasoning_effort'] as const;
  if (!keys.some(key => Object.prototype.hasOwnProperty.call(observed, key) && observed[key] !== pin[key])) return undefined;
  return `model_binding_mismatch: expected=${adapterModelBinding(pin)} observed=${JSON.stringify(observed)}`;
}
export function modelMismatchInEvents(adapter: string, binding: string | undefined, raw: string): string | undefined {
  const pin = parseAdapterModelBinding(adapter, binding);
  if (!pin) return undefined;
  for (const line of raw.split(/\r?\n/)) {
    let record: any; try { record = JSON.parse(line); } catch { continue; }
    const mismatch = modelMismatch(pin, observedMainModel(adapter, record));
    if (mismatch) return mismatch;
  }
  return undefined;
}

// Alternate entry IDs can introduce the same native action surfaces from user config.
const DSH_READONLY_ACTION_PLUGINS = /^@deepseek-ai\/dsh-(?:tool-(?:bash|pwsh|terminal|jobs|workflow|web|exec-host|goal|schedule|document|workspace-dependencies|str-replace-editor|executor-ptc|registry-ptc)(?:-persistent)?|workflow-ptc|ptc-runtime(?:-node)?|plugin-manager\/tools|mcp-(?:client|manager|resources)|computer-use)(?:\/|$)/;

function verifyDshReadonlyConfig(entries: ReturnType<typeof dshEntries>): string | undefined {
  const permission = entries.find(row => row.id === 'permission');
  const preset = permission?.config?.presets?.['read-only'];
  if (permission?.config?.defaultPreset !== 'read-only'
    || preset?.sandbox !== 'read-only' || preset?.approval !== 'never') return 'DSH 视觉只读权限补丁未生效';

  if (entries.find(row => row.id === 'sandbox-policy')?.config?.mode !== 'read-only'
    || entries.find(row => row.id === 'approval')?.config?.policy !== 'never') return 'DSH 最终 sandbox/approval 设置与只读边界不同';

  const unsafe = entries.find(row => DSH_READONLY_ACTION_PLUGINS.test(row.name)
    || row.name === '@deepseek-ai/dsh-tool-fs' && (row.config?.write !== false || row.config?.edit !== false || row.config?.applyPatch !== false));
  if (unsafe) return `DSH 只读调用发现启用的原生操作入口 ${unsafe.id}，未启动模型请求`;

  const unsafeDelegation = entries.find(row => row.name === '@deepseek-ai/dsh-tool-subagent' && (
    !['spawn', 'fork'].includes(row.config?.provider) || row.config?.agentOptions !== undefined
    || row.config?.agentPreset !== undefined || row.config?.allowedAgentPresets !== undefined
    || ![undefined, false].includes(row.config?.modelSelection) || ![undefined, false].includes(row.config?.modelDiscovery)
  ));
  if (unsafeDelegation) return `DSH 只读调用发现可改写子会话作用域或模型的入口 ${unsafeDelegation.id}，未启动模型请求`;
  return undefined;
}

const DSH_MANAGED_NATIVE_TOOLS = new Set([
  'tool-fs', 'tool-fs-search', 'tool-registry-native', 'tool-executor-native', 'tool-subagent', 'tool-subagent-control',
  'tool-agent-team', 'tool-todo', 'tool-skill', 'tool-call-timeout-policy',
]);

const dshManagedReadScopeModule = (): string =>
  pathToFileURL(path.resolve(__dirname, '../../../agents/deepseek-harness/managed-read-scope.cjs')).href;

function dshManagedRefusal(readonly: boolean, details: string): string {
  return `provider_authorization_unsupported: DSH 受管执行（${readonly ? '只读独审/read-only' : '作者/workspace-write'}）${details}\n`
    + '请按上述条件核对本地来源，待配置与原签发一致后沿本单原授权入口续办。未启动模型请求。';
}

/** Early exceptions can contain raw source paths, model candidates or parser output. */
export function dshManagedPreflightFailure(role: 'author' | 'verifier', error: unknown): string {
  const message = error instanceof Error ? error.message : typeof error === 'string' ? error : '';
  let detail = '模型选择尚未确定或不能准确回放；请核对正式 provider/model、推理设置、原生 profile 来源及冻结路由身份。';
  if (error instanceof Error && 'dshSourceDetail' in error) {
    detail = `原生模型来源配置无法核实：${error.dshSourceDetail}；请核对前台 profile 级与 home 级配置中的 provider/model 及文件可读性。`;
  } else if (/私密输入范围/.test(message)) detail = '无法核对本项目的私密输入范围，请恢复本单已签材料与项目控制资料的读取边界。';
  else if (/permission options|permission patch|non-interactive|readonly invocation|visual readonly patch|启动参数/.test(message)) {
    detail = '受管角色启动参数或授权不符；请核对标准 headless、对应角色补丁、非交互审批及原签发权限。';
  } else if (/CLI 版本|内置 provider|原生配置子进程|原生模型配置或清单读取|CLI 身份/.test(message)) {
    detail = '原生 CLI 身份或配置读取无法核实；请核对有效 DSH 版本、可执行入口、原生 home 与冻结路由。';
  } else if (/DSH_PROFILE_DIR|前台模型来源|原生配置来源|DSH 来源须|DSH_HOME|ENOENT|EACCES|配置不是原生 entry list/.test(message)
    || error instanceof Error && error.name.startsWith('YAML')) {
    detail = '原生模型来源配置无法核实；请核对前台 DSH_HOME/profiles/<profile>/cordis.patch.yml、provider/model 及文件可读性。';
  } else if (/路由未冻结|路由.*变化|动态表达式/.test(message)) {
    detail = '冻结来源路由声明无法匹配；请核对前台 profile 与 headless/home 原生覆盖层的 API 路由、模型输入声明和原绑定。';
  }
  return dshManagedRefusal(role === 'verifier', detail);
}

function safeDshEntryIdentifier(value: unknown, name = false): string | undefined {
  if (typeof value !== 'string' || value.length > 96) return undefined;
  // Permit ordinary IDs and package/plugin names, excluding paths, URIs and token-like segments.
  const part = '[A-Za-z][A-Za-z0-9]*(?:[-_.][A-Za-z0-9]+)*';
  const pattern = name ? new RegExp(`^(?:@${part}/${part}(?:/${part})*|${part})$`) : new RegExp(`^${part}$`);
  if (!pattern.test(value) || /(?:token|secret|password|credential|api[-_.]?key|bearer|(?:^|[^a-z0-9])(?:sk|ghp|gho|ghu|ghs|ghr)[-_.]|eyJ[A-Za-z0-9]+|[A-Za-z0-9]{25,})/i.test(value)) return undefined;
  return value;
}

function dshEntryIdentity(row: any): string {
  return `id=${safeDshEntryIdentifier(row.id) ?? '（已脱敏，宿主本地核对）'}，name=${safeDshEntryIdentifier(row.name, true) ?? '（已脱敏，宿主本地核对）'}`;
}

function verifyDshManagedConfig(entries: ReturnType<typeof dshEntries>, allEntries: ReturnType<typeof dshEntries>, cwd: string, readonly: boolean): string | undefined {
  const native = '@deepseek-ai/dsh-';
  const issues: string[] = [];
  const required: Record<string, string> = {
    permission: 'permission-presets', 'sandbox-policy': 'sandbox-policy', approval: 'user-approval',
    'fs-sandbox': 'fs-sandbox', 'tool-fs': 'tool-fs', 'tool-fs-search': 'tool-fs-search', 'tool-registry-native': 'tool-registry-native',
  };
  const confirmed = new Map<string, any>();
  for (const [id, plugin] of Object.entries(required)) {
    const matches = entries.filter(row => row.id === id || row.name === native + plugin);
    if (matches.length !== 1 || matches[0].id !== id || matches[0].name !== native + plugin) {
      issues.push(`必需组件 id=${id}，name=${native + plugin} 缺失、错名或重复；实际活动项：${matches.map(dshEntryIdentity).join('；') || '无'}。请恢复唯一正确的原生组件。`);
    } else {
      confirmed.set(id, matches[0]);
    }
  }
  const mode = readonly ? 'read-only' : 'workspace-write';
  const permission = confirmed.get('permission')?.config;
  const preset = permission?.presets?.[mode];
  const policy = confirmed.get('sandbox-policy')?.config;
  const workspace = policy?.workspaceRoot;
  if (confirmed.has('permission')) {
    if (permission?.defaultPreset !== mode) issues.push(`permission.defaultPreset 必须为 ${mode}。`);
    if (Object.keys(permission?.presets ?? {}).length !== 1 || preset?.sandbox !== mode || preset?.approval !== 'never') {
      issues.push(`permission.presets 必须仅有 ${mode}，其 sandbox=${mode}、approval=never。`);
    }
  }
  if (confirmed.has('sandbox-policy')) {
    if (policy?.mode !== mode) issues.push(`sandbox-policy.mode 必须为 ${mode}。`);
    if (!(workspace?.__jsExpr === 'process.cwd()' || typeof workspace === 'string' && path.resolve(workspace) === path.resolve(cwd))) {
      issues.push('sandbox-policy.workspaceRoot 必须为本单项目根。');
    }
    if (policy?.additionalWritableRoots !== undefined && (!Array.isArray(policy.additionalWritableRoots) || policy.additionalWritableRoots.length)) {
      issues.push('sandbox-policy.additionalWritableRoots 必须为空或未设置。');
    }
  }
  if (confirmed.has('approval') && confirmed.get('approval').config?.policy !== 'never') issues.push('approval.policy 必须为 never。');
  if (confirmed.has('tool-fs')) {
    const fsTools = confirmed.get('tool-fs').config;
    for (const [key, expected] of Object.entries({ read: true, readImage: true, write: !readonly, edit: !readonly, applyPatch: !readonly })) {
      if (fsTools?.[key] !== expected) issues.push(`tool-fs.${key} 必须为 ${expected}。`);
    }
  }
  const scopes = entries.filter(row => row.id === 'maison-managed-read-scope');
  const runner = entries.filter(row => row.id === 'headless-runner' || row.name === native + 'headless');
  const module = dshManagedReadScopeModule();
  const skills = entries.filter(row => row.id === 'skill-filesystem' || row.name === native + 'skill-filesystem');
  if (scopes.length !== 1 || scopes[0].name !== module) issues.push(`maison-managed-read-scope 必须唯一并使用发布件内读取守卫；实际活动项：${scopes.map(dshEntryIdentity).join('；') || '无'}。`);
  if (runner.length !== 1 || runner[0].name !== native + 'headless') issues.push(`headless-runner 必须唯一并使用原生 headless 组件；实际活动项：${runner.map(dshEntryIdentity).join('；') || '无'}。`);
  else if (JSON.stringify(runner[0].inject) !== '["headlessStartup","maisonManagedReadScope"]') issues.push('headless-runner.inject 必须绑定 headlessStartup 与 maisonManagedReadScope。');
  if (skills.length > 1 || skills.some(row => row.id !== 'skill-filesystem' || row.name !== native + 'skill-filesystem'
    || row.config?.includeDefaultRoots !== false || row.config?.bundledSkillDir !== undefined
    || JSON.stringify(row.config?.customSkillDirs) !== '[".dsh/skills",".agents/skills"]')
    || entries.some(row => row.name === native + 'upstream-skills')) {
    issues.push(`skill-filesystem 来源须仅为本项目 .dsh/skills、.agents/skills，禁止默认根、bundledSkillDir 与 upstream-skills；相关活动项：${[...skills, ...entries.filter(row => row.name === native + 'upstream-skills')].map(dshEntryIdentity).join('；') || '无'}。`);
  }
  const unapproved = entries.filter(row => {
    if (row === scopes[0]) return false;
    if (row.group && Array.isArray(row.config) && row.name === undefined) return false;
    if (row.name === '@deepseek-ai/cordis-plugin-timer') return false;
    if (typeof row.name !== 'string' || !row.name.startsWith(native)) return true;
    const plugin = row.name.slice(native.length);
    if (DSH_READONLY_ACTION_PLUGINS.test(row.name)
      || /^(?:hmr|mcp-|exec-host|fs-exec-host|agent-preset$|agent-preset\/|workflow-|ptc-|terminal-|computer-use|cua-|app-cast|subagent-(?!spawn-in-process$|fork-in-process$))/u.test(plugin)) return true;
    return plugin.startsWith('tool-') && !DSH_MANAGED_NATIVE_TOOLS.has(plugin);
  });
  for (const row of unapproved) {
    const id = safeDshEntryIdentifier(row.id), name = safeDshEntryIdentifier(row.name, true);
    const settings = row.name === native + 'tool-subagent/model-selection-settings';
    const action = typeof row.name === 'string' && DSH_READONLY_ACTION_PLUGINS.test(row.name);
    const matches = typeof row.id === 'string' && row.id ? allEntries.filter(entry => entry.id === row.id) : [];
    const requiredIdentity = Object.prototype.hasOwnProperty.call(required, row.id)
      || Object.values(required).some(plugin => row.name === native + plugin)
      || scopes.includes(row) || runner.includes(row) || skills.includes(row)
      || row.id === 'subagent-model-selection-settings' && !settings;
    const category = settings ? '子代理模型选择，受管子会话须继承本次冻结模型'
      : action ? '禁止的原生动作入口' : '本角色许可范围之外的原生或外部组件';
    let remedy = '请核实本地组件用途及来源，恢复已签角色的许可组合或反馈 Maison。';
    if (matches.length > 1) remedy = '同一 ID 有多份 entry，请核对 headless、home 和前台来源的重复插入及实际活动项，解除冲突。';
    else if (settings && id !== 'subagent-model-selection-settings') remedy = '请核对其引用及能否恢复为标准 ID subagent-model-selection-settings；确认无 ID 冲突、普通模型选择能力不受损后，经宿主授权纠正，或反馈 Maison 适配实际已知项。';
    if (id && name && matches.length === 1 && !requiredIdentity && (settings || action)) {
      remedy += '\n以下精确覆盖仅供本地核实或反馈 Maison；如已有适用的本次受管专用覆盖入口，可经授权使用该入口：\n'
        + YAML.stringify([{ id, name, disabled: true }]).trimEnd();
    }
    issues.push(`未获准的活动组件 ${dshEntryIdentity(row)}：${category}。${remedy}`);
  }
  for (const row of entries.filter(row => row.name === native + 'tool-subagent')) {
    const provider = row.config?.provider;
    const conditions: string[] = [];
    if (!['spawn', 'fork'].includes(provider)) conditions.push('provider 必须为 spawn 或 fork');
    else if (entries.filter(entry => entry.name === `${native}subagent-${provider}-in-process`
      && entry.config?.providerName === provider).length !== 1) conditions.push(`provider=${provider} 必须有唯一匹配的原生 subagent-${provider}-in-process`);
    for (const key of ['agentOptions', 'agentPreset', 'allowedAgentPresets']) {
      if (row.config?.[key] !== undefined) conditions.push(`${key} 必须未设置`);
    }
    for (const key of ['modelSelection', 'modelDiscovery']) {
      if (![undefined, false].includes(row.config?.[key])) conditions.push(`${key} 必须为 false 或未设置`);
    }
    if (conditions.length) issues.push(`委派组件 ${dshEntryIdentity(row)}：${conditions.join('；')}。请恢复本角色的进程内委派及模型继承。`);
  }
  return issues.length ? dshManagedRefusal(readonly, `的最终有效配置不符：\n- ${issues.join('\n- ')}`) : undefined;
}

/** Final native composition, after authorization/resume transforms; never a credential precheck. */
export function verifyDshModelConfig(argv: string[], pin: AdapterModelPin, env: NodeJS.ProcessEnv, cwd: string, deadline = Infinity,
  readonlyInvocation = false, managedExecutionOnly = false): string | undefined {
  const role = readonlyInvocation ? 'verifier' : 'author';
  const mismatch = (reason: string, recovery: string) => managedExecutionOnly
    ? dshManagedRefusal(readonlyInvocation, `的${reason}。${recovery}`) : `${reason}。${recovery}`;
  let config: string;
  try {
    assertModelReplay(pin, cwd, env, deadline);
    // The first inner-app option ends the launcher's profile and patch arguments.
    const appArgs = argv.findIndex(arg => arg === '--json' || arg === '--session-id');
    const args = argv.slice(1, appArgs < 0 ? undefined : appArgs);
    config = readNativeModelMetadata(argv[0], [...args, '--dump-config'], env, cwd, deadline);
  } catch (error) {
    if (managedExecutionOnly) return dshManagedPreflightFailure(role, error);
    throw error;
  }
  try {
    const parsed = parseDshConfiguration(config);
    const entries = dshEntries(parsed, readonlyInvocation || managedExecutionOnly);
    const selection = mountedDshEntries(parsed).find(row => row.id === 'agent-default-model')?.config;
    const expected = { provider: pin.provider, model: pin.value, reasoningEffort: pin.reasoning_effort };
    const expr = (key: string) => `JSON.parse(process.env.MAISON_GOAL_MODEL_PIN).${key}`;
    const differentSelection = Object.entries(expected).filter(([key, value]) => {
      const configKey = key === 'model' ? 'value' : key === 'reasoningEffort' ? 'reasoning_effort' : key;
      return selection?.[key]?.__jsExpr !== expr(configKey) && selection?.[key] !== value;
    }).map(([key]) => key);
    if (differentSelection.length) return mismatch(`DSH 最终模型配置 ${managedExecutionOnly ? differentSelection.join('、') : differentSelection[0]} 与冻结绑定不同`, '请核对 agent-default-model 中的正式 provider/model 及推理设置，恢复与本次 pin 一致的绑定。');
    const source = dshSourceMetadata(pin);
    const final = dshDeclaredModel(parsed, pin);
    const routeRecovery = final.repeated ? '同一路由在 headless、home 或前台 profile 级有多处独立声明，请只保留一处。'
      : dshForegroundLayer(pin).split ? '同一 provider 行的新增与覆盖分写在 profile 级和 home 级，后台先加载 home 级，无法还原前台次序；请将该行完整写在同一级。'
        : '请核对原生 headless/home 级覆盖与前台 profile 的模型路由及输入声明，按原来源契约对齐。';
    if (final.problem) return mismatch(`后台最终配置${final.problem}，与前台生效来源不同`, routeRecovery);
    if (source.builtin && final.builtin && dshBuiltinRouteIdentity(pin, final.config, argv[0], env, cwd, deadline) !== pin.route_identity) {
      return mismatch('DSH 内置路由版本、endpoint 或 apiKeyEnv 与冻结身份不同', '请核对原生 CLI 精确版本与冻结路由。' + routeRecovery);
    }
    const different = !source.builtin !== !final.builtin ? '路由类型' : dshDeclarationDifference(source, final)
      ?? (!source.builtin && dshRouteIdentity(final.provider, final.model) !== pin.route_identity ? '路由声明' : undefined);
    if (different) return mismatch(`后台最终模型来源的 ${different} 与前台生效来源及冻结身份不同`, routeRecovery);
    if (managedExecutionOnly) return verifyDshManagedConfig(entries, dshEntries(parsed), cwd, readonlyInvocation);
    if (readonlyInvocation) return verifyDshReadonlyConfig(entries);
    if (entries.find(row => row.id === 'permission')?.config?.defaultPreset !== 'danger-full-access') return 'DSH 框架权限补丁未生效';
  } catch {
    return mismatch('DSH 最终配置无法与前台模型来源精确核对', '请核对最终 dump 的原生 entry list、准确 CLI 版本和冻结前台来源的可读性。');
  }
  return undefined;
}
