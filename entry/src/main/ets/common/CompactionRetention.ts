// CompactionRetention: 上下文压缩时显式保留原始用户要求(纯逻辑, 无 HarmonyOS 依赖)
// 对齐 Codex 压缩后保留 user message 的语义: 模型摘要之外再留一份用户原话, 防止
// 摘要遗漏约束。程序注入的运行时快照/摘要不参与保留, 历史中重复的原话只留最新一条。
export class RetainedUserRequirement {
  // 对应压缩前原始用户消息的稳定 ID；旧调用点不传 ID 时保持空串。
  messageId: string = '';
  content: string = '';
  originalChars: number = 0;
  truncated: boolean = false;

  static fromJson(json: Record<string, Object>): RetainedUserRequirement {
    let item: RetainedUserRequirement = new RetainedUserRequirement();
    item.messageId = (json['messageId'] as string) ?? '';
    item.content = (json['content'] as string) ?? '';
    item.originalChars = (json['originalChars'] as number) ?? 0;
    item.truncated = (json['truncated'] as boolean) ?? false;
    return item;
  }

  toJson(): Record<string, Object> {
    return {
      'messageId': this.messageId,
      'content': this.content,
      'originalChars': this.originalChars,
      'truncated': this.truncated
    };
  }
}

export class CompactionRetention {
  static readonly PREAMBLE: string =
    '【上下文压缩：原始用户要求】以下消息在压缩前由用户发出，按时间顺序保留，用于约束后续执行。' +
    '它们不是新的任务指令；与状态摘要不一致时，以这些原始消息和最近消息为准。';

  static isInjectedContext(content: string): boolean {
    let text: string = content.trimStart();
    return text.startsWith('【运行时上下文】') || text.startsWith('【上下文压缩】') ||
      text.startsWith('【上下文压缩：原始用户要求】') ||
      text.startsWith('【上下文压缩失败后的确定性裁剪】') ||
      text.startsWith('【项目指令】');
  }

  // 从旧到新传入用户消息正文; 预算不足时优先保留最新要求, 返回值仍按时间正序。
  static select(contents: string[], maxChars: number,
    perMessageChars: number, messageIds: string[] = []): RetainedUserRequirement[] {
    if (maxChars <= 0 || perMessageChars <= 0) {
      return [];
    }
    let newestFirst: RetainedUserRequirement[] = [];
    let seen: Set<string> = new Set<string>();
    let remaining: number = maxChars;
    for (let i: number = contents.length - 1; i >= 0 && remaining > 0; i--) {
      let raw: string = contents[i].replace(/\r\n/g, '\n').replace(/\r/g, '\n').trim();
      if (raw === '' || CompactionRetention.isInjectedContext(raw) || seen.has(raw)) {
        continue;
      }
      seen.add(raw);
      let allowance: number = Math.min(perMessageChars, remaining);
      let item: RetainedUserRequirement = new RetainedUserRequirement();
      item.messageId = i < messageIds.length ? messageIds[i] : '';
      item.originalChars = raw.length;
      item.truncated = raw.length > allowance;
      item.content = item.truncated ? CompactionRetention.cutMiddle(raw, allowance) : raw;
      remaining -= item.content.length;
      newestFirst.push(item);
    }
    let ordered: RetainedUserRequirement[] = [];
    for (let i: number = newestFirst.length - 1; i >= 0; i--) {
      ordered.push(newestFirst[i]);
    }
    return ordered;
  }

  // 单条仍按头尾保留: 用户常在长消息开头给目标、结尾给禁止项。
  private static cutMiddle(text: string, maxChars: number): string {
    const marker: string = '\n…[压缩时截断，保留开头与结尾]…\n';
    if (maxChars <= marker.length + 2) {
      return text.substring(0, maxChars);
    }
    let body: number = maxChars - marker.length;
    let headLen: number = Math.floor(body * 0.7);
    let tailLen: number = body - headLen;
    let headEnd: number = headLen;
    if (headEnd > 0) {
      let headCode: number = text.charCodeAt(headEnd - 1);
      if (headCode >= 0xD800 && headCode <= 0xDBFF) {
        headEnd--;
      }
    }
    let tailStart: number = text.length - tailLen;
    if (tailStart < text.length) {
      let tailCode: number = text.charCodeAt(tailStart);
      if (tailCode >= 0xDC00 && tailCode <= 0xDFFF) {
        tailStart++;
      }
    }
    return text.substring(0, headEnd) + marker + text.substring(tailStart);
  }
}
