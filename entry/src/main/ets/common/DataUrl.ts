// DataUrl: 纯逻辑的 base64 data URL 解析(无 HarmonyOS 依赖, 供 harness 单测)。
// 只接受标准 `data:<mime>;base64,<payload>` 形式: 必须带 data: 前缀、含 ;base64,、
// payload 非空且长度/字符/填充符合 base64 规则; 不合法一律返回 null, 由调用方回退 Base64 内联。
export class ParsedDataUrl {
  mime: string = '';
  base64: string = '';
}

export function parseBase64DataUrl(dataUrl: string): ParsedDataUrl | null {
  if (typeof dataUrl !== 'string' || dataUrl.length < 13 || !dataUrl.startsWith('data:')) {
    return null;
  }
  let comma: number = dataUrl.indexOf(';base64,');
  if (comma < 5) {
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
  parsed.mime = dataUrl.substring(5, comma);
  parsed.base64 = payload;
  return parsed;
}
