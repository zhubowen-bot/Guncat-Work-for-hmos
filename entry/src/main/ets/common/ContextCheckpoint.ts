import { Message } from '../model/Message';
import { ToolCallRecord } from '../model/ToolCallRecord';
import { RetainedUserRequirement } from './CompactionRetention';
import {
  CompactionSummaryContract,
  CompactionSummaryResult,
  CompactionSummarySection,
  ContextCompactionMetrics
} from './ContextCompression';

// 上下文检查点是“模型可见窗口”的持久化边界，不替代完整 UI 历史与工作区产物。
// 后续任务/重启后只使用最新检查点；检查点损坏或覆盖边界已变化时回退完整历史。
export class ContextCheckpoint {
  version: number = 0;
  id: string = '';
  trigger: string = '';
  summary: string = '';
  // v2 保留模型原始输出与六段统计；summary 是可安装的规范正文，summaryRaw 是逐字原始证据。
  // 两者都不设应用侧字符上限，是否装得下由真实请求预算判定。
  summaryFormat: string = '';
  summaryRaw: string = '';
  summarySections: CompactionSummarySection[] = [];
  metrics: ContextCompactionMetrics = new ContextCompactionMetrics();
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
    item.version = ContextCheckpoint.strictNumber(json['version'], 0);
    item.id = ContextCheckpoint.strictString(json['id']);
    item.trigger = ContextCheckpoint.strictString(json['trigger']);
    let rawSummary: Object = json['summary'];
    if (typeof rawSummary === 'string') {
      item.summary = rawSummary as string;
    }
    item.summaryFormat = ContextCheckpoint.strictString(json['summaryFormat']);
    item.summaryRaw = ContextCheckpoint.strictString(json['summaryRaw']);
    item.coveredThroughMessageId = ContextCheckpoint.strictString(json['coveredThroughMessageId']);
    item.coveredMessageCount = ContextCheckpoint.strictNumber(json['coveredMessageCount'], 0);
    item.prefixFingerprint = ContextCheckpoint.strictString(json['prefixFingerprint']);
    item.createdAt = ContextCheckpoint.strictNumber(json['createdAt'], 0);
    item.beforeChars = ContextCheckpoint.strictNumber(json['beforeChars'], 0);
    item.afterChars = ContextCheckpoint.strictNumber(json['afterChars'], 0);
    item.model = ContextCheckpoint.strictString(json['model']);
    item.provider = ContextCheckpoint.strictString(json['provider']);
    let rawSections: Object = json['summarySections'];
    if (rawSections instanceof Array) {
      let sectionValues: Object[] = rawSections as Object[];
      let sections: CompactionSummarySection[] = [];
      for (let i: number = 0; i < sectionValues.length; i++) {
        if (sectionValues[i] instanceof Object && !(sectionValues[i] instanceof Array)) {
          sections.push(CompactionSummarySection.fromJson(
            sectionValues[i] as Record<string, Object>));
        }
      }
      item.summarySections = sections;
    }
    let rawMetrics: Object = json['metrics'];
    if (rawMetrics instanceof Object && !(rawMetrics instanceof Array)) {
      item.metrics = ContextCompactionMetrics.fromJson(rawMetrics as Record<string, Object>);
    }
    let rawRetained: Object = json['retained'];
    if (rawRetained instanceof Array) {
      let values: Object[] = rawRetained as Object[];
      let parsed: RetainedUserRequirement[] = [];
      for (let i: number = 0; i < values.length; i++) {
        if (values[i] instanceof Object && !(values[i] instanceof Array)) {
          parsed.push(RetainedUserRequirement.fromJson(values[i] as Record<string, Object>));
        }
      }
      item.retained = parsed;
    }
    return item;
  }

  toJson(): Record<string, Object> {
    let sectionsJson: Object[] = [];
    for (let i: number = 0; i < this.summarySections.length; i++) {
      sectionsJson.push(this.summarySections[i].toJson());
    }
    let retainedJson: Object[] = [];
    for (let i: number = 0; i < this.retained.length; i++) {
      retainedJson.push(this.retained[i].toJson());
    }
    return {
      'version': this.version,
      'id': this.id,
      'trigger': this.trigger,
      'summary': this.summary,
      'summaryFormat': this.summaryFormat,
      'summaryRaw': this.summaryRaw,
      'summarySections': sectionsJson,
      'metrics': this.metrics.toJson(),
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

  private static strictString(value: Object | undefined): string {
    return typeof value === 'string' ? value as string : '';
  }

  private static strictNumber(value: Object | undefined, fallback: number): number {
    if (typeof value !== 'number') {
      return fallback;
    }
    let n: number = value as number;
    if (!Number.isFinite(n)) {
      return fallback;
    }
    return n;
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
  static readonly VERSION: number = 2;
  static readonly LEGACY_VERSION: number = 1;
  static readonly TRIGGER_AUTO: string = 'auto';
  static readonly TRIGGER_OVERFLOW: string = 'overflow';
  static readonly TRIGGER_MANUAL: string = 'manual';

  // v2 采用 128 位四通道指纹，降低旧 32 位 FNV 碰撞导致“改了前缀仍命中旧摘要”的概率。
  // 只覆盖 UI 存档会稳定保留的字段：思考与超长工具参数会在落盘时裁剪，不能参与指纹。
  static fingerprintPrefix(messages: Message[], endInclusive: number): string {
    let end: number = endInclusive < messages.length ? endInclusive : messages.length - 1;
    let hashes: number[] = [0x811C9DC5, 0x9E3779B1, 0x85EBCA6B, 0xC2B2AE35];
    for (let i: number = 0; i <= end; i++) {
      let m: Message = messages[i];
      ContextCheckpointLogic.hashText4(hashes, m.id);
      ContextCheckpointLogic.hashText4(hashes, m.role);
      ContextCheckpointLogic.hashText4(hashes, m.content);
      ContextCheckpointLogic.hashText4(hashes, m.timestamp.toString());
      ContextCheckpointLogic.hashText4(hashes, m.attachments.length.toString());
      for (let a: number = 0; a < m.attachments.length; a++) {
        ContextCheckpointLogic.hashText4(hashes, m.attachments[a].name);
        ContextCheckpointLogic.hashText4(hashes, m.attachments[a].type);
        ContextCheckpointLogic.hashText4(hashes, m.attachments[a].parsedText);
        ContextCheckpointLogic.hashText4(hashes, m.attachments[a].fileId);
      }
      ContextCheckpointLogic.hashText4(hashes, m.toolCalls.length.toString());
      for (let c: number = 0; c < m.toolCalls.length; c++) {
        let call: ToolCallRecord = m.toolCalls[c];
        ContextCheckpointLogic.hashText4(hashes, call.id);
        ContextCheckpointLogic.hashText4(hashes, call.name);
        ContextCheckpointLogic.hashText4(hashes, call.result);
        ContextCheckpointLogic.hashText4(hashes, call.isError ? '1' : '0');
      }
    }
    let out: string = '';
    for (let i: number = 0; i < hashes.length; i++) {
      out += ('00000000' + (hashes[i] >>> 0).toString(16)).slice(-8);
    }
    return out;
  }

  // v1 只用于读取旧存档和验证旧指纹，新检查点不再写这个弱指纹。
  private static legacyFingerprintPrefix(messages: Message[], endInclusive: number): string {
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
    let supportedVersion: boolean = checkpoint.version === ContextCheckpointLogic.VERSION ||
      checkpoint.version === ContextCheckpointLogic.LEGACY_VERSION;
    if (!supportedVersion || typeof checkpoint.summary !== 'string' ||
      checkpoint.summary.trim() === '' ||
      checkpoint.coveredThroughMessageId === '' ||
      checkpoint.prefixFingerprint === '' ||
      !Number.isInteger(checkpoint.coveredMessageCount) ||
      checkpoint.coveredMessageCount <= 0) {
      return -1;
    }
    if (checkpoint.version === ContextCheckpointLogic.VERSION) {
      if (checkpoint.summaryFormat !== CompactionSummaryContract.FORMAT ||
        checkpoint.summaryRaw.trim() === '' || checkpoint.summarySections.length !==
          CompactionSummaryContract.SPECS.length) {
        return -1;
      }
      let verified: CompactionSummaryResult = CompactionSummaryContract.validateOutput(
        checkpoint.summaryRaw, 'stop', 0);
      if (!verified.ok || verified.summary !== checkpoint.summary.trim()) {
        return -1;
      }
    }
    for (let i: number = 0; i < messages.length; i++) {
      if (messages[i].id !== checkpoint.coveredThroughMessageId) {
        continue;
      }
      if (i + 1 !== checkpoint.coveredMessageCount) {
        continue;
      }
      let actualFingerprint: string = checkpoint.version === ContextCheckpointLogic.LEGACY_VERSION ?
        ContextCheckpointLogic.legacyFingerprintPrefix(messages, i) :
        ContextCheckpointLogic.fingerprintPrefix(messages, i);
      if (actualFingerprint === checkpoint.prefixFingerprint &&
        ContextCheckpointLogic.retainedSourcesValid(messages, i, checkpoint)) {
        return i;
      }
    }
    return -1;
  }

  private static retainedSourcesValid(messages: Message[], coveredIndex: number,
    checkpoint: ContextCheckpoint): boolean {
    if (!(checkpoint.retained instanceof Array)) {
      return false;
    }
    let seen: Set<string> = new Set<string>();
    for (let i: number = 0; i < checkpoint.retained.length; i++) {
      let retained: RetainedUserRequirement = checkpoint.retained[i];
      if (typeof retained.content !== 'string' || retained.content.trim() === '' ||
        !Number.isFinite(retained.originalChars) ||
        retained.originalChars < retained.content.length) {
        return false;
      }
      // 旧 v1 可能没有来源 ID；新 schema 的保留原话必须能在覆盖前缀中找到唯一来源。
      if (checkpoint.version === ContextCheckpointLogic.LEGACY_VERSION &&
        retained.messageId === '') {
        continue;
      }
      if (retained.messageId === '' || seen.has(retained.messageId)) {
        return false;
      }
      seen.add(retained.messageId);
      let sourceIndex: number = -1;
      for (let m: number = 0; m <= coveredIndex; m++) {
        if (messages[m].id === retained.messageId) {
          sourceIndex = m;
          break;
        }
      }
      if (sourceIndex < 0 || messages[sourceIndex].role !== 'user') {
        return false;
      }
    }
    return true;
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
    beforeChars: number, afterChars: number, model: string, provider: string,
    summaryResult?: CompactionSummaryResult | null,
    metrics?: ContextCompactionMetrics | null,
    expectedPrefixFingerprint: string = ''): ContextCheckpoint | null {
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
    let fingerprint: string = ContextCheckpointLogic.fingerprintPrefix(messages, coveredIndex);
    if (expectedPrefixFingerprint !== '' && fingerprint !== expectedPrefixFingerprint) {
      return null;
    }
    let hasV2Result: boolean = summaryResult !== undefined && summaryResult !== null;
    if (hasV2Result) {
      let result: CompactionSummaryResult = summaryResult as CompactionSummaryResult;
      if (!result.ok || result.rawText.trim() === '' ||
        result.summary.trim() !== summary.trim()) {
        return null;
      }
      let verified: CompactionSummaryResult = CompactionSummaryContract.validateOutput(
        result.rawText, 'stop', 0);
      if (!verified.ok || verified.summary !== result.summary) {
        return null;
      }
    }
    let checkpoint: ContextCheckpoint = new ContextCheckpoint();
    checkpoint.version = hasV2Result ? ContextCheckpointLogic.VERSION :
      ContextCheckpointLogic.LEGACY_VERSION;
    checkpoint.id = id;
    checkpoint.trigger = trigger;
    checkpoint.summary = summary.trim();
    checkpoint.coveredThroughMessageId = coveredThroughMessageId;
    checkpoint.coveredMessageCount = coveredIndex + 1;
    checkpoint.prefixFingerprint = hasV2Result ? fingerprint :
      ContextCheckpointLogic.legacyFingerprintPrefix(messages, coveredIndex);
    if (hasV2Result) {
      let result: CompactionSummaryResult = summaryResult as CompactionSummaryResult;
      checkpoint.summaryFormat = CompactionSummaryContract.FORMAT;
      checkpoint.summaryRaw = result.rawText;
      checkpoint.summarySections = result.sections;
      checkpoint.metrics = metrics === undefined || metrics === null ?
        new ContextCompactionMetrics() : metrics;
    }
    checkpoint.retained = retained;
    checkpoint.createdAt = Date.now();
    checkpoint.beforeChars = beforeChars;
    checkpoint.afterChars = afterChars;
    checkpoint.model = model;
    checkpoint.provider = provider;
    if (!ContextCheckpointLogic.retainedSourcesValid(messages, coveredIndex, checkpoint)) {
      return null;
    }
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

  // 实时安装与重启恢复必须生成逐字相同的摘要包装消息，否则同一检查点在两条路径下
  // 会得到不同的请求前缀（破坏 KV 缓存，且恢复后的“覆盖 N 条”口径会与实时窗口不一致）。
  static formatSummaryMessage(summary: string, coveredMessageCount: number): string {
    return '【上下文压缩】以下为此前 ' + coveredMessageCount.toString() +
      ' 条会话历史的状态摘要，请基于它继续任务；后续附带的原始用户消息优先于摘要中的改写:\n' +
      summary;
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

  private static hashText4(hashes: number[], text: string): void {
    let lanes: number = hashes.length;
    for (let lane: number = 0; lane < lanes; lane++) {
      let value: number = hashes[lane];
      let multiplier: number = 0x01000193 + lane * 0x00000163;
      for (let i: number = 0; i < text.length; i++) {
        value = Math.imul(value ^ text.charCodeAt(i), multiplier);
      }
      hashes[lane] = Math.imul(value ^ (0x1F + lane * 0x11), multiplier) >>> 0;
    }
  }
}
