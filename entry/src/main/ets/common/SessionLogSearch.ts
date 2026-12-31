// SessionLogSearch: 会话日志按行检索的纯逻辑(无 HarmonyOS 依赖)
// 从文本尾部向前扫描并按页返回历史命中，片段以 query 命中位置为中心，
// 同时处理 CRLF 与 UTF-16 代理对边界，供设备侧 session_search 与桌面 harness 复用。
export class SessionLogSearchHit {
  line: number = 0;
  snippet: string = '';
}

export class SessionLogSearchResult {
  hits: SessionLogSearchHit[] = [];
  hasMore: boolean = false;
  nextOffset: number = 0;
  // Stable cursor for append-only logs: pass this as beforeLine to fetch older hits only
  // (lines with number < beforeLine). Existing line numbers never change when new lines append.
  nextBeforeLine: number = 0;
}

function isHighSurrogate(code: number): boolean {
  return code >= 0xD800 && code <= 0xDBFF;
}

function isLowSurrogate(code: number): boolean {
  return code >= 0xDC00 && code <= 0xDFFF;
}

function alignSnippetStart(line: string, pos: number): number {
  if (pos > 0 && pos < line.length &&
    isLowSurrogate(line.charCodeAt(pos)) &&
    isHighSurrogate(line.charCodeAt(pos - 1))) {
    return pos + 1;
  }
  return pos;
}

function alignSnippetEnd(line: string, pos: number): number {
  if (pos > 0 && pos < line.length &&
    isLowSurrogate(line.charCodeAt(pos)) &&
    isHighSurrogate(line.charCodeAt(pos - 1))) {
    return pos - 1;
  }
  return pos;
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function compileQuery(query: string): RegExp {
  return new RegExp(escapeRegExp(query), 'i');
}

export function extractSnippet(line: string, query: string, maxSnippetChars: number,
  matchStart: number = -1, matchLength: number = -1): string {
  let limit: number = Math.floor(maxSnippetChars);
  if (!(limit > 0) || line.length === 0) {
    return '';
  }
  if (line.length <= limit) {
    return line;
  }

  let at: number = Math.floor(matchStart);
  if (!(at >= 0) || at >= line.length) {
    let match: RegExpExecArray | null = query === '' ? null : compileQuery(query).exec(line);
    at = match === null ? 0 : match.index;
  }
  let focusLen: number = Math.floor(matchLength);
  if (!(focusLen >= 0)) {
    focusLen = query.length;
  }
  if (focusLen > line.length - at) {
    focusLen = line.length - at;
  }

  if (limit < 3) {
    at = alignSnippetStart(line, at);
    if (at >= line.length) {
      at = Math.max(0, line.length - 1);
    }
    let end: number = Math.min(line.length, at + limit);
    end = alignSnippetEnd(line, end);
    return end > at ? line.substring(at, end) : '';
  }

  let inner: number = limit - 2;
  let lead: number = focusLen < inner ? Math.floor((inner - focusLen) / 2) : 0;
  let start: number = at - lead;
  let maxStart: number = Math.max(0, line.length - inner);
  if (start < 0) {
    start = 0;
  } else if (start > maxStart) {
    start = maxStart;
  }
  let end: number = Math.min(line.length, start + inner);
  start = alignSnippetStart(line, start);
  end = alignSnippetEnd(line, end);
  if (end <= start) {
    return '';
  }
  let prefix: string = start > 0 ? '…' : '';
  let suffix: string = end < line.length ? '…' : '';
  return prefix + line.substring(start, end) + suffix;
}

export class SessionLogSearch {
  static readonly DEFAULT_MAX_RESULTS: number = 40;
  static readonly DEFAULT_MAX_SNIPPET_CHARS: number = 500;

  static extractSnippet(line: string, query: string, maxSnippetChars: number): string {
    return extractSnippet(line, query, maxSnippetChars);
  }

  // offset 表示从日志尾部跳过的最新命中条数（旧接口，日志追加时会漂移）；
  // beforeLine > 0 是追加安全游标：只搜索行号严格小于 beforeLine 的旧行。
  // 当前页仍按行号升序返回；hasMore 表示还存在更早匹配，nextBeforeLine 可直接用于下一页。
  static search(text: string, query: string,
    maxResults: number = SessionLogSearch.DEFAULT_MAX_RESULTS,
    maxSnippetChars: number = SessionLogSearch.DEFAULT_MAX_SNIPPET_CHARS,
    offset: number = 0,
    beforeLine: number = 0): SessionLogSearchResult {
    let out: SessionLogSearchResult = new SessionLogSearchResult();
    let skipTarget: number = Math.floor(offset);
    if (!(skipTarget > 0)) {
      skipTarget = 0;
    }
    let lineBound: number = Math.floor(beforeLine);
    if (!(lineBound > 0)) {
      lineBound = 0;
    }
    out.nextOffset = skipTarget;
    let pageSize: number = Math.floor(maxResults);
    if (!(pageSize > 0) || text === '' || query === '') {
      return out;
    }

    let totalBreaks: number = 0;
    let i: number = 0;
    while (i < text.length) {
      let ch: string = text.charAt(i);
      if (ch === '\r') {
        totalBreaks++;
        i += i + 1 < text.length && text.charAt(i + 1) === '\n' ? 2 : 1;
      } else if (ch === '\n') {
        totalBreaks++;
        i++;
      } else {
        i++;
      }
    }
    let endsWithBreak: boolean = text.charAt(text.length - 1) === '\n' ||
      text.charAt(text.length - 1) === '\r';
    let lineNo: number = endsWithBreak ? totalBreaks : totalBreaks + 1;
    let cursor: number = text.length;
    let skipped: number = 0;
    let hitsNewestFirst: SessionLogSearchHit[] = [];
    let regex: RegExp = compileQuery(query);
    let hasMore: boolean = false;

    while (cursor > 0 && lineNo > 0) {
      let contentEnd: number = cursor;
      let tailChar: string = text.charAt(contentEnd - 1);
      if (tailChar === '\n') {
        contentEnd--;
        if (contentEnd > 0 && text.charAt(contentEnd - 1) === '\r') {
          contentEnd--;
        }
      } else if (tailChar === '\r') {
        contentEnd--;
      }
      let lineStart: number = contentEnd;
      while (lineStart > 0) {
        let prev: string = text.charAt(lineStart - 1);
        if (prev === '\n' || prev === '\r') {
          break;
        }
        lineStart--;
      }

      if (contentEnd > lineStart && (lineBound === 0 || lineNo < lineBound)) {
        let line: string = text.substring(lineStart, contentEnd);
        let match: RegExpExecArray | null = regex.exec(line);
        if (match !== null) {
          if (skipped < skipTarget) {
            skipped++;
          } else if (hitsNewestFirst.length < pageSize) {
            let hit: SessionLogSearchHit = new SessionLogSearchHit();
            hit.line = lineNo;
            hit.snippet = extractSnippet(line, query, maxSnippetChars, match.index, match[0].length);
            hitsNewestFirst.push(hit);
          } else {
            hasMore = true;
            break;
          }
        }
      }

      cursor = lineStart;
      lineNo--;
    }

    for (let j: number = hitsNewestFirst.length - 1; j >= 0; j--) {
      out.hits.push(hitsNewestFirst[j]);
    }
    out.hasMore = hasMore;
    out.nextOffset = skipTarget + out.hits.length;
    // The oldest hit on this page is the exclusive upper line bound for the next (older) page.
    // Appending new log lines never moves this boundary, so pages cannot duplicate or skip hits.
    out.nextBeforeLine = hasMore && out.hits.length > 0 ? out.hits[0].line : 0;
    return out;
  }
}
