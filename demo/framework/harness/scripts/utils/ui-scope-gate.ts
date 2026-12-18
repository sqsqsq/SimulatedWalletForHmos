/** 路径判据：pages/components/presentation 目录下的 .ets */
export function isUiSensitivePath(rel: string): boolean {
  const p = rel.replace(/\\/g, '/');
  if (!p.endsWith('.ets')) return false;
  return /(^|\/)(pages|components|presentation)\//.test(p);
}

/** 内容判据：ArkUI UI 结构标志（只对 .ets 生效） */
export function hasUiContentMarkers(content: string): boolean {
  return (
    content.includes('@Entry') ||
    content.includes('@Component') ||
    /\bbuild\s*\(\s*\)/.test(content) ||
    content.includes('NavDestination') ||
    /\bTabs\b/.test(content) ||
    content.includes('bindSheet')
  );
}

/** 资源判据：UI media/resource 文件（resources/<qualifier>/media/**） */
export function isUiMediaResourcePath(rel: string): boolean {
  return /(^|\/)resources\/[^/]+\/media\//.test(rel.replace(/\\/g, '/'));
}

/** 单个变更条目的 UI 分类（内容由调用方按 disk/base 侧提供；null=读不到，仅按路径判） */
export function isUiSensitiveFile(rel: string, content: string | null): boolean {
  const p = rel.replace(/\\/g, '/');
  if (isUiMediaResourcePath(p)) return true;
  if (!p.endsWith('.ets')) return false;
  if (isUiSensitivePath(p)) return true;
  return content !== null && hasUiContentMarkers(content);
}
