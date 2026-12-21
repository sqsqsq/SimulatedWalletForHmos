'use strict';

const path = require('node:path');
const { spawn } = require('node:child_process');
const { pathToFileURL } = require('node:url');

const STORY_TOOL = 'story_tool';
const maxResultBytes = 64 * 1024;
const unavailable = reason => ({ status: 'waiting', reason, unlock_condition: 'Check the authorized Story tool and continue the same request.' });

function invokeStoryTool(root, args, signal) {
  if (signal?.aborted) return Promise.resolve(unavailable('action_cancelled'));
  const harness = path.resolve(__dirname, '../../harness');
  const env = {};
  const system = new Set(['PATH', 'PATHEXT', 'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'SYSTEMDRIVE', 'TMP', 'TEMP', 'TMPDIR',
    'LANG', 'LC_ALL', 'LC_CTYPE', 'TZ', 'MAISON_MANAGED_WRITE_REQUEST', 'MAISON_DSH_OPAQUE_INPUTS']);
  for (const [key, value] of Object.entries(process.env)) if (system.has(key.toUpperCase())) env[key] = value;
  env.TS_NODE_PROJECT = path.join(harness, 'tsconfig.json');
  const child = spawn('node', ['-r', path.join(harness, 'node_modules', 'ts-node', 'register', 'transpile-only'),
    path.join(harness, 'scripts', 'check-component-blueprint.ts'), '--story-tool', args.binding_id, '--tool-input', JSON.stringify(args.paths)], {
    cwd: root, env, shell: false, windowsHide: true, stdio: ['pipe', 'pipe', 'ignore'],
  });
  return new Promise(resolve => {
    const chunks = [];
    let bytes = 0, stopping = false;
    const cancel = () => {
      if (stopping) return;
      stopping = true;
      // An EOF is a portable cancellation signal, including on Windows where
      // child.kill('SIGTERM') would terminate Node before its cleanup handler.
      child.stdin.end();
    };
    signal?.addEventListener('abort', cancel, { once: true });
    child.stdin.on('error', () => {});
    child.stdout.on('data', chunk => {
      if (stopping) return;
      bytes += chunk.length;
      if (bytes > maxResultBytes) cancel();
      else chunks.push(chunk);
    });
    const finish = result => {
      signal?.removeEventListener('abort', cancel);
      child.stdin.destroy();
      resolve(result);
    };
    child.once('error', () => finish(unavailable('story_tool_transport_unavailable')));
    child.once('close', code => {
      if (signal?.aborted) return finish(unavailable('action_cancelled'));
      if (bytes > maxResultBytes) return finish(unavailable('action_result_too_large'));
      if (code === 0) {
        try {
          const value = JSON.parse(Buffer.concat(chunks).toString('utf8'));
          if (value && ['success', 'waiting', 'failed'].includes(value.status)) return finish(value);
        } catch { /* Raw process output is never returned to the author. */ }
      }
      finish(unavailable('story_tool_transport_unavailable'));
    });
    if (signal?.aborted) cancel();
  });
}

async function registerStoryTool(ctx, nativeRequire, root, checkPaths) {
  const { defineTool, ToolArgsError } = await import(pathToFileURL(nativeRequire.resolve('@deepseek-ai/dsh-tools')).href);
  const paths = { oneOf: [{ type: 'string' }, { type: 'array', items: { type: 'string' } }], required: true };
  ctx.tools.register(defineTool({
    name: STORY_TOOL,
    description: 'Run a signed local Story tool from the selected extension. Use the binding ID and the actual authorized source and output file paths. Read the returned files to check the result.',
    parameters: {
      binding_id: { type: 'string', required: true, description: 'A local Story tool binding ID listed in this request.' },
      input: { ...paths, description: 'One source file path or an array of source paths in this project.' },
      output: { ...paths, description: 'One output file path or an array of output paths in the signed write scope.' },
    },
    output: {
      schema: { type: 'json' },
      render: (_args, value) => [{ type: 'text', text: JSON.stringify(value) }],
    },
    async execute(args, exec) {
      const admitted = checkPaths(args);
      if (!admitted) throw new ToolArgsError(['Choose a signed Story tool and authorized input and output file paths.']);
      return invokeStoryTool(root, { binding_id: args.binding_id, paths: admitted }, exec.signal);
    },
  }));
}

module.exports = { STORY_TOOL, registerStoryTool };
