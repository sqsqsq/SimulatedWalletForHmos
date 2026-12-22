import * as fs from 'fs';
import * as path from 'path';
import { createHash } from 'crypto';
import { realProjectPath } from './project-relative-path';
import { namedRequestPaths, resolveRequirementReferenceImages, isRequirementReferenceImage, type RequestIntake } from './request-intake';

export interface PublicationOriginalIdentity {
  path: string;
  sha256: string;
}

const relative = (root: string, file: string) => path.relative(root, file).replace(/\\/g, '/');
const managedRead = require('../../../agents/deepseek-harness/managed-read-scope.cjs') as {
  authorizedProjectPath(root: string, run: undefined, file: string): boolean;
};

/** Raw originals have the same physical file restrictions as formal Story links and tools. */
export function publicationOriginalIdentity(root: string, ref: string): PublicationOriginalIdentity {
  const file = realProjectPath(root, ref, '出版原件');
  const stat = fs.lstatSync(file, { throwIfNoEntry: false });
  if (path.relative(path.resolve(root, ref), file) !== '' || !managedRead.authorizedProjectPath(root, undefined, file)
    || !stat?.isFile() || stat.isSymbolicLink() || stat.nlink !== 1) {
    throw new Error(`出版原件不是本单可读的普通文件：${ref}`);
  }
  return { path: relative(root, file), sha256: createHash('sha256').update(fs.readFileSync(file)).digest('hex') };
}

export interface PublicationReferenceCandidate {
  path: string;
  required: boolean;
  explicitReference?: true;
}

/** Exact user references only. The engineering resolver may additionally discover sibling images. */
export function publicationReferenceCandidates(root: string, users: readonly { text: string }[], intake?: Pick<RequestIntake, 'targets' | 'explicit_targets'>): PublicationReferenceCandidate[] {
  const named = namedRequestPaths(root, users.map(user => user.text).join('\n'), { preserveInputPath: true });
  const explicit = new Set(intake?.explicit_targets ?? []);
  const referenceImages = new Set(resolveRequirementReferenceImages(root, undefined, {
    explicitSourcePaths: [...named.values()].filter(entry => entry.role !== 'excluded' && isRequirementReferenceImage(entry.file)).map(entry => entry.file),
  }).map(file => relative(root, file)));
  return [...named].flatMap(([ref, entry]) => {
    if (entry.role === 'excluded' || entry.write === 'only' || entry.writeTarget || explicit.has(ref)) return [];
    const required = entry.role === 'source';
    const candidate: PublicationReferenceCandidate = { path: ref, required,
      ...(entry.explicitReference ? { explicitReference: true } : {}) };
    // Additional image formats remain ordinary read-only originals. Their
    // format does not grant an unsupported native image-reading capability.
    if (!isRequirementReferenceImage(ref)) return /\.(?:gif|bmp|svg)$/iu.test(ref) ? [candidate] : [];
    // Keep explicit missing references and first-use mentioned references for diagnostics.
    return referenceImages.has(ref) || required || !fs.existsSync(entry.file)
      ? [candidate] : [];
  });
}
