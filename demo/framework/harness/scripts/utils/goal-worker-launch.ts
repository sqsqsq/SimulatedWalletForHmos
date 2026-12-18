import * as path from 'path';
import { spawn, spawnSync } from 'child_process';
import { sanitizeSpawnEnv } from './process-integrity';

export function spawnIndependentWorker(entry: string, args: readonly string[], logFd: number,
  spawnChild: typeof spawn = spawn, preload = require.resolve('ts-node/register/transpile-only')) {
  return spawnChild(process.execPath, ['-r', preload, entry, ...args], {
    detached: true, stdio: ['ignore', logFd, logFd], windowsHide: true, cwd: process.cwd(),
    env: { ...sanitizeSpawnEnv(process.env).env, TS_NODE_PROJECT: path.resolve(__dirname, '../../tsconfig.json') },
  });
}

/** An exited launcher keeps the Windows worker out of its waiter's process tree. */
export function launchStandaloneRequestWorker(entry: string, args: readonly string[], logFd: number,
  onError: (error: Error) => void): number | undefined {
  if (process.platform !== 'win32') {
    const child = spawnIndependentWorker(entry, args, logFd);
    child.once('error', onError);
    child.unref();
    return child.pid;
  }
  const launcher = [
    "const child = require('child_process').spawn(process.execPath, process.argv.slice(1),",
    "  { detached: true, stdio: ['ignore', 2, 2], windowsHide: true });",
    "child.once('spawn', () => { process.stdout.write(String(child.pid)); child.unref(); });",
    "child.once('error', error => { console.error(error.message); process.exitCode = 1; });",
  ].join('\n');
  const preload = require.resolve('ts-node/register/transpile-only');
  const child = spawnSync(process.execPath, ['-e', launcher, '--', '-r', preload, entry, ...args], {
    stdio: ['ignore', 'pipe', logFd], encoding: 'utf8', windowsHide: true,
    timeout: 15000, cwd: process.cwd(),
    env: { ...sanitizeSpawnEnv(process.env).env, TS_NODE_PROJECT: path.resolve(__dirname, '../../tsconfig.json') },
  });
  const pid = Number(child.stdout);
  // A helper killed after spawn may still leave a viable worker. The existing feature fence handles its startup.
  if (Number.isInteger(pid) && pid > 0) return pid;
  onError(child.error ?? new Error('Windows 独立启动进程没有提交执行者 PID，请查看原运行日志。'));
  return undefined;
}
