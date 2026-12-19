import { createRequire } from 'node:module';
import { extensionRoot } from '../../../../hooks/shared/paths.mjs';
import fs from 'node:fs';
import path from 'node:path';
import { sha256Hex, canonicalJson, resolveAuthorizedPath } from '../../../../hooks/shared/paths.mjs';

export function readPublishHistory(featureRoot) {
  const dir = path.join(featureRoot, 'AR/story-src');
  const history = path.join(dir, 'publish-history');
  const sources = fs.existsSync(history) ? fs.readdirSync(history).filter(n => n.endsWith('.json')).map(n => path.join(history,n)) : [];
  const current = path.join(dir, 'publish.json');
  if (fs.existsSync(current)) sources.push(current);
  const operations = new Map();
  for (const file of sources) {
    const record = JSON.parse(fs.readFileSync(resolveAuthorizedPath(featureRoot,[dir],file),'utf8'));
    if (record.schema !== 1 || record.feature && record.feature !== path.basename(featureRoot)) throw new Error('渠道记录身份错误：' + file);
    for (const kind of ['archive','restore']) {
      const op = record[kind];
      if (!op) continue;
      if (!op.id || !op.items) throw new Error('渠道操作缺少身份或目标：' + file);
      operations.set(kind + '/' + op.id, { ...op, kind });
    }
  }
  const all = [...operations.values()].sort((a,b) => (a.seq ?? 0) - (b.seq ?? 0));
  const confirmed = all.filter(op => op.items['AR-design.md']?.readback?.sha256);
  return { all, last_confirmed: confirmed.at(-1) ?? null,
    pending: all.filter(op => Object.values(op.items).some(it => !it.readback && (it.written_at || it.pending))) };
}

export function publicationStatus(paths) {
  const history = readPublishHistory(paths.featureRoot);
  const story = fs.existsSync(paths.storyPath) ? sha256Hex(fs.readFileSync(paths.storyPath)) : null;
  const remote = history.last_confirmed?.items['AR-design.md']?.readback?.sha256;
  return { ...history, story_sha256: story, matches_readback: !!story && remote === story };
}

const waiting = (reason, unlock_condition) => ({status:'waiting', reason, unlock_condition});
const unknown = () => waiting('write_state_unknown','原操作写入状态尚不可核，请在有权查询时核实本单读回，再续办同一请求。');

export function managedArchive(input) {
  const {project_root:root, feature_dir, receipt_path, recover_only, locator, blueprint_id, component_id,
    request_file, design, document, baseline} = input;
  const payload = {locator, blueprint_id, component_id, request_file, design, document, baseline};
  if (typeof recover_only !== 'boolean' || Object.values(payload).some(v => !v)) return unknown();
  const feature = resolveAuthorizedPath(root,[root],feature_dir);
  const request = resolveAuthorizedPath(root,[root],request_file);
  const receipt = resolveAuthorizedPath(root,[path.dirname(request)],receipt_path);
  if (path.dirname(receipt) !== path.dirname(request) || !receipt.endsWith('.receipt.json')
      || path.resolve(root,document.path) !== path.join(feature,'AR/story.md')) return unknown();
  const history = readPublishHistory(feature);
  const matched = history.all.filter(op => op.kind === 'archive' && op.payload && canonicalJson(op.payload) === canonicalJson(payload));
  const sent = matched.filter(op => op.status !== 'not_written');
  if (sent.length) {
    if (sent.length !== 1) return unknown();
    const readback = sent[0].items['AR-design.md']?.readback;
    if (!readback?.revision?.trim() || readback.sha256 !== document.sha256) return unknown();
    const actual = {...payload,readback:{revision:readback.revision,sha256:readback.sha256}};
    if (fs.existsSync(receipt)) {
      if (canonicalJson(JSON.parse(fs.readFileSync(receipt,'utf8'))) !== canonicalJson(actual)) return unknown();
    } else fs.writeFileSync(receipt, JSON.stringify(actual) + '\n', { flag:'wx' });
    return {status:'success', receipt:receipt_path};
  }
  if (history.pending.length) return unknown();
  if (recover_only) return matched.length
    ? waiting('not_written','此前未发出写入，可清除原待办后按当前稿继续。') : unknown();
  if (!matched.length) {
    const file = path.join(extensionRoot(root),'devops/adapters/scripts/archive.js');
    if (!fs.existsSync(file)) return unknown();
    const channel = createRequire(import.meta.url)(file);
    if (!channel.recordNotWritten) return unknown();
    resolveAuthorizedPath(root,[feature],path.join(feature,'AR/story-src/publish-history'));
    channel.recordNotWritten(feature,payload);
  }
  return waiting('review_required','当前文稿没有同版独立读者通过结论，本次不执行新归档写入。');
}
