/**
 * device_test.install → provider `hdc_app`
 */
import * as fs from 'fs';
import * as path from 'path';
import { featurePhaseReportsDir } from '../../../../harness/config';
import { computeHapBuildFingerprint, computeHapSha256Full } from '../build-fingerprint';
import type { CapabilityProvider } from './types';
import {
  installHap,
  probeDevices,
  runHdcShellBmDump,
  parseInstalledBundleVersionFromDump,
  loadAppInstallCandidateMeta,
  uninstallBundleViaBm,
  type DeviceProbeResult,
  type HdcInstallResult,
} from '../hdc-runner';
import { detectInstallDowngrade } from '../device-install-diag';

/**
 * S9：testing 链路的运行期锁屏恢复——统一走 device-recovery-bridge，
 * 四个设备边界（UT aa test / UT install / testing install / testing run / warmup）同一语义。
 */
function recoverDeviceLockForTesting(projectRoot: string): ReturnType<typeof import('../device-recovery-bridge').recoverAfterLockFailure> {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const bridge = require('../device-recovery-bridge') as typeof import('../device-recovery-bridge');
  return bridge.recoverAfterLockFailure(projectRoot);
}


export const provider: CapabilityProvider = {
  id: 'hdc_app',
  capability: 'device_test.install',
  exports: ['installDeviceTestApp'],
};

export type DeviceTestInstallOptions = {
  /** 工程根（读取 AppScope/app.json5 做版本预检） */
  projectRoot: string;
  harnessRoot: string;
  frameworkRoot?: string;
  phase: string;
  hapPath: string;
  skipEnvVar?: string;
  /** 上游 build 是否复用已有 HAP（用于装机复用启发） */
  buildReused?: boolean;
  /** Covering the selected HAP does not grant uninstall or data removal. */
  forbidUninstall?: true;
} & ({ feature: string; reportDir?: never; expectedHapSha256Full?: never } | { reportDir: string; feature?: never; expectedHapSha256Full: string });

function installReportDir(opts: DeviceTestInstallOptions): string {
  return opts.reportDir === undefined ? featurePhaseReportsDir(opts.projectRoot, opts.feature, opts.phase, opts.frameworkRoot) : opts.reportDir;
}

export interface DeviceTestInstallResult {
  executed: boolean;
  skippedByEnv?: boolean;
  reused?: boolean;
  probe: DeviceProbeResult;
  install?: HdcInstallResult;
  ok: boolean;
  logPath?: string;
  errors: Array<{ message: string }>;
  /**
   * d9e4b7c1 T2：**调用 hdc install 之前**计算的完整 64 hex HAP 摘要——
   * device-test-evidence 的 build 绑定字段。装机后写 meta 时才算（旧口径）存在
   * "安装中 HAP 被并发重建 → 记到设备上没有的字节"的 TOCTOU；装前计算钉死
   * "装入的就是这些字节"。
   * B08 D2（plan 9b2d5e7c）：装机复用分支同源回传当前 HAP 的完整摘要——它是执行键的输入
   * （check-testing.ts:4431），复用分支回 null 会让代理与外层的执行键交替、复用被"最新一条"
   * 挡住（宿主 run 20260907T063800Z-26c3b0 一小时内真机跑了四遍）。未执行安装路径仍为 null。
   */
  hapSha256Full?: string | null;
}

function envTruthy(name: string): boolean {
  const v = process.env[name]?.trim().toLowerCase();
  return v === '1' || v === 'true' || v === 'yes';
}

function envForceInstall(): boolean {
  return envTruthy('HARNESS_DEVICE_TEST_FORCE_INSTALL');
}

function hapFileFingerprint(hapPath: string): { mtimeMs: number; size: number } | null {
  try {
    const st = fs.statSync(hapPath);
    return { mtimeMs: st.mtimeMs, size: st.size };
  } catch {
    return null;
  }
}
// P0-9a：meta 机器写入 hap 内容指纹（sha256 前 12 hex）。注意：消费侧"当前指纹"仍须现算
// 实际 hap 文件（build-fingerprint.ts），本字段仅供人读/对账——mtime/size 不得作判定新鲜度键。

function writeInstallArtifacts(
  opts: DeviceTestInstallOptions,
  payload: {
    logLines: string[];
    ok: boolean;
    install?: HdcInstallResult;
    bundleName: string;
    candidateVersionCode: number | null;
    candidateVersionName?: string;
    bmDumpExitCode: number;
    deviceInstalledProbe: boolean;
    deviceVersionCodeParsed: number | null;
    deviceParseAmbiguous: boolean;
    downgradeDetected: boolean;
    downgradeBlocked: boolean;
    uninstallAttempted: boolean;
    keepUserData: boolean;
    reused?: boolean;
    hapMtimeMs?: number | null;
    hapSizeBytes?: number | null;
  },
): string | undefined {
  try {
    const reportDir = installReportDir(opts);
    fs.mkdirSync(reportDir, { recursive: true });
    const logAbs = path.join(reportDir, 'hdc-app-install.log');
    fs.writeFileSync(logAbs, payload.logLines.join('\n\n'), 'utf-8');
    const logPath = path.relative(process.cwd(), logAbs).replace(/\\/g, '/');

    const metaAbs = path.join(reportDir, 'device-test-install.meta.json');
    fs.writeFileSync(
      metaAbs,
      JSON.stringify(
        {
          ok: payload.ok,
          exitCode: payload.install?.exitCode ?? null,
          durationMs: payload.install?.durationMs ?? null,
          hapPath: opts.hapPath,
          bundleName: payload.bundleName,
          candidateVersionCode: payload.candidateVersionCode,
          candidateVersionName: payload.candidateVersionName ?? null,
          bmDumpExitCode: payload.bmDumpExitCode,
          deviceInstalledProbe: payload.deviceInstalledProbe,
          deviceVersionCodeParsed: payload.deviceVersionCodeParsed,
          deviceParseAmbiguous: payload.deviceParseAmbiguous,
          downgradeDetected: payload.downgradeDetected,
          downgradeBlocked: payload.downgradeBlocked,
          uninstallAttempted: payload.uninstallAttempted,
          uninstallKeepUserData: payload.keepUserData,
          installDiagnosisKind: payload.install?.diagnosis?.kind ?? null,
          reused: Boolean(payload.reused),
          hapMtimeMs: payload.hapMtimeMs ?? null,
          hapSizeBytes: payload.hapSizeBytes ?? null,
          hapSha256: computeHapBuildFingerprint(opts.hapPath),
          timestamp: new Date().toISOString(),
        },
        null,
        2,
      ),
      'utf-8',
    );
    return logPath;
  } catch {
    return undefined;
  }
}

/** A byte-identical rebuilt HAP changes local stat fields, not the recorded physical installation. */
export function adoptInstallMetadataForExecutionReuse(opts: DeviceTestInstallOptions, expectedHapSha256Full: string): boolean {
  const metaPath = path.join(installReportDir(opts), 'device-test-install.meta.json');
  const temporary = `${metaPath}.${process.pid}.tmp`;
  try {
    if (!/^[a-f0-9]{64}$/i.test(expectedHapSha256Full)) return false;
    const prior = JSON.parse(fs.readFileSync(metaPath, 'utf8')) as Record<string, unknown>;
    const stat = fs.statSync(opts.hapPath);
    if (prior.ok !== true || typeof prior.hapSha256 !== 'string' || !prior.hapSha256
      || !expectedHapSha256Full.startsWith(prior.hapSha256.toLowerCase())
      || computeHapSha256Full(opts.hapPath) !== expectedHapSha256Full) return false;
    fs.writeFileSync(temporary, JSON.stringify({ ...prior, reused: true, hapPath: opts.hapPath,
      hapMtimeMs: stat.mtimeMs, hapSizeBytes: stat.size }, null, 2) + '\n', 'utf8');
    fs.renameSync(temporary, metaPath);
    return true;
  } catch { try { fs.unlinkSync(temporary); } catch { /* Preserve the prior physical record. */ } return false; }
}

/** plan b3d7e5a1 T3（codex P1）：设备 versionCode 的唯一展示口径——null 永远写成未解析，不写成确定值。 */
export function describeDeviceVersionCode(parse: { versionCode: number | null; versionCodeUnknownReason?: 'parsed_zero' }): string {
  if (parse.versionCode !== null) return String(parse.versionCode);
  return parse.versionCodeUnknownReason === 'parsed_zero' ? '(未解析：bm dump 报 0，按 unknown)' : '(未解析)';
}

/** 复用装机的版本判据：设备/候选任一未知即不比较，只有确定值不等才拒绝复用。 */
export function installVersionAllowsReuse(deviceVersionCode: number | null, candidateVersionCode: number | null): boolean {
  return deviceVersionCode === null || candidateVersionCode === null || deviceVersionCode === candidateVersionCode;
}

/** 复用装机的日志行：版本未知时明说 unknown，绝不写"同 versionCode"。 */
export function describeInstallReuse(parse: { versionCode: number | null; versionCodeUnknownReason?: 'parsed_zero' }, candidateVersionCode: number | null): string {
  const device = describeDeviceVersionCode(parse);
  const versionClause = parse.versionCode === null
    ? `设备 versionCode ${device}，按 HAP 指纹 + bundle 复用，不断言版本相同`
    : candidateVersionCode === null
      ? `设备 versionCode=${device}，候选未声明 versionCode，按 HAP 指纹 + bundle 复用`
      : `设备 versionCode=${device} 与候选一致`;
  return `[reuse] 跳过 hdc install：HAP 未变且设备已装同 bundle；${versionClause}`;
}

export function installDeviceTestApp(opts: DeviceTestInstallOptions): DeviceTestInstallResult {
  const skipEnv = opts.skipEnvVar ?? 'HARNESS_SKIP_DEVICE_TEST_INSTALL';
  const errors: Array<{ message: string }> = [];

  if (process.env[skipEnv]) {
    return {
      executed: false,
      skippedByEnv: true,
      probe: probeDevices(),
      ok: false,
      errors: [{ message: `环境变量 ${skipEnv} 已设置；不允许作为 testing 阶段出口，请去掉后重跑。` }],
    };
  }

  const probe = probeDevices();
  if (!probe.hdcPresent) {
    return {
      executed: false,
      probe,
      ok: false,
      errors: [{ message: '未找到 hdc（HarmonyOS Device Connector）。请将 DevEco SDK toolchains 加入 PATH。' }],
    };
  }
  if (!probe.available) {
    return {
      executed: false,
      probe,
      ok: false,
      errors: [
        {
          message:
            '无在线设备或模拟器（hdc list targets 为空）。请先连接真机/模拟器后再跑 testing harness。',
        },
      ],
    };
  }

  if (!opts.hapPath?.trim() || !fs.existsSync(opts.hapPath)) {
    return {
      executed: false,
      probe,
      ok: false,
      errors: [{ message: `HAP 不存在或路径无效：${opts.hapPath ?? '(空)'}` }],
    };
  }

  const hapFp = hapFileFingerprint(opts.hapPath);
  const reportDir = installReportDir(opts);
  const prevMetaPath = path.join(reportDir, 'device-test-install.meta.json');
  type PrevInstallMeta = {
    hapMtimeMs?: number | null;
    hapSizeBytes?: number | null;
    bundleName?: string;
    candidateVersionCode?: number | null;
    deviceVersionCodeParsed?: number | null;
    deviceInstalledProbe?: boolean;
  };
  let prevMeta: PrevInstallMeta | null = null;
  if (fs.existsSync(prevMetaPath)) {
    try {
      prevMeta = JSON.parse(fs.readFileSync(prevMetaPath, 'utf-8')) as PrevInstallMeta;
    } catch {
      prevMeta = null;
    }
  }

  const uninstallBefore = !opts.forbidUninstall && envTruthy('HARNESS_DEVICE_TEST_UNINSTALL_BEFORE_INSTALL');
  const keepUserData = envTruthy('HARNESS_DEVICE_TEST_UNINSTALL_KEEP_DATA');

  let candidate: ReturnType<typeof loadAppInstallCandidateMeta>;
  try {
    candidate = loadAppInstallCandidateMeta(opts.projectRoot);
  } catch (e) {
    return {
      executed: false,
      probe,
      ok: false,
      errors: [{ message: `读取应用版本元数据失败：${(e as Error).message}` }],
    };
  }

  const bmDump = runHdcShellBmDump(candidate.bundleName);
  const installedParse = parseInstalledBundleVersionFromDump(bmDump.output);

  const devVc = installedParse.versionCode;
  const candVc = candidate.versionCode;

  /** bm dump 报 0 已在解析边界归 null（plan b3d7e5a1 T3），仅在可确信更高版本已装时判降级。 */
  const downgradeDetected = detectInstallDowngrade(candVc, installedParse);

  const versionAllowsReuse = installVersionAllowsReuse(devVc, candVc);

  const canReuseInstall =
    !envForceInstall() &&
    !uninstallBefore &&
    !downgradeDetected &&
    Boolean(opts.buildReused) &&
    hapFp !== null &&
    prevMeta !== null &&
    prevMeta.hapMtimeMs === hapFp.mtimeMs &&
    prevMeta.hapSizeBytes === hapFp.size &&
    prevMeta.bundleName === candidate.bundleName &&
    prevMeta.candidateVersionCode === candVc &&
    prevMeta.deviceInstalledProbe === true &&
    installedParse.installed &&
    versionAllowsReuse;

  if (canReuseInstall) {
    // B08 D2：与真装分支同源（computeHapSha256Full(opts.hapPath)）——执行键的 HAP 输入不因复用而空
    const reusedHapSha256Full = computeHapSha256Full(opts.hapPath);
    const logLines = [
      `[hap] ${opts.hapPath}`,
      describeInstallReuse(installedParse, candVc),
      `[hap_fp] mtimeMs=${hapFp!.mtimeMs} size=${hapFp!.size}`,
      `[hap_sha256_full] ${reusedHapSha256Full ?? '(不可读)'}`,
    ];
    const logPath = writeInstallArtifacts(opts, {
      logLines,
      ok: true,
      bundleName: candidate.bundleName,
      candidateVersionCode: candVc,
      candidateVersionName: candidate.versionName,
      bmDumpExitCode: bmDump.exitCode,
      deviceInstalledProbe: installedParse.installed,
      deviceVersionCodeParsed: devVc,
      deviceParseAmbiguous: Boolean(installedParse.ambiguous),
      downgradeDetected: false,
      downgradeBlocked: false,
      uninstallAttempted: false,
      keepUserData,
      reused: true,
      hapMtimeMs: hapFp!.mtimeMs,
      hapSizeBytes: hapFp!.size,
    });
    return {
      executed: false,
      reused: true,
      probe,
      ok: true,
      logPath,
      errors: [],
      hapSha256Full: reusedHapSha256Full,
    };
  }

  const logLines: string[] = [];
  logLines.push(`[hap] ${opts.hapPath}`);
  if (opts.reportDir && process.env.HARNESS_HDC_TARGET) logLines.push(`[install target] ${process.env.HARNESS_HDC_TARGET}`);
  logLines.push(`[device] hdcPresent=${probe.hdcPresent} available=${probe.available} targets=${probe.targets.join(',')}`);
  logLines.push(
    `[candidate] bundle=${candidate.bundleName} versionCode=${candVc === null ? '(未声明)' : String(candVc)} versionName=${candidate.versionName ?? '(无)'}`,
  );
  logLines.push(
    `[bm_dump] exit=${bmDump.exitCode} installed=${installedParse.installed} deviceVersionCode=${describeDeviceVersionCode(installedParse)} ambiguous=${Boolean(installedParse.ambiguous)}`,
  );
  logLines.push('[bm_dump_raw]', bmDump.output.slice(0, 50_000));

  let uninstallAttempted = false;

  const runUninstallOnce = (): void => {
    if (!uninstallBefore || uninstallAttempted) {
      return;
    }
    uninstallAttempted = true;
    const ur = uninstallBundleViaBm(candidate.bundleName, { keepUserData });
    logLines.push(
      `$ hdc shell bm uninstall -n ${candidate.bundleName}${keepUserData ? ' -k' : ''}\nexit=${ur.exitCode}\n${ur.output}`,
    );
  };

  let install: HdcInstallResult | undefined;
  let ok = false;
  let downgradeBlocked = false;
  let hapSha256Full: string | null = null;
  const installCandidate = (uninstallFirst = false): HdcInstallResult => {
    hapSha256Full = computeHapSha256Full(opts.hapPath);
    logLines.push(`[hap_sha256_full_pre_install] ${hapSha256Full ?? '(不可读)'}`);
    if (opts.expectedHapSha256Full !== undefined && hapSha256Full !== opts.expectedHapSha256Full) {
      return { ok: false, exitCode: -1, durationMs: 0, output: '待装 HAP 字节与当前构建凭据不符，未执行安装。' };
    }
    if (uninstallFirst) runUninstallOnce();
    return installHap(opts.hapPath);
  };

  if (downgradeDetected && !uninstallBefore) {
    downgradeBlocked = true;
    errors.push({
      message: [
        'device_test.install：检测到设备上已安装版本高于本次待装包（降级场景）。',
        `  bundleName=${candidate.bundleName}`,
        `  设备端 versionCode=${devVc}（解析自 bm dump），工程 AppScope/app.json5 versionCode=${candVc}。`,
        '可选处理方式：',
        '  1) 提高 app.json5 的 versionCode 后重新编译再打 HAP；',
        `  2) 手动卸载设备应用：hdc shell bm uninstall -n ${candidate.bundleName}；`,
        '  3) 自动化卸载重装（慎用，可能丢失数据）：设置 HARNESS_DEVICE_TEST_UNINSTALL_BEFORE_INSTALL=1（需保留用户数据时再加 HARNESS_DEVICE_TEST_UNINSTALL_KEEP_DATA=1）后重跑 testing harness。',
      ].join('\n'),
    });
    ok = false;
  } else {
    // P1（四轮 review）：前检必须排在**任何设备变更之前**，且 blocked 后**不得**
    // 落入后续任何设备分支。上一版有两条穿透：
    //   ① 降级场景的 `runUninstallOnce()` 在前检**之前**就卸载了；
    //   ② blocked 只构造失败对象却没短路，公共重试分支
    //      `if (!install.ok && uninstallBefore && ...)` 仍会 bm uninstall + installHap。
    // 现在整段设备操作都收在 `if (!deviceBlocked)` 里，blocked 时一条命令都不发。
    // eslint-disable-next-line @typescript-eslint/no-require-imports
    const bridge = require('../device-recovery-bridge') as typeof import('../device-recovery-bridge');
    const preReady = bridge.ensureReadyBefore(opts.projectRoot);
    logLines.push(`[device-ready/testing-install] ${preReady.note}`);

    if (preReady.blocked) {
      // 构造与"装机时命中锁屏"同形的诊断，让结论层归入 externalBlocked/device_blocked
      install = {
        ok: false,
        exitCode: -1,
        durationMs: 0,
        output: `[device-ready] 装机前置检查判定设备不可用，已阻断：${preReady.note}`,
        diagnosis: {
          kind: preReady.systemSetup ? 'ability_start_failed' : 'device_locked',
          ...(preReady.systemSetup ? { systemSetup: preReady.systemSetup } : {}),
          summary: `设备未就绪——已在装机前阻断（未执行卸载或安装）。${preReady.note}`,
          suggestion: preReady.note,
        },
      };
      ok = false;
      errors.push({ message: `${install.diagnosis!.summary}\n修复建议：${install.diagnosis!.suggestion}` });
      logLines.push(install.output);
    } else {
      install = installCandidate(downgradeDetected && uninstallBefore);

      // S9：**正式 testing 装机链路**的运行期锁屏恢复。此前只有 UT 侧接了，testing
      // 走的是本文件——手机在 testing 装机前刚锁屏时，这里会直接失败且指引指向"查签名"。
      // 与其它边界同款语义：只在锁屏诊断命中时恢复一次，恢复失败如实失败、不重试不切目标。
      if (!install.ok && install.diagnosis?.kind === 'device_locked') {
        const rec = recoverDeviceLockForTesting(opts.projectRoot);
        logLines.push(`[device-recovery/testing-install] ${rec.note}`);
        if (rec.recovered) install = installCandidate();
        else if (rec.systemSetup) install.diagnosis = { kind: 'ability_start_failed', systemSetup: rec.systemSetup, summary: rec.note, suggestion: rec.note };
      }
      logLines.push(install.output);

      // 公共重试：仅在设备可用的前提下才允许卸载重装。
      // **恢复失败后仍是 device_locked 时也不得进来**——那说明设备还锁着。
      if (!install.ok && uninstallBefore && !uninstallAttempted
          && install.diagnosis?.kind !== 'device_locked' && !install.diagnosis?.systemSetup) {
        install = installCandidate(true);
        logLines.push(install.output);
      }

      ok = Boolean(install?.ok);
      if (install && !install.ok) {
        const diagnosis = install.diagnosis;
        errors.push({
          message: opts.expectedHapSha256Full !== undefined && hapSha256Full !== opts.expectedHapSha256Full
            ? install.output : diagnosis
            ? `${diagnosis.summary}\n修复建议：${diagnosis.suggestion}`
            : `hdc install 失败（exit=${install.exitCode}）。`,
        });
      }
    }
  }

  const logPath = writeInstallArtifacts(opts, {
    logLines,
    ok,
    install,
    bundleName: candidate.bundleName,
    candidateVersionCode: candVc,
    candidateVersionName: candidate.versionName,
    bmDumpExitCode: bmDump.exitCode,
    deviceInstalledProbe: installedParse.installed,
    deviceVersionCodeParsed: devVc,
    deviceParseAmbiguous: Boolean(installedParse.ambiguous),
    downgradeDetected,
    downgradeBlocked,
    uninstallAttempted,
    keepUserData,
    reused: false,
    hapMtimeMs: hapFp?.mtimeMs ?? null,
    hapSizeBytes: hapFp?.size ?? null,
  });

  return {
    executed: true,
    reused: false,
    probe,
    install,
    ok,
    logPath,
    errors,
    hapSha256Full,
  };
}
