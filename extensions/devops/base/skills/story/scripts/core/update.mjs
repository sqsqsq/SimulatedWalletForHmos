import fs from 'node:fs';
import path from 'node:path';
import { atomicWriteJson, resolveAuthorizedPath, sha256Hex } from '../../../../hooks/shared/paths.mjs';

export function updateRecord(paths, id) {
  if (!/^[A-Za-z0-9][A-Za-z0-9_.-]*$/.test(id ?? '')) throw new Error('请提供本轮 --update-id');
  const dir = path.join(paths.srcDir, 'updates', id);
  const file = resolveAuthorizedPath(paths.root, [paths.featureRoot], path.join(dir, 'record.json'));
  const record = fs.existsSync(file) ? JSON.parse(fs.readFileSync(file, 'utf8')) : null;
  if (record && (record.feature !== paths.feature || record.update_id !== id)) throw new Error('更新记录与本次身份不符');
  return { dir, file, record };
}

export function updateInputs(paths, id, request) {
  const {file,record} = updateRecord(paths,id);
  if (record) {
    if (record.request !== request) throw new Error('本轮已有不同原话，请保留原记录并另选更新编号');
    return record;
  }
  if (!request?.trim()) throw new Error('更新需提供本次变更原话');
  const story = fs.readFileSync(paths.storyPath);
  const change = {feature: paths.feature, update_id: id, request, started_at:new Date().toISOString(),
    before: {'AR/story.md': {sha256:sha256Hex(story), bytes:story.toString('base64')}}};
  atomicWriteJson(file, change);
  return change;
}
