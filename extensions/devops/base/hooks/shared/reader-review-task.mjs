import fs from 'node:fs';
import path from 'node:path';
import { resolveAuthorizedPath, relDisplay, sha256Hex } from './paths.mjs';
import { describeEdition } from '../../skills/story/scripts/core/story-doc.mjs';
import { figureAssets } from '../../skills/story/scripts/core/figures.mjs';

/** 只备料，独立身份、签发、收件与重入仍须由原生调用方负责。 */
export function buildReaderReviewTask({projectRoot,featureDir,storyPath,basisRefs}) {
  const feature = resolveAuthorizedPath(projectRoot,[projectRoot],featureDir);
  const file = resolveAuthorizedPath(projectRoot,[feature],storyPath);
  if (file!==path.join(feature,'AR/story.md') || !Array.isArray(basisRefs) || !basisRefs.length)
    throw new Error('缺同一原单的本地稿或有效依据定位');
  const storyBytes = fs.readFileSync(file);
  const figures = figureAssets(feature,storyBytes.toString('utf8'));
  const refs = basisRefs.map(ref=>{
    const input = resolveAuthorizedPath(projectRoot,[projectRoot],ref.path ?? ref);
    const bytes = fs.readFileSync(input);
    const sha256 = sha256Hex(bytes);
    if (!bytes.length || input===file || (ref.sha256 && ref.sha256.replace(/^sha256:/,'')!==sha256))
      throw new Error('依据缺失、自引或版本不符 '+input);
    return {path:relDisplay(projectRoot,input),sha256};
  });
  const contract = fs.readFileSync(new URL('../../skills/story/contracts/story-chapters.json',import.meta.url),'utf8');
  const rules = fs.readFileSync(new URL('../../rules/story-reader-rules.yaml',import.meta.url),'utf8');
  const {chapters,verdicts}=JSON.parse(contract);
  const dimensions=verdicts?.chapter_dimensions;
  if (!Array.isArray(dimensions) || !dimensions.length || !chapters.every(ch=>ch.guide && ch.boundary && ch.questions?.length))
    throw new Error('章节合同缺少用途、边界、问题或全篇判断，先修复当前安装的章合同');
  const basisIdentity = {refs,chapters:sha256Hex(contract),rules:sha256Hex(rules)};
  return {
    status:'awaiting_host',story_path:relDisplay(projectRoot,file),story:storyBytes.toString('utf8'),
    figures:figures.map(row=>({...row,path:relDisplay(projectRoot,path.join(feature,row.path))})),
    basis:refs,edition:describeEdition({storyBytes,figureAssets:figures,basisIdentity}),
    instruction:'先读完整稿和实际图面，说明读者据此会做什么，哪里会走错。再按本单已生效的依据核每项适用条件。成稿在哪里让人做对，验收能否识别只做对一半？把遗漏、图文冲突和验收缺口按原因合并，指出位置、后果和未查范围。保留等价表达。不要把对设计方案的个人取舍写成文稿错误。',
    chapters:chapters.map(({title,guide,boundary,questions})=>({title,guide,boundary,questions})),
    chapter_dimensions:dimensions,rules,
  };
}
