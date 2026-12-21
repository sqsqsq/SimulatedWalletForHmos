import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { asRecord } from './component-blueprint-model';
import { parseStoryReplyObject } from './story-publication-reply';
import { isInsideProjectRoot, realProjectPath, validateProjectRelativePath } from './project-relative-path';
import type { PhaseWriteDomain } from './repair-responsibility';
import type { ExtensionBinding, ExtensionStoryWritePath } from './types';

export interface StoryFile { path: string; sha256: string }
export interface StoryResource extends StoryFile { remote_name?: string }
export interface StoryEditorSource { resource: string; source: string; sha256: string }
export interface StoryReadyReply { document?: string; resources?: string[]; editor_sources?: { resource: string; source: string }[]; view_paths?: string[] }
export interface StoryDraft {
  basis: string;
  document: StoryFile;
  resources: StoryResource[];
  editor_sources: StoryEditorSource[];
  view_paths: string[];
  author_invocation?: string;
}

interface ScopedResource extends ExtensionStoryWritePath { path: string }
export interface StoryWriteScope {
  projectRoot: string;
  outputRoot: string;
  document: string;
  declarations: ScopedResource[];
  domains: PhaseWriteDomain[];
  sources: string[];
}

const relative = (root: string, file: string) => path.relative(root, file).replace(/\\/g, '/');
const hash = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex');
const ordered = (a: string, b: string) => a < b ? -1 : a > b ? 1 : 0;
const comparable = (value: string) => process.platform === 'win32' ? value.toLowerCase() : value;
const within = (file: string, dir: string) => comparable(file) === comparable(dir) || comparable(file).startsWith(comparable(dir) + '/');

function physicalPath(root: string, file: string): string {
  const safe = validateProjectRelativePath(root, file, '本单 Story 资源');
  const requested = path.resolve(root, safe);
  const actual = realProjectPath(root, safe, '本单 Story 资源');
  if (relative(requested, actual) !== '') throw new Error(`Story 资源不得经过重定向路径：${file}`);
  return actual;
}

function storyFiles(root: string, file: string, directory: boolean): StoryFile[] {
  const actual = physicalPath(root, file);
  const info = fs.lstatSync(actual, { throwIfNoEntry: false });
  if (!info) return [];
  if (directory) {
    if (!info.isDirectory() || info.isSymbolicLink()) throw new Error(`Story 专属资源目录无效：${file}`);
    const result: StoryFile[] = [];
    for (const name of fs.readdirSync(actual).sort(ordered)) {
      const child = `${file}/${name}`;
      const member = fs.lstatSync(path.resolve(root, child));
      result.push(...storyFiles(root, child, member.isDirectory() && !member.isSymbolicLink()));
    }
    return result;
  }
  if (!info.isFile() || info.nlink !== 1 || info.isSymbolicLink()) throw new Error(`Story 资源须为普通单链接文件：${file}`);
  return [{ path: file, sha256: hash(fs.readFileSync(actual)) }];
}

export function resolveStoryWriteScope(root: string, output: string, knowledge: ExtensionBinding, owner: string,
  sources: string[], excluded: string[], only: string[], protectedInputs: string[] = []): StoryWriteScope {
  const outputRoot = relative(root, output);
  const forbidden = ['blueprint', 'goal-runs', 'context', 'reports', 'sources', 'change-units', 'external-source', 'publication-author'];
  const qualify = (value: string, directory: boolean): string => {
    const rel = validateProjectRelativePath(output, value, '本单 Story 声明');
    const requested = path.resolve(output, rel);
    const local = relative(output, requested);
    const file = relative(root, requested);
    if (!local || !isInsideProjectRoot(output, requested) || forbidden.includes(local.split('/')[0].toLowerCase())
      || !directory && local.toLowerCase().endsWith('.receipt.json')) throw new Error(`本单 Story 资源越出专属业务位置：${value}`);
    const protectedPaths = [...sources, ...protectedInputs, ...excluded];
    if (protectedPaths.some(input => within(file, input) || directory && within(input, file))) {
      throw new Error(`本单 Story 声明与受保护输入或用户限制重叠：${value}`);
    }
    if (only.length && !only.some(input => within(file, input))) throw new Error(`本单 Story 声明超出用户明确写入范围：${value}`);
    // Check existing directory members before issuing a prefix, including redirects and hard links.
    storyFiles(root, file, directory);
    return file;
  };
  const document = qualify(knowledge.document!, false);
  if (!document.toLowerCase().endsWith('.md')) throw new Error('本单 Story 正文必须为独立 Markdown 文件。');
  const declarations = (knowledge.writePaths ?? []).map(value => ({ ...value, path: qualify(value.path, value.match === 'directory') }));
  const paths = [document, ...declarations.map(item => item.path)];
  if (paths.some((file, index) => paths.slice(index + 1).some(other => within(file, other) || within(other, file)))) {
    throw new Error('本单 Story 正文及资源写域不得重叠。');
  }
  const domains: PhaseWriteDomain[] = [
    { owner, kind: 'artifact', match: 'exact', path: document, source: '本单 Story 正文' },
    ...declarations.map(item => ({ owner, kind: 'artifact' as const, match: item.match === 'directory' ? 'prefix' as const : 'exact' as const,
      path: item.path, source: item.purpose })),
  ];
  return { projectRoot: root, outputRoot, document, declarations, domains, sources };
}

export function storyReadyReply(output: string | undefined): StoryReadyReply | undefined {
  try {
    const data = parseStoryReplyObject(output);
    if (data?.status !== 'ready') return undefined;
    if (data.findings !== undefined && (!Array.isArray(data.findings) || data.findings.length)) return undefined;
    if (data.document !== undefined && typeof data.document !== 'string') return undefined;
    for (const key of ['resources', 'view_paths'] as const) {
      if (data[key] !== undefined && (!Array.isArray(data[key]) || !data[key].every(value => typeof value === 'string'))) return undefined;
    }
    if (data.editor_sources !== undefined && (!Array.isArray(data.editor_sources) || !data.editor_sources.every(value => {
      const row = asRecord(value);
      return typeof row?.resource === 'string' && typeof row.source === 'string';
    }))) return undefined;
    return data as StoryReadyReply;
  } catch { return undefined; }
}

function storyReferences(text: string): { destination: string; image: boolean }[] {
  const prose = text.replace(/^ {0,3}(`{3,}|~{3,})[^\r\n]*(?:\r?\n|$)[\s\S]*?(?:^ {0,3}\1[`~]*[ \t]*$|(?![\s\S]))/gm, '')
    .replace(/`[^`\r\n]*`/g, '');
  const links: { destination: string; image: boolean }[] = [];
  const definitions = new Map<string, string>();
  for (const match of prose.matchAll(/^\s*\[([^\]]+)\]:\s*(?:<([^>]+)>|([^\s]+))/gm)) definitions.set(match[1].toLowerCase(), match[2] ?? match[3]);
  for (const match of prose.matchAll(/(!?)\[[^\]]*\]\(\s*(?:<([^>]+)>|([^\s)]+))(?:\s+[^)]*)?\)/g)) {
    links.push({ destination: match[2] ?? match[3], image: !!match[1] });
  }
  for (const match of prose.matchAll(/(!?)\[([^\]]+)\]\[([^\]]*)\]/g)) {
    const destination = definitions.get((match[3] || match[2]).toLowerCase());
    if (destination) links.push({ destination, image: !!match[1] });
  }
  for (const match of prose.matchAll(/<(img|a)\b[^>]*?\s(?:src|href)\s*=\s*["']([^"']+)["'][^>]*>/gi)) links.push({ destination: match[2], image: match[1].toLowerCase() === 'img' });
  return links;
}

function resolveStoryLink(root: string, document: string, destination: string): string | undefined {
  if (/^(?:https?:|data:|mailto:|#)/i.test(destination)) return undefined;
  const local = decodeURIComponent(destination.split(/[?#]/, 1)[0]);
  if (!local || path.isAbsolute(local) || /^[a-z]:/i.test(local)) throw new Error(`Story 引用不是本单相对资源：${destination}`);
  return relative(root, path.resolve(path.dirname(path.resolve(root, document)), local));
}

function disclosedFile(scope: StoryWriteScope, file: string, scratch?: string): StoryFile {
  if (!scope.domains.some(domain => domain.match === 'exact' ? comparable(file) === comparable(domain.path) : within(file, domain.path))
    && !(scratch && within(file, scratch))) throw new Error(`Story 交回位置超出本单授权：${file}`);
  const found = storyFiles(scope.projectRoot, file, false)[0];
  if (!found) throw new Error(`Story 交回文件缺失：${file}`);
  return found;
}

const readyPath = (root: string, file: string): string => relative(root, physicalPath(root, file));

export function collectStoryDraft(scope: StoryWriteScope, basis: string, ready: StoryReadyReply,
  invokeId?: string, scratch?: string): StoryDraft {
  const root = scope.projectRoot;
  if (ready.document !== undefined && comparable(readyPath(root, ready.document)) !== comparable(scope.document)) throw new Error('Story 交回的正文与本单声明不一致。');
  const document = storyFiles(root, scope.document, false)[0];
  if (!document) throw new Error('本单 Story 正文缺失。');
  const documentBytes = fs.readFileSync(path.resolve(root, document.path));
  const body = documentBytes.toString('utf8');
  if (!body.trim()) throw new Error('本单 Story 正文缺失。');
  if (hash(documentBytes) !== document.sha256) throw new Error('读取期间本单 Story 正文已变化。');
  const resources: StoryResource[] = [];
  const requiredEditorSources = new Set<string>();
  for (const declaration of scope.declarations) {
    const files = storyFiles(root, declaration.path, declaration.match === 'directory');
    if (!files.length && (declaration.required || declaration.delivery === 'archive' && declaration.match === 'exact')) {
      throw new Error(`本单必需 Story 资源缺失：${declaration.path}`);
    }
    if (declaration.delivery === 'production') continue;
    for (const file of files) {
      if (declaration.editor_source_required) requiredEditorSources.add(file.path);
      resources.push({ ...file, ...(declaration.delivery === 'archive' ? {
        remote_name: declaration.match === 'directory' ? relative(path.resolve(root, declaration.path), path.resolve(root, file.path)) : declaration.remote_name ?? path.posix.basename(file.path),
      } : {}) });
    }
  }
  resources.sort((a, b) => ordered(a.path, b.path));
  const names = resources.flatMap(resource => resource.remote_name ? [resource.remote_name] : []);
  if (new Set(names).size !== names.length) throw new Error('本单应传附件名称重复。');
  for (const file of ready.resources ?? []) {
    const normalized = readyPath(root, file);
    if (!resources.some(resource => comparable(resource.path) === comparable(normalized))) throw new Error(`Story 交回的资源不在当前正式成果声明中：${file}`);
  }
  for (const { destination, image } of storyReferences(body)) {
    const resolved = resolveStoryLink(root, document.path, destination);
    if (!resolved) continue;
    if (resolved === document.path || resources.some(resource => resource.path === resolved)) continue;
    if (!image && scope.sources.includes(resolved) && storyFiles(root, resolved, false).length) continue;
    throw new Error(`Story 正文引用的实际正式资源缺失或未经声明：${destination}`);
  }
  const editor_sources: StoryEditorSource[] = [];
  for (const relation of ready.editor_sources ?? []) {
    const resourcePath = readyPath(root, relation.resource);
    const resource = resources.find(candidate => comparable(candidate.path) === comparable(resourcePath));
    if (!resource || editor_sources.some(value => value.resource === resource.path)) {
      throw new Error(`Story 图义编辑源的成果关系无效：${relation.resource}`);
    }
    const [file, ...fragment] = relation.source.split('#');
    const sourceFile = readyPath(root, file);
    const source = disclosedFile(scope, sourceFile);
    const sourceBytes = fs.readFileSync(path.resolve(root, source.path));
    if (!sourceBytes.toString('utf8').trim() || hash(sourceBytes) !== source.sha256) throw new Error(`Story 编辑源无内容或核对期间已变化：${source.path}`);
    editor_sources.push({ resource: resource.path, source: sourceFile + (fragment.length ? '#' + fragment.join('#') : ''), sha256: source.sha256 });
  }
  const missingEditorSources = [...requiredEditorSources].filter(file => !editor_sources.some(relation => relation.resource === file));
  if (missingEditorSources.length) throw new Error(`本单已声明需要编辑源的成果缺少真实编辑源关系：${missingEditorSources.join('、')}`);
  editor_sources.sort((a, b) => ordered(a.resource, b.resource));
  const views = [...new Set((ready.view_paths ?? []).map(file => readyPath(root, file)))].sort(ordered);
  for (const file of views) disclosedFile(scope, file, scratch);
  const view_paths = views.filter(file => !scratch || !within(file, scratch));
  return { basis, document, resources, editor_sources, view_paths, ...(invokeId ? { author_invocation: invokeId } : {}) };
}

export function storyArchiveAttachments(draft: StoryDraft): { path: string; sha256: string; remote_name: string }[] {
  return draft.resources.flatMap(resource => resource.remote_name ? [{ path: resource.path, sha256: resource.sha256, remote_name: resource.remote_name }] : [])
    .sort((a, b) => ordered(a.remote_name, b.remote_name));
}

export function storyDraftFileIdentities(root: string, draft: StoryDraft): StoryFile[] {
  return [draft.document, ...draft.resources, ...draft.editor_sources.map(relation => ({ path: relation.source.split('#', 1)[0], sha256: relation.sha256 })),
    ...draft.view_paths.flatMap(file => storyFiles(root, file, false))];
}

export function storyRequiresArchiveReferenceEvidence(root: string, draft: StoryDraft): boolean {
  const contents = fs.readFileSync(path.resolve(root, draft.document.path));
  if (hash(contents) !== draft.document.sha256) throw new Error('归档前本单 Story 正文已变化。');
  return storyReferences(contents.toString('utf8')).some(({ destination }) => {
    const resolved = resolveStoryLink(root, draft.document.path, destination);
    return !!resolved && draft.resources.some(resource => comparable(resource.path) === comparable(resolved));
  });
}
