#!/usr/bin/env ts-node
// ============================================================================
// Goal status — read progress projection (JSON / Markdown / watch)
// ============================================================================

import minimist from 'minimist';
import { detectRepoLayout, inferRepoLayout } from '../repo-layout';
import { loadFrameworkConfig } from '../config';
import { resolveWorkflowSpec, workflowForExistingRun } from '../workflow-loader';
import { isInitialDesignManifest, loadGoalRunManifestFromRun } from './utils/goal-manifest';
import { initialDesignDeliveryLines, projectInitialDesignDelivery, readInitialDesignPresentation } from './utils/initial-design-delivery';
import {
  buildLiveGoalStatusSnapshot,
  formatGoalStatusJson,
  formatGoalStatusText,
  generateProgressMarkdown,
  resolveLatestRunId,
  runStatusWatchLoop,
} from './utils/goal-progress';
import { assessFeature, assessmentReasons } from './utils/feature-assessment';
import { createGoalWaitReader, parseGoalWaitCursor, waitForGoalStatus } from './utils/goal-status-wait';

async function main(): Promise<number> {
  const argv = minimist(process.argv.slice(2), {
    string: ['feature', 'run-id', 'project-root', 'after', 'timeout-ms'],
    boolean: ['json', 'markdown', 'watch', 'wait', 'help'],
    alias: { f: 'feature', h: 'help' },
    default: { 'run-id': 'latest' },
  });

  if (argv.help) {
    console.log(`
Goal status — progress projection reader

  npx ts-node scripts/goal-status.ts --feature <f> [--run-id latest|id] [--project-root <root>] [--json|--markdown] [--watch] [--tail N] [--max-ticks N]
  npx ts-node scripts/goal-status.ts --feature <f> --run-id <id> --wait --json [--after <cursor>] [--timeout-ms N]
  --wait 默认观察60分钟，原请求终态或需外界处理时提前返回；--timeout-ms 正数可调整本段长短。
  到期返回 timeout/最近状态/cursor，用 --after 续等；不终止或重启后台任务。
`);
    return 0;
  }

  const feature = argv.feature ? String(argv.feature) : '';
  if (!feature) {
    console.error('[goal-status] BLOCKER: --feature required');
    return 1;
  }

  const requestedProjectRoot = String(argv['project-root'] ?? '').trim();
  const layout = requestedProjectRoot
    ? inferRepoLayout(requestedProjectRoot)
    : detectRepoLayout(__dirname);
  const projectRoot = layout.projectRoot;
  const frameworkRoot = layout.frameworkRoot;
  const cfg = loadFrameworkConfig(projectRoot);
  const featuresDir = cfg.paths.features_dir ?? 'doc/features';
  let workflow = resolveWorkflowSpec(projectRoot, { config: cfg, frameworkRoot });

  let runId = String(argv['run-id'] ?? 'latest');
  if (argv.after && runId === 'latest') runId = parseGoalWaitCursor(String(argv.after)).requested_run_id;
  if (runId === 'latest') {
    const latest = resolveLatestRunId(projectRoot, featuresDir, feature);
    if (!latest) {
      console.error(`[goal-status] no goal runs for feature ${feature}`);
      return 1;
    }
    runId = latest;
  }

  let manifest;
  try {
    manifest = loadGoalRunManifestFromRun(projectRoot, runId, { feature, featuresDir });
    if (!isInitialDesignManifest(manifest)) workflow = workflowForExistingRun(workflow, manifest, frameworkRoot, projectRoot);
  } catch (e) {
    console.error((e as Error).message);
    return 1;
  }

  const tailN = Number(argv.tail) || 0;
  const watch = Boolean(argv.watch);
  const maxTicks = Number(argv['max-ticks']) || 0;
  const wantJson = Boolean(argv.json);
  const wantMd = Boolean(argv.markdown);

  if (argv.wait) {
    if (watch) throw new Error('[goal-status] --wait and --watch are separate display modes');
    const timeoutMs = argv['timeout-ms'] === undefined ? undefined : Number(argv['timeout-ms']);
    if (timeoutMs !== undefined && (!Number.isFinite(timeoutMs) || timeoutMs <= 0)) throw new Error('[goal-status] --timeout-ms must be positive');
    const cancel = new AbortController();
    const onCancel = () => cancel.abort();
    process.once('SIGINT', onCancel);
    process.once('SIGTERM', onCancel);
    try {
      const read = createGoalWaitReader({ projectRoot, frameworkRoot, featuresDir, feature, runId });
      const result = await waitForGoalStatus({ projectRoot, feature, runId, after: argv.after, timeoutMs, signal: cancel.signal,
        read });
      if (wantJson) console.log(JSON.stringify(result, null, 2));
      else {
        const observation = result.observation;
        const snapshot = observation?.snapshot;
        const disposition = snapshot && 'kind' in snapshot && snapshot.kind === 'initial_design_delivery'
          ? snapshot.current_disposition : undefined;
        const candidate = disposition && 'candidateSha256' in disposition ? disposition.candidateSha256 : undefined;
        const presentation = observation && disposition && readInitialDesignPresentation(projectRoot, observation.feature, observation.run_id,
          typeof candidate === 'string' ? candidate : undefined);
        const wait = presentation ? presentation.wait : undefined;
        const next = wait?.next ?? (presentation && observation?.stopped ? '在原运行报告核对停止原因及后续条件。'
          : presentation && presentation.verification && snapshot?.next_action === 'construction'
          ? '继续独立核验原请求' : snapshot?.next_action);
        console.log([`Goal ${observation?.feature ?? feature} · run ${observation?.run_id ?? runId}`,
          `等待结果：${result.reason}；状态：${observation?.status ?? 'UNKNOWN'}；完成：${observation?.complete ?? false}`,
          ...(wait ? wait.causes.map(cause => `${cause.step}待补：${cause.detail}${cause.owner ? `；负责方 ${cause.owner}` : ''}`
            + (cause.original ? `；原件 ${cause.original}` : '')) : [result.detail]),
          next ? `下一步：${next}` : null,
          result.cursor ? `cursor=${result.cursor}` : null].filter(Boolean).join('\n'));
      }
      return result.reason === 'read_error' ? 1 : result.reason === 'cancelled' ? 130 : 0;
    } finally {
      process.removeListener('SIGINT', onCancel);
      process.removeListener('SIGTERM', onCancel);
    }
  }
  if (argv.after || argv['timeout-ms'] !== undefined) throw new Error('[goal-status] --after/--timeout-ms require --wait');

  const renderOnce = (): void => {
    if (isInitialDesignManifest(manifest)) {
      const delivery = projectInitialDesignDelivery({ projectRoot, frameworkRoot, manifest });
      if (wantJson) console.log(JSON.stringify(delivery, null, 2));
      else console.log(initialDesignDeliveryLines(delivery, projectRoot).join('\n'));
      return;
    }
    const snapshot = buildLiveGoalStatusSnapshot({
      projectRoot,
      manifest,
      workflow,
      featuresDir,
      feature,
      runId,
      tailN: tailN > 0 ? tailN : undefined,
    });

    if (wantJson) {
      console.log(formatGoalStatusJson(snapshot));
      return;
    }

    if (wantMd) {
      console.log(generateProgressMarkdown(snapshot));
      return;
    }

    console.log(formatGoalStatusText(snapshot, feature, runId));

    // goal-fakepass-hardening t8 / plan b2d7f4e9 §3.5：feature 级完成状态——唯一入口 assessFeature
    // （expectedChain 由 workflow SSOT 独立解析；禁止消费文件存在性/自报字段）。
    try {
      const a = assessFeature(projectRoot, feature, { frameworkRoot, runId });
      if (a.complete) {
        console.log('feature_status=FEATURE_COMPLETED (verify=VALID)');
      } else {
        const reasons = assessmentReasons(a);
        const brief = reasons.slice(0, 3).join('；');
        console.log(
          `feature_status=FEATURE_INCOMPLETE (record=${a.record.state}${brief ? `; ${brief}${reasons.length > 3 ? '…' : ''}` : ''})`,
        );
      }
    } catch (err) {
      console.log(`feature_status=FEATURE_INCOMPLETE (verify 失败：${(err as Error).message})`);
    }
  };

  if (watch) {
    await runStatusWatchLoop({
      render: () => {
        try {
          console.clear();
        } catch {
          /* non-TTY */
        }
        renderOnce();
      },
      maxTicks,
    });
    return 0;
  }

  renderOnce();
  return 0;
}

void main()
  .then((code) => process.exit(code))
  .catch((err) => {
    console.error((err as Error).message ?? err);
    process.exit(1);
  });
