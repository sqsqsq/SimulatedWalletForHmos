'use strict';

const path = require('node:path');
const agentInstructionFiles = ['AGENTS.md', 'AGENTS.override.md', 'CLAUDE.md', 'CLAUDE.local.md', 'GEMINI.md', '.cursorrules'];
const CONSTRUCTION_PRODUCT_DOMAIN_SOURCE = 'current authorized work unit';
const comparable = value => process.platform === 'win32' ? value.toLowerCase() : value;

function isAgentInstructionPath(file) {
  const name = comparable(path.posix.basename(file.replace(/\\/g, '/')));
  return agentInstructionFiles.some(candidate => comparable(candidate) === name);
}

function workUnitWriteDisposition(resolution, file, options, isNew = false) {
  const normalize = value => path.relative(resolution.projectRoot, path.resolve(resolution.projectRoot, value)).replace(/\\/g, '/');
  const relative = comparable(normalize(file));
  if (!relative || relative === '..' || relative.startsWith('../') || path.isAbsolute(relative)) return 'denied';
  const within = prefix => relative === prefix || relative.startsWith(prefix + '/');
  const matches = files => files?.some(file => within(comparable(normalize(file))));
  if (within('framework') || isAgentInstructionPath(relative) || matches(resolution.immutableInputPaths) || matches(resolution.excludedWritePaths)) return 'denied';
  if (resolution.executionRole === 'verifier') {
    return resolution.verifierResultPath && relative === comparable(normalize(resolution.verifierResultPath)) ? 'allowed' : 'denied';
  }
  if (resolution.executionRole !== 'author') return 'denied';
  const extensionRoot = resolution.extensionControlRoot && normalize(resolution.extensionControlRoot);
  if (extensionRoot && within(comparable(extensionRoot))) return 'denied';
  if (matches(resolution.observedWritePaths)) return 'observed';
  const inDomain = domain => (domain.match === 'exact' ? relative === comparable(domain.path) : within(comparable(domain.path)))
    && !domain.excludedPrefixes?.some(prefix => within(comparable(prefix)));
  const unrestricted = resolution.unrestrictedDelivery;
  if (unrestricted && matches([unrestricted.requirementsRoot])) {
    if (matches(options?.includeFiles)) return 'denied';
    // A signed tool workspace may sit under the configured requirements root. Its scratch is observed without ownership.
    if (resolution.domains.some(domain => domain.kind === 'phase_workspace' && inDomain(domain))) return 'observed';
    return matches([unrestricted.currentRequirement]) || isNew && resolution.observeNewPaths ? 'observed' : 'denied';
  }
  if (resolution.domains.some(inDomain)) return 'allowed';
  if (!resolution.domains.length && matches(options?.ownedPrefixes) && !matches(options?.includeFiles)) return 'allowed';
  if (isNew && resolution.observeNewPaths) return 'observed';
  if (unrestricted && !matches(options?.includeFiles)) return 'observed';
  return 'denied';
}

const workUnitMayWritePath = (resolution, file, options) => workUnitWriteDisposition(resolution, file, options) === 'allowed';

module.exports = { CONSTRUCTION_PRODUCT_DOMAIN_SOURCE, agentInstructionFiles, isAgentInstructionPath, workUnitMayWritePath, workUnitWriteDisposition };
