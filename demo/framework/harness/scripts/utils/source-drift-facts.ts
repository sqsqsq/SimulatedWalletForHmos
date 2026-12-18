import { diffChangedFiles, diffChangedFilesWithStatus } from './git-diff';
import { canonicalizeSourceDrift, type SourceDriftFacts } from './adjudication';

/**
 * 普通（direct）模式 provider：trace.start_commit / HARNESS_DIFF_BASE_REF 起算的 git diff。
 *
 * **集合口径与改造前逐字等值**——`files` 由调用方传入既有 `diffChangedFiles` +
 * protected-prefix 过滤后的结果，本函数只负责**分区**（不增删任何条目）：
 *   untracked → added；status diff 命中 A/D → added/deleted；其余 → modified。
 * 拿不到 status（非 git / baseRef 不可达）时全部归 modified：集合不变、分类保守。
 */
export function partitionDriftByGitStatus(args: {
  projectRoot: string;
  baseRef?: string;
  /** 已过滤的业务变更文件全集（POSIX 归一）——本函数不得增删其中任何条目 */
  files: readonly string[];
  /** 既有 diffChangedFiles().untrackedFiles（同样已过滤） */
  untrackedFiles?: readonly string[];
  provenance: string;
}): SourceDriftFacts {
  const norm = (p: string): string => p.replace(/\\/g, '/').trim();
  const all = new Set(args.files.map(norm));
  const untracked = new Set((args.untrackedFiles ?? []).map(norm));

  const statusByPath = new Map<string, string>();
  if (args.baseRef) {
    const sd = diffChangedFilesWithStatus({ projectRoot: args.projectRoot, baseRef: args.baseRef });
    if (sd.executed) {
      for (const e of sd.entries) statusByPath.set(norm(e.path), e.status);
    }
  }

  const added: string[] = [];
  const modified: string[] = [];
  const deleted: string[] = [];
  for (const f of all) {
    if (untracked.has(f)) { added.push(f); continue; }
    const st = statusByPath.get(f);
    if (st === 'A') added.push(f);
    else if (st === 'D') deleted.push(f);
    else modified.push(f);
  }
  return canonicalizeSourceDrift({
    added,
    modified,
    deleted,
    provenance: args.provenance,
    baseline_kind: 'trace_start_commit',
  });
}

/**
 * 便捷 provider（普通模式全流程）：解析 baseRef → git diff → protected 过滤 → 分区。
 * `filter` 由调用方注入（protected prefixes 属 profile 知识，本模块保持中性）。
 */
export function driftFactsFromTraceBase(args: {
  projectRoot: string;
  baseRef?: string;
  pathspecs: string[];
  filter: (files: string[]) => string[];
  provenance: string;
}): SourceDriftFacts | null {
  const diff = diffChangedFiles({
    projectRoot: args.projectRoot,
    baseRef: args.baseRef,
    pathspecs: args.pathspecs,
  });
  if (!diff.executed) return null;
  return partitionDriftByGitStatus({
    projectRoot: args.projectRoot,
    baseRef: diff.baseRef,
    files: args.filter(diff.changedFiles),
    untrackedFiles: args.filter(diff.untrackedFiles),
    provenance: args.provenance,
  });
}
