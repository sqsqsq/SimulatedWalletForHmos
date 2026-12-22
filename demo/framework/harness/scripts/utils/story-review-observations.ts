import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { realProjectPath } from './project-relative-path';
import { unquotedDesignText } from './request-intake';
import { resolveStoryLink, storyMarkdownFences, storyMarkdownProse, storyReferences, type StoryDraft, type StoryFile } from './story-publication-artifacts';
import type { PublicationFinding, PublicationObservation, PublicationVerdict } from './story-publication-review';
import type { StoryReviewAccess } from './story-review-access';

interface StoryDisplayEvidence extends StoryFile { association: 'object' | 'identified' | 'reported' }

export interface StoryReviewSubject {
  subject: string;
  kind: 'mermaid' | 'svg' | 'image';
  object: StoryFile;
  sourceEvidence: string[];
  displayEvidence: StoryDisplayEvidence[];
  displayRequired: boolean;
  requirements: string[];
  label?: string;
  line?: number;
}

export interface StoryReviewProjection {
  document: StoryFile;
  documentLines: number;
  subjects: StoryReviewSubject[];
  evidence: string[];
}

interface ProjectionOptions {
  userMessages: readonly { id: string; text: string }[];
  displayRequired?: boolean;
  ruleRefs?: readonly StoryFile[];
  sources?: readonly StoryFile[];
  originalSources?: readonly StoryFile[];
  views?: readonly StoryFile[];
  knowledgePath?: string;
}

interface Figure extends StoryReviewSubject {
  labels: string[];
  diagramType?: 'flow' | 'sequence' | 'state';
}

const samePath = (a: string, b: string) => process.platform === 'win32' ? a.toLowerCase() === b.toLowerCase() : a === b;
const filePart = (ref: string) => ref.split('#', 1)[0];
const fileName = (ref: string) => path.posix.basename(filePart(ref));
const stem = (ref: string) => path.posix.parse(ref).name.toLowerCase();
const lineAt = (body: string, index: number) => body.slice(0, index).split('\n').length;

function bytesFor(root: string, file: StoryFile): Buffer {
  const bytes = fs.readFileSync(realProjectPath(root, file.path, 'Story 当前独审原件'));
  if (createHash('sha256').update(bytes).digest('hex') !== file.sha256) throw new Error(`Story 独审原件实际版本已变化：${file.path}`);
  return bytes;
}

function figureKind(bytes: Buffer): 'svg' | 'image' | undefined {
  const prefix = bytes.toString('utf8', 0, Math.min(bytes.length, 4096));
  if (/^\s*(?:(?:<\?xml[^>]*\?>|<!--[\s\S]*?-->|<!DOCTYPE[^>]*>)\s*)*<svg\b/i.test(prefix)) return 'svg';
  if (bytes.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]))
    || bytes[0] === 255 && bytes[1] === 216 && bytes[2] === 255
    || /^GIF8[79]a/.test(prefix) || prefix.startsWith('RIFF') && bytes.toString('ascii', 8, 12) === 'WEBP') return 'image';
  return undefined;
}

function headingAt(prose: string, index: number): string | undefined {
  return [...prose.slice(0, index).matchAll(/^ {0,3}#{1,6}\s+(.+?)\s*#*\s*$/gm)].at(-1)?.[1]?.trim();
}

function diagramType(code: string): Figure['diagramType'] {
  if (/^\s*(?:%%[^\n]*\n\s*)*(?:flowchart|graph)\b/i.test(code)) return 'flow';
  if (/^\s*(?:%%[^\n]*\n\s*)*sequenceDiagram\b/i.test(code)) return 'sequence';
  if (/^\s*(?:%%[^\n]*\n\s*)*stateDiagram(?:-v2)?\b/i.test(code)) return 'state';
  return undefined;
}

function inlineFigures(body: string, document: StoryFile): Figure[] {
  const prose = storyMarkdownProse(body, true).replace(/<!--[\s\S]*?-->/g, span => span.replace(/[^\r\n]/g, ' '));
  const candidates: { index: number; kind: 'mermaid' | 'svg'; position: number; diagramType?: Figure['diagramType'] }[] = [];
  const mermaids = storyMarkdownFences(body).filter(fence => /^mermaid(?:\s|$)/i.test(fence.info) && fence.body.trim());
  mermaids.forEach((fence, index) => candidates.push({ index: fence.index, kind: 'mermaid', position: index + 1, diagramType: diagramType(fence.body) }));
  [...prose.matchAll(/<svg\b[^>]*>[\s\S]*?<\/svg\s*>/gi)].forEach((svg, index) => candidates.push({ index: svg.index!, kind: 'svg', position: index + 1 }));
  return candidates.sort((a, b) => a.index - b.index).map(candidate => {
    const subject = `${document.path}#${candidate.kind}-${candidate.position}`;
    const label = headingAt(prose, candidate.index);
    return { subject, kind: candidate.kind, object: document, sourceEvidence: [subject], displayEvidence: [], displayRequired: false,
      requirements: [], label, labels: label ? [label] : [], line: lineAt(body, candidate.index), diagramType: candidate.diagramType };
  });
}

function explicitTargets(clause: string, figures: Figure[]): Figure[] {
  const generic = /^(?:流程图|时序图|状态图|图|图示|图形|图表|配图|图片|Mermaid\s*图|SVG\s*图)$/i;
  const named = figures.filter(figure => [figure.subject, ...(figure.subject === figure.object.path ? [fileName(figure.subject)] : []),
    ...figure.labels.filter(label => /图|diagram|chart/i.test(label) && !generic.test(label))].some(name => name && clause.toLowerCase().includes(name.toLowerCase())));
  if (named.length) return named;
  const types: [RegExp, Figure['diagramType'], RegExp][] = [
    [/(?:^|[\s，、：:检看查对视验和与及]|所有|每张|本单|的)(?:流程图|flowchart)/i, 'flow', /流程图|flowchart/i],
    [/(?:^|[\s，、：:检看查对视验和与及]|所有|每张|本单|的)(?:时序图|sequence diagram)/i, 'sequence', /时序图|sequence diagram/i],
    [/(?:^|[\s，、：:检看查对视验和与及]|所有|每张|本单|的)(?:状态图|state diagram)/i, 'state', /状态图|state diagram/i],
  ];
  const selectedTypes = types.filter(([pattern]) => pattern.test(clause));
  if (selectedTypes.length) return figures.filter(figure => selectedTypes.some(([, kind, label]) => figure.diagramType === kind
    || figure.labels.some(value => label.test(value))));
  if (/Mermaid\s*(?:图|diagram|diagrams)/i.test(clause)) return figures.filter(figure => figure.kind === 'mermaid');
  if (/SVG\s*(?:图|diagram|diagrams)/i.test(clause)) return figures.filter(figure => figure.kind === 'svg');
  if (/(?:Story|文稿|正文|稿件)\s*(?:(?:中|里|内|的|所有|全部|各|每张|每幅)\s*)*(?:图示|配图|图形|图表|图片|图)(?![义意])/i.test(clause)
    || /(?:所有|全部|每张|每幅|本单)\s*(?:图示|配图|图形|图表|图片|图)(?![义意])/i.test(clause)
    || /(?:目检|目视(?:检查)?|查看|看|检查|核对|核验)\s*(?:这些|本次|本单)?\s*(?:图示|配图|图形|图表|图片|图)(?![义意])/i.test(clause)
    || /\b(?:Story(?:'s)?\s+(?:all\s+)?|all\s+|each\s+)(?:diagrams?|figures?|images?)\b/i.test(clause)) return figures;
  return [];
}

const visualAspects: [string, RegExp][] = [
  ['clipping', /裁切|裁剪|clipping|cropping/i], ['obstruction', /遮挡|重叠|overlap|occlusion/i],
  ['layout', /排版|布局|可读性|readability|layout/i], ['arrows', /箭头落点|arrowheads?/i],
  ['appearance', /视觉(?:呈现|还原|一致)|实际显示|画面呈现|visual (?:appearance|presentation)|rendered appearance/i],
];

function displayDirective(text: string) {
  const aspects = visualAspects.filter(([, pattern]) => pattern.test(text)).map(([kind]) => kind);
  const sourceOnly = /(?:只|仅)(?:需|要)?(?:核|检查|核对|确认)?(?:业务)?图义|(?:source|semantics) only/i.test(text);
  const negative = /(?:无需|不用|不必|不需要|不要求|取消|撤回|不要)\s*(?:(?:再|实际|额外|单独|做|进行|此前的|之前的|刚才的|上述)\s*)*(?:目检|目视|视觉|查看|看|检查|核对|核验|验证|显示|呈现)|(?:无需|不用|不必|不需要|不要求)\s*对[^，,。]{1,40}(?:目检|目视|视觉检查)|(?:do not|no need to)\s+(?:visually|inspect|view|check)/i.test(text);
  const action = /目检|目视|视觉(?:检查|核对|核验|复核|验收|还原)|visually (?:inspect|check|review)|visual inspection/i.test(text)
    || aspects.length > 0 && /看|查看|检查|核对|核验|验证|确认|inspect|check|review/i.test(text);
  return { aspects, sourceOnly, negative, action };
}

function unrelatedContext(text: string): boolean {
  return !/Story|文稿|稿件|正文/i.test(text) && /真机|应用(?:页面|界面)|页面|界面|\bUI\b|原型图|参考图|截图/i.test(text);
}

function requestedClauses(message: string, figures: Figure[]): string[] {
  const clauses: string[] = [];
  const shape = (text: string) => {
    const intent = displayDirective(text);
    return { instruction: intent.action || intent.sourceOnly || intent.negative,
      target: explicitTargets(text, figures).length > 0, aspect: intent.aspects.length > 0 };
  };
  for (const sentence of unquotedDesignText(message).split(/[。！？!?；;\r\n]+|(?=更正[：:]|改为[：:])/u)) {
    const [first, ...parts] = sentence.split(/[，,]/);
    let current = first;
    for (const part of parts) {
      const left = shape(current);
      const right = shape(part);
      // Join complementary object, action or aspect phrases. Independent clauses keep their own negation and modality.
      const continuation = !unrelatedContext(current) && !unrelatedContext(part) && (left.target && !left.instruction && right.instruction && !right.target
        || left.instruction && right.target && !right.instruction
        || left.target && left.instruction && right.aspect && !right.instruction && !right.target
        || !left.instruction && !left.target && right.instruction && /^(?:例如|比如|示例|样例|建议|最好|如果方便|有空|可选)\s*[：:]?\s*$/u.test(current.trim()));
      if (continuation) current += `，${part}`;
      else { clauses.push(current); current = part; }
    }
    clauses.push(current);
  }
  return clauses;
}

function userDisplayRequirements(figures: Figure[], messages: ProjectionOptions['userMessages']): Map<string, string[]> {
  const active = new Map(figures.map(figure => [figure.subject, new Map<string, string>()]));
  for (const message of messages) {
    for (const clause of requestedClauses(message.text, figures)) {
      const text = clause.trim();
      if (!text || /^(?:例如|比如|示例|样例)/u.test(text)) continue;
      if (unrelatedContext(text)) continue;
      if (/(?:建议|最好|可以|如果方便|有空|尽量|可选|optional|suggest)/i.test(text) && !/(?:必须|务必|要求|请|must|required)/i.test(text)) continue;
      const { aspects, sourceOnly, negative, action } = displayDirective(text);
      if (!action && !sourceOnly && !(negative && aspects.length)) continue;
      let subjects = explicitTargets(text, figures);
      const scoped = subjects.length > 0;
      // A direct correction such as “不用看裁切” can retract an earlier same-request visual requirement.
      if (!subjects.length && (negative || sourceOnly) && !/图|Mermaid|SVG/i.test(text.replace(/图义/g, ''))) {
        subjects = figures.filter(figure => active.get(figure.subject)!.size > 0);
      }
      for (const subject of subjects) {
        const requirements = active.get(subject.subject)!;
        if (negative || sourceOnly) {
          if (sourceOnly || !aspects.length) requirements.clear();
          else {
            for (const aspect of aspects) requirements.delete(aspect);
            if (!scoped) requirements.delete('display');
          }
        } else for (const aspect of aspects.length ? aspects : ['display']) requirements.set(aspect, `用户消息 ${message.id}：${text}`);
      }
    }
  }
  return new Map([...active].map(([subject, requirements]) => [subject, [...new Set(requirements.values())]]));
}

export function storyReviewProjection(root: string, draft: StoryDraft, options: ProjectionOptions): StoryReviewProjection {
  const body = bytesFor(root, draft.document).toString('utf8');
  const figures = inlineFigures(body, draft.document);
  const imageLinks = storyReferences(body).filter(link => link.image).map(link => ({ ...link,
    target: resolveStoryLink(root, draft.document.path, link.destination, true) }));
  for (const resource of draft.resources) {
    const kind = figureKind(bytesFor(root, resource));
    if (!kind) continue;
    const labels = imageLinks.filter(link => link.target && samePath(link.target, resource.path)).map(link => link.label).filter(Boolean);
    const relation = draft.editor_sources.find(source => samePath(source.resource, resource.path));
    figures.push({ subject: resource.path, kind, object: resource, sourceEvidence: [resource.path, ...(relation ? [relation.source] : [])],
      displayEvidence: [{ ...resource, association: 'object' }], displayRequired: false, requirements: [], labels: [...labels, fileName(resource.path)], label: labels[0] });
  }
  const originals = options.originalSources ?? options.sources ?? [];
  const views = (options.views ?? []).filter(view => !originals.some(file => samePath(filePart(file.path), view.path))
    && figureKind(bytesFor(root, view)) === 'image');
  const viewIdentity = (figure: Figure) => figure.subject === figure.object.path ? stem(figure.subject) : figure.subject.split('#', 2)[1];
  const user = userDisplayRequirements(figures, options.userMessages);
  for (const figure of figures) {
    const requirements = user.get(figure.subject) ?? [];
    if (options.displayRequired) requirements.push(`已采用规则明确要求实际显示：${options.ruleRefs?.map(ref => ref.path).join('、') || '本单成文规则'}`);
    if (figure.kind === 'image') requirements.push('最终交付本身为位图，实际图义需要核对该正式图。');
    figure.requirements = requirements;
    figure.displayRequired = requirements.length > 0;
    if (figure.kind !== 'image') {
      for (const view of views) {
        if (figure.displayEvidence.some(file => samePath(file.path, view.path))) continue;
        const named = figures.filter(candidate => viewIdentity(candidate) === stem(view.path));
        if (!named.length || named.includes(figure)) figure.displayEvidence.push({ ...view, association: named.length === 1 ? 'identified' : 'reported' });
      }
    }
  }
  const evidence = new Set([draft.document.path, ...figures.map(figure => figure.subject), ...draft.resources.map(file => file.path),
    ...draft.editor_sources.flatMap(source => [source.source, filePart(source.source)]), ...views.map(view => view.path),
    ...[...options.ruleRefs ?? [], ...options.sources ?? []].flatMap(file => [file.path, filePart(file.path)]),
    ...(options.knowledgePath ? [options.knowledgePath] : [])]);
  const subjects = figures.map(({ labels: _labels, diagramType: _diagramType, ...figure }) => figure);
  return { document: draft.document, documentLines: body.split('\n').length, subjects, evidence: [...evidence] };
}

function figureLocator(projection: StoryReviewProjection, ref: string): boolean {
  return samePath(filePart(ref), projection.document.path) && /^(?:mermaid|svg)-\d+$/i.test(ref.split('#', 2)[1] ?? '');
}

function knownRef(projection: StoryReviewProjection, ref: string): boolean {
  const file = filePart(ref);
  if (!projection.evidence.some(evidence => samePath(filePart(evidence), file))) return false;
  if (figureLocator(projection, ref)) return projection.subjects.some(subject => samePath(subject.subject, ref));
  if (samePath(file, projection.document.path)) {
    const lines = /^L(\d+)(?:-L?(\d+))?$/.exec(ref.split('#', 2)[1] ?? '');
    if (lines) return Number(lines[1]) >= 1 && Number(lines[2] ?? lines[1]) >= Number(lines[1])
      && Number(lines[2] ?? lines[1]) <= projection.documentLines;
  }
  return true;
}

function refersTo(evidence: string[], ref: string, projection: StoryReviewProjection): boolean {
  return evidence.some(candidate => samePath(filePart(candidate), filePart(ref))
    && (!figureLocator(projection, ref) || !figureLocator(projection, candidate) || samePath(candidate, ref)));
}

function displayAccess(subject: StoryReviewSubject, file: StoryDisplayEvidence, access?: StoryReviewAccess): 'native' | 'signed' | undefined {
  if (access?.capability === 'text-only') return undefined;
  const latest = access?.images.filter(image => samePath(image.path, file.path)).at(-1);
  if (latest) return latest.sha256 === file.sha256 && latest.read === 'success' ? 'native' : undefined;
  if (subject.kind === 'svg' && file.association === 'object') return undefined;
  if (access?.signedImages.some(image => samePath(image.path, file.path) && image.sha256 === file.sha256)) return 'signed';
  return undefined;
}

function concreteFinding(text: string): boolean {
  return !/^(?:(?:已(?:查看|观察|核对|检查|审读)|看过|已阅|正确|通过|无问题|满足|ok|pass|reviewed|looks good)[。.!！,，\s]*)+$/i.test(text.trim());
}

const normalizedFinding = (finding: string) => finding.replace(/[\s。.!！,，]/g, '').toLowerCase();

function actualDisplay(subject: StoryReviewSubject, observation: PublicationObservation, verdict: PublicationVerdict,
  projection: StoryReviewProjection, access?: StoryReviewAccess): boolean {
  return subject.displayEvidence.some(file => {
    if (!observation.evidence.some(ref => samePath(ref, file.path)) || !displayAccess(subject, file, access)) return false;
    if (file.association !== 'reported') return true;
    // For an unbound viewing file, repeated generic statements cannot establish different figures' correspondence.
    return !(verdict.observations ?? []).some(other => other.basis === 'display' && !samePath(other.subject, subject.subject)
      && projection.subjects.some(figure => samePath(figure.subject, other.subject)) && other.evidence.some(ref => samePath(ref, file.path))
      && normalizedFinding(other.finding) === normalizedFinding(observation.finding));
  });
}

function needsDisplay(subject: StoryReviewSubject, projection: StoryReviewProjection, access?: StoryReviewAccess): boolean {
  if (subject.displayRequired) return true;
  return subject.displayEvidence.some(file => {
    if (file.association === 'reported' && projection.subjects.filter(figure => figure.displayEvidence.some(candidate => samePath(candidate.path, file.path))).length > 1) return false;
    const available = displayAccess(subject, file, access);
    return available === 'native' || available === 'signed' && access?.capability === 'image';
  });
}

export function publicationReviewObservationIssues(projection: StoryReviewProjection, verdict: PublicationVerdict,
  access?: StoryReviewAccess): PublicationFinding[] {
  if (verdict.status !== 'ready') return [];
  const findings: PublicationFinding[] = [];
  if (verdict.invalid_observations) findings.push({ kind: 'missing_evidence', problem: '独立观察回报缺必要字段或结构不可核。',
    evidence: [projection.document.path], close_condition: '以 observations 数组交回每项 subject、basis、evidence、finding 的完整当前观察。' });
  const checked = new Map<string, Set<PublicationObservation['basis']>>();
  for (const observation of verdict.observations ?? []) {
    const subject = projection.subjects.find(figure => samePath(figure.subject, observation.subject));
    const invalidRefs = [...new Set([observation.subject, ...observation.evidence].filter(ref => !knownRef(projection, ref)))];
    const bodyStatement = !subject && samePath(filePart(observation.subject), projection.document.path) && observation.basis === 'source'
      && refersTo(observation.evidence, projection.document.path, projection);
    const related = subject && subject.sourceEvidence.every(ref => refersTo(observation.evidence, ref, projection));
    const valid = !invalidRefs.length && concreteFinding(observation.finding) && (bodyStatement || subject && related && (observation.basis === 'source'
      ? subject.kind !== 'image' : actualDisplay(subject, observation, verdict, projection, access)));
    if (valid) {
      if (subject) {
        const bases = checked.get(subject.subject) ?? new Set();
        bases.add(observation.basis);
        checked.set(subject.subject, bases);
      }
    } else {
      const detail = invalidRefs.length ? `无效引用：${invalidRefs.join('、')}` : `回报依据：${observation.evidence.join('、')}`;
      findings.push({ kind: 'missing_evidence', problem: `独立观察的对象或依据不可核实：${observation.subject} (${observation.basis})，${detail}`,
        evidence: [subject?.subject ?? projection.document.path], close_condition: '指向当前实际对象、获准同版原件与具体核对所见，修正无法支持该结论的依据。' });
    }
  }
  for (const subject of projection.subjects) {
    const bases = checked.get(subject.subject);
    const display = needsDisplay(subject, projection, access);
    if (bases?.has('display') || !display && bases?.has('source')) continue;
    findings.push({ kind: 'missing_evidence', problem: display ? `当前 Story 图缺必要实际显示观察：${subject.subject}`
      : `当前 Story 图缺图义观察：${subject.subject}`, evidence: [subject.subject],
      close_condition: display ? '取得并核对当前实际显示，交回该对象的具体所见及同版依据。' : '直接核当前最终表达的业务关系，交回该对象的具体结论及实际原件定位。' });
  }
  return findings;
}
