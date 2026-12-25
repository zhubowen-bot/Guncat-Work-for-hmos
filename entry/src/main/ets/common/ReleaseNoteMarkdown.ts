// 发布说明随包保留仓库原文；仅渲染前把仓库相对引用改成应用内可打开的绝对地址。
const REPOSITORY = 'zhubowen-bot/Guncat-Work-for-hmos';
const BLOB_BASE = 'https://github.com/' + REPOSITORY + '/blob/main/';
const RAW_BASE = 'https://raw.githubusercontent.com/' + REPOSITORY + '/main/';
const RELEASE_DIR = 'docs/releases/';

const MARKDOWN_LINK_RE = /(!?\[[^\]]*\]\()([^)\s]+)(\))/g;
const HTML_LINK_RE = /(\b(?:href|src)=["'])([^"']+)(["'])/g;
const FENCE_RE = /^ {0,3}(`{3,}|~{3,})/;

function isExternal(target: string): boolean {
  return target === '' ||
    target.startsWith('#') ||
    target.startsWith('//') ||
    target.startsWith('$rawfile(') ||
    /^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(target);
}

function splitSuffix(target: string): string[] {
  let end: number = target.length;
  const query: number = target.indexOf('?');
  const hash: number = target.indexOf('#');
  if (query >= 0 && query < end) {
    end = query;
  }
  if (hash >= 0 && hash < end) {
    end = hash;
  }
  return [target.substring(0, end), target.substring(end)];
}

function resolveRepositoryPath(target: string): string {
  const parts: string[] = splitSuffix(target);
  const path: string = parts[0];
  const suffix: string = parts[1];
  if (path === '') {
    return '';
  }

  const segments: string[] = path.startsWith('/') ?
    path.substring(1).split('/') :
    (RELEASE_DIR + path).split('/');
  const resolved: string[] = [];
  for (let i: number = 0; i < segments.length; i++) {
    const segment: string = segments[i];
    if (segment === '' || segment === '.') {
      continue;
    }
    if (segment === '..') {
      if (resolved.length === 0) {
        return '';
      }
      resolved.pop();
      continue;
    }
    resolved.push(segment);
  }
  return resolved.length === 0 ? '' : resolved.join('/') + suffix;
}

function rewriteTarget(target: string, image: boolean): string {
  if (isExternal(target)) {
    return target;
  }
  const repositoryPath: string = resolveRepositoryPath(target);
  if (repositoryPath === '') {
    return target;
  }
  return (image ? RAW_BASE : BLOB_BASE) + repositoryPath;
}

function rewriteInlineLinks(segment: string): string {
  let normalized: string = segment.replace(
    MARKDOWN_LINK_RE,
    (whole: string, prefix: string, target: string, suffix: string): string => {
      const image: boolean = prefix.startsWith('!');
      return prefix + rewriteTarget(target, image) + suffix;
    }
  );
  normalized = normalized.replace(
    HTML_LINK_RE,
    (whole: string, prefix: string, target: string, suffix: string): string => {
      const image: boolean = prefix.toLowerCase().startsWith('src=');
      return prefix + rewriteTarget(target, image) + suffix;
    }
  );
  return normalized;
}

function rewriteLineOutsideInlineCode(line: string): string {
  let cursor: number = 0;
  let plainStart: number = 0;
  let output: string = '';
  while (cursor < line.length) {
    const tick: number = line.indexOf('`', cursor);
    if (tick < 0) {
      break;
    }
    let runEnd: number = tick;
    while (runEnd < line.length && line.charAt(runEnd) === '`') {
      runEnd++;
    }
    const delimiter: string = line.substring(tick, runEnd);
    const close: number = line.indexOf(delimiter, runEnd);
    if (close < 0) {
      break;
    }
    output += rewriteInlineLinks(line.substring(plainStart, tick));
    output += line.substring(tick, close + delimiter.length);
    cursor = close + delimiter.length;
    plainStart = cursor;
  }
  output += rewriteInlineLinks(line.substring(plainStart));
  return output;
}

export function normalizeReleaseNoteMarkdown(content: string): string {
  const lines: string[] = content.split('\n');
  let fenceChar: string = '';
  let fenceLength: number = 0;
  for (let i: number = 0; i < lines.length; i++) {
    const line: string = lines[i];
    const fence: RegExpExecArray | null = FENCE_RE.exec(line);
    if (fence !== null) {
      const marker: string = fence[1];
      if (fenceChar === '') {
        fenceChar = marker.charAt(0);
        fenceLength = marker.length;
        continue;
      }
      if (marker.charAt(0) === fenceChar && marker.length >= fenceLength) {
        fenceChar = '';
        fenceLength = 0;
        continue;
      }
    }
    if (fenceChar === '') {
      lines[i] = rewriteLineOutsideInlineCode(line);
    }
  }
  return lines.join('\n');
}
