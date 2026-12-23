import * as fs from 'fs';
import * as path from 'path';
import type { ProjectStructureProvider, SourceDirectoryScan } from '../../../harness/profile-host-loader';
import { EXCLUDED_DIR_NAMES } from '../../../harness/scripts/utils/product-source-files';
import { readBuildProfileModules } from './hvigor-runner';

/** build-profile.json5 names the packages. Only without that list do directories holding src/main stand in for it. */
export const discoverProjectStructure: ProjectStructureProvider = projectRoot => {
  const modules = readBuildProfileModules(projectRoot).map(module => ({ name: module.name, package_path: module.srcPath }));
  return { modules, sourceRoots: modules.length ? [] : scanSourceDirectories(projectRoot) };
};

export const scanSourceDirectories: SourceDirectoryScan = projectRoot => {
  const found: string[] = [];
  const visit = (dir: string): void => {
    let entries: fs.Dirent[];
    try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch { return; }
    for (const entry of entries) {
      const child = path.join(dir, entry.name);
      if (!entry.isDirectory() || entry.name.startsWith('.') || EXCLUDED_DIR_NAMES.has(entry.name)) continue;
      if (fs.existsSync(path.join(child, 'src', 'main'))) found.push(path.relative(projectRoot, child).split(path.sep).join('/'));
      else visit(child);
    }
  };
  visit(path.resolve(projectRoot));
  return found;
};
