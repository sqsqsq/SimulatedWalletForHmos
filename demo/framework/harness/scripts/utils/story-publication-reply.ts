import { asRecord } from './component-blueprint-model';

function parseObject(text: string): Record<string, unknown> | undefined {
  try { return asRecord(JSON.parse(text)); }
  catch { return undefined; }
}

/** A business handback is either the whole object or a single complete final fenced object. */
export function parseStoryReplyObject(output: string | undefined): Record<string, unknown> | undefined {
  const text = (output ?? '').trim();
  const direct = parseObject(text);
  if (direct) return direct;

  const lines = text.split(/\r?\n/);
  if (lines.length === 1) {
    const wrapped = /^```(?:json)?[ \t]*(\{.*\})[ \t]*```$/i.exec(text);
    return wrapped ? parseObject(wrapped[1]) : undefined;
  }
  const fences = lines.flatMap((line, index) => /^ {0,3}(?:`{3,}|~{3,})/.test(line) ? [index] : []);
  if (fences.length !== 2) return undefined;
  const [opening, closing] = fences;
  if (closing !== lines.length - 1 || !/^ {0,3}```(?:[ \t]*json)?[ \t]*$/i.test(lines[opening])
    || !/^ {0,3}```[ \t]*$/.test(lines[closing])) return undefined;

  const explanation = lines.slice(0, opening).join('\n');
  // Explanations may contain inline code, but must not include another business result or a partial result declaration.
  if (/["'](?:status|findings)["']\s*:|^\s*status\s*:\s*(?:ready|needs_owner|waiting)\b/im.test(explanation)) return undefined;
  return parseObject(lines.slice(opening + 1, closing).join('\n'));
}
