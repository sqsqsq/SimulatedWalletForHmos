/**
 * 宿主公开只读接口的唯一接点：加载模块、转发查询、归类加载失败、在多张候选请求里消歧。
 * 不读请求原文，不判断完成或独审，不解释知识和材料。查询原样返回 `{ status, data }` 或 `{ status, reason, issues }`，`null` 就是未知。
 */
import * as fs from 'node:fs';
import * as path from 'node:path';
import { createRequire } from 'node:module';
import { sameTicket } from './paths.mjs';

const require = createRequire(import.meta.url);
export const PLUGIN = 'devops';
const RECOVERY = '确认工程已安装 Maison 3.2 并完成依赖安装，再重跑同一命令';
const unavailable = reason => ({ status: 'unavailable', reason, recovery: RECOVERY });

function query(projectRoot, q) {
  let api;
  try { api = require(path.join(path.resolve(projectRoot), 'framework', 'harness', 'extension-read.cjs')); } catch (error) {
    return unavailable(`宿主只读接口不可用：${error.code ?? error.message}`);
  }
  if (api.apiVersion !== 1) return unavailable(`宿主只读接口版本为 ${api.apiVersion}，本插件需要 1`);
  const given = Object.fromEntries(Object.entries(q).filter(([, v]) => v !== null && v !== undefined && v !== ''));
  try {
    const first = api.read(path.resolve(projectRoot), given);
    return first?.status === 'stale' ? api.read(path.resolve(projectRoot), given) : first;
  } catch (error) { return unavailable(`宿主查询异常：${error.message}`); }
}

/** 哪些绑定已选、已就绪或损坏，入口桥是否正常。 */
export const readExtension = root => query(root, { kind: 'extension', plugin_id: PLUGIN });
/** 施工单元的目录和设计引用。普通需求按配置直接定位，不来这里。 */
export const readFeature = (root, feature) => query(root, { kind: 'feature', feature });
/** 正式设计是否准入、引用了哪些原件、有哪些施工单元。 */
export const readBlueprint = (root, id) => query(root, { kind: 'blueprint', blueprint_id: id });
/** 指向同一张单的全部请求，不论主体是谁、写在哪个目录，外部单写成单号还是它的本地目录。 */
export function findSameTarget(root, locator) {
  const found = query(root, { kind: 'requests', plugin_id: PLUGIN, locator, include_mismatched: true });
  return found.status === 'ok' ? { ...found, data: { ...found.data, items: found.data.items.filter(row => row.plugin_id === PLUGIN && sameTicket(root, row.locator, locator)) } } : found;
}
/** 有哪些原请求。至少给主体、外部单号或请求文件之一；加 `include_mismatched` 时回来的只是候选。 */
export const findRequests = (root, filter = {}) => (['feature', 'locator', 'request_file'].some(k => filter[k])
  ? query(root, { kind: 'requests', ...filter }) : { status: 'invalid', reason: '查原请求要给主体、外部单号或请求文件中的一个' });
/** 本单义务、审读、现稿、附件、引用和未决操作。 */
export const readDelivery = (root, requestFile, subjectId = null) => query(root, { kind: 'delivery', request_file: requestFile, subject_id: subjectId });
/** 已采信的工作、归属和时段。`feature` 加 `run_id`、`request_file`、`report_file` 三选一。 */
export const readActivities = (root, selector) => query(root, { kind: 'activities', ...selector });
/** 本次操作的起点、原委托或本题答复。只在持有用户对话的主会话里用，受派动作查询会被宿主拒绝。 */
export function confirmInteraction(root, q) {
  // 宿主按原请求里记下的定位认办理对象，写成 `local:` 单目录的也要原样带回去
  const at = q.request_file ? findRequests(root, { request_file: q.request_file, include_mismatched: true }).data?.items[0]?.locator : null;
  return query(root, { kind: 'interaction', plugin_id: PLUGIN, ...q, ...(sameTicket(root, at, q.subject_ref) ? { subject_ref: at } : {}) });
}

const real = p => { try { return fs.realpathSync(p); } catch { return path.resolve(p); } };
const sameFile = (a, b) => (process.platform === 'win32' ? real(a).toLowerCase() === real(b).toLowerCase() : real(a) === real(b));
/** 这张请求和本单有没有关系：主体或原运行的需求是它，或者由本插件从这张外部单取的材料。别的提供方的同号单不算。 */
const concerns = (root, row, id) => [row.subject_id, row.origin_feature].includes(id) || (row.plugin_id === PLUGIN && sameTicket(root, row.locator, id));
/** 一张管着现稿的请求了结没有：`request` 仍在办，`free` 可以直接改，`unknown` 核不清。只看宿主这次怎么说，不拿以前几轮的结论推翻它。 */
function draftOwner(delivery) {
  const { publication: p, request: r, owner_run: run } = delivery;
  if (p.archive_pending || delivery.pending_operation_id || delivery.pending_unknown_reason) return 'request';
  if (r.complete === true || ['new_request', 'verification_completed'].includes(r.next_action)) return 'free';
  if (r.complete === false) return 'request';
  return !run && p.complete === true ? 'free' : 'unknown';
}

/**
 * 哪些请求管着这份稿，各带这次读到的交付和了结没有。写的就是这个文件的算，单号或字节相同都不算。
 * 输出根还没定的，本单仍在办或核不清的才算，它接下来会写这份稿；已经了结的没有成稿，打算写到别处的也碰不到它。
 */
const managers = (root, rows, id, storyPath) => rows.flatMap((row) => {
  const here = at => sameFile(path.join(root, at, 'AR', 'story.md'), storyPath);
  if (row.output_root ? !here(row.output_root) : !concerns(root, row, id)) return [];
  const got = readDelivery(root, row.request_file), state = got.status === 'ok' ? draftOwner(got.data) : 'unknown', planned = got.data?.output_root;
  return row.output_root || (state !== 'free' && (!planned || here(planned))) ? [{ row, got, state }] : [];
});

/**
 * 现稿现在归谁。有一张在办就交回那一张；没有在办的、但有一张或整个查询核不清，就按核不清；其余可以直接改。
 * 几张都管着、又没用 `requestFile` 指明沿哪一张办，也按核不清：能读哪些件还定不下来。
 */
export function findDraftOwner(root, { feature, storyPath, requestFile = null }) {
  const say = (result, row = null, got = null) => ({
    result, request_file: row?.request_file ?? null,
    ...(got?.status === 'ok' ? { next_action: got.data.request.next_action, owner: got.data.request.owner ?? null } : got ? { reason: got.reason, ...(got.recovery ? { recovery: got.recovery } : {}) } : {}),
  });
  const found = findRequests(root, { feature, include_mismatched: true });
  if (found.status !== 'ok') return say('unknown', null, found);
  const rows = managers(root, found.data.items, feature, storyPath), hit = rows.find(r => r.state === 'request') ?? rows.find(r => r.state === 'unknown') ?? rows[0];
  if (rows.length > 1 && !requestFile && hit.state !== 'request') return say('unknown', null, { reason: `有 ${rows.length} 张原请求都管着这份稿`, recovery: '按来由和时间选定一张，用 --request-file 指明后以原编号重跑' });
  return hit ? say(hit.state, hit.row, hit.got) : say('free');
}

/**
 * 本次操作对应哪张原请求。指定了就核它与目标相符；没指定时唯一一张管着现稿的直接采用，几张都管着交用户选。
 * `publishing` 表示 `feature` 是要上传到的外部单：请求关联过外部单就必须是本插件的这一张，没关联过的由归档一步核目标。
 * 查询不可用不等于没有请求：`query` 带回原因，由各命令决定继续还是停。
 */
export function resolveStoryContext(projectRoot, { feature, requestFile = null, storyPath = null, publishing = false }) {
  const none = extra => ({ ok: true, managed: false, request_file: null, row: null, delivery: null, output_root: null, subject_id: feature, related: [], query: null, ...extra });
  const stop = (reason, message, extra = {}) => ({ ok: false, reason, message, ...extra });
  const adopt = (row, related, got = readDelivery(projectRoot, row.request_file)) => {
    if (got.status !== 'ok') return none({ request_file: row.request_file, row, output_root: row.output_root, subject_id: row.subject_id || feature, related, query: got });
    return none({ managed: true, request_file: row.request_file, row, delivery: got.data, output_root: got.data.output_root, subject_id: row.subject_id || feature, related });
  };
  if (requestFile) {
    const found = findRequests(projectRoot, { request_file: requestFile, include_mismatched: true });
    if (found.status === 'missing') return stop('request_not_found', `原请求文件不存在：${requestFile}`);
    if (found.status === 'invalid') return stop('invalid_request_file', found.reason);
    if (found.status !== 'ok') return none({ request_file: requestFile, query: found });
    const [row] = found.data.items;
    if (publishing ? row.locator && !(row.plugin_id === PLUGIN && sameTicket(projectRoot, row.locator, feature)) : !concerns(projectRoot, row, feature)) {
      return stop('request_target_mismatch', `原请求 ${row.request_file} 对应的主体或外部单（${row.subject_id || '无'}，${row.locator ? `${row.plugin_id} 的 ${row.locator}` : '无'}）与本次目标 ${feature} 不符，已停止操作`, { request: row });
    }
    return adopt(row, found.data.items.slice(1));
  }
  const found = findRequests(projectRoot, { feature, include_mismatched: true });
  if (found.status !== 'ok') return none({ query: found });
  const mine = managers(projectRoot, found.data.items, feature, storyPath);
  const related = found.data.items.filter(row => !mine.some(m => m.row === row) && concerns(projectRoot, row, feature));
  if (mine.length === 1) return adopt(mine[0].row, related, mine[0].got);
  if (!mine.length) return none({ related });
  return stop('ambiguous_request', '有几张原请求都对得上，请按来由和时间选一张，用 --request-file 指明', {
    candidates: mine.map(({ row: r }) => ({ request_file: r.request_file, subject_id: r.subject_id, locator: r.locator, output_root: r.output_root, document_sha256: r.recorded_document_sha256, match_reason: r.match_reason })),
  });
}

const NEXT = {
  await_construction_approval: '等用户批准施工', resume_publication: '沿原请求把成文办完', new_request: '原交付成立，后来的改动按新请求办', verification_completed: '核验已结束',
};

/** 把一次 `delivery` 换成五个互不推导的结论。`null` 传入时五行都是未知。 */
export function publicationView(delivery) {
  const p = delivery?.publication, r = delivery?.request, review = p?.review;
  const row = (key, state, text) => ({ key, state, text });
  const because = reason => (reason ? `：${reason}` : '');
  if (!p || !r) {
    return ['review_history', 'review_current', 'local_current', 'publication_complete', 'request_complete'].map(key => row(key, 'unknown', '尚未核实'));
  }
  const history = review.verdict === 'ready' ? row('review_history', 'yes', review.current ? '曾通过独立审读' : '曾通过独立审读（针对之前的版本）')
    : review.verdict === 'needs_owner' ? row('review_history', 'no', '上次审读交回原决定方，没有通过')
      : review.verdict === 'waiting' ? row('review_history', 'no', '上次审读缺少依据，没有完成') : row('review_history', 'unknown', '没有审读记录');
  const current = review.current ? row('review_current', 'yes', '当前版本已通过独立审读')
    : review.required === null ? row('review_current', 'unknown', `是否要求独审尚未核实${because(review.reason)}`)
      : review.required ? row('review_current', 'no', `当前版本未审${because(review.reason)}`) : row('review_current', 'not_required', '本单不要求独审');
  const local = p.required === null ? row('local_current', 'unknown', `本地稿是否有效尚未核实${because(p.reason)}`)
    : p.local_current ? row('local_current', 'yes', '本地正式稿有效')
      : p.preview_only ? row('local_current', 'no', '现在只有初稿，还没有正式收件')
        : p.required || p.document ? row('local_current', 'no', `现稿不是已签收的正式版本${because(p.reason)}`) : row('local_current', 'not_required', '没有正式稿，本单也不要求');
  const result = p.required === null ? row('publication_complete', 'unknown', `是否必交尚未核实${because(p.reason)}`)
    : p.archive_pending ? row('publication_complete', 'no', '有一次上传还没核清结果')
      : p.complete ? row('publication_complete', 'yes', p.preview_only ? '本次只要初稿，已交' : p.required ? '本次应交的正式稿已交齐' : '本单免稿')
        : row('publication_complete', 'no', `本次应交的正式稿尚未满足${because(p.reason)}`);
  const todo = [r.next_action && `下一步：${NEXT[r.next_action] ?? r.next_action}`, r.owner && `由 ${r.owner === 'user' ? '用户' : r.owner} 处理`, r.unlock_condition && `继续条件：${r.unlock_condition}`].filter(Boolean).join('，');
  const request = r.complete === true ? row('request_complete', 'yes', r.target === 'publication' ? '本单只核收已有的稿，已完成，没有施工要办' : '整单已完成')
    : r.complete === false ? row('request_complete', 'no', `整单未完成${todo ? `。${todo}` : because(r.reason)}`) : row('request_complete', 'unknown', `目前没有可核的整单结论${because(r.reason)}`);
  return [history, current, local, result, request];
}
