/**
 * 纯 Markdown 链接、图片引用与目标编码解析（零文件系统访问、零宿主依赖）。
 * 供材料读取、图文检查、正文校验与宿主只读投影单向共用。
 */

export function markdownLinks(line) {
  const s = String(line ?? ''), links = [], bad = [];
  let i = 0;
  while ((i = s.indexOf('](', i)) >= 0) {
    const open = s.lastIndexOf('[', i);
    let j = i + 2, target = null;
    if (s[j] === '<') {
      const close = s.indexOf('>', j);
      if (close > j && s[close + 1] === ')') { target = s.slice(j + 1, close); j = close + 2; }
    } else {
      let depth = 0, k = j;
      for (; k < s.length; k++) {
        const c = s[k];
        if (c === '\\') { k++; continue; }
        if (/\s/.test(c)) break;
        if (c === '(') depth++;
        else if (c === ')') { if (!depth) break; depth--; }
      }
      if (s[k] === ')' && k > j) { target = s.slice(j, k); j = k + 1; }
    }
    const from = open >= 0 && s[open - 1] === '!' ? open - 1 : Math.max(open, 0);
    if (target === null) { bad.push({ start: from, text: s.slice(from, i + 30) }); i += 2; continue; }
    links.push({ start: from, end: j, text: s.slice(open + 1, i), target: target.replace(/\\([|()])/g, '$1'), image: s[from] === '!' });
    i = j;
  }
  return { links, bad };
}

export function imageLinks(line) {
  const { links, bad } = markdownLinks(line);
  const decoded = t => { try { return decodeURIComponent(t.split(/[?#]/)[0]) || null; } catch { return null; } };
  const images = links.filter(l => l.image).map(l => ({
    alt: l.text, target: l.target, external: /^(https?:|data:)/i.test(l.target), path: decoded(l.target),
  }));
  return { images, bad: bad.filter(b => b.text.startsWith('!')) };
}

export function markdownTarget(file) {
  const s = String(file ?? '').replace(/[%#?<>]/g, c => `%${c.charCodeAt(0).toString(16).toUpperCase()}`);
  return /[\s()]/.test(s) ? `<${s}>` : s;
}

/**
 * 统一遮蔽不可见 Markdown 区域（围栏行、单行/多行 HTML 注释，及可选的行内代码段），
 * 逐行保持原始行号与列偏移，避免注释、围栏或行内示例产生假标题、假链接或假验收覆盖。
 */
export function maskNonVisibleLines(lines, fencedSet = new Set(), { maskInlineCode = true } = {}) {
  const out = [];
  let inComment = false;
  for (let i = 0; i < lines.length; i++) {
    const raw = String(lines[i] ?? '');
    if (fencedSet?.has?.(i)) {
      out.push(' '.repeat(raw.length));
      continue;
    }
    const chars = raw.split('');
    let idx = 0;
    while (idx < raw.length) {
      if (inComment) {
        const end = raw.indexOf('-->', idx);
        if (end < 0) {
          for (let k = idx; k < raw.length; k++) chars[k] = ' ';
          idx = raw.length;
        } else {
          for (let k = idx; k < end + 3; k++) chars[k] = ' ';
          inComment = false;
          idx = end + 3;
        }
        continue;
      }
      if (raw[idx] === '`') {
        let ticks = 1;
        while (raw[idx + ticks] === '`') ticks++;
        const delim = '`'.repeat(ticks);
        const close = raw.indexOf(delim, idx + ticks);
        if (close >= 0) {
          const end = close + ticks;
          if (maskInlineCode) {
            for (let k = idx; k < end; k++) chars[k] = ' ';
          }
          idx = end;
          continue;
        }
        idx += ticks;
        continue;
      }
      if (raw.startsWith('<!--', idx)) {
        const end = raw.indexOf('-->', idx + 4);
        if (end < 0) {
          for (let k = idx; k < raw.length; k++) chars[k] = ' ';
          inComment = true;
          idx = raw.length;
        } else {
          for (let k = idx; k < end + 3; k++) chars[k] = ' ';
          idx = end + 3;
        }
        continue;
      }
      idx += 1;
    }
    out.push(chars.join(''));
  }
  return out;
}
