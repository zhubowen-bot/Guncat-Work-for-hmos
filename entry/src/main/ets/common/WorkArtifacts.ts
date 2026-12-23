// WorkArtifacts: 从工作模式消息的工具调用记录中汇总“生成/改动的文件”。
// 该模块只做纯数据推导, 不依赖设备 API; 结果用于对话流末尾的 Codex 风格产物卡片。
// 优先采用模型最后调用的 select_artifacts 显式选定清单; 没有该调用时回退到
// “所有写文件工具记录”的旧汇总方式(兼容旧会话与模型未调用的情况)。
import { Message } from '../model/Message';
import { ToolCallRecord } from '../model/ToolCallRecord';
import { FileDiff, DiffHunk, DiffLine } from './DiffUtil';

// 模型在最终总结前调用, 显式声明产物卡片要展示的文件
export const SELECT_ARTIFACT_TOOL: string = 'select_artifacts';

// 单个产物/改动文件
export class WorkArtifactFile {
  path: string = '';
  // 结构化 diff(可能为 null: 二进制/Office 产物或旧消息没有 meta)
  diff: FileDiff | null = null;
  // 是否有可用于缩略展示的行级 diff
  hasDiff: boolean = false;
  // 总新增/删除行数(无 diff 时为 0)
  adds: number = 0;
  dels: number = 0;

  static empty(): WorkArtifactFile {
    return new WorkArtifactFile();
  }
}

// 汇总结果
export class WorkArtifactSummary {
  files: WorkArtifactFile[] = [];
  totalAdds: number = 0;
  totalDels: number = 0;

  static empty(): WorkArtifactSummary {
    return new WorkArtifactSummary();
  }
}

// 会改动工作区文件的工具名
const MUTATING_TOOLS: string[] = [
  'write_file', 'append_file', 'delete_file', 'move_file',
  'write_docx', 'edit_docx', 'write_xlsx', 'edit_xlsx',
  'write_pptx', 'edit_ppt', 'write_csv', 'write_svg',
  'download_file', 'transform_file', 'edit', 'str_replace_editor'
];

export class WorkArtifactUtil {
  // 从会话消息中提取全部改动文件, 同一文件多次改动时按顺序合并 hunks 与统计
  static collect(messages: Message[]): WorkArtifactSummary {
    let summary: WorkArtifactSummary = WorkArtifactSummary.empty();
    let map: Map<string, WorkArtifactFile> = new Map<string, WorkArtifactFile>();
    let hasSelection: boolean = false;
    let selectedPaths: string[] = [];
    for (let i: number = 0; i < messages.length; i++) {
      let msg: Message = messages[i];
      if (msg.role !== 'assistant') {
        continue;
      }
      let calls: ToolCallRecord[] = msg.toolCalls;
      for (let j: number = 0; j < calls.length; j++) {
        let call: ToolCallRecord = calls[j];
        if (call.name === SELECT_ARTIFACT_TOOL) {
          if (call.durationMs < 0 || call.isError) {
            continue;
          }
          let selection: string[] | null = WorkArtifactUtil.selectionFromCall(call);
          if (selection !== null) {
            hasSelection = true;
            selectedPaths = selection;
          }
          continue;
        }
        if (call.durationMs < 0 || call.isError) {
          continue;
        }
        if (MUTATING_TOOLS.indexOf(call.name) < 0) {
          continue;
        }
        let path: string = WorkArtifactUtil.pathFromCall(call);
        path = WorkArtifactUtil.normalizePath(path);
        if (path === '' || path === '.') {
          continue;
        }
        // 删除文件/目录不在“可预览产物”中展示
        if (call.name === 'delete_file') {
          continue;
        }
        let existing: WorkArtifactFile | undefined = map.get(path);
        if (existing === undefined) {
          existing = WorkArtifactFile.empty();
          existing.path = path;
          map.set(path, existing);
          summary.files.push(existing);
        }
        let diff: FileDiff | null = WorkArtifactUtil.parseDiffMeta(call);
        if (diff !== null) {
          existing.hasDiff = true;
          if (existing.diff === null) {
            existing.diff = diff;
          } else {
            WorkArtifactUtil.mergeDiff(existing.diff, diff);
          }
          existing.adds = existing.diff.adds;
          existing.dels = existing.diff.dels;
        }
      }
    }
    if (hasSelection) {
      let ordered: WorkArtifactFile[] = [];
      for (let s: number = 0; s < selectedPaths.length; s++) {
        let selectedPath: string = selectedPaths[s];
        let existingSelected: WorkArtifactFile | undefined = map.get(selectedPath);
        if (existingSelected === undefined) {
          existingSelected = WorkArtifactFile.empty();
          existingSelected.path = selectedPath;
        }
        ordered.push(existingSelected);
      }
      summary.files = ordered;
      for (let k: number = 0; k < ordered.length; k++) {
        summary.totalAdds += ordered[k].adds;
        summary.totalDels += ordered[k].dels;
      }
      return summary;
    }
    for (let k: number = 0; k < summary.files.length; k++) {
      summary.totalAdds += summary.files[k].adds;
      summary.totalDels += summary.files[k].dels;
    }
    return summary;
  }

  // 归一化工作区相对路径: 统一斜杠、去掉前导 ./, 合并重复 /, 去掉尾部 /
  static normalizePath(raw: string): string {
    let p: string = raw.trim().replace(/\\/g, '/');
    while (p.startsWith('./')) {
      p = p.substring(2);
    }
    p = p.replace(/\/+/g, '/');
    while (p.length > 1 && p.endsWith('/')) {
      p = p.substring(0, p.length - 1);
    }
    return p;
  }

  // 解析 select_artifacts 的入参 paths(JSON 字符串数组 / 实际数组 / 换行或逗号分隔文本)
  // 返回 null 表示缺少或无法解析; 返回 [] 表示模型明确声明“没有产物”。
  static parseSelectionArgs(argsJson: string): string[] | null {
    let args: Record<string, Object> | null = WorkArtifactUtil.parseArgs(argsJson);
    if (args === null) {
      return null;
    }
    return WorkArtifactUtil.pathsFromValue(args['paths']);
  }

  // 从一次 select_artifacts 调用中取最终选定路径:
  // 优先使用执行时校验落盘的 meta(只含真实存在的文件), 旧数据/缺失时解析 argsJson。
  static selectionFromCall(call: ToolCallRecord): string[] | null {
    if (call.meta !== '') {
      let fromMeta: string[] | null = WorkArtifactUtil.parseMetaSelection(call.meta);
      if (fromMeta !== null) {
        return fromMeta;
      }
    }
    return WorkArtifactUtil.parseSelectionArgs(call.argsJson);
  }

  private static parseMetaSelection(meta: string): string[] | null {
    try {
      let parsed: Object = JSON.parse(meta);
      if (parsed instanceof Array) {
        return WorkArtifactUtil.normalizePathList(parsed as Object[]);
      }
      if (typeof parsed === 'object' && parsed !== null) {
        let rec: Record<string, Object> = parsed as Record<string, Object>;
        let artifacts: Object | undefined = rec['artifacts'];
        if (artifacts instanceof Array) {
          return WorkArtifactUtil.normalizePathList(artifacts as Object[]);
        }
      }
    } catch (e) {
      return null;
    }
    return null;
  }

  private static pathsFromValue(value: Object | undefined): string[] | null {
    if (value === undefined || value === null) {
      return null;
    }
    if (value instanceof Array) {
      return WorkArtifactUtil.normalizePathList(value as Object[]);
    }
    if (typeof value === 'string') {
      return WorkArtifactUtil.pathsFromText(value as string);
    }
    return null;
  }

  private static pathsFromText(text: string): string[] | null {
    let trimmed: string = text.trim();
    if (trimmed === '') {
      return null;
    }
    if (trimmed.startsWith('[')) {
      try {
        let parsed: Object = JSON.parse(trimmed);
        if (!(parsed instanceof Array)) {
          return null;
        }
        return WorkArtifactUtil.normalizePathList(parsed as Object[]);
      } catch (e) {
        return null;
      }
    }
    let rawItems: string[] = [];
    if (trimmed.indexOf('\n') >= 0 || trimmed.indexOf('\r') >= 0) {
      let lines: string[] = trimmed.split(/\r?\n/);
      for (let i: number = 0; i < lines.length; i++) {
        rawItems.push(lines[i]);
      }
    } else if (trimmed.indexOf(',') >= 0) {
      let parts: string[] = trimmed.split(',');
      for (let i: number = 0; i < parts.length; i++) {
        rawItems.push(parts[i]);
      }
    } else {
      rawItems.push(trimmed);
    }
    let out: string[] = [];
    for (let i: number = 0; i < rawItems.length; i++) {
      let normalized: string = WorkArtifactUtil.normalizePath(rawItems[i]);
      if (normalized === '' || normalized === '.') {
        continue;
      }
      if (out.indexOf(normalized) < 0) {
        out.push(normalized);
      }
    }
    return out.length > 0 ? out : null;
  }

  private static normalizePathList(items: Object[]): string[] | null {
    let out: string[] = [];
    for (let i: number = 0; i < items.length; i++) {
      let item: Object = items[i];
      if (typeof item !== 'string') {
        return null;
      }
      let normalized: string = WorkArtifactUtil.normalizePath(item as string);
      if (normalized === '' || normalized === '.') {
        continue;
      }
      if (out.indexOf(normalized) < 0) {
        out.push(normalized);
      }
    }
    return out;
  }

  // 解析工具调用里代表输出文件的相对路径
  static pathFromCall(call: ToolCallRecord): string {
    let args: Record<string, Object> | null = WorkArtifactUtil.parseArgs(call.argsJson);
    if (args === null) {
      return '';
    }
    if (call.name === 'move_file') {
      return WorkArtifactUtil.strArg(args, 'to');
    }
    if (call.name === 'transform_file') {
      let out: string = WorkArtifactUtil.strArg(args, 'output');
      return out !== '' ? out : '';
    }
    return WorkArtifactUtil.strArg(args, 'path');
  }

  // 解析 tool call meta 中的 FileDiff JSON
  static parseDiffMeta(call: ToolCallRecord): FileDiff | null {
    if (call.meta === '') {
      return null;
    }
    try {
      let parsed: Object = JSON.parse(call.meta);
      if (typeof parsed === 'object' && parsed !== null) {
        return FileDiff.fromJson(parsed as Record<string, Object>);
      }
    } catch (e) {
      return null;
    }
    return null;
  }

  // 把同一文件的后续 diff 合并到已有 diff 中(按时间顺序追加 hunks, 累计统计)
  private static mergeDiff(target: FileDiff, incoming: FileDiff): void {
    for (let i: number = 0; i < incoming.hunks.length; i++) {
      let hunk: DiffHunk = DiffHunk.empty();
      hunk.header = incoming.hunks[i].header;
      let lines = incoming.hunks[i].lines;
      for (let j: number = 0; j < lines.length; j++) {
        hunk.lines.push(DiffLine.of(lines[j].type, lines[j].text));
      }
      target.hunks.push(hunk);
    }
    target.adds += incoming.adds;
    target.dels += incoming.dels;
    target.truncated = target.truncated || incoming.truncated;
  }

  private static parseArgs(argsJson: string): Record<string, Object> | null {
    if (argsJson.trim() === '') {
      return null;
    }
    try {
      let parsed: Object = JSON.parse(argsJson);
      if (typeof parsed === 'object' && parsed !== null && !(parsed instanceof Array)) {
        return parsed as Record<string, Object>;
      }
    } catch (e) {
      return null;
    }
    return null;
  }

  private static strArg(args: Record<string, Object>, key: string): string {
    let v: Object = args[key];
    if (typeof v === 'string') {
      return v as string;
    }
    return '';
  }
}

