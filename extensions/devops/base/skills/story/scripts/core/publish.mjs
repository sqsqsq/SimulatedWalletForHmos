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
