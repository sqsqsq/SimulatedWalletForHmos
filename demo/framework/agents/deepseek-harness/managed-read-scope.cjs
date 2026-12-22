'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { createHash } = require('node:crypto');
const { createRequire } = require('node:module');
const { pathToFileURL } = require('node:url');
const { CONSTRUCTION_PRODUCT_DOMAIN_SOURCE, workUnitMayWritePath, workUnitWriteDisposition } = require('../shared/work-unit-write-authority.cjs');
const { IMAGE_RESOURCE_TOOL, registerImageResourceTool } = require('./image-resource-tool.cjs');
const { STORY_TOOL, registerStoryTool } = require('./story-tool.cjs');

const localTools = new Set([
  'list_agents', 'send_message', 'wait_agent', 'subagent', 'subagent_fork',
  'team_task_create', 'team_task_list', 'team_task_get', 'team_task_update',
  'todo_write', 'exit_plan_mode', 'skill',
]);
const privateNames = [
  '.git', '.codex', '.cursor', '.claude', '.opencode', '.cac', '.ssh', '.aws',
  '.hylyre', '.mcp.json', '.netrc', '.npmrc', '.ohpmrc', 'framework.local.json',
  '.env', '.env.*', '.credentials', '.credentials.*', 'credentials', 'credentials.*',
];
const nativeHomes = ['.dsh', '.agents'];
const controlNames = [
  'manifest.json', 'run-control.json', 'events.jsonl', 'agent-events.jsonl',
  'agent-output.log', 'agent-stderr.log', 'accepted-agent-events-e*.jsonl', 'execution-report-e*.json',
  'phase-execute-request.json', 'request-e*.json', 'binding-e*.json', '.run-control.mutex',
];
const fileTools = new Set(['read', 'read_image', 'write', 'edit']);
const searchTools = new Set(['glob', 'grep']);
const sha256 = bytes => createHash('sha256').update(bytes).digest('hex');
const denial = 'This operation is outside the materials authorized for this managed DSH request.';

function within(root, file) {
  const relative = path.relative(root, file);
  return relative === '' || !path.isAbsolute(relative) && relative !== '..' && !relative.startsWith('..' + path.sep);
}

function physical(file) {
  let parent = file;
  const suffix = [];
  for (;;) {
    try {
      return path.join(fs.realpathSync.native(parent), ...suffix);
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
      const next = path.dirname(parent);
      if (next === parent) throw error;
      suffix.unshift(path.basename(parent));
      parent = next;
    }
  }
}

function matches(name, names) {
  return names.some(pattern => {
    const wildcard = pattern.indexOf('*');
    return wildcard < 0 ? name === pattern
      : name.startsWith(pattern.slice(0, wildcard)) && name.endsWith(pattern.slice(wildcard + 1));
  });
}

function trustedRun(root, raw) {
  if (!raw) return;
  const original = JSON.parse(raw);
  const file = fs.realpathSync.native(original.path);
  if (!within(root, file)) throw new Error(denial);
  const bytes = fs.readFileSync(file);
  if (sha256(bytes) !== original.sha256) throw new Error(denial);
  const request = JSON.parse(bytes.toString('utf8'));
  const { context } = request;
  const run = fs.realpathSync.native(context.runDir);
  if (!within(root, run) || !within(run, file) ||
    fs.realpathSync.native(context.projectRoot) !== root || context.authority?.managed_execution_only !== true) {
    throw new Error(denial);
  }
  return { run, file, request, images: context.workInput?.material?.imageInputs, boundary: request.write_boundary,
    writeOptions: request.snapshot_options, storyTools: context.workInput?.material?.storyTools };
}

function scopedPath(root, input) {
  if (typeof input !== 'string' || !input.trim() || input.includes('\0') || /^[\\/]{2}/u.test(input)
    || /^[A-Za-z]:(?![\\/])/u.test(input)) return;
  const file = path.resolve(root, input);
  if (path.parse(file).root.length && file.slice(path.parse(file).root.length).includes(':')) return;
  return file;
}

function authorizedProjectPath(root, run, file) {
  if (!within(root, file)) return false;
  const parts = path.relative(root, file).split(path.sep).map(part => part.toLowerCase());
  if (parts.some(part => matches(part, privateNames))) return false;
  const home = parts.findIndex(part => nativeHomes.includes(part));
  if (home >= 0 && (home !== 0 || parts[1] !== 'skills')) return false;
  return !parts.includes('goal-runs') || !!run && within(run, file) &&
    !parts.slice(path.relative(root, run).split(path.sep).length).some(part => matches(part, controlNames));
}

function createScope(root, run, spillRoot, opaque = {}, images = []) {
  const spills = new Map();
  const compare = file => process.platform === 'win32' ? file.toLowerCase() : file;
  const privateFiles = new Set((opaque.files ?? []).map(compare));
  const privatePatterns = [...privateNames, ...(opaque.patterns ?? [])];
  const signedImages = new Map(images.flatMap(ref => {
    const file = scopedPath(root, ref.path);
    return file && within(root, file) && /^[a-f0-9]{64}$/u.test(ref.sha256) ? [[file, ref.sha256]] : [];
  }));
  const relativeName = file => path.relative(root, file).split(path.sep).join('/');
  const isOpaque = file => privateFiles.has(compare(relativeName(file))) ||
    path.relative(root, file).split(path.sep).some(part => matches(part.toLowerCase(), opaque.patterns ?? []));
  function signedImageReference(input) {
    const file = scopedPath(root, input);
    const hash = signedImages.get(file);
    if (!hash || isOpaque(file)) return;
    const actual = physical(file);
    if (within(root, actual) && !isOpaque(actual) && fs.statSync(actual, { throwIfNoEntry: false })?.isFile()) {
      return { file, actual, sha256: hash };
    }
  }
  function signedImage(input) {
    const reference = signedImageReference(input);
    if (reference && sha256(fs.readFileSync(reference.actual)) === reference.sha256) return reference.file;
  }
  function image(input) {
    return signedImages.has(scopedPath(root, input)) ? signedImage(input) : resolve(input);
  }
  function resolve(input, allowSpill = false) {
    const file = scopedPath(root, input);
    if (!file) return;
    const approved = allowSpill && spills.get(file);
    if (approved && physical(file) === file && approved === sha256(fs.readFileSync(file))) return file;
    if (!authorizedProjectPath(root, run, file) || isOpaque(file)) return;
    const actual = physical(file);
    if (authorizedProjectPath(root, run, actual) && !isOpaque(actual)) return file;
  }
  const sessionDirectory = session => 'session-' + sha256(String(session.header.id)).slice(0, 12);
  function remember(file) {
    if (!/^[a-f0-9]{12}-[A-Za-z0-9_.-]+$/u.test(path.basename(file)) || spills.has(file) || physical(file) !== file) return;
    try {
      if (fs.lstatSync(file, { throwIfNoEntry: false })?.isFile()) spills.set(file, sha256(fs.readFileSync(file)));
    } catch { /* A removed or unreadable native result is unavailable. */ }
  }
  function observeSpill(exec, result) {
    const session = exec.agent?.session;
    if (result.isError || !session?.header?.id) return;
    const text = result.content?.filter(part => part.type === 'text').map(part => part.text).join('\n');
    if (!text) return;
    const directory = path.join(spillRoot, sessionDirectory(session));
    if (!fs.existsSync(directory) || physical(directory) !== directory) return;
    for (const name of fs.readdirSync(directory)) {
      const file = path.join(directory, name);
      if (text.includes(file)) remember(file);
    }
  }
  function restoreSpill(session, input) {
    // Exact-SID resume can see native results already published in that
    // session. Other temp files and other sessions' results stay private.
    if (!session?.header?.id) return;
    const file = scopedPath(root, input);
    if (!file || spills.has(file)) return;
    const directory = path.dirname(file), priorRoot = path.dirname(directory);
    if (path.basename(directory) !== sessionDirectory(session) ||
      path.dirname(priorRoot) !== path.dirname(spillRoot) || !/^dsh-spill-[A-Za-z0-9]{6}$/u.test(path.basename(priorRoot))) return;
    const notice = 'result stored at: ' + file + '.';
    if (session.deriveMessages().some(message => message.role === 'tool' &&
      message.content.some(part => part.type === 'text' && part.text.includes(notice)))) remember(file);
  }
  function searchExclusions(target) {
    // Native rg does not follow descendant links. The explicit starting
    // directory is canonicalized separately before the process starts.
    const names = [...privatePatterns];
    const actual = physical(target);
    const relative = path.relative(root, actual).split(path.sep);
    if (!(relative.length >= 2 && nativeHomes.includes(relative[0]) && relative[1] === 'skills')) names.push(...nativeHomes);
    if (run && within(run, actual)) names.push(...controlNames);
    else names.push('goal-runs');
    const protectedPaths = new Set(privateFiles);
    if (compare(target) !== compare(actual)) {
      for (const file of privateFiles) {
        const original = path.join(root, file);
        if (within(actual, original)) protectedPaths.add(relativeName(path.join(target, path.relative(actual, original))));
      }
    }
    const exact = [...protectedPaths].map(file => '--iglob=!/' + file.replace(/[\\!*?\[\]{}]/gu, '\\$&'));
    return [...exact, ...names.flatMap(name => [`--iglob=!**/${name}`, `--iglob=!**/${name}/**`])];
  }
  const isSignedImageFile = file => [...signedImages.keys()].some(source =>
    path.relative(physical(source), file) === '');
  return { resolve, image, signedImage, signedImageReference, isSignedImageFile, hasSignedImages: signedImages.size > 0,
    observeSpill, restoreSpill, searchExclusions };
}

function isStoryAuthor(authority) {
  return authority?.request?.context?.phase === 'design-publication-author' && authority.boundary?.executionRole === 'author';
}

function storyMayWrite(root, scope, authority, input) {
  if (!isStoryAuthor(authority)) return false;
  const file = scope.resolve(input);
  if (!file || path.relative(file, physical(file)) !== '') return false;
  const stat = fs.lstatSync(file, { throwIfNoEntry: false });
  if (stat && (!stat.isFile() || stat.nlink !== 1)) return false;
  return path.relative(root, authority.boundary.projectRoot) === '' &&
    workUnitMayWritePath(authority.boundary, file, authority.writeOptions, !stat);
}

function storyToolPaths(root, scope, authority, args) {
  const grant = authority?.storyTools;
  if (!isStoryAuthor(authority) || !grant?.bindings?.some(binding => binding.id === args.binding_id)
    || typeof grant.output_root !== 'string' || typeof grant.scratch_dir !== 'string') return;
  const asPaths = value => typeof value === 'string' ? [value] : Array.isArray(value) ? value : undefined;
  const inputs = asPaths(args.input);
  const outputs = asPaths(args.output);
  if (!inputs || !outputs?.length) return;
  const readPaths = grant.read_paths.map(file => path.resolve(root, file));
  const outputRoot = path.resolve(root, grant.output_root);
  const scratch = path.resolve(root, grant.scratch_dir);
  const inStoryOutput = file => within(outputRoot, file) || within(scratch, file);
  const normalize = file => path.relative(root, file).split(path.sep).join('/');
  const actualInputs = [];
  const actualOutputs = [];
  for (const input of inputs) {
    const file = scope.resolve(input);
    if (!file || path.relative(file, physical(file)) !== '' || !fs.statSync(file, { throwIfNoEntry: false })?.isFile()
      || !readPaths.some(read => path.relative(read, file) === '') && !(inStoryOutput(file) && storyMayWrite(root, scope, authority, input))) return;
    actualInputs.push(normalize(file));
  }
  for (const output of outputs) {
    const target = scope.resolve(output);
    if (!target || !inStoryOutput(target) || !storyMayWrite(root, scope, authority, output)) return;
    const file = normalize(target);
    if (actualOutputs.some(prior => path.relative(path.resolve(root, prior), path.resolve(root, file)) === '')) return;
    actualOutputs.push(file);
  }
  return { input: actualInputs, output: actualOutputs };
}

async function apply(ctx) {
  const root = fs.realpathSync.native(process.cwd());
  const authority = trustedRun(root, process.env.MAISON_MANAGED_WRITE_REQUEST);
  const run = authority?.run;
  const opaque = JSON.parse(process.env.MAISON_DSH_OPAQUE_INPUTS || '{}');
  const spillRoot = fs.realpathSync.native(ctx.spillStore.root);
  const native = createRequire(process.argv[1]);
  const loadNative = name => import(pathToFileURL(native.resolve(name)).href);
  const [{ FsError }, { resolveRgPath }, { parsePatch }] = await Promise.all([
    loadNative('@deepseek-ai/dsh-fs'), loadNative('@deepseek-ai/dsh-util-ripgrep'), loadNative('@deepseek-ai/dsh-fs-patch'),
  ]);
  const rgPath = await resolveRgPath();
  const scope = createScope(root, run, spillRoot, opaque, authority?.images);
  const framework = fs.realpathSync.native(path.resolve(__dirname, '../..'));
  const storyAuthor = isStoryAuthor(authority);
  const canUseStoryTool = storyAuthor && Array.isArray(authority.storyTools?.bindings) && authority.storyTools.bindings.length > 0;
  function mayWrite(input) {
    const file = scope.resolve(input);
    if (!file) return false;
    const actual = physical(file);
    if (within(framework, actual)) return false;
    if (storyAuthor) return storyMayWrite(root, scope, authority, input);
    if (!run || !within(run, actual)) return true;
    const boundary = authority?.boundary;
    return boundary?.executionRole === 'author' &&
      boundary.domains?.some(domain => domain.match === 'exact' && path.relative(path.resolve(root, domain.path), actual) === '') &&
      workUnitMayWritePath(boundary, actual, authority.writeOptions, !fs.existsSync(actual));
  }

  const boundary = authority?.boundary;
  const productDomains = boundary?.domains?.filter(domain => domain.kind === 'source' &&
    domain.source === CONSTRUCTION_PRODUCT_DOMAIN_SOURCE) ?? [];
  const canCrop = boundary?.executionRole === 'author' && scope.hasSignedImages && productDomains.length > 0
    && typeof boundary.projectRoot === 'string' && path.relative(root, boundary.projectRoot) === '';
  const productWrites = canCrop ? { ...boundary, domains: productDomains } : undefined;
  function mayWriteResource(input) {
    const file = scope.resolve(input);
    if (!productWrites || !file || !mayWrite(file)) return false;
    const actual = physical(file);
    return !(run && within(run, actual)) && !scope.isSignedImageFile(actual) &&
      workUnitWriteDisposition(productWrites, actual, authority.writeOptions, !fs.existsSync(actual)) === 'allowed';
  }

  // The native filesystem resolver is shared by patch preflight, move
  // destinations and instruction discovery. Keep those reads under the
  // same policy as explicit read/grep calls.
  const files = ctx.fs;
  const resolve = files.resolve.bind(files);
  files.resolve = async (input, options) => {
    const admittedImage = scope.signedImage(input);
    if (!admittedImage && !scope.resolve(input, true)) throw new FsError(denial, 'FS_NOT_FOUND');
    const target = await resolve(input, options);
    const actual = files.processPath(target);
    if (!(admittedImage && actual === physical(admittedImage)) && !scope.resolve(actual, true)) throw new FsError(denial, 'FS_NOT_FOUND');
    return target;
  };

  // Apply mandatory exclusions to the native packaged search, after user
  // filters and before its optional starting path. Preserve native output,
  // pagination, spill, process supervision and cancellation.
  const runner = ctx.subprocess;
  const spawn = runner.spawn.bind(runner);
  runner.spawn = spec => {
    const [binary, flags, verb] = spec.argv;
    if (binary !== rgPath) return spawn(spec);
    if (flags !== '--no-config' || !['--files', '--json'].includes(verb)) throw new Error(denial);
    const split = spec.argv.indexOf('--');
    const cwd = fs.realpathSync.native(spec.cwd);
    if (cwd !== root) throw new Error(denial);
    const target = scope.resolve(split < 0 ? cwd : spec.argv[split + 1], verb === '--json');
    if (!target) throw new Error(denial);
    const exclusions = fs.statSync(target).isDirectory() ? scope.searchExclusions(target) : [];
    const searchArgs = split < 0 ? spec.argv : spec.argv.slice(0, split);
    return spawn({ ...spec, argv: [...searchArgs, '--no-follow', ...exclusions, ...(split < 0 ? [] : spec.argv.slice(split))] });
  };

  ctx.tools.guard(exec => {
    try {
      const cwd = exec.agent?.session?.header?.cwd;
      if (!cwd || fs.realpathSync.native(cwd) !== root || exec.host !== undefined) return denial;
      if (exec.name === IMAGE_RESOURCE_TOOL) return canCrop ? undefined : denial;
      if (exec.name === STORY_TOOL) return canUseStoryTool && storyToolPaths(root, scope, authority, exec.arguments) ? undefined : denial;
      if (fileTools.has(exec.name)) {
        const file = exec.arguments.file_path;
        if (exec.name === 'read') scope.restoreSpill(exec.agent.session, file);
        if (exec.name === 'read_image') return scope.image(file) ? undefined : denial;
        const allowed = ['write', 'edit'].includes(exec.name) ? mayWrite(file) : scope.resolve(file, true);
        return allowed ? undefined : denial;
      }
      if (exec.name === 'apply_patch') {
        // Invalid syntax remains the native parser's diagnostic. Valid
        // operations must resolve both source and move destination before use.
        let operations;
        try { operations = parsePatch(exec.arguments.input); } catch { return undefined; }
        for (const operation of operations) {
          if (!mayWrite(operation.path) || operation.moveTo && !mayWrite(operation.moveTo)) return denial;
        }
        return undefined;
      }
      if (searchTools.has(exec.name)) {
        const target = exec.arguments.path ?? root;
        if (exec.name === 'grep') scope.restoreSpill(exec.agent.session, target);
        return scope.resolve(target, exec.name === 'grep') ? undefined : denial;
      }
      return localTools.has(exec.name) ? undefined : denial;
    } catch {
      return denial;
    }
  });
  ctx.on('tools/result', scope.observeSpill);
  ctx.on('agent/pre-step', (step, next) => {
    const cwd = step.agent?.session?.header?.cwd;
    return cwd && fs.realpathSync.native(cwd) === root ? next() : { kind: 'reject' };
  });
  if (canCrop) await registerImageResourceTool(ctx, native, scope, mayWriteResource);
  if (canUseStoryTool) await registerStoryTool(ctx, native, root, args => storyToolPaths(root, scope, authority, args));
  ctx.provide('maisonManagedReadScope', true);
}

module.exports = { name: 'maison-managed-read-scope', inject: ['tools', 'fs', 'subprocess', 'spillStore', 'sandboxPolicy'], apply, createScope,
  trustedRun, isStoryAuthor, storyToolPaths, authorizedProjectPath };
