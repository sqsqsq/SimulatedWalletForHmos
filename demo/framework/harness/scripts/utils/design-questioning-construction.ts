import * as fs from 'fs';
import * as path from 'path';
import { extractAcceptanceIdRefs } from './check-acceptance';
import { resolveBlueprintPointer, stableAddressIndex } from './blueprint-addressing';
import { asRecord, asRecords, asStrings, type BlueprintRecord } from './component-blueprint-model';
import { loadCanonicalBlueprint, resolveComponentBlueprintRefFromLoaded } from './component-blueprint-path';
import { asChangeUnitArtifact, enumerateCanonicalChangeUnits, parseChangeUnitFeatureId } from './change-unit-path';
import { readPublishedBlueprintQuestioning } from './blueprint-questioning';
import { retiredChangeUnitIds } from './component-closure-inputs';
import { type DeliveryRunFacts } from './delivery-origin';
import { isInitialDesignManifest } from './goal-manifest';
import { filterAuthoritativeEvents, type GoalRunEvent } from './goal-runner-phase';
import { workUnitToolCurrent, workUnitToolDir, type WorkUnitToolObservation } from './work-unit-tools';

/** Match the observed source bytes from the previous independent request to this comparison. */
export function constructionWriteChain(runs: readonly DeliveryRunFacts[], questioningStart?: string, observationTime?: string) {
  type Write = { before: unknown; after: unknown; producer: unknown; preimage: unknown; run: DeliveryRunFacts; time: number; windowKnown: boolean };
  const byPath = new Map<string, Write[]>();
  const since = Date.parse(questioningStart ?? '');
  const until = observationTime === undefined ? Infinity : Date.parse(observationTime);
  const key = (file: string) => process.platform === 'win32' ? file.replace(/\\/g, '/').toLowerCase() : file;
  const hash = (value: unknown) => value === null || typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
  if (Number.isFinite(since) && until > since) for (const run of runs) {
    if (isInitialDesignManifest(run.manifest)) continue;
    const starts = new Map<string, GoalRunEvent>();
    const lastByPath = new Map<string, number>();
    for (const event of filterAuthoritativeEvents(run.events)) {
      if (event.type === 'agent_invoke_start' && event.invoke_id) starts.set(event.invoke_id, event);
      if (event.type !== 'phase_write_observed') continue;
      const time = Date.parse(event.ts ?? '');
      if (time >= until) continue;
      const start = event.invoke_id && starts.get(event.invoke_id);
      const startTime = Date.parse((start && start.ts) || '');
      const windowKnown = !!start && event.phase === start.phase && startTime > since && time >= startTime
        && (!event.run_id || event.run_id === run.manifest.run_id);
      const record = asRecord(event);
      for (const [rows, producer] of [[record?.owned, undefined], [record?.produced, record?.producer]]) {
        for (const row of asRecords(rows)) {
          if (typeof row.path !== 'string') continue;
          const file = key(row.path);
          if (time < since && !(startTime >= since) && !lastByPath.has(file)) continue;
          const writes = byPath.get(file) ?? [];
          writes.push({ before: row.pre_sha256, after: row.post_sha256, producer, preimage: row.preimage_base64, run, time,
            windowKnown: windowKnown && time >= (lastByPath.get(file) ?? since) });
          byPath.set(file, writes);
          lastByPath.set(file, time);
        }
      }
    }
  }
  for (const writes of byPath.values()) writes.sort((left, right) => left.time - right.time);
  return (relative: string, before: string | null, after: string | null): readonly Write[] | undefined => {
    const writes = byPath.get(key(relative));
    if (!writes?.length) return;
    let current: unknown = before;
    let previous: Write | undefined;
    for (const write of writes) {
      if (!write.windowKnown || !hash(write.after) || write.before !== current || write.before === write.after
        || previous?.time === write.time && previous.run !== write.run) return;
      current = write.after;
      previous = write;
    }
    if (current === after) return writes;
  };
}

/** Read the existing CU request and machine report together. A check remains a fact about its own inputs. */
export function constructionQuestioningEvidence(projectRoot: string, frameworkRoot: string, blueprintId: string,
  runs: readonly DeliveryRunFacts[] = []): { instruction: string; files: string[] } | undefined {
  const files = new Set<string>();
  const rows: unknown[] = [];
  const relative = (file: string) => path.relative(projectRoot, file).replace(/\\/g, '/');
  for (const run of runs) {
    const { feature, run_id: runId, report_dir: reportDir } = run.manifest;
    if (feature === blueprintId) continue;
    const runDir = path.resolve(projectRoot, reportDir);
    const events = filterAuthoritativeEvents(run.events);
    for (const event of events) {
      if (event.type !== 'harness_end') continue;
      const observed = asRecord(event)?.work_unit_tool_result as WorkUnitToolObservation | undefined;
      if (!observed?.executed || !['compile', 'ut'].includes(observed.operation)
        || observed.invoke_id !== event.invoke_id || event.phase !== observed.operation) continue;
      const start = events.find(item => item.type === 'harness_start' && item.invoke_id === event.invoke_id && item.phase === event.phase);
      const candidate = asRecord(start)?.candidate_sha256;
      if (!candidate || candidate !== asRecord(event)?.candidate_sha256 || !workUnitToolCurrent(projectRoot, frameworkRoot, observed)) continue;
      const directory = workUnitToolDir(projectRoot, feature, runId, observed.operation, observed.invoke_id);
      const file = path.join(directory, observed.operation === 'compile' ? 'compile-report.json' : 'script-report.json');
      const report = relative(file);
      if (!observed.evidence.some(ref => ref.path === report) || !fs.existsSync(file)) continue;
      files.add(file);
      rows.push({ feature, run_id: runId, operation: observed.operation, candidate_sha256: candidate,
        report, result: observed.successful ? 'passed' : 'failed', observations: observed.observations?.map(ref => ref.path) ?? [] });
    }
  }
  if (!rows.length) return;
  return { files: [...files], instruction: '## 工作单元工具事实\n按报告所绑定的用例和候选核对真实检查、失败及未执行状态。写入权限由同一请求的作者签发原件确定。\n' + JSON.stringify(rows, null, 2) };
}

function acceptanceRowAt(blueprint: BlueprintRecord, pointer: string): BlueprintRecord | undefined {
  for (let at = pointer; at.startsWith('/'); at = at.slice(0, at.lastIndexOf('/'))) {
    const row = asRecord(resolveBlueprintPointer(blueprint, at)?.value);
    if (typeof row?.id === 'string' && /\/acceptance\/(?:criteria|boundaries|performance)\/\d+$/.test(at)) return row;
  }
}

export function questioningConstructionHandoff(blueprint: BlueprintRecord, result: BlueprintRecord,
  projectRoot: string, canonicalPath: string): BlueprintRecord[] {
  const counts = new Map<string, Set<BlueprintRecord>>();
  for (const target of stableAddressIndex(blueprint).values()) {
    const acceptance = asRecord(target.acceptance);
    for (const row of ['criteria', 'boundaries', 'performance'].flatMap(key => asRecords(acceptance?.[key]))) {
      if (typeof row.id !== 'string') continue;
      const id = row.id.toUpperCase(), rows = counts.get(id) ?? new Set<BlueprintRecord>();
      rows.add(row); counts.set(id, rows);
    }
  }
  return asRecords(result.items).flatMap(item => {
    if (item.disposition !== 'answered_with_evidence' || typeof item.answer !== 'string') return [];
    const refs = asStrings(item.verification_refs);
    const pointers = refs.flatMap(ref => {
      const fragment = ref.indexOf('#/');
      if (fragment > 0 && path.relative(canonicalPath, path.resolve(projectRoot, ref.slice(0, fragment)))) return [];
      const pointer = fragment >= 0 ? ref.slice(fragment + 1) : ref.replace(/^blueprint:(?=\/)/, '');
      const row = acceptanceRowAt(blueprint, pointer);
      return typeof row?.id === 'string' ? [{ id: row.id.toUpperCase(), pointer }] : [];
    });
    return item.answer.split(/\r?\n/).flatMap(line => {
      const match = /^\s*(?:-\s*)?施工交接 (acceptance:[A-Z0-9_-]+)[：:]\s*(\S.*)$/i.exec(line);
      if (!match || !refs.includes(match[1])) return [];
      const id = match[1].slice('acceptance:'.length).toUpperCase();
      const rows = counts.get(id);
      if (!rows || !extractAcceptanceIdRefs(id).includes(id)) return [];
      const exact = rows.size > 1 ? [...new Set(pointers.filter(row => row.id === id).map(row => row.pointer))] : [];
      return [{ acceptance_id: id, step: match[2], question_id: String(item.question_id ?? item.scope_ref),
        ...(exact.length ? { verification_refs: exact } : {}) }];
    });
  });
}

/** Only explicitly tagged construction steps with an active, unambiguous CU acceptance owner reach plan. */
export function changeUnitQuestioningPlanHandoff(projectRoot: string, feature: string): string[] {
  try {
    const { blueprintId, changeUnitId } = parseChangeUnitFeatureId(feature);
    const loaded = loadCanonicalBlueprint(projectRoot, blueprintId);
    const questioning = asRecord(asRecord(loaded.blueprint.review_summary)?.questioning);
    const handoff = asRecords(questioning?.handoff);
    if (!handoff.length || readPublishedBlueprintQuestioning(projectRoot, loaded.blueprint, loaded.canonicalPath).issues.length) return [];
    const rowsById = new Map<string, Array<{ cu: string; row: BlueprintRecord; predicate: boolean }>>();
    const retired = retiredChangeUnitIds(projectRoot, blueprintId);
    for (const unit of enumerateCanonicalChangeUnits(projectRoot, blueprintId)) {
      const cu = asChangeUnitArtifact(unit.changeUnit);
      if (retired.has(cu.change_unit_id)) continue;
      let targets: unknown[];
      try {
        resolveComponentBlueprintRefFromLoaded(loaded, cu.component_blueprint_ref);
        targets = cu.design_refs.map(ref => resolveComponentBlueprintRefFromLoaded(loaded, ref).target);
      } catch { continue; }
      const predicateIds = new Set(cu.target_predicates.flatMap(predicate => predicate.verification_refs.flatMap(extractAcceptanceIdRefs)));
      for (const target of targets) {
        const acceptance = asRecord(asRecord(target)?.acceptance);
        for (const row of ['criteria', 'boundaries', 'performance'].flatMap(key => asRecords(acceptance?.[key]))) {
          if (typeof row.id !== 'string') continue;
          const id = row.id.toUpperCase();
          if (!rowsById.has(id)) rowsById.set(id, []);
          rowsById.get(id)!.push({ cu: cu.change_unit_id, row, predicate: predicateIds.has(id) });
        }
      }
    }
    const reminders = handoff.flatMap(item => {
      const id = String(item.acceptance_id);
      if (typeof item.step !== 'string' || !item.step.trim() || typeof item.question_id !== 'string') return [];
      const refs = asStrings(item.verification_refs);
      const exact = refs.map(ref => acceptanceRowAt(loaded.blueprint, ref));
      const rows = rowsById.get(id) ?? [];
      const candidates = refs.length ? rows.filter(({ row }) => exact.includes(row)) : rows;
      if (new Set(candidates.map(({ row }) => row)).size !== 1) return [];
      const predicates = candidates.filter(row => row.predicate);
      const owners = new Set((predicates.length ? predicates : candidates).map(({ cu }) => cu));
      return owners.size === 1 && owners.has(changeUnitId) ? [`- ${id}：${item.step}（原质询 ${item.question_id}）`] : [];
    });
    return reminders.length ? ['## 已采纳的质询施工交接（本 CU 的 plan）',
      '依据本 CU 的 typed 验收，将以下施工前置和用例步骤写入对应计划并交原验证责任方。当前原需求及 AC 仍是业务承诺的权威来源。', ...new Set(reminders)] : [];
  } catch { return []; }
}
