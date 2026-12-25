import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { managedArchive } from '../../skills/story/scripts/core/publish.mjs';

/** 归档动作入口。回件里的 `parts`、`remote_version` 和原因由归档模块给出，这里原样交回。 */
export default managedArchive;

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  console.log(JSON.stringify(await managedArchive(JSON.parse(fs.readFileSync(0, 'utf8')))));
}
