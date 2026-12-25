import { createRequire } from 'node:module';
import { randomUUID } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {
  atomicWriteJson, extensionRoot, sha256Hex, canonicalJson, resolveAuthorizedPath, enterpriseUnavailable, LEFTOVER_ENTERPRISE, relDisplay, sameTicket, sourceOf,
} from '../../../../hooks/shared/paths.mjs';
import { resolveProjectPaths } from '../../../../hooks/shared/feature-paths.mjs';
import { findRequests, findSameTarget, PLUGIN, readBlueprint, readDelivery, readExtension } from '../../../../hooks/shared/framework-access.mjs';
import { markdownLinks } from '../../../../hooks/shared/markdown-links.mjs';
import { checkSvgText } from './figures.mjs';
import {
  asScope, BODY, finishedThen, idOf, isComplete, isHash, itemsOf, linkGap, partState, readPublishHistory, recordFiles, replacedIn, scopeAfter, unregistered, versionOf, wasSent,
} from './publish-history.mjs';
import { describeStory, readStoryInputs } from './story-check.mjs';

const ARCHIVE_BINDING = 'story-archive-action';
const requireChannel = createRequire(import.meta.url);
const waiting = (reason, unlock_condition, extra = {}) => ({ status: 'waiting', reason, unlock_condition, ...extra });
const byName = (a, b) => (a.remote_name < b.remote_name ? -1 : a.remote_name > b.remote_name ? 1 : 0);

function channel(root, name) {
  const file = resolveAuthorizedPath(root, [root], path.join(extensionRoot(root), 'devops/adapters/scripts', `${name}.js`));
  const broken = (reason, why) => Object.assign(new Error(`渠道脚本 ${relDisplay(root, file)} ${why}。请先修复目标环境的对接脚本。已经发出过的，修好后按原操作核平台上的原件，不重发`), { reason });
  if (!fs.existsSync(file)) throw broken('adapter_missing', '不存在');
  try { return requireChannel(file); } catch (error) { throw broken('adapter_load_failed', `加载失败（${error?.message ?? error}）`); }
}

function isSafeRemoteName(name) {
  return typeof name === 'string' && Boolean(name.trim()) && name === name.trim() && !/[\\/:\0]/.test(name)
    && !['.', '..', 'review.md', BODY].includes(name) && path.basename(name) === name;
}

function computeSelectionSha256(locator, requestFile, document, attachments) {
  return sha256Hex(canonicalJson([
    locator, requestFile, { path: document.path, sha256: document.sha256 },
    attachments.map(a => ({ path: a.path, remote_name: a.remote_name, sha256: a.sha256 })).sort(byName),
  ]));
}

/** 渠道能力决定能写什么。只有原子创建时，只能在平台证实目标不存在时首次创建。 */
function writeAllowed(cap, scope, op) {
  if (cap?.conditional_write === true) return true;
  return cap?.atomic_create === true && op.kind === 'archive' && !op.resume && scope.target === 'absent';
}

/** 渠道记录可能在哪几处：这份稿所在目录、本单默认目录，和指向同一外部目标的各请求的输出目录。`rows` 是宿主里的这些请求。 */
export function historyRoots(root, locator, own, rows = findSameTarget(root, locator).data?.items ?? []) {
  const dirs = [own, resolveProjectPaths(root, locator).featureRoot, ...rows.map(r => r.output_root && path.join(root, r.output_root))].filter(d => d && fs.existsSync(d));
  return [...new Map(dirs.map(d => [fs.realpathSync(d).toLowerCase(), path.resolve(d)])).values()];
}

/** 各处的渠道记录，哪份读坏都抛错。 */
function histories(root, locator, own, rows) {
  const list = historyRoots(root, locator, own, rows).map(dir => ({ dir, ...readPublishHistory(dir, { feature: locator }) }));
  const replaced = replacedIn(list.flatMap(h => h.all));
  return list.map(h => ({ ...h, replaced, pending: h.pending.filter(op => !replaced.has(idOf(op))) }));
}

const pathOf = (root, dir, item) => (item.local_path_base === 'project_root' ? item.local_path : relDisplay(root, path.join(dir, item.local_path ?? item.backup?.path ?? item.remote_path)));

// ─── 平台现状与基线 ─────────────────────────────────────────────────────

const sameVersion = (a, b) => Boolean(a && b && a.revision === b.revision && a.sha256 === b.sha256);
const failureCode = error => error?.reason ?? (/^[a-z][a-z_]+$/.test(String(error?.code ?? '')) ? error.code : 'remote_unavailable');

/** 平台是不是还停在 `baseline` 说的那一版：版本号和内容都要对上。 */
const stillAt = (baseline, scope) => (baseline.kind === 'absent' ? scope.target === 'absent' : sameVersion(baseline, versionOf(scope)));

/** 各处记录里最后写成正文的那一次。 */
function lastWritten(list) {
  const at = op => Date.parse(op.items[BODY].readback.at ?? op.completed_at) || 0;
  return list.map(h => h.last_confirmed).filter(Boolean).sort((a, b) => at(a) - at(b)).at(-1) ?? null;
}

/** 上次整组读回的那一版；没有归档过就用原请求取材时的版本。没有整组读回或都没有时返回 `null`，不拿当前版本顶替。 */
function knownBaseline(list, external) {
  const last = lastWritten(list);
  if (last) {
    const done = isComplete(last) && last.composite_readback;
    return done ? { revision: done.revision, sha256: done.sha256, scope: scopeAfter(last), source: 'publish_history' } : null;
  }
  const base = external?.remote_baseline;
  return base?.kind === 'absent' || (String(base?.revision ?? '').trim() && isHash(base.sha256)) ? { ...base, source: 'request_baseline' } : null;
}

/** 哪几件变了。没有写前范围时说不出是哪件。 */
function changedNames(before, now) {
  if (!before) return '正文或附件';
  const a = new Map(before.attachments.map(x => [x.remote_name, x.sha256])), b = new Map(now.attachments.map(x => [x.remote_name, x.sha256]));
  return [...(before.document_sha256 !== now.document_sha256 ? ['正文'] : []), ...[...new Set([...a.keys(), ...b.keys()])].filter(n => a.get(n) !== b.get(n))].join('、') || '页面';
}

// ─── 写前核对 ───────────────────────────────────────────────────────

/** 一件还在不在，字节是不是清单那一版。返回 `[原因, 说明]`，没有问题返回 `null`。 */
function changedFile(root, file, kind = 'attachment') {
  const abs = resolveAuthorizedPath(root, [root], path.resolve(root, file.path));
  if (!fs.statSync(abs, { throwIfNoEntry: false })?.isFile()) return [`${kind}_missing`, `${file.path} 不在了`];
  return sha256Hex(fs.readFileSync(abs)) === file.sha256 ? null : [`${kind}_changed`, `${file.path} 已不是清单里的那一版`];
}

/** 上传后的正文是什么：本地链接换成平台上能打开的，附件路径按正文所在目录算。 */
const linkOf = (document, file) => path.posix.relative(path.posix.dirname(document.path), file.path);
const remoteDocument = ({ root, adapter, document, attachments }) => adapter.prepareRemoteDocument(
  fs.readFileSync(path.resolve(root, document.path), 'utf8'), attachments.map(a => ({ path: linkOf(document, a), remote_name: a.remote_name })));

/**
 * 本次应传的是哪几件说得清没有，手上的是不是对应的那一版：名称不重，用途齐，字节就是清单那一版，点名件和设计评审附件还与各自的原件相同。
 * 返回每一处 `[原因, 说明]`。写前核对用它，判断现在这一组送到没有也用它。只看件本身，渠道开没开、审没审不在这里。
 */
function setGaps({ root, document, attachments, uses, basis, subject_id }) {
  const names = new Set(), gaps = [];
  for (const { path: file, remote_name: name } of attachments) {
    if (!isSafeRemoteName(name)) gaps.push(['invalid_attachment_name', `远端附件名不能用：${name}`]);
    if (names.has(name)) gaps.push(['duplicate_attachment_name', `两件附件重名：${name}。请先定好各自的远端名称`]);
    names.add(name);
    if (uses.filter(u => u.path === file).length !== 1) gaps.push(['attachment_use_missing', `附件 ${file} 没有写明用途`]);
  }
  if (!gaps.length && uses.length !== attachments.length) gaps.push(['attachment_use_missing', '附件用途和附件清单对不上']);
  gaps.push(...[changedFile(root, document, 'document'), ...attachments.map(a => changedFile(root, a))].filter(Boolean));
  for (const { path: file, remote_name: name, sha256 } of attachments) {
    const { uses: roles = [], original } = uses.find(u => u.path === file) ?? {}, off = roles.includes('named') && original && changedFile(root, original);
    if (off || (roles.includes('named') && original?.sha256 !== sha256)) gaps.push(['named_copy_mismatch', `点名附件 ${file} 与用户给的原件不是同一份${off ? `：${off[1]}` : ''}`]);
    if (name === 'design-review.md') {
      const view = basis?.design?.review_sha256 ? null : readBlueprint(root, subject_id).data?.projection;
      if ((view ? view.status === 'valid' && view.sha256 : basis?.design?.review_sha256) !== sha256) gaps.push(['design_review_mismatch', '设计评审附件与正式设计的人读稿不是同一版']);
    }
  }
  return gaps;
}

/** 本次应传的每一件能不能传。返回 `[原因, 说明, 附带信息]`，没有问题返回 `null`。清单以外的旧件不看。 */
function contentGap(ctx, delivery) {
  const { root, document, attachments, references, needsEvidence } = ctx, home = path.posix.dirname(path.posix.dirname(document.path));
  const [unclear] = setGaps({ ...ctx, subject_id: delivery.subject_id });
  if (unclear) return unclear;

  if (!Array.isArray(references)) return ['references_unknown', '还不知道正文引用了哪些附件，核不了平台上的链接'];
  const stray = references.find(r => !attachments.some(a => a.remote_name === r.remote_name && a.sha256 === r.sha256));
  if (stray) return ['invalid_payload', `正文引用的 ${stray.remote_name} 不在应传附件里`];
  if (needsEvidence === false && references.length) return ['invalid_payload', '正文引用了附件，却写明不用核引用，两处互相矛盾'];

  const localDir = path.join(root, home, 'AR', 'figures', 'local');
  const locals = fs.existsSync(localDir) ? fs.readdirSync(localDir, { recursive: true }).map(n => path.join(localDir, String(n))).filter(f => fs.statSync(f).isFile()).map(f => sha256Hex(fs.readFileSync(f))) : [];
  const storyDir = path.posix.dirname(document.path);
  for (const { path: file, remote_name: name, sha256 } of attachments) {
    if (locals.includes(sha256)) return ['local_figure_disallowed', `${file} 是只供本地查看的图，不上传`];
    if (/\.svg$/i.test(name)) {
      const { problems } = checkSvgText(file, fs.readFileSync(path.resolve(root, file), 'utf8'), file.startsWith(`${storyDir}/`) ? storyDir : path.posix.dirname(file));
      if (problems.length) return ['attachment_unsafe', problems.join('；')];
    }
  }
  const { findings, references: links } = describeStory({ storyPath: document.path, editorSources: delivery.publication.editor_sources, ...readStoryInputs(root, { storyPath: document.path, outputRoot: home, extra: attachments, delivery }) });
  if (findings.length) return ['invalid_figure_sources', `正文引用或图源没过检查：${findings.map(f => f.problem).join('；')}`];
  const cited = new Set(links.filter(l => l.from.startsWith(`${document.path}#`)).map(l => l.to.split('#', 1)[0]));
  const off = attachments.filter(a => cited.has(a.path) !== references.some(r => r.remote_name === a.remote_name));
  if (off.length) return ['invalid_payload', `引用清单与正文对不上：${off.map(a => `${a.remote_name} ${cited.has(a.path) ? '正文引用了，清单里没有' : '清单里有，正文没有引用'}`).join('、')}`];
  const { unresolved, sha256: after } = remoteDocument(ctx);
  if (unresolved.length) return ['unresolved_links', `正文里有上传后打不开的本地链接：${unresolved.map(u => `第 ${u.line} 行 ${u.target}`).join('、')}`, { unresolved }];
  return !attachments.length && after !== document.sha256 ? ['body_transformed', '没有附件要传，渠道却改动了正文，上传后核不出是不是这一版'] : null;
}

/** 本单要求独审时，核的是不是这一版。义务不明就停，不替宿主认定。 */
function reviewGap(publication, documentSha) {
  const { required, current } = publication.review;
  if (required === null) return ['review_obligation_unknown', '本单是否要求独立审读还没核实'];
  return required && !(current && publication.document?.sha256 === documentSha) ? ['review_required', '本版未审，未上传。先完成这一版的独立审读'] : null;
}

/** 归档渠道现在有没有启用。关着时不写平台，只核旧结果不受影响。 */
function channelGap(root) {
  const installed = readExtension(root);
  if (installed.status !== 'ok') return ['host_state_unavailable', `不知道归档渠道启用没有（${installed.reason}）`];
  return installed.data.rows.some(r => r.bindingId === ARCHIVE_BINDING && r.state === 'scheduled') ? null
    : ['binding_unavailable', `归档渠道没有启用。用户同意后执行 extension.ts enable --ability devops --binding ${ARCHIVE_BINDING} 再上传`];
}

/**
 * 现在还能不能把这些件写到平台，一次列全，不联网。首写、续写和 `--status` 都用这一份：目标是企业系统单，渠道开着，
 * 收件由本插件交付且没有关联到别的外部单，依据没有缺口，传的是现在有效并按要求审过的那一版，每一件都还是清单里的原件。
 */
function sendGaps(ctx, got = readDelivery(ctx.root, ctx.request_file, ctx.subject_id)) {
  const { root, locator, document, managed = false } = ctx, origin = sourceOf(root, locator), gaps = [], add = gap => gap && gaps.push({ reason: gap[0], text: gap[1], ...gap[2] });
  if (origin.kind !== 'system') add(origin.kind === 'unknown' ? ['enterprise_unavailable', enterpriseUnavailable(origin.reason)] : ['invalid_external_locator', `${locator} 不是企业系统单，不能归档到需求系统。${origin.leftover ? LEFTOVER_ENTERPRISE : ''}`]);
  add(channelGap(root));
  if (got.status !== 'ok') { add(['host_state_unavailable', `原请求的状态没有读到（${got.reason}）`]); return gaps; }
  const delivery = got.data, p = delivery.publication, provider = p.plugin_id ?? (managed ? PLUGIN : null);
  if (provider !== PLUGIN) add(['publication_provider_mismatch', provider ? `这份正式稿由 ${provider} 交付，不能由本插件归档` : '宿主没有说明这份正式稿由哪个插件交付，不能凭外部来源推断']);
  if (delivery.locator && (!sameTicket(root, delivery.locator, locator) || delivery.plugin_id !== PLUGIN)) add(['request_target_mismatch', `原请求的外部单是 ${delivery.plugin_id} 的 ${delivery.locator}，不是本次目标 ${locator}`]);
  if (delivery.origin_gap) add(['origin_gap', `原请求依据有缺口（${delivery.origin_gap}）`]);
  const file = path.resolve(root, document.path), now = fs.existsSync(file) ? sha256Hex(fs.readFileSync(file)) : null, signed = p.document?.sha256 ?? null;
  const other = signed === document.sha256 && now === signed ? '' : `现稿 ${now ? now.slice(0, 12) : '不在了'}，未审或未收件。已收件的是 ${signed?.slice(0, 12) ?? '无'}。两版这次都没有上传`;
  const review = reviewGap(p, document.sha256);
  if (review) add([review[0], other ? `${review[1]}。${other}` : review[1]]);
  if (other || !p.local_current) add(['document_changed', other || `现稿不是现在有效的正式版本${p.reason ? `（${p.reason}）` : ''}`]);
  if (!gaps.length) add(contentGap(ctx, delivery));
  if (!gaps.length && ctx.resume) add(formalGap(ctx, p));
  return gaps;
}

/** 一组随传的件，以及每件的用途和点名原件。原件按位置和字节两样认，换成另一份同样内容的文件也算换了。 */
const rowsOf = (attachments, uses) => attachments.map((a) => {
  const use = uses.find(u => u.path === a.path);
  return { path: a.path, remote_name: a.remote_name, sha256: a.sha256, uses: [...(use?.uses ?? [])].sort(), purpose: use?.purpose ?? null, original: use?.original ? { path: use.original.path, sha256: use.original.sha256 } : null };
});

/** 这张请求现在正式随传的件。 */
const formalOf = p => rowsOf(p.attachments, p.attachment_uses);

/** 两组随传的件差在哪里，两头都比：撤下的、换版的、改了用途、远端名称或原件的、后来加进来的。`sent` 里的件不算后来加的；`filesOnly` 时只比件和版本。 */
function rowChanges(then, now, { sent = then, filesOnly = false } = {}) {
  const same = (a, b) => canonicalJson(a) === canonicalJson(b);
  return [...then.flatMap((was) => {
    const row = now.find(a => a.path === was.path);
    const told = !row ? '已不在正式附件里' : row.sha256 !== was.sha256 ? '换过版' : filesOnly || same(row, was) ? null : same(row.original, was.original) ? '用途或远端名称变了' : '对应的点名原件换了一份';
    return told ? [`${was.path} ${told}`] : [];
  }), ...now.filter(a => !sent.some(was => was.path === a.path)).map(a => `${a.path} 是后来加进正式附件的`)];
}

/** 随稿归档的两个目录，与 `manifest.yaml` 里 `delivery: archive` 的声明一致。正式资源里别处的是只在本地用的图。 */
const travels = (home, file) => ['AR/figures/publish/', 'AR/attachments/'].some(dir => file.startsWith(home === '.' ? dir : `${home}/${dir}`));

/**
 * 原操作的正式附件与现在的正式附件差在哪里。只为那一次临时点名的件不在正式清单里，由 `contentGap` 核原件。
 * 宿主还有待办时附件清单说的是原操作，不能证明现在，改看现稿的资源。它不带用途，所以只比件和版本。
 */
function formalChanges({ managed, document, attachments, uses, formal }, p) {
  if (!managed) return rowChanges(formal, formalOf(p));
  const home = path.posix.dirname(path.posix.dirname(document.path));
  return rowChanges(attachments.filter(a => uses.find(u => u.path === a.path).uses.some(role => role !== 'named')), p.resources.filter(r => travels(home, r.path)), { sent: attachments, filesOnly: true });
}

/** 一次归档是替哪张原请求做的。旧记录没写的返回 `null`。 */
const requestOf = op => op.request_file ?? op.payload?.request_file ?? null;

/** 同上，恢复看它撤回的是哪一次归档。 */
const ownerOf = (list, op) => requestOf(op) ?? requestOf(list.flatMap(h => h.all).find(a => a.kind === 'archive' && a.id === op.archive_id) ?? {});

/** 是不是两张不同的原请求。有一头不知道时不算，由调用处另外说明。 */
const otherRequest = (root, a, b) => Boolean(a && b && path.resolve(root, a) !== path.resolve(root, b));

/**
 * 登记的引用范围和证明要求，与这次要的差在哪里，空列表就是一样。证明要求提高和降低都算变，已经拿到更强的证明也不能代替登记。
 * 比的是请求自己要不要证明（`evidence_requested`）。`requires_reference_evidence` 是合计，还含渠道转换正文带来的，没单独记过又转换过正文的旧记录说不准，只看现在要的证明那次拿到没有。
 * `attachments` 以外的引用是后来稿子的，不比。旧记录没写的那一项不比。`asOp` 是核旧和补写：这次没说的照原操作登记的来。
 */
function proofGap(op, { attachments, references: given, needsEvidence }, asOp = false) {
  const { expected_references: was, composite_readback: done, items: { [BODY]: body } } = op, converted = (body.expected_remote_body_sha256 ?? body.local_sha256) !== body.local_sha256;
  const asked = op.evidence_requested ?? (converted ? undefined : op.requires_reference_evidence), references = given ?? (asOp ? was : null), needs = needsEvidence ?? (asOp ? asked : false);
  const names = rows => attachments.filter(a => rows.some(r => r.remote_name === a.remote_name && r.sha256 === a.sha256)).map(a => a.remote_name).sort().join('/');
  return [...(Array.isArray(was) && (!references || names(was) !== names(references)) ? [references ? '正文引用的附件变了' : '没有说明正文引用了哪些附件'] : []),
    ...(asked === undefined ? (needs && done && !done.reference_evidence ? ['现在要求证明正文里的链接能打开，那一次没有取得'] : [])
      : asked !== needs ? [`正文里的链接现在${needs ? '' : '不'}要求证明能打开，那一次登记的是${asked ? '' : '不'}要求`] : [])];
}

/**
 * 一次归档传的那一组，与现在选定的这一组差在哪里，空列表就是同一组。别的原请求做的归档不算这张请求的，内容相同也不算。正式附件两头比；当时只为那一次点名的件不成为以后的义务，这次点名的件要那一次传过同一份。
 * 受管归档没有临时点名，整份清单都是正式的。没写用途的旧记录只比有哪些件、各是哪一版、叫什么名。引用范围和证明要求也是登记的一部分，一起比。
 */
function groupChanges({ root, dir, op }, pick) {
  const { request_file, document, attachments, formal } = pick;
  const sent = itemsOf(op).filter(i => i !== op.items[BODY]).map(i => ({ path: pathOf(root, dir, i), remote_name: i.remote_path, sha256: i.local_sha256 }));
  const known = op.attachment_uses, then = op.formal ?? rowsOf(sent, known ?? []), now = known ? formal : rowsOf(formal, []);
  const by = requestOf(op);
  return [...(otherRequest(root, by, request_file) ? [`那次归档是原请求 ${by} 的，不是这张请求的`] : []), ...(op.items[BODY].local_sha256 === document.sha256 ? [] : ['正文换过版']), ...rowChanges(then, now),
    ...attachments.filter(a => !formal.some(f => f.path === a.path) && !sent.some(s => s.path === a.path && s.remote_name === a.remote_name && s.sha256 === a.sha256)).map(a => `${a.path} 是这次点名的，那一次没有传过这一份`), ...proofGap(op, pick)];
}

/** 本次记录目录自己的那一份。`historyRoots()` 总把它排在最前，目录还没建时没有，不拿别处的顶替。 */
const ownHistory = (list, dir) => (fs.existsSync(dir) ? list[0] : undefined);

/**
 * 平台上最后写成的那一次，是不是就是现在选定的这一组。返回差在哪里，空列表才是。`--status`、只核原操作和能不能沿用上一次归档都用它，不联网：
 * 现在的正文和应传附件说得清，这次点名的一条不少，实物就是对应的那一版；那一次整组核清，之后没有别的归档写过或正在写这张单；两组一样。
 */
function currentChanges(root, list, hit, pick) {
  if (pick.held) return [pick.held];
  if (!pick.formal) return ['现在的正式稿和应传附件没有读到，或还没有正式收件'];
  if (!hit || !isComplete(hit.op)) return ['还没有一次核清的归档'];
  if (list.some(h => h.pending.length)) return ['这张单还有一次归档没有核清'];
  if (lastWritten(list)?.id !== hit.op.id) return ['这张单后来又有一次归档或恢复'];
  return [...(pick.unnamed ?? []), ...groupChanges({ root, ...hit }, pick), ...setGaps({ root, ...pick }).map(([, text]) => text)];
}

/** 这次交来的用途、引用范围和证明要求，与原操作登记的差在哪里。角色、说明、点名原件、引用的件和证明要求都比，只换了依据引用不算。 */
function registeredGap(op, ctx) {
  const { attachments, uses, recoverOnly, resume } = ctx;
  return [...(op.attachment_uses ? rowChanges(rowsOf(attachments, op.attachment_uses), rowsOf(attachments, uses)) : []), ...proofGap(op, ctx, Boolean(recoverOnly || resume))];
}

/** 用途没变、只是换了依据引用的，把新依据补进原记录，旧的也留着。 */
function keepBasis(dir, op, uses) {
  const kept = op.attachment_uses?.map(u => ({ ...u, basis_refs: [...new Set([...(u.basis_refs ?? []), ...(uses.find(x => x.path === u.path)?.basis_refs ?? [])])] }));
  if (kept && canonicalJson(kept) !== canonicalJson(op.attachment_uses)) amendRecord(dir, 'archive', op.id, { attachment_uses: kept });
}

/** 续写只替原来那一组补完。正式附件变过，补完也不是现在这一组，要按现在的清单重新核对和授权。 */
function formalGap(ctx, p) {
  if (!ctx.managed && !ctx.formal) return ['formal_attachments_unknown', '原操作没有记下当时的正式附件清单，只能核，不能补'];
  const off = formalChanges(ctx, p);
  return off.length ? ['formal_attachments_changed', `原操作随传的件与现在的正式附件不同：${off.join('、')}。剩余的件不再补传，原操作仍可以核。要传现在这一组，按现在的清单重新核对后另行归档`] : null;
}

// ─── 核原操作、清同一目标的旧账、写入 ─────────────────────────────────────────

/** 这次操作以前就在平台现在这个确切版本上拿到过的引用证明。 */
const provenAt = (op, scope) => (sameVersion(op.composite_readback, versionOf(scope)) ? op.composite_readback.reference_evidence : undefined);

/**
 * 按平台现在的内容给这次操作定结论。`observed` 是这一轮刚读到的件，整组读不到时用它。引用了哪些件、要不要证明只看原操作记下的，不拿新版稿推断。
 * 说核清了就是 `isComplete()` 也认的那种核清，两处用同一个 `linkGap()`。
 */
function judge({ root, dir, managed = false }, op, scope, observed = {}, why = '') {
  const parts = Object.entries(op.items).map(([key, item]) => {
    const seen = scope ? (key === BODY ? scope.document_sha256 : scope.attachments.find(a => a.remote_name === item.remote_path)?.sha256 ?? null) : observed[key];
    return { path: pathOf(root, dir, item), state: partState(item, seen === undefined ? undefined : { sha256: seen }) };
  });
  const named = state => parts.filter(p => p.state === state).map(p => path.posix.basename(p.path)).join('、');
  const out = (reason, text) => waiting(reason, text, { remote_version: versionOf(scope), parts });
  const conflict = named('conflict'), unknown = named('unknown'), left = named('not_written'), expected = scopeAfter(op);
  if (!conflict && !unknown && !left) {
    if (!scope) return out('write_state_unknown', `每件都已写入并读回，整组还没核到${why}。恢复连接后只核原操作`);
    const evidence = scope.reference_evidence ?? provenAt(op, scope), gap = linkGap(managed ? { ...op, completed_at: null } : op, evidence);
    // 独立归档以前核清过的不重开，如实说明这次没核到什么。原请求要凭回执收口，不能省
    const kept = !evidence && !managed && isComplete(op) && (gap || !op.expected_references) ? { note: '这次操作当时已经办完，各件现在都还在。正文里的链接这次没有核' } : {};
    if (gap === 'unknown') return out('write_state_unknown', '每件都已写入。当时引用了哪些件没有记录，无法证明正文里的链接能打开，也不拿现在的稿推断。原请求记得引用范围的回原请求核；留有覆盖前备份的，可以由用户决定先恢复，再重新归档');
    if (gap && !kept.note) return out('write_state_unknown', `每件都已写入，正文里的附件链接没有核上：${(scope.reference_gaps ?? ['渠道没有给出证明']).join('；')}。拿到证明前只核原操作，不重发`);
    return { status: 'success', ...kept, parts, expected_document_sha256: scope.document_sha256, readback: { revision: scope.revision, sha256: scope.sha256, document: { sha256: scope.document_sha256 }, attachments: scope.attachments,
      ...(evidence ? { reference_evidence: evidence } : {}) } };
  }
  if (conflict || (scope && expected && expected.sha256 !== scope.sha256)) {
    return out('version_conflict', `${conflict || changedNames(expected, scope)} 在平台上被别人改过。请查看双方版本，由有权者决定保留哪一份。确需覆盖时，请确认的是 remote_version 这一版${unknown ? `。${unknown} 还没核清，先核清` : ''}`);
  }
  if (!unknown && parts.every(p => p.state === 'not_written')) return out('not_written', '这次一件都没有发出');
  return out('write_state_unknown', unknown ? `先只核原操作，查清 ${unknown} 是否已写入${why}${left ? `。核清前不补发 ${left}` : ''}` : `已写成的都已核上，还差 ${left}。获准补传后沿原操作只补这几件`);
}

/** 只改一次操作里的这几个字段，值为 `undefined` 的删掉。和渠道脚本用同一把短锁，拿到锁再读一遍，别的内容照原样留着。 */
function amendRecord(dir, kind, id, fields) {
  const home = path.join(dir, 'AR', 'story-src'), lock = path.join(home, 'publish.json.lock'), deadline = Date.now() + 5000;
  for (;;) {
    try { fs.closeSync(fs.openSync(lock, 'wx')); break; } catch (error) {
      if (error.code !== 'EEXIST') throw error;
      if (Date.now() > deadline) throw new Error(`归档记录正被占用：确认没有别的归档在跑，删掉 ${lock} 再重试`);
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 30);
    }
  }
  try {
    for (const file of recordFiles(dir)) {
      const record = JSON.parse(fs.readFileSync(file, 'utf8'));
      if (record[kind]?.id === id) atomicWriteJson(file, { ...record, [kind]: { ...record[kind], ...fields } }, { root: dir, allowedRoots: [home] });
    }
  } finally { fs.rmSync(lock, { force: true }); }
}

/**
 * 重新读平台，补记读回，再定结论。`sent` 是刚才那次发送交回的结果。平台写入为零。
 * 没登记引用范围又没办完的旧操作，先在它的记录里写明范围不知道（`expected_references: null`），再让渠道去核：这以后不论谁补写 `completed_at`、进程停在哪一步，都不会被当成当时办完的。
 */
async function conclude(ctx, kind, id, sent = {}) {
  const { root, dir, locator, adapter, references, needsEvidence = null } = ctx, find = () => readPublishHistory(dir, { feature: locator }).all.find(op => op.kind === kind && op.id === id);
  let before = find();
  if (!before) return { result: waiting(failureCode(sent.error), `${sent.error?.message ?? '找不到原操作的记录'}。没有上传`, { parts: ctx.none ?? [] }) };
  let scope, why = '';
  try {
    if (unregistered(before) ? !finishedThen(before) : before.expected_references === null && before.completed_at) {
      amendRecord(dir, kind, id, { expected_references: null, completed_at: undefined });
      before = find();
    }
    scope = asScope((await adapter.recoverOne(locator, kind, id, { featureRoot: dir, projectRoot: root, expected_references: references ?? null, requires_reference_evidence: needsEvidence })).scope);
  } catch (error) { why = `（这次没核成：${error.message}）`; }
  let op = find();
  const { error } = sent, broken = op.completed_at !== before.completed_at;
  if (broken) {
    amendRecord(dir, kind, id, { completed_at: before.completed_at, composite_readback: before.composite_readback });
    op = find();
  }
  let result = judge(ctx, op, scope, sent.observed, why);
  if (broken) {
    result = waiting(result.reason ?? 'write_state_unknown', `渠道脚本核 ${id} 时写了 completed_at。它只说明那次操作当时已经办完，补核不能补记。这个标记和这次的整组读回都已撤回，逐件读回还在。请先修复渠道脚本，再只核原操作${result.unlock_condition ? `。${result.unlock_condition}` : ''}`,
      { remote_version: versionOf(scope), parts: result.parts });
  }
  if (error && result.reason === 'not_written') Object.assign(result, { reason: error.code === 'conflict' ? 'version_conflict' : failureCode(error), unlock_condition: `${error.message}。没有上传` });
  else if (error?.code === 'resume_unsupported') Object.assign(result, { reason: error.code, unlock_condition: error.message });
  return { result: { ...result, archive_id: id }, op, scope };
}

/**
 * 同一目标还有别的待办没有。宿主待办和各输出根的渠道记录都查，查不全就停。
 * 核清了的补记读回；只剩冲突或没补完的，用户确认过平台现在这个确切版本才可以取代。
 * 每件都写成、只缺整组读回或引用证明的，覆盖确认和换稿都不能冲销，只能补核。撤回的正是这一次时例外：平台上是什么已经清楚。
 */
async function settleOthers(ctx, scope) {
  const { root, dir, locator, adapter, operationId = null, consent = null, managed = false, undoing = null } = ctx, stop = (reason, text, extra) => ({ stop: [reason, text, { remote_version: versionOf(scope), ...extra }] });
  const found = findSameTarget(root, locator);
  if (found.status !== 'ok') return stop('host_state_unavailable', `查不到这个目标还有没有别的归档待办（${found.reason}）`);
  const hosts = found.data.items.filter(row => (row.pending_operation_id || row.pending_unknown_reason) && (!operationId || row.pending_operation_id !== operationId));
  if (hosts.length && !managed) return stop('managed_archive_pending', `原请求 ${hosts[0].request_file} 还有一次归档没有核清，请回原请求处理`, { request_file: hosts[0].request_file });
  const read = () => histories(root, locator, dir, found.data.items);
  let list;
  try { list = read(); } catch (error) { return stop('write_state_unknown', `${error.message}。先修好这份记录`); }
  const open = list.flatMap(h => h.pending.filter(op => idOf(op) !== operationId).map(op => [h.dir, op])), supersedes = [];
  for (const row of hosts) {
    const id = row.pending_operation_id, [hit, at] = list.flatMap(h => h.all.filter(op => op.operation_id === id).map(op => [op, h.dir])).find(([op]) => op.status !== 'not_written') ?? [];
    if (list.some(h => h.replaced.has(id)) || (hit && (open.some(([, op]) => op === hit) || isComplete(hit)))) continue;
    if (!hit) return stop('write_state_unknown', `原请求 ${row.request_file} 还有一次外写没有核清${row.pending_unknown_reason ? `（${row.pending_unknown_reason}）` : ''}，请先回那张请求核实`, { request_file: row.request_file });
    open.push([at, hit]);
  }
  for (const [at, op] of open) {
    const { result, op: now, scope: seen } = await conclude({ ...ctx, dir: at, references: null, needsEvidence: null }, op.kind, op.id);
    const states = new Set(result.parts.map(p => p.state)), landed = states.size === 1 && states.has('confirmed'), undo = landed && op.id === undoing;
    if (landed && isComplete(now)) continue;
    const owner = ownerOf(list, op), old = { pending_operation: { archive_id: op.id, operation_id: op.operation_id ?? null, kind: op.kind, request_file: owner, output_root: relDisplay(root, at), parts: result.parts } };
    const reason = states.has('conflict') || result.reason === 'version_conflict' ? 'version_conflict' : 'write_state_unknown';
    if (!undo && (states.has('unknown') || landed || !sameVersion(consent, versionOf(seen)))) {
      return stop(reason, `这个目标上的旧操作 ${op.id} 还没了结：${result.unlock_condition}${otherRequest(root, owner, ctx.request_file) ? `。它是原请求 ${owner} 的，要回那张请求核实和补完，这张请求的许可不能替它补` : ''}`, old);
    }
    supersedes.push({ output_root: relDisplay(root, at), operation_id: idOf(op), confirmed_version: versionOf(seen), confirmed_by: undo ? 'restore' : consent.user_ref ?? 'confirm-remote' });
  }
  return { list: open.length ? read() : list, supersedes };
}

/** 首写。每个停下的地方都在发送之前，回件列出每一件都没有写。 */
async function sendFirst(ctx) {
  const { root, dir, locator, adapter, document, attachments, uses, references, identity, consent } = ctx, prepared = remoteDocument(ctx);
  const proof = Boolean(ctx.needsEvidence || references.length || prepared.sha256 !== document.sha256);
  const stop = (reason, text, extra = {}) => ({ ...waiting(reason, `${text}。没有上传`, extra), parts: ctx.none });
  let scope;
  try { scope = asScope(await adapter.readRemoteScope(locator, { expected_references: references, requires_reference_evidence: proof })); } catch (error) { return stop(failureCode(error), `没读到平台现状：${error.message}`); }
  const remote_version = versionOf(scope);
  if (!writeAllowed(adapter.capabilities, scope, { kind: 'archive' })) return stop('conditional_write_unavailable', '渠道不能保证只在平台仍是已核的那一版时才写入，会盖掉别人的修改', { remote_version });
  const others = await settleOthers(ctx, scope);
  if (others.stop) return stop(...others.stop);

  // 覆盖许可只对用户看过的那一个确切版本有效。没有许可时只认取件或上次读回的基线
  const known = knownBaseline(others.list, ctx.external), { baseline = known } = ctx;
  if (consent) {
    if (!sameVersion(consent, remote_version)) return stop('version_conflict', '平台现在的版本与你确认的不是同一版，请重新核对', { remote_version });
  } else if (baseline ? !stillAt(baseline, scope) : scope.document_sha256 !== null || scope.attachments.length) {
    if (!baseline) return stop('baseline_unknown', '平台上已有内容，这里没有可核的旧版本记录。请核对 remote_version 这一版，确认覆盖后带 --confirm-remote 和 --selection-sha256 再上传', { remote_version });
    return stop('version_conflict', `平台上的${changedNames(known && known.sha256 === baseline.sha256 ? known.scope : null, scope)}已经变了。请核对 remote_version 这一版，由有权者决定是否覆盖`, { remote_version });
  }

  const wanted = [{ remote_name: BODY, sha256: prepared.sha256 }, ...attachments], remoteHas = (a, s) => (a.remote_name === BODY ? s.document_sha256 : s.attachments.find(x => x.remote_name === a.remote_name)?.sha256) === a.sha256;
  // 这里最后一次归档就是这张请求的现在这一组，平台也还停在它写成的那一版：沿用它，不重发。更早的、别的请求的都不沿用，照常另记一次，状态才说得准；渠道看到字节一致同样不发。
  // 受管动作换了编号也另记：宿主以后按这个编号来核，要查得到
  const own = ownHistory(others.list, dir), prior = own?.last_confirmed, pick = { formal: rowsOf(attachments, uses), ...ctx };
  if (prior?.kind === 'archive' && (!ctx.managed || prior.operation_id === ctx.operationId) && sameVersion(prior.composite_readback, remote_version) && wanted.every(a => remoteHas(a, scope)) && !currentChanges(root, others.list, { dir: own.dir, op: prior }, pick).length && !registeredGap(prior, ctx).length) {
    keepBasis(own.dir, prior, uses);
    return { ...judge(ctx, { ...prior, expected_references: references, requires_reference_evidence: proof, items: {} }, scope), parts: wanted.map((a, i) => ({ path: i ? a.path : document.path, state: 'confirmed' })), archive_id: prior.id, reused: true };
  }

  const before = new Map(scope.attachments.map(a => [a.remote_name, a.sha256]));
  const item = (file, remote_path, expected) => ({ local_path: file.path, local_path_base: 'project_root', local_sha256: file.sha256, remote_path, expected_remote_sha256: expected ?? null });
  const operation = {
    ...identity, expected_references: references, requires_reference_evidence: proof, evidence_requested: Boolean(ctx.needsEvidence), attachment_uses: uses, ...(ctx.formal ? { formal: ctx.formal } : {}), ...(consent ? { overwrite_confirmation: consent } : {}), ...(others.supersedes.length ? { supersedes: others.supersedes } : {}),
    baseline_scope: { target: scope.target, revision: scope.revision ?? null, document_sha256: scope.document_sha256, attachments: scope.attachments },
    items: { [BODY]: { ...item(document, 'design.md', scope.document_sha256), expected_remote_body_sha256: prepared.sha256 },
      ...Object.fromEntries([...attachments].sort(byName).map(a => [a.remote_name, { ...item(a, a.remote_name, before.get(a.remote_name)), link: linkOf(document, a) }])) },
  };
  return (await conclude(ctx, 'archive', identity.id, await deliver(ctx, () => adapter.archiveOne(locator, operation, { featureRoot: dir, projectRoot: root })))).result;
}

/** 渠道抛错时不知道写没写，交给随后的核对去认。 */
async function deliver(ctx, send) {
  if (ctx.run) ctx.run.state = 'unknown';
  try { return await send(); } catch (error) { return { error: { code: 'channel_failed', reason: error.reason, message: error.message }, observed: {} }; }
}

/** 本地已有这次操作：先认账。一件没发过又不是只核或补写时返回 `null`，照常首写。 */
async function continueOwn(ctx, op) {
  const { root, dir, locator, adapter, recoverOnly, resume } = ctx;
  if (!itemsOf(op).some(wasSent)) return recoverOnly || resume ? { ...waiting('not_written', '这次一件都没有发出。重新核委托、版本和覆盖许可后再上传', { parts: ctx.none }), archive_id: op.id } : null;
  const { result, op: now, scope } = await conclude(ctx, 'archive', op.id);
  if (!resume || result.reason !== 'write_state_unknown' || result.parts.some(p => p.state === 'unknown')) return result;
  const left = result.parts.filter(p => p.state === 'not_written').map(p => p.path), stay = (unlock_condition, reason = result.reason, extra = {}) => ({ ...result, reason, unlock_condition, ...extra });
  if (!left.length || canonicalJson([...resume.paths].sort()) !== canonicalJson([...left].sort())) return left.length ? stay(`补写的件要恰好是还没发的这几件：${left.join('、')}`) : result;
  if (!now.baseline_scope) return stay('原操作没有记录写入前的范围，解释不了平台现在的样子，只能核，不能补');
  if (!sameVersion(resume.baseline, result.remote_version)) return stay('平台现在已经不是给出的那个版本，内容仍都是本次写的。换用 remote_version 重新发起补写');
  if (!writeAllowed(adapter.capabilities, scope, { kind: 'archive', resume: true })) return stay('渠道不能按期望版本写，补写可能盖掉别人的修改。剩余的件保留', 'conditional_write_unavailable');
  // 补的是原操作：选择、用途、引用和证明要求都用它当时记下的，再核这些件现在还该不该传、能不能写
  const changed = ctx.managed ? registeredGap(now, ctx) : [];
  if (changed.length) return stay(`${changed.join('、')}。补写只补原操作登记的那一份，不能混进新的用途。剩余的件不再补传，原操作仍可以核。没有补写`, 'formal_attachments_changed');
  const [gap] = sendGaps({ ...ctx, formal: now.formal, uses: now.attachment_uses ?? ctx.uses, references: now.expected_references ?? ctx.references, needsEvidence: now.requires_reference_evidence ?? ctx.needsEvidence });
  if (gap) return stay(`${gap.text}。没有补写`, gap.reason);
  const others = await settleOthers(ctx, scope);
  if (others.stop) return stay(others.stop[1], others.stop[0], others.stop[2]);
  return (await conclude(ctx, 'archive', op.id, await deliver(ctx, () => adapter.archiveOne(locator, now, { featureRoot: dir, projectRoot: root, resume_paths: resume.paths, resume_baseline: resume.baseline })))).result;
}

// ─── 受管入口 ──────────────────────────────────────────────────────

const isVersion = v => Boolean(typeof v?.revision === 'string' && v.revision.trim() && isHash(v.sha256));

function payloadProblem({ locator, subject_id, request_file, basis, document, attachments, baseline }, { project_root, output_root, receipt_path, recover_only, resume_paths, resume_baseline, overwrite_confirmation: consent = null }) {
  const text = v => typeof v === 'string' && Boolean(v.trim()), file = f => Boolean(f && text(f.path) && isHash(f.sha256));
  if (![locator, subject_id, request_file, project_root, output_root, receipt_path].every(text)) return '缺目标、主体、请求、工程根、输出根或回执位置';
  if (typeof recover_only !== 'boolean') return '没有写明是否只核原操作';
  if (!['trivial', 'compact', 'full', 'sources'].includes(basis?.kind) || !isHash(basis.sha256)) return '设计依据不完整';
  if (!file(document) || !Array.isArray(attachments) || !attachments.every(file)) return '正文或附件缺路径或摘要';
  if (!isVersion(baseline) && canonicalJson(baseline ?? null) !== '{"kind":"absent"}') return '没有写明平台上现在应当是哪一版。不知道不等于没有内容';
  if (consent !== null && !(isVersion(consent) && text(consent.user_ref))) return '覆盖确认要写明平台的确切版本和用户许可的定位';
  if (consent !== null && !sameVersion(consent, baseline)) return '覆盖确认的版本与载荷写明的基线不是同一版';
  if ((resume_paths === undefined) !== (resume_baseline === undefined) || (resume_paths !== undefined && (recover_only || !Array.isArray(resume_paths) || !resume_paths.length || !isVersion(resume_baseline)))) return '补写要同时给出剩余的件和平台确切版本，且不能与只核原操作并用';
  return null;
}

/** 回执写在宿主给的位置。那里已经有一份就只核对，不改写：同一编号的另一次登记由宿主另给位置。 */
function writeOrVerifyReceipt(file, actual) {
  if (!fs.existsSync(file)) { atomicWriteJson(file, actual); return true; }
  try { return canonicalJson(JSON.parse(fs.readFileSync(file, 'utf8'))) === canonicalJson(actual); } catch { return false; }
}

/** 发送前就停下的受管操作留一条“没有发出”的记录，宿主再来核时才说得清。 */
function recordUnsent(dir, payload, operation_id) {
  const file = path.join(dir, 'AR', 'story-src', 'publish-history', `unsent-${operation_id}.json`);
  if (fs.existsSync(file)) return;
  fs.mkdirSync(path.dirname(resolveAuthorizedPath(dir, [dir], file)), { recursive: true });
  fs.writeFileSync(file, `${JSON.stringify({ schema: 1, feature: payload.locator, archive: { id: `unsent-${operation_id}`, operation_id, payload, status: 'not_written', items: {} } })}\n`, { flag: 'wx' });
}

/**
 * 宿主归档动作：只按输入办。新的一次办理、只核原操作、补写是三件事，不自己接着往下做。
 * 操作编号只由七个载荷字段算出，不含用途。原操作办完以后获准换了用途，编号可以不变，这时另记一次：编号后加序号，平台字节一致就不重发，
 * 原来那一次的用途、读回和备份移进历史原样留着。同一编号有几次登记时，认最后一次。
 * 发送前出的错照实报原因。发送过，或读不出以前发没发过，才是不知道写没写。
 */
export async function managedArchive(input) {
  const run = { state: 'unknown' };
  try { return await archiveManaged(input, run); } catch (error) {
    return waiting(run.state === 'unknown' ? 'write_state_unknown' : error.reason ?? 'archive_not_started', `${error.message}。${run.state === 'unknown' ? '不知道写没写，请核对原请求和平台上的原件，不重复发送' : '没有上传'}`,
      { parts: [input?.document, ...(input?.attachments ?? [])].filter(f => f?.path).map(f => ({ path: f.path, state: run.state })) });
  }
}

async function archiveManaged(input, run) {
  const { project_root: root, output_root, receipt_path, recover_only, attachment_uses: uses = [], expected_references: references = null } = input ?? {};
  // 覆盖确认只随新的一次写入。核旧结果和续写原操作都不当作新的许可
  const consent = recover_only || input?.resume_paths ? null : input?.overwrite_confirmation ?? null;
  const { locator, subject_id, request_file, basis, document, attachments, baseline } = input ?? {}, payload = { locator, subject_id, request_file, basis, document, attachments, baseline };
  run.state = 'not_written';
  const bad = payloadProblem(payload, input ?? {});
  if (bad) return waiting('invalid_payload', `${bad}，没有上传`);
  const operationId = sha256Hex(canonicalJson(payload)), every = state => [document, ...attachments].map(f => ({ path: f.path, state }));
  if (input.operation_id && input.operation_id !== operationId) return waiting('operation_id_mismatch', '载荷与操作编号对不上，没有上传', { parts: every('not_written') });
  const dir = resolveAuthorizedPath(root, [root], path.resolve(root, output_root)), request = resolveAuthorizedPath(root, [root], path.resolve(root, request_file));
  const receipt = resolveAuthorizedPath(root, [path.dirname(request)], path.resolve(root, receipt_path));
  if (path.dirname(receipt) !== path.dirname(request) || !receipt.endsWith('.receipt.json')) return waiting('invalid_payload', '回执要放在请求文件同一目录，没有上传', { parts: every('not_written') });

  run.state = 'unknown';
  const mine = readPublishHistory(dir, { feature: locator }).all.filter(op => op.kind === 'archive' && op.operation_id === operationId), sent = mine.filter(o => o.status !== 'not_written'), op = sent.at(-1);
  if (!op && (recover_only || input.resume_paths)) {
    return mine.length ? waiting('not_written', '这次一件都没有发出。重新核委托、版本和覆盖许可后再上传', { parts: every('not_written') })
      : waiting('write_state_unknown', '渠道没有这次操作的记录。查不到不等于没有发出，请在平台上核实本单现状', { parts: every('unknown'), remote_version: null });
  }
  if (!op) run.state = 'not_written';
  const ctx = {
    root, dir, locator, request_file, subject_id, basis, document, attachments, uses, references, needsEvidence: input.requires_reference_evidence ?? null, baseline, consent, operationId, managed: true, run, none: every('not_written'), recoverOnly: recover_only,
    resume: input.resume_paths && { paths: input.resume_paths, baseline: input.resume_baseline }, identity: { id: `op-${operationId.slice(0, 24)}`, operation_id: operationId, payload },
  };
  const outcome = async () => {
    try { ctx.adapter = channel(root, 'archive'); } catch (error) { return waiting(error.reason, error.message, { parts: op ? Object.values(op.items).map(i => ({ path: pathOf(root, dir, i), state: partState(i) })) : ctx.none }); }
    const known = op && await continueOwn(ctx, op);
    if (known) {
      const list = histories(root, locator, dir), now = list.flatMap(h => h.all).find(o => o.kind === 'archive' && o.id === op.id), off = registeredGap(now, ctx);
      if (known.status !== 'success') return off.length && known.reason === 'write_state_unknown' ? { ...known, unlock_condition: `${known.unlock_condition}。这次给出的与原操作登记的不同：${off.join('、')}。先按原来登记的核清，不混进去补` } : known;
      if (input.resume_paths && off.length) return waiting('formal_attachments_changed', `原操作已经核清，它登记的不是这一份：${off.join('、')}。没有补写。重新核委托后按新的一次办理`, { parts: known.parts, remote_version: { revision: known.readback.revision, sha256: known.readback.sha256 } });
      if (recover_only && off.length) return waiting('not_written', `原操作已经核清，它登记的不是这一份：${off.join('、')}。这一份还没有登记，没有替它写过任何一件。重新核委托后按新的一次办理`, { parts: ctx.none });
      if (recover_only || input.resume_paths) return known;
      if (!off.length && lastWritten(list)?.id === now.id) { keepBasis(dir, now, uses); return known; }
      ctx.identity.id += `-${sent.length + 1}`;
    } else if (op) ctx.identity.id = op.id;
    // 平台上是这个编号自己写成的那一版，从那一版接着办，不拿最初的基线来比。换用途不需要覆盖谁，原来的覆盖确认已经用过，不再带
    const done = sent.filter(isComplete).at(-1)?.composite_readback;
    if (op) run.state = 'not_written';
    if (done) Object.assign(ctx, { baseline: { revision: done.revision, sha256: done.sha256 }, consent: null });
    const [gap] = sendGaps(ctx);
    if (!gap) return sendFirst(ctx);
    const { reason, text, ...extra } = gap;
    return waiting(reason, `${text}。没有上传`, { ...extra, parts: ctx.none });
  };
  const result = await outcome();
  if (result.status !== 'success') {
    if (!op && result.parts.every(p => p.state === 'not_written') && !mine.length) recordUnsent(dir, payload, operationId);
    return result;
  }
  const { expected_document_sha256, readback } = result;
  return writeOrVerifyReceipt(receipt, { operation_id: operationId, payload, expected_document_sha256, readback }) ? { status: 'success', receipt: receipt_path }
    : waiting('write_state_unknown', `${receipt_path} 已有另一份回执，与这次读回的不同，请核对后再处理`, { parts: result.parts, remote_version: { revision: readback.revision, sha256: readback.sha256 } });
}

// ─── 独立归档、恢复和状态 ───────────────────────────────────────────────

function parseConfirmRemote(raw) {
  if (!raw) return null;
  let version;
  try { version = JSON.parse(String(raw)); } catch (error) { throw new Error(`--confirm-remote 须为合法 JSON 对象 {"revision": "...", "sha256": "..."}（${error.message}）`); }
  if (!isVersion(version)) throw new Error('--confirm-remote 缺少有效的 revision 或 64 位 sha256');
  return { revision: version.revision.trim(), sha256: version.sha256 };
}

/** 用户这次点名随传的原件，直接读原件字节，只对这一次有效。同一件已在清单里就合并用途，原来登记的原件不换。返回没能成立的每一条，空列表才是都读到了。 */
function withNamed(root, file, attachments, uses) {
  let rows;
  try { rows = JSON.parse(fs.readFileSync(resolveAuthorizedPath(root, [root], path.resolve(root, file)), 'utf8')); } catch (error) { return [`点名附件的清单 ${file} 读不出来（${error.message}）`]; }
  if (!Array.isArray(rows)) return ['--attachments 的文件要是一个列表，每项写 original、purpose 和 basis_ref'];
  const add = ({ original, remote_name, purpose, basis_ref }) => {
    if (![original, purpose, basis_ref].every(v => typeof v === 'string' && v.trim())) throw new Error('点名附件要写 original、purpose 和 basis_ref');
    const inside = ref => fs.statSync(resolveAuthorizedPath(root, [root], path.resolve(root, ref)), { throwIfNoEntry: false })?.isFile();
    const rule = basis_ref.split('#', 1)[0];
    if (/^(?![A-Za-z]:|[\\/])\S+\.[A-Za-z0-9]{1,8}$/.test(rule) && !inside(rule)) throw new Error(`点名附件的依据 ${rule} 不存在或读不了`);
    if (!inside(original)) throw new Error(`点名附件不存在：${original}`);
    const at = original.replace(/\\/g, '/'), sha256 = sha256Hex(fs.readFileSync(path.resolve(root, original))), known = uses.find(u => u.path === at);
    if (known) Object.assign(known, { uses: [...new Set([...known.uses, 'named'])], purpose: [...new Set([known.purpose, purpose])].join('；'), original: known.original ?? { path: at, sha256 }, basis_refs: [...new Set([...(known.basis_refs ?? []), basis_ref])] });
    else {
      attachments.push({ path: at, remote_name: remote_name ?? path.posix.basename(at), sha256 });
      uses.push({ path: at, uses: ['named'], purpose, original: { path: at, sha256 }, basis_refs: [basis_ref] });
    }
  };
  const problems = [];
  for (const row of rows) try { add(row ?? {}); } catch (error) { problems.push(error.message); }
  return problems;
}

/** 收件时没有关联外部单，取自本地目录的也算。这时要传到哪张单由用户另外指定。 */
const unassigned = delivery => !delivery.locator || /^local:/i.test(delivery.locator);

/**
 * 独立归档的操作记录和备份放在哪：收件关联着这张外部单时跟着稿件走。本地核收、没有关联外部单的稿放到目标单自己的目录，
 * 以后不论从哪份稿归档到这张单都查得到，同一份稿先后传到两张单也不混。
 */
const recordDir = (paths, ctx) => (ctx.delivery && unassigned(ctx.delivery) ? resolveProjectPaths(paths.root, paths.feature).featureRoot : paths.featureRoot);

/** 独立归档要传什么、还缺什么条件。归档、`--status` 和只核原操作用同一份结论，不联网。`held` 说明平台现状为什么还定不下来，`unnamed` 是这次点名而没能成立的。 */
function standaloneSelection(paths, ctx, values) {
  const { root, feature } = paths, blocked = [], block = (reason, text, extra = {}) => blocked.push({ reason, text, ...extra });
  const delivery = ctx.delivery, p = delivery?.publication, request_file = ctx.request_file;
  const out = { blocked, document: null, attachments: [], uses: [], selection: null, dir: recordDir(paths, ctx) };
  if (!ctx.ok) block(ctx.reason, ctx.message, ctx.candidates ? { candidates: ctx.candidates } : {});
  else if (ctx.query) block('host_state_unavailable', `原请求查不清（${ctx.query.reason}）`);
  else if (p && (p.archive_pending || delivery.pending_operation_id || delivery.pending_unknown_reason)) {
    Object.assign(out, { managedPending: true, document: p.document, held: '原请求还有一次归档没有核清' });
    block('managed_archive_pending', `原请求 ${request_file} 还有一次归档没有核清，请回原请求处理`, { request_file });
  } else if (p?.document && !p.preview_only) {
    Object.assign(out, { document: p.document, attachments: p.attachments.map(a => ({ ...a })), uses: p.attachment_uses.map(u => ({ ...u })), references: p.expected_references, needsEvidence: p.requires_reference_evidence,
      formal: formalOf(p), basis: delivery.basis, external: delivery.external_source, request_file, subject_id: delivery.subject_id, target_given: unassigned(delivery) });
    out.unnamed = values.has('--attachments') ? withNamed(root, values.get('--attachments'), out.attachments, out.uses) : [];
    if (out.unnamed.length) block('invalid_named_attachment', out.unnamed.join('；'));
    try { out.adapter = channel(root, 'archive'); } catch (error) { block(error.reason, error.message); }
    if (out.adapter) blocked.push(...sendGaps({ ...out, root, locator: feature }, { status: 'ok', data: delivery }));
    // 点名的没读全就定不下是哪几件，不给只含一部分的摘要
    if (!out.unnamed.length) out.selection = computeSelectionSha256(feature, request_file, out.document, out.attachments);
  } else {
    const now = fs.existsSync(paths.storyPath) ? sha256Hex(fs.readFileSync(paths.storyPath)) : null;
    const same = now ? (findRequests(root, { feature, include_mismatched: true }).data?.items ?? []).filter(row => row.recorded_document_sha256 === now && row.request_file !== request_file) : [];
    block('formal_receipt_required', '这份稿还没有正式收件。稿子本地照常可读可改。要上传，可以另行授权由 Maison 正式核收现有这份稿并做必要审查，不用重写，也不重做工程', same.length ? { same_bytes: same.map(r => ({ request_file: r.request_file, subject_id: r.subject_id, locator: r.locator, output_root: r.output_root })) } : {});
  }
  // 同一外部单上别的请求还有外写没核清，这次也不能写。真正写之前还会连渠道记录一起再核
  const others = findSameTarget(root, feature), open = others.data?.items.find(r => r.request_file !== request_file && (r.pending_operation_id || r.pending_unknown_reason));
  if (others.status !== 'ok') block('host_state_unavailable', out.held = `查不到这个目标还有没有别的归档待办（${others.reason}）`);
  else if (open) block('managed_archive_pending', `${out.held = `原请求 ${open.request_file} 还有一次归档没有核清`}，请回原请求处理`, { request_file: open.request_file });
  return out;
}

const archiveArgs = (feature, ...rest) => ['publish', '--feature', feature, '--archive', ...rest];

/** 只核这一次。带上它自己的原请求，接着办的人不会换了身份。请求文件已经不在的只按编号核。 */
const recoverArgs = (root, feature, id, owner) => archiveArgs(feature, '--archive-id', id, ...(owner && fs.existsSync(path.resolve(root, owner)) ? ['--request-file', owner] : []), '--recover-only');

/**
 * 独立命令的下一步：没核清先核，核清了才补。冲突由用户定，不给命令。`acting` 是这次替哪张原请求办。
 * 挡在前面的是别的请求的旧操作时也不给：照着做就换成了替那张请求写，要由用户明确回到那张请求。没写是哪张请求的只核不补。
 */
function nextArgs(root, feature, result, acting) {
  const { reason, archive_id: id, parts = [], remote_version: at, operation_id: host = null, kind = 'archive', request_file: owner = acting } = result.pending_operation ? { reason: 'write_state_unknown', remote_version: result.remote_version, ...result.pending_operation } : result;
  const left = parts.filter(p => p.state === 'not_written').map(p => p.path);
  if (reason !== 'write_state_unknown' || !id || host || kind !== 'archive' || left.length === parts.length || otherRequest(root, owner, acting)) return null;
  return parts.some(p => p.state === 'unknown') || !left.length || !at ? recoverArgs(root, feature, id, owner)
    : owner ? archiveArgs(feature, '--archive-id', id, '--request-file', owner, '--resume-paths', left.join(','), '--confirm-remote', JSON.stringify(at)) : null;
}

/** 归档前的现状与核对单：将写什么、还缺什么条件、原操作停在哪。普通查询不联网，带 `--remote` 才读平台现版。 */
export async function publicationStatus(paths, values, flags, ctx) {
  const { root, feature } = paths, story = fs.existsSync(paths.storyPath) ? sha256Hex(fs.readFileSync(paths.storyPath)) : null;
  const pick = standaloneSelection(paths, ctx, values), list = histories(root, feature, pick.dir), here = ctx.request_file ? ownHistory(list, pick.dir) : list[0];
  const pending = list.flatMap(h => h.pending.map(op => ({ dir: h.dir, op })))[0], host = pick.managedPending ? ctx.delivery : null;
  const last = here?.last_confirmed ?? null, changes = currentChanges(root, list, last && { dir: here.dir, op: last }, pick);
  const owner = pending ? ownerOf(list, pending.op) : null, foreign = otherRequest(root, owner, ctx.request_file);
  if (foreign) pick.blocked.push({ reason: 'write_state_unknown', text: `原请求 ${owner} 对这张单还有一次没有了结的写入，编号 ${pending.op.id}。了结以前这张请求不能写，也不能替它补。要核实或补完它，先用 --request-file ${owner} 查 publish --status`, request_file: owner });
  else if (pending && !owner) pick.blocked.push({ reason: 'write_state_unknown', text: `这张单还有一次没有了结的写入，编号 ${pending.op.id}。记录里没有写是替哪张原请求做的，不拿别的请求顶替，只能按编号核`, request_file: null });
  const out = {
    output_root: paths.featureRel, story_path: relDisplay(root, paths.storyPath), story_sha256: story,
    matches_readback: !changes.length, readback_changes: changes, last_confirmed: last, pending: list.flatMap(h => h.pending),
    restorable: list.flatMap(h => h.restorable.map(op => ({ archive_id: op.id, at: op.items[BODY].readback.at, output_root: relDisplay(root, h.dir), before: op.items[BODY].before }))),
    ready: !pick.blocked.length && !pending, blocked_by: pick.blocked,
    pending_operation: pending || host ? {
      ...(pending && itemsOf(pending.op).every(i => i.readback) ? { note: '每件都写入并读回过，整组读回或引用证明还没核到，只能补核' } : {}),
      archive_id: pending?.op.id ?? null, operation_id: pending?.op.operation_id ?? host?.pending_operation_id ?? null, kind: pending?.op.kind ?? 'archive', target: feature,
      request_file: pending ? owner : ctx.request_file, output_root: relDisplay(root, pending?.dir ?? pick.dir),
      parts: pending ? itemsOf(pending.op).map(i => ({ path: pathOf(root, pending.dir, i), remote_name: i.remote_path, state: partState(i), note: i.readback ? `上次读回于 ${i.readback.at}，本次未核` : wasSent(i) ? '发出过，还没核清' : '没有发出' })) : [],
    } : null,
    request_file: pick.request_file ?? ctx.request_file ?? null, document: pick.document, selection_sha256: pending || host ? null : pick.selection,
    will_write: pick.selection ? [{ path: pick.document.path, remote_name: null }, ...pick.attachments.map(a => ({ path: a.path, remote_name: a.remote_name, purpose: pick.uses.find(u => u.path === a.path)?.purpose ?? null }))] : [],
    authorization: `本命令不代表许可。上传须有用户本次明确的归档要求${pick.target_given ? `。这份稿收件时没有关联外部单，目标 ${feature} 来自本次命令，要对得上用户点名的那一张` : ''}`,
  };
  out.next_args = pending ? (pending.op.operation_id || foreign ? null : pending.op.kind === 'archive' ? recoverArgs(root, feature, pending.op.id, owner) : ['publish', '--feature', feature, '--restore', '--archive-id', pending.op.archive_id])
    : out.ready ? archiveArgs(feature, '--request-file', out.request_file, '--selection-sha256', out.selection_sha256, ...(values.has('--attachments') ? ['--attachments', values.get('--attachments')] : [])) : null;
  if (flags.has('--remote') && sourceOf(root, feature).kind === 'system') {
    try {
      const scope = asScope(await channel(root, 'archive').readRemoteScope(feature, { expected_references: null }));
      Object.assign(out, { remote_target: scope.target, remote_version: scope.target === 'exists' ? { ...versionOf(scope), document_sha256: scope.document_sha256 } : null });
    } catch (error) { out.remote_error = `没读到远端：${error.message}`; }
  }
  return out;
}

async function archiveStandalone(paths, flags, values, found) {
  const { root, feature } = paths, id = values.get('--archive-id'), resumePaths = values.get('--resume-paths')?.split(',').map(s => s.trim()).filter(Boolean), confirm = parseConfirmRemote(values.get('--confirm-remote'));
  const shape = { root, locator: feature, consent: confirm };
  if (flags.has('--recover-only') || resumePaths) {
    if (!id || (flags.has('--recover-only') && resumePaths) || (resumePaths && !confirm)) return waiting('invalid_payload', '核或补一次归档要用 --archive-id 指明原操作。补写另给 --resume-paths 和 --confirm-remote，且不与 --recover-only 并用');
    const hit = histories(root, feature, recordDir(paths, found)).flatMap(h => h.all.filter(op => op.kind === 'archive' && op.id === id).map(op => ({ dir: h.dir, op })))[0];
    if (!hit) return waiting('write_state_unknown', `没有找到编号为 ${id} 的归档记录。查不到不等于没有发出，请在平台上核实`, { parts: [] });
    const owner = requestOf(hit.op), chosen = values.get('--request-file');
    if (hit.op.operation_id) return waiting('managed_archive_pending', '这次归档是原请求发出的，请回原请求核实和续办', { request_file: owner });
    if (otherRequest(root, owner, chosen)) return waiting('request_target_mismatch', `编号 ${id} 的归档是替原请求 ${owner} 做的，不是这次指定的 ${chosen}。没有核，也没有上传。要核实或补完它，改用 --request-file ${owner}，能不能补也以那张请求得到的许可为准`, { request_file: owner });
    if (resumePaths && !owner) return waiting('write_state_unknown', `编号 ${id} 的归档没有记下是替哪张原请求做的，不拿别的请求顶替。只能核，不能补。没有上传`, { archive_id: id, request_file: null });
    const files = itemsOf(hit.op).map(i => ({ path: pathOf(root, hit.dir, i), remote_name: i.remote_path, sha256: i.local_sha256 })), at = Object.keys(hit.op.items).indexOf(BODY);
    const own = { ...shape, consent: null, dir: hit.dir, adapter: channel(root, 'archive'), recoverOnly: flags.has('--recover-only'), resume: resumePaths && { paths: resumePaths, baseline: confirm },
      operationId: id, request_file: owner, document: files[at], attachments: files.filter((_, i) => i !== at), uses: hit.op.attachment_uses ?? [], references: null, none: files.map(f => ({ path: f.path, state: 'not_written' })) };
    const out = await continueOwn(own, hit.op);
    if (out.status !== 'success') return { ...out, request_file: owner, next_args: nextArgs(root, feature, out, owner) };
    // 原操作办完是一回事，现在要传的是不是同一组是另一回事，后一件和 `--status` 用同一个判断
    const got = owner ? readDelivery(root, owner) : { data: found.delivery }, list = histories(root, feature, hit.dir);
    const pick = standaloneSelection(paths, { ok: true, delivery: got.data, request_file: owner }, values);
    const changes = currentChanges(root, list, { dir: hit.dir, op: list.flatMap(h => h.all).find(op => op.kind === 'archive' && op.id === id) }, pick);
    const note = [out.note, changes.length && `核清的是原来那一次，不能当作现在这一组也已送到：${changes.join('、')}${pick.formal && !pick.held ? '。要传现在这一组，另行归档' : ''}`].filter(Boolean).join('。');
    return { ...out, request_file: owner, ...(note ? { note } : {}), matches_readback: !changes.length, readback_changes: changes };
  }
  const { blocked, document, attachments, request_file, selection, target_given, ...pick } = standaloneSelection(paths, found, values);
  if (blocked.length) { const { reason, text, ...extra } = blocked[0]; return waiting(reason, `${text}。没有上传`, { ...extra, selection_sha256: selection }); }
  const wanted = values.get('--sha256'), chosen = values.get('--selection-sha256');
  if (wanted && wanted !== document.sha256) return waiting('document_changed', '指定的 --sha256 不是现在这一版正文。没有上传');
  if (wanted && !chosen && attachments.length) return waiting('selection_required', '本单带附件，只给 --sha256 定不下附件是哪几件。请核对 publish --status 列出的件，再带上 --selection-sha256', { selection_sha256: selection });
  if (confirm && !chosen) return waiting('selection_required', '覆盖确认只对你看过的这一版正文和附件有效。请核对 publish --status 列出的件，再同时带上 --selection-sha256。没有上传', { selection_sha256: selection });
  if (target_given && !chosen) return waiting('selection_required', `这份稿收件时没有关联外部单。请先用 publish --status 核对目标 ${feature} 和要传的件，再带上 --selection-sha256。没有上传`, { selection_sha256: selection });
  if (chosen && chosen !== selection) return waiting('selection_mismatch', '指定的 --selection-sha256 与现在的正文和附件对不上，请重新用 publish --status 核对。没有上传', { selection_sha256: selection });
  const result = await sendFirst({ ...pick, ...shape, request_file, document, attachments, none: [document, ...attachments].map(f => ({ path: f.path, state: 'not_written' })),
    identity: { id: `standalone-${randomUUID().replace(/-/g, '').slice(0, 20)}`, request_file, selection_sha256: selection } });
  return { ...result, selection_sha256: selection, next_args: result.status === 'success' ? null : nextArgs(root, feature, result, request_file) };
}

/** 恢复后的正文与平台现有附件对不对得上。附件不动，只如实列出。 */
function referencesAfterRestore(text, archive, scope) {
  const before = archive.baseline_scope && new Map(archive.baseline_scope.attachments.map(a => [a.remote_name, a.sha256])), now = new Map(scope.attachments.map(a => [a.remote_name, a.sha256]));
  const out = { usable: [], stale: [], missing: [], unverified: [] }, seen = new Set();
  for (const line of text.split(/\r?\n/)) {
    for (const { target } of markdownLinks(line).links) {
      let name = path.posix.basename(String(target).split(/[?#]/, 1)[0]);
      try { name = decodeURIComponent(name); } catch { /* 解不开的按原样比 */ }
      if (!name || seen.has(name) || /^(?:#|mailto:|data:)/i.test(target) || (/^[a-z][a-z0-9+.-]*:/i.test(target) && !now.has(name) && !before?.has(name))) continue;
      seen.add(name);
      if (!now.has(name)) out.missing.push({ remote_name: name });
      else if (!before?.has(name)) out.unverified.push({ remote_name: name });
      else if (before.get(name) === now.get(name)) out.usable.push({ remote_name: name });
      else out.stale.push({ remote_name: name, backup: archive.items[name]?.before?.path ?? null });
    }
  }
  return out;
}

/** 把平台正文恢复到某次归档之前。只写正文，本地稿和平台附件不动。 */
async function restoreRemote(paths, values, found) {
  const { root, feature } = paths, wanted = values.get('--archive-id'), cancel = values.get('--cancel-conflict'), confirm = parseConfirmRemote(values.get('--confirm-remote')), origin = sourceOf(root, feature);
  if (origin.kind !== 'system') return origin.kind === 'unknown' ? waiting('enterprise_unavailable', enterpriseUnavailable(origin.reason)) : waiting('invalid_external_locator', `${feature} 不是企业系统单，没有平台正文可恢复`);
  const list = histories(root, feature, recordDir(paths, found)), hits = list.flatMap(h => h.restorable.map(op => ({ dir: h.dir, all: h.all, op }))).filter(h => !wanted || h.op.id === wanted);
  if (!hits.length) return waiting('no_restorable_archive', `没有找到可以恢复的归档${wanted ? ` ${wanted}` : ''}，或它没有留下覆盖前的备份`);
  if (hits.length > 1) return waiting('ambiguous_archive', '有几次归档都能恢复，请按时间选一次，用 --archive-id 指明', { candidates: hits.map(h => ({ archive_id: h.op.id, at: h.op.items[BODY].readback.at, output_root: relDisplay(root, h.dir), before_sha256: h.op.items[BODY].before.sha256 })) });
  const [{ dir, op: archive }] = hits, { before, readback } = archive.items[BODY], backup = resolveAuthorizedPath(root, [path.join(dir, '.backups', 'cloud')], path.join(dir, before.path));
  if (!fs.existsSync(backup) || sha256Hex(fs.readFileSync(backup)) !== before.sha256) return waiting('backup_unusable', `覆盖前的备份 ${relDisplay(root, backup)} 不在了或已被改动。不拿本地稿代替`);
  const adapter = channel(root, 'restore'), opts = { featureRoot: dir, projectRoot: root }, ctx = { root, dir, locator: feature, adapter, consent: confirm, undoing: archive.id, references: [], none: [] };
  let scope;
  try { scope = asScope(await adapter.readRemoteScope(feature, { expected_references: null })); } catch (error) { return waiting(failureCode(error), `没读到平台现状：${error.message}。没有恢复`); }
  const others = await settleOthers(ctx, scope);
  if (others.stop) return waiting(others.stop[0], `${others.stop[1]}。没有恢复`, others.stop[2]);

  const observed = scope.document_sha256, conflict_version = observed ?? 'absent', remote_version = versionOf(scope), changed = ![before.sha256, readback.sha256].includes(observed);
  const operation = {
    id: randomUUID(), archive_id: archive.id, expected_references: [], baseline_scope: { target: scope.target, revision: scope.revision ?? null, document_sha256: observed, attachments: scope.attachments },
    ...(others.supersedes.length ? { supersedes: others.supersedes } : {}),
    items: { [BODY]: { backup: before, local_path: before.path, local_sha256: before.sha256, remote_path: 'design.md', expected_remote_sha256: observed } },
  };
  const closed = observed !== before.sha256 && !cancel ? channelGap(root) : null;
  if (changed && !sameVersion(confirm, remote_version)) {
    const cancelled = { status: 'cancelled', archive_id: archive.id, conflict_version };
    if (!confirm && others.list.some(h => h.all.some(op => op.status === 'cancelled' && op.archive_id === archive.id && (op.conflict_version ?? 'absent') === conflict_version))) return cancelled;
    if (cancel === conflict_version) { await adapter.restoreFromArchive(feature, { ...operation, status: 'cancelled', conflict_version }, opts); return cancelled; }
    if (!closed) return waiting('version_conflict', '平台正文在那次归档之后被别人改过。请查看这一版再决定：确需恢复就用 --confirm-remote 指明 remote_version，不恢复就用 --cancel-conflict 指明 conflict_version', { archive_id: archive.id, conflict_version, remote_version });
  }
  if (cancel) return waiting('version_conflict', '平台现在不是要取消的那个冲突版本，没有恢复', { archive_id: archive.id, conflict_version, remote_version });
  if (closed) return waiting(closed[0], `${closed[1]}。没有恢复`);
  if (observed !== before.sha256 && !writeAllowed(adapter.capabilities, scope, { kind: 'restore' })) return waiting('conditional_write_unavailable', `渠道不能保证只在平台仍是已核的那一版时才写入，没有恢复。覆盖前的正文在 ${relDisplay(root, backup)}`, { backup: relDisplay(root, backup), remote_version });
  if (changed) operation.confirmed_version = remote_version;
  const { result, scope: after } = await conclude(ctx, 'restore', operation.id, await deliver(ctx, () => adapter.restoreFromArchive(feature, operation, opts)));
  if (result.status !== 'success') return { ...result, archive_id: archive.id };
  const references = referencesAfterRestore(fs.readFileSync(backup, 'utf8'), archive, after), off = [...references.stale, ...references.missing].map(r => r.remote_name);
  return { status: 'restored', archive_id: archive.id, verified: true, document_sha256: before.sha256, references,
    message: `正文已恢复。${off.length ? `其中引用的 ${off.join('、')} 在平台上已不是归档前那一版或已经没有，与恢复的正文对不上，没有自动补传` : references.unverified.length ? '它引用的附件是不是归档前那一版没有核到' : ''}` };
}

export async function publish(paths, flags, values, ctx) {
  resolveAuthorizedPath(paths.root, [paths.root], paths.featureRoot);
  if (flags.has('--archive') === flags.has('--restore')) throw new Error('归档与恢复须按本次委托单独执行');
  const result = flags.has('--restore') ? await restoreRemote(paths, values, ctx) : await archiveStandalone(paths, flags, values, ctx);
  const { readback, expected_document_sha256, next_args = null, ...rest } = result, done = result.status === 'success';
  return { ok: result.status !== 'waiting', ...rest, ...(done ? { mode: 'standalone_archive', verified: true, readback } : flags.has('--archive') ? { next_args } : {}) };
}
