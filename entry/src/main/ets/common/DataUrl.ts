// DataUrl: 纯逻辑的 base64 data URL 解析(无 HarmonyOS 依赖, 供 harness 单测)。
// 标准形式 `data:<mime>;base64,<payload>`; 为兼容旧会话/插件留存, 也接受缺少 `data:`
// 前缀的 `<mime>;base64,<payload>`(与早期只查 `;base64,` 标记的行为兼容)。
// payload 非空且长度/字符/填充符合 base64 规则; 不合法一律返回 null, 由调用方回退 Base64 内联。
export class ParsedDataUrl {
  mime: string = '';
  base64: string = '';
}

export function parseBase64DataUrl(dataUrl: string): ParsedDataUrl | null {
  if (typeof dataUrl !== 'string' || dataUrl.length < 12) {
    return null;
  }
  let comma: number = dataUrl.indexOf(';base64,');
  if (comma < 0) {
    return null;
  }
  let payload: string = dataUrl.substring(comma + 8);
  if (payload.length === 0 || payload.length % 4 !== 0) {
    return null;
  }
  if (!/^[A-Za-z0-9+/]*={0,2}$/.test(payload)) {
    return null;
  }
  let parsed: ParsedDataUrl = new ParsedDataUrl();
  if (dataUrl.startsWith('data:')) {
    // `data:;base64,...` 允许空 mime(marker 位于 index 5)
    if (comma < 5) {
      return null;
    }
    parsed.mime = dataUrl.substring(5, comma);
  } else {
    // 旧格式/非标准插件输出: `image/png;base64,...`(此前只认 ;base64, 标记, 现在继续可解码)
    parsed.mime = dataUrl.substring(0, comma);
  }
  parsed.base64 = payload;
  return parsed;
}
