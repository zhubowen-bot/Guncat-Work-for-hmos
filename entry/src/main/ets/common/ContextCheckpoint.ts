import { Message } from '../model/Message';
import { ToolCallRecord } from '../model/ToolCallRecord';
import { RetainedUserRequirement } from './CompactionRetention';

// 上下文检查点是“模型可见窗口”的持久化边界，不替代完整 UI 历史与工作区产物。
// 后续任务/重启后只使用最新检查点；检查点损坏或覆盖边界已变化时回退完整历史。
export class ContextCheckpoint {
  version: number = 0;
  id: string = '';
  trigger: string = '';
  summary: string = '';
  coveredThroughMessageId: string = '';
  coveredMessageCount: number = 0;
  prefixFingerprint: string = '';
  retained: RetainedUserRequirement[] = [];
  createdAt: number = 0;
  beforeChars: number = 0;
  afterChars: number = 0;
  model: string = '';
  provider: string = '';

  static fromJson(json: Record<string, Object>): ContextCheckpoint {
    let item: ContextCheckpoint = new ContextCheckpoint();
    item.version = (json['version'] as number) ?? 0;
    item.id = (json['id'] as string) ?? '';
    item.trigger = (json['trigger'] as string) ?? '';
    let rawSummary: Object = json['summary'];
    if (typeof rawSummary === 'string') {
      item.summary = rawSummary as string;
    }
    item.coveredThroughMessageId = (json['coveredThroughMessageId'] as string) ?? '';
    item.coveredMessageCount = (json['coveredMessageCount'] as number) ?? 0;
    item.prefixFingerprint = (json['prefixFingerprint'] as string) ?? '';
    item.createdAt = (json['createdAt'] as number) ?? 0;
    item.beforeChars = (json['beforeChars'] as number) ?? 0;
    item.afterChars = (json['afterChars'] as number) ?? 0;
    item.model = (json['model'] as string) ?? '';
    item.provider = (json['provider'] as string) ?? '';
    let rawRetained: Object = json['retained'];
    if (rawRetained instanceof Array) {
      let values: Object[] = rawRetained as Object[];
      let parsed: RetainedUserRequirement[] = [];
      for (let i: number = 0; i < values.length; i++) {
        if (values[i] instanceof Object) {
          parsed.push(RetainedUserRequirement.fromJson(values[i] as Record<string, Object>));
        }
      }
      item.retained = parsed;
    }
    return item;
  }

  toJson(): Record<string, Object> {
    let retainedJson: Object[] = [];
    for (let i: number = 0; i < this.retained.length; i++) {
      retainedJson.push(this.retained[i].toJson());
    }
    return {
      'version': this.version,
      'id': this.id,
      'trigger': this.trigger,
      'summary': this.summary,
      'coveredThroughMessageId': this.coveredThroughMessageId,
      'coveredMessageCount': this.coveredMessageCount,
      'prefixFingerprint': this.prefixFingerprint,
      'retained': retainedJson,
      'createdAt': this.createdAt,
      'beforeChars': this.beforeChars,
      'afterChars': this.afterChars,
      'model': this.model,
      'provider': this.provider
    };
  }
}

// 最近一次真实请求的 usage 锚点。仅用于增量预算估算，不单独决定模型窗口。
export class ContextUsageAnchor {
  provider: string = '';
  model: string = '';
  protocol: string = '';
  promptTokens: number = 0;
  promptChars: number = 0;
  updatedAt: number = 0;

  static fromJson(json: Record<string, Object>): ContextUsageAnchor {
    let item: ContextUsageAnchor = new ContextUsageAnchor();
    item.provider = (json['provider'] as string) ?? '';
    item.model = (json['model'] as string) ?? '';
    item.protocol = (json['protocol'] as string) ?? '';
    item.promptTokens = (json['promptTokens'] as number) ?? 0;
    item.promptChars = (json['promptChars'] as number) ?? 0;
    item.updatedAt = (json['updatedAt'] as number) ?? 0;
    return item;
  }

  toJson(): Record<string, Object> {
    return {
      'provider': this.provider,
      'model': this.model,
      'protocol': this.protocol,
      'promptTokens': this.promptTokens,
      'promptChars': this.promptChars,
      'updatedAt': this.updatedAt
    };
  }
}

export class ConversationContextState {
  checkpoint: ContextCheckpoint | null = null;
  usage: ContextUsageAnchor | null = null;

  static fromJson(json: Record<string, Object>): ConversationContextState {
    let state: ConversationContextState = new ConversationContextState();
    let rawCheckpoint: Object = json['checkpoint'];
    if (rawCheckpoint instanceof Object) {
      state.checkpoint = ContextCheckpoint.fromJson(rawCheckpoint as Record<string, Object>);
    }
    let rawUsage: Object = json['usage'];
    if (rawUsage instanceof Object) {
      state.usage = ContextUsageAnchor.fromJson(rawUsage as Record<string, Object>);
    }
    return state;
  }

  toJson(): Record<string, Object> {
    return {
      'checkpoint': this.checkpoint === null ? null : this.checkpoint.toJson(),
      'usage': this.usage === null ? null : this.usage.toJson()
    };
  }
}

export class ContextProjection {
  checkpointUsed: boolean = false;
  suffixStartIndex: number = 0;
  checkpoint: ContextCheckpoint | null = null;
}

export class ContextBudgetDecision {
  overBudget: boolean = false;
  estimatedTokens: number = 0;
  chars: number = 0;
  tokenRatio: number = 0;
}

export class ContextCheckpointLogic {
  static readonly VERSION: number = 1;
  static readonly TRIGGER_AUTO: string = 'auto';
  static readonly TRIGGER_OVERFLOW: string = 'overflow';
  static readonly TRIGGER_MANUAL: string = 'manual';

  // 只覆盖 UI 存档会稳定保留的字段：思考与超长工具参数会在落盘时裁剪，不能参与指纹。
  static fingerprintPrefix(messages: Message[], endInclusive: number): string {
    let end: number = endInclusive < messages.length ? endInclusive : messages.length - 1;
    let hash: number = 0x811C9DC5;
    for (let i: number = 0; i <= end; i++) {
      let m: Message = messages[i];
      hash = ContextCheckpointLogic.hashText(hash, m.id);
      hash = ContextCheckpointLogic.hashText(hash, m.role);
      hash = ContextCheckpointLogic.hashText(hash, m.content);
      hash = ContextCheckpointLogic.hashText(hash, m.timestamp.toString());
      hash = ContextCheckpointLogic.hashText(hash, m.attachments.length.toString());
      for (let a: number = 0; a < m.attachments.length; a++) {
        hash = ContextCheckpointLogic.hashText(hash, m.attachments[a].name);
        hash = ContextCheckpointLogic.hashText(hash, m.attachments[a].type);
        hash = ContextCheckpointLogic.hashText(hash, m.attachments[a].parsedText);
        hash = ContextCheckpointLogic.hashText(hash, m.attachments[a].fileId);
      }
      hash = ContextCheckpointLogic.hashText(hash, m.toolCalls.length.toString());
      for (let c: number = 0; c < m.toolCalls.length; c++) {
        let call: ToolCallRecord = m.toolCalls[c];
        hash = ContextCheckpointLogic.hashText(hash, call.id);
        hash = ContextCheckpointLogic.hashText(hash, call.name);
        hash = ContextCheckpointLogic.hashText(hash, call.result);
        hash = ContextCheckpointLogic.hashText(hash, call.isError ? '1' : '0');
      }
    }
    return ('00000000' + hash.toString(16)).slice(-8);
  }

  static locateCoveredIndex(messages: Message[], checkpoint: ContextCheckpoint): number {
    if (checkpoint.version !== ContextCheckpointLogic.VERSION ||
      typeof checkpoint.summary !== 'string' || checkpoint.summary.trim() === '' ||
      checkpoint.coveredThroughMessageId === '' ||
      checkpoint.prefixFingerprint === '') {
      return -1;
    }
    for (let i: number = 0; i < messages.length; i++) {
      if (messages[i].id !== checkpoint.coveredThroughMessageId) {
        continue;
      }
      if (checkpoint.coveredMessageCount > 0 && i + 1 !== checkpoint.coveredMessageCount) {
        continue;
      }
      if (ContextCheckpointLogic.fingerprintPrefix(messages, i) === checkpoint.prefixFingerprint) {
        return i;
      }
    }
    return -1;
  }

  static project(messages: Message[], state: ConversationContextState): ContextProjection {
    let result: ContextProjection = new ContextProjection();
    let checkpoint: ContextCheckpoint | null = state.checkpoint;
    if (checkpoint === null) {
      return result;
    }
    let coveredIndex: number = ContextCheckpointLogic.locateCoveredIndex(messages, checkpoint);
    if (coveredIndex < 0) {
      return result;
    }
    result.checkpointUsed = true;
    result.suffixStartIndex = coveredIndex + 1;
    result.checkpoint = checkpoint;
    return result;
  }

  static createCheckpoint(id: string, trigger: string, summary: string,
    retained: RetainedUserRequirement[], messages: Message[], coveredThroughMessageId: string,
    beforeChars: number, afterChars: number, model: string, provider: string): ContextCheckpoint | null {
    if (summary.trim() === '' || coveredThroughMessageId === '') {
      return null;
    }
    let coveredIndex: number = -1;
    for (let i: number = 0; i < messages.length; i++) {
      if (messages[i].id === coveredThroughMessageId) {
        coveredIndex = i;
        break;
      }
    }
    if (coveredIndex < 0) {
      return null;
    }
    let checkpoint: ContextCheckpoint = new ContextCheckpoint();
    checkpoint.version = ContextCheckpointLogic.VERSION;
    checkpoint.id = id;
    checkpoint.trigger = trigger;
    checkpoint.summary = summary.trim();
    checkpoint.coveredThroughMessageId = coveredThroughMessageId;
    checkpoint.coveredMessageCount = coveredIndex + 1;
    checkpoint.prefixFingerprint =
      ContextCheckpointLogic.fingerprintPrefix(messages, coveredIndex);
    checkpoint.retained = retained;
    checkpoint.createdAt = Date.now();
    checkpoint.beforeChars = beforeChars;
    checkpoint.afterChars = afterChars;
    checkpoint.model = model;
    checkpoint.provider = provider;
    return checkpoint;
  }

  // 有真实 usage 时只对锚点之后新增的字符按实测比例估算；锚点不完整才退回字符估算。
  static estimateTokens(anchorTokens: number, anchorChars: number, currentChars: number): number {
    if (currentChars <= 0) {
      return 0;
    }
    if (anchorTokens > 0 && anchorChars > 0) {
      let ratio: number = anchorTokens / anchorChars;
      if (currentChars >= anchorChars) {
        return Math.ceil(anchorTokens + (currentChars - anchorChars) * ratio);
      }
      return Math.ceil(currentChars * ratio);
    }
    return Math.ceil(currentChars / 2);
  }

  static budgetDecision(chars: number, anchorTokens: number, anchorChars: number,
    thresholdTokens: number, maxChars: number): ContextBudgetDecision {
    let result: ContextBudgetDecision = new ContextBudgetDecision();
    result.chars = chars;
    result.estimatedTokens = ContextCheckpointLogic.estimateTokens(anchorTokens, anchorChars, chars);
    result.tokenRatio = anchorTokens > 0 && anchorChars > 0 ? anchorTokens / anchorChars : 0.5;
    result.overBudget = chars >= maxChars || result.estimatedTokens >= thresholdTokens;
    return result;
  }

  private static hashText(hash: number, text: string): number {
    let value: number = hash;
    for (let i: number = 0; i < text.length; i++) {
      value = Math.imul(value ^ text.charCodeAt(i), 0x01000193);
    }
    return Math.imul(value ^ 0x1F, 0x01000193) >>> 0;
  }
}
