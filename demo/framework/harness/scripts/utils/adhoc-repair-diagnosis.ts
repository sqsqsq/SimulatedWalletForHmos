import { ADHOC_FEATURE } from './adhoc-canonical-paths';
import {
  isDeviceTestBuildOk,
  runDeviceTestAppBuild,
} from '../../../profiles/hmos-app/harness/providers/device-test-build';
import { installDeviceTestApp } from '../../../profiles/hmos-app/harness/providers/device-test-install';
const FORCE_INSTALL_ENV = 'HARNESS_DEVICE_TEST_FORCE_INSTALL';

export interface AdhocCurrentBuildResult {
  ok: boolean;
  hapPath: string | null;
  hapSha256Full: string | null;
  reason?: string;
}

export function installCurrentBuildForAdhoc(
  opts: { projectRoot: string; harnessRoot: string; frameworkRoot?: string; log?: (line: string) => void },
  deps: { build?: typeof runDeviceTestAppBuild; install?: typeof installDeviceTestApp } = {},
): AdhocCurrentBuildResult {
  const log = opts.log ?? ((): void => {});
  const target = {
    projectRoot: opts.projectRoot,
    harnessRoot: opts.harnessRoot,
    frameworkRoot: opts.frameworkRoot,
    feature: ADHOC_FEATURE,
    phase: 'testing',
  };
  // 不传 product / buildMode：由 provider 内的同一解析器决定（与 testing 同源）
  const build = (deps.build ?? runDeviceTestAppBuild)(target);
  // 与 check-testing 的 deviceTestGateCompileOk 同一判据：复用同源 HAP 或真实构建成功
  if (!(build.reused === true || isDeviceTestBuildOk(build.hvigor)) || !build.hapPath) {
    const detail = build.productSelection?.source === 'unresolved'
      ? build.hvigor.logExcerpt
      : [`product=${build.resolvedProduct} buildMode=${build.resolvedBuildMode}`,
          ...(build.hvigor.errors ?? []).map(e => e.message), ...(build.hvigor.diagnostics ?? []),
          build.artifactValidation ? JSON.stringify(build.artifactValidation) : '',
          `命令：${build.hvigor.command ?? '(未知)'}；元数据：${build.hvigor.metaPath ?? '(无)'}`,
          build.hvigor.environment ? `有效环境：${JSON.stringify(build.hvigor.environment)}` : '',
          build.hvigor.logExcerpt, build.hvigor.logPath ? `日志：${build.hvigor.logPath}` : '']
        .filter(Boolean).join('\n') || `exit=${build.hvigor.exitCode ?? 'null'}`;
    return { ok: false, hapPath: null, hapSha256Full: null, reason: `[adhoc] 当前构建出包失败，未装机：\n${detail}` };
  }
  log(`product=${build.resolvedProduct} build_mode=${build.resolvedBuildMode} hap=${build.hapPath}${build.reused ? '（复用同源 HAP）' : ''}`);

  const prior = process.env[FORCE_INSTALL_ENV];
  process.env[FORCE_INSTALL_ENV] = '1';
  let install: ReturnType<typeof installDeviceTestApp>;
  try {
    install = (deps.install ?? installDeviceTestApp)({ ...target, hapPath: build.hapPath, buildReused: build.reused === true });
  } finally {
    if (prior === undefined) delete process.env[FORCE_INSTALL_ENV];
    else process.env[FORCE_INSTALL_ENV] = prior;
  }
  if (!install.ok) {
    return {
      ok: false,
      hapPath: build.hapPath,
      hapSha256Full: install.hapSha256Full ?? null,
      reason: `[adhoc] 当前构建装机失败：\n${install.errors.map(e => e.message).join('\n') || '(无诊断)'}`,
    };
  }
  log(`hap_sha256_full=${install.hapSha256Full ?? '(不可读)'}`);
  return { ok: true, hapPath: build.hapPath, hapSha256Full: install.hapSha256Full ?? null };
}
