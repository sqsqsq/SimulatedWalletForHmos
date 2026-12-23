// AGENTS.md / CLAUDE.md 里由 Maison 维护的一段。段外是工程自己写的，任何更新都不动它。
import { createHash } from 'crypto';
import { assertNoUnreplacedPlaceholders, renderAgentsTemplate, type TemplateVars } from './template-renderer';

const digest = (text: string): string => createHash('sha256').update(text).digest('hex');
const entryLf = (body: string) => body.replace(/\r\n/g, '\n');

// --------------------------------------------------------------------------
// 随插件安装、停用单独更新的小段
// --------------------------------------------------------------------------

export const ENTRY_SECTIONS = ['EXTENSION_SKILL_SECTION', 'COMPONENT_DESIGN_KNOWLEDGE'] as const;
type EntrySection = (typeof ENTRY_SECTIONS)[number];
export type EntrySections = Record<EntrySection, string>;

function entryStart(key: EntrySection): string {
  return `<!-- agent-maison:instance-extension:${key} `;
}

function entryEnd(key: EntrySection): string {
  return `<!-- /agent-maison:instance-extension:${key} -->`;
}

function markedEntry(key: EntrySection, body: string, eol = '\n'): string {
  const lf = entryLf(body);
  return `${entryStart(key)}${digest(lf)} -->\n${lf}\n${entryEnd(key)}`.replace(/\n/g, eol);
}

/** undefined = 这一小段被手工改过或标记不完整，保留原样。 */
export function entryWithSection(current: string, key: EntrySection, previous: string, body: string, checkoutCrlf: boolean): string | undefined {
  const prefix = entryStart(key);
  const suffix = entryEnd(key);
  const start = current.indexOf(prefix);
  if (start >= 0) {
    const headerEnd = current.indexOf('\n', start);
    if (headerEnd < 0) return undefined;
    const contentStart = headerEnd + 1;
    const end = current.indexOf('\n' + suffix, contentStart);
    if (end < 0) return undefined;
    const eol = current[headerEnd - 1] === '\r' ? '\r\n' : '\n';
    const footerEol = current[end - 1] === '\r' ? '\r\n' : '\n';
    const header = current.slice(start, contentStart - eol.length);
    const old = current.slice(contentStart, end + 1 - footerEol.length);
    const canonical = entryLf(old);
    const signed = (value: string) => header === `${prefix}${digest(value)} -->`;
    if (footerEol !== eol || old !== canonical.replace(/\n/g, eol) || (!signed(canonical) && !signed(old))) {
      return undefined;
    }
    if (canonical === entryLf(body)) return current;
    return current.slice(0, start) + markedEntry(key, body, eol) + current.slice(end + suffix.length + 1);
  }
  const eol = /\r?\n/.exec(current)?.[0] ?? '\n';
  const previousInFile = checkoutCrlf ? entryLf(previous).replace(/\n/g, '\r\n') : previous;
  const position = previousInFile ? current.indexOf(previousInFile) : -1;
  if (position >= 0 && position === current.lastIndexOf(previousInFile)) {
    return current.slice(0, position) + markedEntry(key, body, eol) + current.slice(position + previousInFile.length);
  }
  return body && (key === 'EXTENSION_SKILL_SECTION' || previous !== body)
    ? current + (current.endsWith('\n') ? eol : eol + eol) + markedEntry(key, body, eol) + eol
    : current;
}

// --------------------------------------------------------------------------
// 整段
// --------------------------------------------------------------------------

const OPEN = '<!-- agent-maison:entry ';
const CLOSE = '<!-- /agent-maison:entry -->';
/** 没有标记的旧文件靠这句辨认：早先版本整份生成，正文里都带着模板路径。 */
const GENERATED_BY = 'framework/templates/AGENTS.md.template';
const SECTION = /<!-- agent-maison:instance-extension:(\w+) [^\n]*-->\n[\s\S]*?\n<!-- \/agent-maison:instance-extension:\1 -->/g;
const SECTION_MARKS = /<!-- \/?agent-maison:instance-extension:[^\n]*-->\n?/g;

/** 小段会单独更新，不计入整段摘要。 */
const bodyDigest = (body: string): string => digest(entryLf(body).trim().replace(SECTION, '$1'));
/** 只用来判断“内容是不是同一份”：忽略小段标记和空行。 */
const bare = (text: string): string => entryLf(text).replace(SECTION_MARKS, '').replace(/\n\s*\n/g, '\n').trim();

export function renderEntry(template: string, vars: TemplateVars): string {
  const marked = { ...vars };
  for (const key of ENTRY_SECTIONS) marked[key] = markedEntry(key, (vars[key] ?? '').trim());
  // 工程按 autocrlf 检出时模板是 CRLF；换行由写入时的目标文件决定
  const body = entryLf(renderAgentsTemplate(template, marked)).trim();
  assertNoUnreplacedPlaceholders(body, 'agent entry');
  return `${OPEN}${bodyDigest(body)} -->\n${body}\n${CLOSE}\n`;
}

export type EntryMerge =
  | { effect: 'created' | 'updated' | 'unchanged'; content: string; replaced?: boolean }
  | { effect: 'conflict'; reason: string };

/**
 * 把新渲染的整段放进现有入口文件。
 * former：早先版本会生成的内容，用来认出“没人改过的旧文件”。overwrite：用户已同意用新版内容替换整份冲突文件。
 */
export function mergeEntry(current: string | undefined, rendered: string, options: { former?: () => string[]; overwrite?: boolean } = {}): EntryMerge {
  if (current === undefined) return { effect: 'created', content: rendered };
  let block = rendered.trimEnd();
  const put = (from: number, to: number, eol: string, replaced = false): EntryMerge => {
    const content = current.slice(0, from) + block.replace(/\n/g, eol) + current.slice(to);
    return { effect: content === current ? 'unchanged' : 'updated', content, ...(replaced ? { replaced } : {}) };
  };
  const everything = current.trimEnd().length;
  const fileEol = current.includes('\r\n') ? '\r\n' : '\n';

  const open = current.indexOf(OPEN);
  if (open >= 0) {
    const headerEnd = current.indexOf('\n', open);
    const close = headerEnd < 0 ? -1 : current.indexOf(CLOSE, headerEnd);
    if (close < 0) return options.overwrite ? put(0, everything, fileEol, true) : { effect: 'conflict', reason: 'Maison 受管段的结束标记不见了，分不清哪些是工程自己写的' };
    const span = [open, close + CLOSE.length] as const;
    const eol = current[headerEnd - 1] === '\r' ? '\r\n' : '\n';
    const body = current.slice(headerEnd + 1, close);
    const signed = current.slice(open, headerEnd).trim() === `${OPEN}${bodyDigest(body)} -->`;
    if (!signed && !block.startsWith(`${OPEN}${bodyDigest(body)} -->`)) {
      return options.overwrite ? put(...span, eol, true) : { effect: 'conflict', reason: 'Maison 受管段里有手工改动' };
    }
    for (const key of ENTRY_SECTIONS) {
      if (!body.includes(entryStart(key)) || entryWithSection(body, key, '', '', false) !== undefined) continue;
      const kept = [...entryLf(body).matchAll(SECTION)].find(match => match[1] === key)?.[0];
      if (!kept) return { effect: 'conflict', reason: `受管段里的 ${key} 标记不完整` };
      block = block.replace(SECTION, (section, name: string) => name === key ? kept : section);
    }
    return put(...span, eol);
  }

  if (!current.includes(GENERATED_BY)) {
    const content = `${current}${current.trim() ? (current.endsWith('\n') ? fileEol : fileEol + fileEol) : ''}${block.replace(/\n/g, fileEol)}${fileEol}`;
    return { effect: 'updated', content };
  }
  const plain = rendered.slice(rendered.indexOf('\n') + 1, rendered.indexOf(CLOSE));
  for (const known of [plain, ...(options.former?.() ?? [])]) {
    if (bare(current) === bare(known)) return put(0, everything, fileEol);
    const text = entryLf(known).trim().replace(/\n/g, fileEol);
    const at = current.indexOf(text);
    if (at >= 0) return put(at, at + text.length, fileEol);
  }
  return options.overwrite ? put(0, everything, fileEol, true)
    : { effect: 'conflict', reason: '这份文件由早先版本的 Maison 整份生成，内容又和已知模板都对不上，分不清是旧模板还是手工改动' };
}
