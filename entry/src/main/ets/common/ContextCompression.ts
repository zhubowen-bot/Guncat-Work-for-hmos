import { PromptBudget } from './PromptBudget';

// 上下文压缩摘要的数据契约与遥测模型（纯逻辑，无 HarmonyOS 依赖）。
//
// 摘要不是普通回复：它会在压缩后取代整段执行历史，缺一段就可能丢掉硬约束、证据或下一步。
// 因此模型必须返回带起止标记的六节交接单；应用只接受完整收尾且六节齐全的结果，绝不按字符
// 位置裁切摘要。总窗口是否装得下由实际预算检查决定，失败时保留原历史并显式报告。

export class CompactionSummarySection {
  key: string = '';
  title: string = '';
  chars: number = 0;
  tokens: number = 0;

  static fromJson(json: Record<string, Object>): CompactionSummarySection {
    let item: CompactionSummarySection = new CompactionSummarySection();
    item.key = (json['key'] as string) ?? '';
    item.title = (json['title'] as string) ?? '';
    item.chars = (json['chars'] as number) ?? 0;
    item.tokens = (json['tokens'] as number) ?? 0;
    return item;
  }

  toJson(): Record<string, Object> {
    return {
      'key': this.key,
      'title': this.title,
      'chars': this.chars,
      'tokens': this.tokens
    };
  }
}

export class CompactionSummaryResult {
  ok: boolean = false;
  rawText: string = '';
  summary: string = '';
  rawChars: number = 0;
  summaryChars: number = 0;
  sections: CompactionSummarySection[] = [];
  errorCode: string = '';
  error: string = '';
  finishReason: string = '';
  modelAttempts: number = 0;
  droppedInputMessages: number = 0;
  promptTokens: number = 0;
  outputTokens: number = 0;
  cacheHitTokens: number = 0;
  cacheWriteTokens: number = 0;
  costUsd: number = 0;
  costCny: number = 0;

  static failure(code: string, message: string): CompactionSummaryResult {
    let result: CompactionSummaryResult = new CompactionSummaryResult();
    result.errorCode = code;
    result.error = message;
    return result;
  }
}

export class CompactionSummarySpec {
  key: string = '';
  heading: string = '';

  constructor(key: string, heading: string) {
    this.key = key;
    this.heading = heading;
  }
}

export class CompactionSummaryContract {
  static readonly FORMAT: string = 'guncat_state_summary_v2';
  static readonly BEGIN_MARKER: string = '<<<GUNCAT_CONTEXT_SUMMARY_V2_BEGIN>>>';
  static readonly END_MARKER: string = '<<<GUNCAT_CONTEXT_SUMMARY_V2_END>>>';
  static readonly SECTION_OBJECTIVE: string = 'objective';
  static readonly SECTION_PROGRESS: string = 'progress';
  static readonly SECTION_DECISIONS: string = 'decisions';
  static readonly SECTION_EVIDENCE: string = 'evidence';
  static readonly SECTION_REFERENCES: string = 'references';
  static readonly SECTION_NEXT_STEPS: string = 'next_steps';
  static readonly SPECS: CompactionSummarySpec[] = [
    new CompactionSummarySpec(CompactionSummaryContract.SECTION_OBJECTIVE,
      '## 1. 当前目标与硬约束'),
    new CompactionSummarySpec(CompactionSummaryContract.SECTION_PROGRESS,
      '## 2. 进度'),
    new CompactionSummarySpec(CompactionSummaryContract.SECTION_DECISIONS,
      '## 3. 关键决策与理由'),
    new CompactionSummarySpec(CompactionSummaryContract.SECTION_EVIDENCE,
      '## 4. 发现与证据'),
    new CompactionSummarySpec(CompactionSummaryContract.SECTION_REFERENCES,
      '## 5. 关键引用'),
    new CompactionSummarySpec(CompactionSummaryContract.SECTION_NEXT_STEPS,
      '## 6. 下一步')
  ];

  // 不设置固定字数上限。目标是完整交接：保留硬约束、关键证据、精确路径与全部可执行下一步，
  // 删除重复日志和不再影响决策的中间过程。结束标记是交付完整性的一部分，不能省略。
  static instruction(correction: string = ''): string {
    let lines: string[] = [];
    lines.push('【上下文压缩指令】以上是本次待压缩的执行历史。请生成一份可供另一个模型无缝接手的');
    lines.push('「状态交接单」，它将与近期原文和系统另行保留的原始用户要求并列使用。');
    lines.push('必须严格输出下列六个 Markdown 二级标题，顺序不变，标题文字逐字一致：');
    for (let i: number = 0; i < CompactionSummaryContract.SPECS.length; i++) {
      lines.push(CompactionSummaryContract.SPECS[i].heading);
    }
    lines.push('各节必须写全、写清，不允许因为篇幅原因省略或改写关键约束、文件路径、命令、');
    lines.push('验证证据和下一步。删除的是重复日志与无关过程，不是句尾、路径或待办；不设固定');
    lines.push('字符数上限。6. 下一步必须列出所有尚未完成的动作，不能只写第一条。');
    lines.push('输出格式必须完整包在以下两行标记之间，最后一行必须是结束标记：');
    lines.push(CompactionSummaryContract.BEGIN_MARKER);
    lines.push('...上述六个标题与正文...');
    lines.push(CompactionSummaryContract.END_MARKER);
    lines.push('不要输出标记外的前言、结语、代码块围栏，也不要调用任何工具。');
    lines.push('1. 当前目标与硬约束：用户要完成什么、明确禁止什么、交付边界是什么。');
    lines.push('2. 进度：已完成、正在进行、尚未开始的步骤，保持真实先后顺序。');
    lines.push('3. 关键决策与理由：已经选定的方案、放弃的方案及原因。');
    lines.push('4. 发现与证据：重要数据、结论、失败尝试与规避方式；分别标明「已验证」「推断」或「未验证」。');
    lines.push('5. 关键引用：已读取/修改/产出的文件路径、符号名、命令与定位信息；只在确有后续价值时保留。');
    lines.push('6. 下一步：继续执行时最先做什么，以及还有哪些待确认或待验证事项。');
    if (correction !== '') {
      lines.push('【完整性纠正】' + correction);
    }
    return lines.join('\n');
  }

  static validate(raw: string, finishReason: string): CompactionSummaryResult {
    return CompactionSummaryContract.validateOutput(raw, finishReason, 0);
  }

  // toolCallCount 是本次摘要响应实际返回的工具调用数。压缩请求禁止调用工具；即使正文看起来
  // 完整，混入工具调用也说明模型没有遵守“单次无副作用交接”的协议，必须整份拒绝。
  static validateOutput(raw: string, finishReason: string,
    toolCallCount: number): CompactionSummaryResult {
    let result: CompactionSummaryResult = new CompactionSummaryResult();
    result.rawText = raw;
    result.rawChars = raw.length;
    result.finishReason = finishReason;
    let normalized: string = raw.replace(/\r\n/g, '\n').replace(/\r/g, '\n').trim();
    if (finishReason === 'max_tokens') {
      result.errorCode = 'model_output_limit';
      result.error = '摘要模型输出达到上限，不能证明交接单完整；原历史保持不变';
      return result;
    }
    if (toolCallCount > 0) {
      result.errorCode = 'unexpected_tool_call';
      result.error = '摘要响应包含工具调用，违反纯交接协议；原历史保持不变';
      return result;
    }
    let beginCount: number = CompactionSummaryContract.countOccurrences(
      normalized, CompactionSummaryContract.BEGIN_MARKER);
    let endCount: number = CompactionSummaryContract.countOccurrences(
      normalized, CompactionSummaryContract.END_MARKER);
    if (beginCount === 0 || endCount === 0) {
      result.errorCode = 'missing_end_marker';
      result.error = '摘要缺少完整起止标记，无法证明交接单完整；原历史保持不变';
      return result;
    }
    if (beginCount !== 1 || endCount !== 1) {
      result.errorCode = 'duplicate_marker';
      result.error = '摘要起止标记数量不唯一，无法确认交接边界；原历史保持不变';
      return result;
    }
    let start: number = normalized.indexOf(CompactionSummaryContract.BEGIN_MARKER);
    let end: number = normalized.lastIndexOf(CompactionSummaryContract.END_MARKER);
    if (start < 0 || end < 0 || end <= start) {
      result.errorCode = 'invalid_marker_order';
      result.error = '摘要结束标记位于开始标记之前；原历史保持不变';
      return result;
    }
    let trailing: string = normalized.substring(end + CompactionSummaryContract.END_MARKER.length).trim();
    let leading: string = normalized.substring(0, start).trim();
    if (trailing !== '' || leading !== '') {
      result.errorCode = 'outer_text';
      result.error = '摘要标记之外存在多余文本，无法安全安装；原历史保持不变';
      return result;
    }
    let body: string = normalized.substring(start + CompactionSummaryContract.BEGIN_MARKER.length, end).trim();
    if (body === '') {
      result.errorCode = 'empty_summary';
      result.error = '摘要正文为空；原历史保持不变';
      return result;
    }
    let lines: string[] = body.split('\n');
    let headingLines: number[] = [];
    let currentHeadingIndex: number = -1;
    for (let i: number = 0; i < lines.length; i++) {
      let line: string = lines[i].trim();
      if (line.startsWith('```')) {
        result.errorCode = 'unexpected_code_fence';
        result.error = '摘要不允许使用代码块围栏；原历史保持不变';
        return result;
      }
      if (!line.startsWith('## ')) {
        if (currentHeadingIndex < 0 && line !== '') {
          result.errorCode = 'leading_section_text';
          result.error = '第一个必需段落之前存在额外正文；原历史保持不变';
          return result;
        }
        continue;
      }
      let expectedIndex: number = headingLines.length;
      if (expectedIndex >= CompactionSummaryContract.SPECS.length) {
        result.errorCode = 'unexpected_heading';
        result.error = '摘要包含契约之外的二级标题；原历史保持不变';
        return result;
      }
      let expectedHeading: string = CompactionSummaryContract.SPECS[expectedIndex].heading;
      if (line !== expectedHeading) {
        result.errorCode = 'invalid_heading_order';
        result.error = '摘要必需段落缺失、乱序或标题被改写，期望「' + expectedHeading +
          '」；原历史保持不变';
        return result;
      }
      headingLines.push(i);
      currentHeadingIndex = expectedIndex;
    }
    if (headingLines.length !== CompactionSummaryContract.SPECS.length) {
      result.errorCode = 'missing_section';
      result.error = '摘要未包含完整的六个必需段落；原历史保持不变';
      return result;
    }
    let sections: CompactionSummarySection[] = [];
    for (let i: number = 0; i < CompactionSummaryContract.SPECS.length; i++) {
      let spec: CompactionSummarySpec = CompactionSummaryContract.SPECS[i];
      let startLine: number = headingLines[i] + 1;
      let endLine: number = i + 1 < headingLines.length ? headingLines[i + 1] : lines.length;
      let contentLines: string[] = [];
      for (let lineIndex: number = startLine; lineIndex < endLine; lineIndex++) {
        contentLines.push(lines[lineIndex]);
      }
      let content: string = contentLines.join('\n').trim();
      if (content === '') {
        result.errorCode = 'empty_section';
        result.error = '摘要段落「' + spec.heading + '」为空；原历史保持不变';
        return result;
      }
      let section: CompactionSummarySection = new CompactionSummarySection();
      section.key = spec.key;
      section.title = spec.heading;
      section.chars = content.length;
      section.tokens = PromptBudget.estimateTokens(content);
      sections.push(section);
    }
    result.ok = true;
    result.summary = body;
    result.summaryChars = body.length;
    result.sections = sections;
    return result;
  }

  private static countOccurrences(text: string, needle: string): number {
    if (needle === '') {
      return 0;
    }
    let count: number = 0;
    let from: number = 0;
    while (from <= text.length) {
      let at: number = text.indexOf(needle, from);
      if (at < 0) {
        break;
      }
      count++;
      from = at + needle.length;
    }
    return count;
  }
}

export class ContextCompactionMetrics {
  beforeChars: number = 0;
  afterChars: number = 0;
  savedChars: number = 0;
  savedPercent: number = 0;
  beforeTokens: number = 0;
  afterTokens: number = 0;
  savedTokens: number = 0;
  beforeMessages: number = 0;
  afterMessages: number = 0;
  thresholdTokens: number = 0;
  anchorTokens: number = 0;
  anchorChars: number = 0;
  anchorRatio: number = 0;
  summaryChars: number = 0;
  summaryTokens: number = 0;
  summaryRawChars: number = 0;
  retainedUserMessages: number = 0;
  retainedUserChars: number = 0;
  prunedToolCalls: number = 0;
  prunedToolChars: number = 0;
  prunedToolArgs: number = 0;
  prunedToolResults: number = 0;
  summaryInputMessages: number = 0;
  summaryDroppedInputMessages: number = 0;
  summaryModelAttempts: number = 0;
  summaryFinishReason: string = '';
  modelPromptTokens: number = 0;
  modelOutputTokens: number = 0;
  modelCacheHitTokens: number = 0;
  modelCacheWriteTokens: number = 0;
  modelCostUsd: number = 0;
  modelCostCny: number = 0;
  fallbackTrimmedMessages: number = 0;
  fallbackTrimmedChars: number = 0;
  durationMs: number = 0;

  static fromJson(json: Record<string, Object>): ContextCompactionMetrics {
    let item: ContextCompactionMetrics = new ContextCompactionMetrics();
    item.beforeChars = (json['beforeChars'] as number) ?? 0;
    item.afterChars = (json['afterChars'] as number) ?? 0;
    item.savedChars = (json['savedChars'] as number) ?? 0;
    item.savedPercent = (json['savedPercent'] as number) ?? 0;
    item.beforeTokens = (json['beforeTokens'] as number) ?? 0;
    item.afterTokens = (json['afterTokens'] as number) ?? 0;
    item.savedTokens = (json['savedTokens'] as number) ?? 0;
    item.beforeMessages = (json['beforeMessages'] as number) ?? 0;
    item.afterMessages = (json['afterMessages'] as number) ?? 0;
    item.thresholdTokens = (json['thresholdTokens'] as number) ?? 0;
    item.anchorTokens = (json['anchorTokens'] as number) ?? 0;
    item.anchorChars = (json['anchorChars'] as number) ?? 0;
    item.anchorRatio = (json['anchorRatio'] as number) ?? 0;
    item.summaryChars = (json['summaryChars'] as number) ?? 0;
    item.summaryTokens = (json['summaryTokens'] as number) ?? 0;
    item.summaryRawChars = (json['summaryRawChars'] as number) ?? 0;
    item.retainedUserMessages = (json['retainedUserMessages'] as number) ?? 0;
    item.retainedUserChars = (json['retainedUserChars'] as number) ?? 0;
    item.prunedToolCalls = (json['prunedToolCalls'] as number) ?? 0;
    item.prunedToolChars = (json['prunedToolChars'] as number) ?? 0;
    item.prunedToolArgs = (json['prunedToolArgs'] as number) ?? 0;
    item.prunedToolResults = (json['prunedToolResults'] as number) ?? 0;
    item.summaryInputMessages = (json['summaryInputMessages'] as number) ?? 0;
    item.summaryDroppedInputMessages = (json['summaryDroppedInputMessages'] as number) ?? 0;
    item.summaryModelAttempts = (json['summaryModelAttempts'] as number) ?? 0;
    item.summaryFinishReason = (json['summaryFinishReason'] as string) ?? '';
    item.modelPromptTokens = (json['modelPromptTokens'] as number) ?? 0;
    item.modelOutputTokens = (json['modelOutputTokens'] as number) ?? 0;
    item.modelCacheHitTokens = (json['modelCacheHitTokens'] as number) ?? 0;
    item.modelCacheWriteTokens = (json['modelCacheWriteTokens'] as number) ?? 0;
    item.modelCostUsd = (json['modelCostUsd'] as number) ?? 0;
    item.modelCostCny = (json['modelCostCny'] as number) ?? 0;
    item.fallbackTrimmedMessages = (json['fallbackTrimmedMessages'] as number) ?? 0;
    item.fallbackTrimmedChars = (json['fallbackTrimmedChars'] as number) ?? 0;
    item.durationMs = (json['durationMs'] as number) ?? 0;
    return item;
  }

  toJson(): Record<string, Object> {
    return {
      'beforeChars': this.beforeChars,
      'afterChars': this.afterChars,
      'savedChars': this.savedChars,
      'savedPercent': this.savedPercent,
      'beforeTokens': this.beforeTokens,
      'afterTokens': this.afterTokens,
      'savedTokens': this.savedTokens,
      'beforeMessages': this.beforeMessages,
      'afterMessages': this.afterMessages,
      'thresholdTokens': this.thresholdTokens,
      'anchorTokens': this.anchorTokens,
      'anchorChars': this.anchorChars,
      'anchorRatio': this.anchorRatio,
      'summaryChars': this.summaryChars,
      'summaryTokens': this.summaryTokens,
      'summaryRawChars': this.summaryRawChars,
      'retainedUserMessages': this.retainedUserMessages,
      'retainedUserChars': this.retainedUserChars,
      'prunedToolCalls': this.prunedToolCalls,
      'prunedToolChars': this.prunedToolChars,
      'prunedToolArgs': this.prunedToolArgs,
      'prunedToolResults': this.prunedToolResults,
      'summaryInputMessages': this.summaryInputMessages,
      'summaryDroppedInputMessages': this.summaryDroppedInputMessages,
      'summaryModelAttempts': this.summaryModelAttempts,
      'summaryFinishReason': this.summaryFinishReason,
      'modelPromptTokens': this.modelPromptTokens,
      'modelOutputTokens': this.modelOutputTokens,
      'modelCacheHitTokens': this.modelCacheHitTokens,
      'modelCacheWriteTokens': this.modelCacheWriteTokens,
      'modelCostUsd': this.modelCostUsd,
      'modelCostCny': this.modelCostCny,
      'fallbackTrimmedMessages': this.fallbackTrimmedMessages,
      'fallbackTrimmedChars': this.fallbackTrimmedChars,
      'durationMs': this.durationMs
    };
  }
}

export class ToolPruneStats {
  calls: number = 0;
  charsSaved: number = 0;
  argsTrimmed: number = 0;
  resultsTrimmed: number = 0;
}

export class CompactionMetricsLogic {
  static fillWindow(metrics: ContextCompactionMetrics, beforeChars: number, afterChars: number,
    beforeTokens: number, afterTokens: number, beforeMessages: number, afterMessages: number): void {
    metrics.beforeChars = beforeChars;
    metrics.afterChars = afterChars;
    metrics.savedChars = beforeChars > afterChars ? beforeChars - afterChars : 0;
    metrics.savedPercent = beforeChars > 0 ?
      Math.round(metrics.savedChars * 1000 / beforeChars) / 10 : 0;
    metrics.beforeTokens = beforeTokens;
    metrics.afterTokens = afterTokens;
    metrics.savedTokens = beforeTokens > afterTokens ? beforeTokens - afterTokens : 0;
    metrics.beforeMessages = beforeMessages;
    metrics.afterMessages = afterMessages;
  }

  static applyPruneStats(metrics: ContextCompactionMetrics, stats: ToolPruneStats): void {
    metrics.prunedToolCalls += stats.calls;
    metrics.prunedToolChars += stats.charsSaved;
    metrics.prunedToolArgs += stats.argsTrimmed;
    metrics.prunedToolResults += stats.resultsTrimmed;
  }

  static applySummaryResult(metrics: ContextCompactionMetrics,
    result: CompactionSummaryResult): void {
    metrics.summaryChars = result.summaryChars;
    metrics.summaryRawChars = result.rawChars;
    metrics.summaryTokens = 0;
    for (let i: number = 0; i < result.sections.length; i++) {
      metrics.summaryTokens += result.sections[i].tokens;
    }
    metrics.summaryModelAttempts = result.modelAttempts;
    metrics.summaryFinishReason = result.finishReason;
    metrics.modelPromptTokens = result.promptTokens;
    metrics.modelOutputTokens = result.outputTokens;
    metrics.modelCacheHitTokens = result.cacheHitTokens;
    metrics.modelCacheWriteTokens = result.cacheWriteTokens;
    metrics.modelCostUsd = result.costUsd;
    metrics.modelCostCny = result.costCny;
  }
}

