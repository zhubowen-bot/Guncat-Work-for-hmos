// 输入框斜杠命令的单一事实源：命令名保持英文，展示标题与说明统一中文。
export class SlashCommandDefinition {
  name: string = '';
  title: string = '';
  description: string = '';
}

export class SlashCommandQuery {
  start: number = 0;
  caret: number = 0;
  query: string = '';
}

export class SlashCommandExecutionResult {
  ok: boolean = false;
  message: string = '';
}

export class SlashCommandCatalog {
  static readonly COMPACT_NAME: string = '/compact';
  static readonly STORAGE_NAME: string = '/storage';
  static readonly PURGE_NAME: string = '/purge-archive';
  static readonly PURGE_CONFIRM_NAME: string = '/purge-archive-confirm';

  static all(): SlashCommandDefinition[] {
    let compact: SlashCommandDefinition = new SlashCommandDefinition();
    compact.name = SlashCommandCatalog.COMPACT_NAME;
    compact.title = '压缩上下文';
    compact.description = '把当前会话整理成状态摘要，为后续任务腾出模型上下文。';
    let storage: SlashCommandDefinition = new SlashCommandDefinition();
    storage.name = SlashCommandCatalog.STORAGE_NAME;
    storage.title = '上下文存储状态';
    storage.description = '查看上下文内核的存储占用、归档证据、检查点与压缩审计摘要。';
    let purge: SlashCommandDefinition = new SlashCommandDefinition();
    purge.name = SlashCommandCatalog.PURGE_NAME;
    purge.title = '清理上下文归档';
    purge.description = '查看并清理本会话压缩后归档的原始证据；执行前会弹窗再次确认，释放存储且不可恢复，不影响当前上下文与钉住约束。';
    return [compact, storage, purge];
  }

  // Legacy typing-only command from the previous two-step UX: kept resolvable so an already-typed
  // /purge-archive-confirm still works, but hidden from the command panel (users only see one
  // "清理上下文归档" entry and confirm via the dialog buttons).
  private static hidden(): SlashCommandDefinition[] {
    let purgeConfirm: SlashCommandDefinition = new SlashCommandDefinition();
    purgeConfirm.name = SlashCommandCatalog.PURGE_CONFIRM_NAME;
    purgeConfirm.title = '确认清理上下文归档';
    purgeConfirm.description = '确认清空本会话归档原始证据并释放存储估算；不可恢复，不影响当前上下文与钉住约束。';
    return [purgeConfirm];
  }

  static rank(query: string, limit: number): SlashCommandDefinition[] {
    if (limit <= 0) {
      return [];
    }
    let q: string = query.trim().toLowerCase();
    let commands: SlashCommandDefinition[] = SlashCommandCatalog.all();
    if (q === '') {
      return commands.slice(0, limit);
    }
    let exact: SlashCommandDefinition[] = [];
    let prefix: SlashCommandDefinition[] = [];
    let textMatch: SlashCommandDefinition[] = [];
    for (let i: number = 0; i < commands.length; i++) {
      let command: SlashCommandDefinition = commands[i];
      let lowerName: string = command.name.toLowerCase();
      let lowerTitle: string = command.title.toLowerCase();
      let lowerDescription: string = command.description.toLowerCase();
      if (lowerName === q || lowerName === '/' + q) {
        exact.push(command);
      } else if (lowerName.indexOf('/' + q) === 0 ||
        lowerName.indexOf(q) === 0) {
        prefix.push(command);
      } else if (lowerTitle.indexOf(q) >= 0 || lowerDescription.indexOf(q) >= 0) {
        textMatch.push(command);
      }
    }
    let out: SlashCommandDefinition[] = [];
    SlashCommandCatalog.appendLimited(out, exact, limit);
    SlashCommandCatalog.appendLimited(out, prefix, limit);
    SlashCommandCatalog.appendLimited(out, textMatch, limit);
    return out;
  }

  // 当前只接受无参数命令；后续带参命令仍可沿用同一注册与解析入口。
  static resolveInvocation(text: string): SlashCommandDefinition | null {
    let value: string = text.trim();
    let commands: SlashCommandDefinition[] = SlashCommandCatalog.all().concat(SlashCommandCatalog.hidden());
    for (let i: number = 0; i < commands.length; i++) {
      if (value === commands[i].name) {
        return commands[i];
      }
    }
    return null;
  }

  static isCompactCommand(text: string): boolean {
    let command: SlashCommandDefinition | null = SlashCommandCatalog.resolveInvocation(text);
    return command !== null && command.name === SlashCommandCatalog.COMPACT_NAME;
  }

  static isStorageCommand(text: string): boolean {
    let command: SlashCommandDefinition | null = SlashCommandCatalog.resolveInvocation(text);
    return command !== null && command.name === SlashCommandCatalog.STORAGE_NAME;
  }

  static isPurgeArchiveCommand(text: string): boolean {
    let command: SlashCommandDefinition | null = SlashCommandCatalog.resolveInvocation(text);
    return command !== null && command.name === SlashCommandCatalog.PURGE_NAME;
  }

  static isPurgeArchiveConfirmCommand(text: string): boolean {
    let command: SlashCommandDefinition | null = SlashCommandCatalog.resolveInvocation(text);
    return command !== null && command.name === SlashCommandCatalog.PURGE_CONFIRM_NAME;
  }

  private static appendLimited(out: SlashCommandDefinition[],
    values: SlashCommandDefinition[], limit: number): void {
    for (let i: number = 0; i < values.length && out.length < limit; i++) {
      if (out.indexOf(values[i]) < 0) {
        out.push(values[i]);
      }
    }
  }
}

export class SlashCommandParser {
  // 与 @ 一致，只识别输入末尾仍在输入的命令；命令必须以 / 开头，出现空白即结束。
  static detectAtEnd(text: string): SlashCommandQuery | null {
    if (text === '' || text.charAt(0) !== '/') {
      return null;
    }
    for (let i: number = 1; i < text.length; i++) {
      let ch: string = text.charAt(i);
      if (ch === ' ' || ch === '\n' || ch === '\r' || ch === '\t') {
        return null;
      }
    }
    // 完整命令已无需补全；选中回填后 TextArea 的程序性 onChange 也不能把面板重新打开。
    if (SlashCommandCatalog.resolveInvocation(text) !== null) {
      return null;
    }
    let result: SlashCommandQuery = new SlashCommandQuery();
    result.start = 0;
    result.caret = text.length;
    result.query = text.substring(1);
    return result;
  }

  static applyPick(text: string, query: SlashCommandQuery,
    command: SlashCommandDefinition): string {
    if (query.start < 0 || query.start > text.length) {
      return command.name;
    }
    return text.substring(0, query.start) + command.name;
  }
}
