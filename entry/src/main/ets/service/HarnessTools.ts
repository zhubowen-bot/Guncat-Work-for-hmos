// HarnessTools: Guncat Work 6.1 新增工具集(DeepSeek Harness 移植)
// glob/grep(纯 TS 正则搜索, 对齐 tool-fs-search) / edit+str_replace_editor(对齐 tool-fs 与
// str-replace-editor) / web_fetch(对齐 web-fetch-http) / ask_user_question(对齐 ask-user) /
// schedule_*/goal_*(会话级提醒与目标) / subagent(进程内嵌套代理) / session_search(事件日志检索) /
// run_js(JSVM-API 沙箱, 见 JsCodeService —— 纯计算场景的"执行代码"通道之一,
// 另两条是 run_python(原生 CPython) 与 shell(设备内 IEC 原生命令))。
// 与 WorkFileService 的既有 25 工具并存; dispatch 由 WorkFileService 兜底转发至此。
import { fileIo } from '@kit.CoreFileKit';
import { common } from '@kit.AbilityKit';
import { util } from '@kit.ArkTS';
import { PathMatcher } from '../common/PathMatcher';
import { FileSearchCore, FsAdapter, GrepOptions, GlobHit, GrepHit } from '../common/FileSearchCore';
import { SessionLogSearch, SessionLogSearchResult } from '../common/SessionLogSearch';
import { DiffUtil, FileDiff } from '../common/DiffUtil';
import { EditCore, EditOutcome } from '../common/EditCore';
import { AskUserBridge, AskAnswer } from './AskUserBridge';
import { ScheduleService, ScheduleItem } from './ScheduleService';
import { GoalService, GoalItem } from './GoalService';
import { WebFetchService } from './WebFetchService';
import { SessionLogService } from './SessionLogService';
import { JsCodeService } from './JsCodeService';
import { PythonService } from './PythonService';
import { ToolExecResult, WorkFileService } from './WorkFileService';
import { Constants } from '../common/Constants';
import { AbortSignal } from '../common/Types';

// ===== 设备侧 FsAdapter(fileIo 实现) =====

// glob/grep 走这里读工作区。shell 的软链是 `<名字>.IEC_SYMLINK` 标记文件：
// 列表要还原成逻辑名，读取要跟到目标，否则 `sl.txt` 在 glob/grep 里等同于不存在。
class DeviceFsAdapter implements FsAdapter {
  private root: string = '';

  constructor(root: string) {
    this.root = root;
  }

  list(dirPath: string): string[] {
    try {
      let real: string | null = WorkFileService.followIecLinksPublic(this.root, dirPath);
      if (real === null || !fileIo.accessSync(real) || !fileIo.statSync(real).isDirectory()) {
        return [];
      }
      let names: string[] = fileIo.listFileSync(real);
      let out: string[] = [];
      let links: string[] = [];
      for (let i: number = 0; i < names.length; i++) {
        let name: string = names[i];
        if (name.endsWith(WorkFileService.IEC_LINK_SUFFIX) &&
          name.length > WorkFileService.IEC_LINK_SUFFIX.length) {
          try {
            let st: fileIo.Stat = fileIo.statSync(real + '/' + name);
            if (st.isFile() && st.size > 0 && st.size <= 4096) {
              links.push(name.substring(0, name.length - WorkFileService.IEC_LINK_SUFFIX.length));
              continue;
            }
          } catch (e) {
            // 读不到就按普通文件列出来
          }
        }
        out.push(name);
      }
      for (let i: number = 0; i < links.length; i++) {
        if (out.indexOf(links[i]) < 0) {
          out.push(links[i]);
        }
      }
      return out;
    } catch (e) {
      return [];
    }
  }

  isDir(path: string): boolean {
    // 目录软链不递归：成环时 glob/grep 会无限展开。文件链接仍按文件处理。
    try {
      if (fileIo.accessSync(path + WorkFileService.IEC_LINK_SUFFIX)) {
        return false;
      }
      return fileIo.accessSync(path) && fileIo.statSync(path).isDirectory();
    } catch (e) {
      return false;
    }
  }

  readText(path: string, maxBytes: number): string {
    try {
      let real: string | null = WorkFileService.followIecLinksPublic(this.root, path);
      if (real === null || !fileIo.accessSync(real)) {
        return '';
      }
      let stat: fileIo.Stat = fileIo.statSync(real);
      if (stat.isDirectory() || stat.size === 0 || stat.size > maxBytes) {
        return '';
      }
      if (!HarnessTools.isTextFileName(real)) {
        return '';
      }
      let readLen: number = stat.size < maxBytes ? stat.size : maxBytes;
      let buffer: ArrayBuffer = new ArrayBuffer(readLen);
      let file: fileIo.File = fileIo.openSync(real, fileIo.OpenMode.READ_ONLY);
      try {
        fileIo.readSync(file.fd, buffer, { offset: 0 });
      } finally {
        fileIo.closeSync(file.fd);
      }
      let bytes: Uint8Array = new Uint8Array(buffer);
      if (HarnessTools.looksBinary(bytes)) {
        return '';
      }
      let decoder: util.TextDecoder = util.TextDecoder.create('utf-8', { ignoreBOM: true });
      return decoder.decodeToString(bytes, { stream: false });
    } catch (e) {
      return '';
    }
  }
}

// web_fetch 工具名(工作模式工具表与聊天模式强制注入共用)
export const WEB_FETCH_TOOL_NAME: string = 'web_fetch';

export class HarnessTools {
  // shell 工具的后端钩子：由 EntryAbility 注入原生执行核（IEC）的实现。
  // 之所以用钩子而不是直接 import：IecShellService 是 ArkTS(.ets)，而本文件是
  // TS，TS 不能 import ArkTS 模块；反过来 ArkTS 可以 import TS，所以由 .ets 侧
  // 在启动时把实现挂上来。未注入时直接报错，不静默降级。
  static shellBackendHook: ((context: common.UIAbilityContext, convId: string,
    args: Record<string, Object>) => Promise<ToolExecResult>) | null = null;

  // ===== 工具分类(与 WorkFileService 的并发调度联动) =====

  static isReadOnly(name: string): boolean {
    return name === 'glob' || name === 'grep' || name === 'web_fetch' ||
      name === 'schedule_list' || name === 'goal_get' || name === 'session_search';
  }

  static isMutating(name: string): boolean {
    return name === 'edit' || name === 'str_replace_editor' ||
      name === 'goal_create' || name === 'goal_update' ||
      name === 'schedule_create' || name === 'schedule_delete' ||
      name === 'run_js' || name === Constants.WORK_SHELL_TOOL_NAME ||
      name === PythonService.TOOL_NAME;
  }

  // ===== 分发(由 WorkFileService.dispatchTool 兜底转发) =====

  static async dispatch(context: common.UIAbilityContext, convId: string,
    name: string, args: Record<string, Object>, root: string,
    abortSignal?: AbortSignal | null): Promise<ToolExecResult> {
    if (name === 'glob') {
      return HarnessTools.toolGlob(root, args);
    }
    if (name === 'grep') {
      return HarnessTools.toolGrep(root, args);
    }
    if (name === 'edit') {
      return HarnessTools.toolEdit(context, convId, root, args, false);
    }
    if (name === 'str_replace_editor') {
      return HarnessTools.toolEdit(context, convId, root, args, true);
    }
    if (name === 'web_fetch') {
      return await HarnessTools.toolWebFetch(args);
    }
    if (name === 'ask_user_question') {
      return await HarnessTools.toolAskUser(args);
    }
    if (name === 'schedule_create') {
      return HarnessTools.toolScheduleCreate(root, args);
    }
    if (name === 'schedule_list') {
      let items: ScheduleItem[] = ScheduleService.list(root);
      return HarnessTools.ok('当前提醒:\n' + ScheduleService.renderList(items));
    }
    if (name === 'schedule_delete') {
      let id: string = HarnessTools.strArg(args, 'id', '');
      if (id === '') {
        return HarnessTools.fail('缺少参数 id(schedule_list 中查看)');
      }
      let removed: boolean = ScheduleService.remove(root, id);
      return removed ? HarnessTools.ok('已取消提醒 ' + id) :
        HarnessTools.fail('未找到该提醒: ' + id);
    }
    if (name === 'goal_create') {
      let objective: string = HarnessTools.strArg(args, 'objective', '');
      if (objective === '') {
        return HarnessTools.fail('缺少参数 objective');
      }
      let maxRounds: number = HarnessTools.intArg(args, 'max_rounds', 40);
      let goal: GoalItem = GoalService.create(root, objective, maxRounds);
      return HarnessTools.ok('目标已建立:\n' + GoalService.render(goal));
    }
    if (name === 'goal_get') {
      let goal: GoalItem | null = GoalService.read(root);
      if (goal === null) {
        return HarnessTools.ok('(当前没有目标)');
      }
      return HarnessTools.ok(GoalService.render(goal));
    }
    if (name === 'goal_update') {
      let status: string = HarnessTools.strArg(args, 'status', '');
      let note: string = HarnessTools.strArg(args, 'note', '');
      let bumpRound: boolean = HarnessTools.boolArg(args, 'bump_round', false);
      let goal: GoalItem | null = GoalService.update(root, status, note, bumpRound);
      if (goal === null) {
        return HarnessTools.fail('当前没有目标, 先用 goal_create 建立');
      }
      return HarnessTools.ok('目标已更新:\n' + GoalService.render(goal));
    }
    if (name === 'subagent') {
      let hook: ((ctx: common.UIAbilityContext, cid: string, desc: string,
        prompt: string, outputDir?: string,
        abortSignal?: AbortSignal | null) => Promise<ToolExecResult>) | null =
        WorkFileService.subagentHook;
      if (hook === null) {
        return HarnessTools.fail('子代理服务尚未初始化');
      }
      let description: string = HarnessTools.strArg(args, 'description', '');
      let prompt: string = HarnessTools.strArg(args, 'prompt', '');
      let outputDir: string = HarnessTools.strArg(args, 'output_dir', '');
      if (description.trim() === '' || prompt.trim() === '') {
        return HarnessTools.fail('缺少参数 description / prompt');
      }
      return await hook(context, convId, description, prompt, outputDir, abortSignal);
    }
    if (name === 'session_search') {
      return HarnessTools.toolSessionSearch(context, convId, args);
    }
    if (name === JsCodeService.TOOL_NAME) {
      return await JsCodeService.run(root, args);
    }
    if (name === Constants.WORK_SHELL_TOOL_NAME) {
      const backend = HarnessTools.shellBackendHook;
      if (backend === null) {
        // 没有静默回退：后端没接上就是配置错误，直接报出来。
        return HarnessTools.fail('shell 后端未初始化（IEC 运行核没有接上）');
      }
      return await backend(context, convId, args);
    }
    if (name === PythonService.TOOL_NAME) {
      return await PythonService.run(context, convId, args);
    }
    return HarnessTools.fail('未知工具: ' + name);
  }

  // ===== glob =====

  private static toolGlob(root: string, args: Record<string, Object>): ToolExecResult {
    let pattern: string = HarnessTools.strArg(args, 'pattern', '');
    if (pattern === '') {
      return HarnessTools.fail('缺少参数 pattern, 如 "**/*.csv" 或 "assets/*.svg"');
    }
    let baseRel: string = HarnessTools.strArg(args, 'path', '').replace(/^\/+|\/+$/g, '');
    let adapter: FsAdapter = new DeviceFsAdapter(root);
    let skip: string[] = [Constants.WORK_SPILL_DIR];
    let hits: GlobHit[] = FileSearchCore.globSearch(adapter, root, pattern, baseRel, skip);
    if (hits.length === 0) {
      return HarnessTools.ok('未找到匹配 "' + pattern + '" 的文件');
    }
    let lines: string[] = [];
    for (let i: number = 0; i < hits.length; i++) {
      let abs: string | null = HarnessTools.resolveSafe(root, hits[i].path);
      let sizeLabel: string = '';
      if (abs !== null && fileIo.accessSync(abs)) {
        try {
          sizeLabel = ' (' + HarnessTools.formatSize(fileIo.statSync(abs).size) + ')';
        } catch (e) {
          sizeLabel = '';
        }
      }
      lines.push(hits[i].path + sizeLabel);
    }
    let out: string = '共 ' + hits.length.toString() + ' 个匹配文件:\n' + lines.join('\n');
    if (hits.length >= Constants.WORK_GLOB_MAX_FILES) {
      out += '\n...(已达单次上限, 请用更精确的 pattern 或 path 收窄范围)';
    }
    return HarnessTools.ok(out);
  }

  // ===== grep =====

  private static toolGrep(root: string, args: Record<string, Object>): ToolExecResult {
    let pattern: string = HarnessTools.strArg(args, 'pattern', '');
    if (pattern === '') {
      return HarnessTools.fail('缺少参数 pattern(正则表达式)');
    }
    // 先验证正则合法, 给模型可读的错误
    try {
      new RegExp(pattern, 'i');
    } catch (e) {
      return HarnessTools.fail('pattern 不是合法的正则表达式: ' + pattern);
    }
    let options: GrepOptions = new GrepOptions();
    options.pattern = pattern;
    options.ignoreCase = HarnessTools.boolArg(args, 'ignore_case', true);
    options.glob = HarnessTools.strArg(args, 'glob', '');
    let maxArg: number = HarnessTools.intArg(args, 'max_matches', 0);
    options.maxMatches = maxArg > 0 ? Math.min(maxArg, Constants.WORK_GREP_MAX_MATCHES) :
      Constants.WORK_GREP_MAX_MATCHES;
    let baseRel: string = HarnessTools.strArg(args, 'path', '').replace(/^\/+|\/+$/g, '');
    let adapter: FsAdapter = new DeviceFsAdapter(root);
    let skip: string[] = [Constants.WORK_SPILL_DIR];
    let hits: GrepHit[] = FileSearchCore.grepSearch(adapter, root, options, baseRel, skip);
    if (hits.length === 0) {
      return HarnessTools.ok('未找到匹配 /' + pattern + '/ 的内容');
    }
    let header: string = '共 ' + hits.length.toString() + ' 处匹配(正则 /' + pattern + '/):';
    if (options.glob !== '') {
      header += '(文件名过滤: ' + options.glob + ')';
    }
    return HarnessTools.ok(header + '\n' + FileSearchCore.renderHits(hits));
  }

  // ===== edit / str_replace_editor =====

  private static async toolEdit(context: common.UIAbilityContext, convId: string,
    root: string, args: Record<string, Object>, editorStyle: boolean): Promise<ToolExecResult> {
    let command: string = editorStyle ? HarnessTools.strArg(args, 'command', 'str_replace') :
      'str_replace';
    let rel: string = HarnessTools.strArg(args, 'path', '');
    if (rel === '') {
      return HarnessTools.fail('缺少参数 path');
    }
    let abs: string | null = HarnessTools.resolveSafe(root, rel);
    if (abs === null) {
      return HarnessTools.fail('非法路径: ' + rel);
    }
    // str_replace_editor 的 view/create/insert 分支
    if (editorStyle && command === 'view') {
      let offset: number = HarnessTools.intArg(args, 'view_range_offset', 1);
      let limit: number = HarnessTools.intArg(args, 'view_range_lines', 0);
      let cacheDir: string = context.cacheDir + '/work_office';
      return await WorkFileService.toolReadPublic(root, rel, cacheDir, offset, limit);
    }
    if (editorStyle && command === 'create') {
      if (fileIo.accessSync(abs)) {
        return HarnessTools.fail('文件已存在, create 仅用于新建: ' + rel);
      }
      let text: string = HarnessTools.strArg(args, 'file_text', '');
      return HarnessTools.writeTextFile(root, rel, abs, text, false,
        DiffUtil.computeFileDiff('', text, rel, Constants.WORK_EDIT_CONTEXT_LINES),
        context, convId);
    }
    if (!fileIo.accessSync(abs)) {
      return HarnessTools.fail('文件不存在: ' + rel);
    }
    if (fileIo.statSync(abs).isDirectory()) {
      return HarnessTools.fail('路径是目录而非文件: ' + rel);
    }
    let oldText: string = HarnessTools.readTextFile(abs);
    if (oldText === null) {
      return HarnessTools.fail('这是二进制文件或读取失败, 编辑工具只支持文本文件: ' + rel);
    }
    if (editorStyle && command === 'insert') {
      let lineNo: number = HarnessTools.intArg(args, 'insert_line', 0);
      let text: string = HarnessTools.strArg(args, 'insert_text', '');
      let ins: EditOutcome = EditCore.insertLines(oldText, lineNo, text);
      if (ins.status === 'range') {
        return HarnessTools.fail('insert_line=' + lineNo.toString() + ' 超出范围(共 ' +
          ins.lineTotal.toString() + ' 行)');
      }
      return HarnessTools.writeTextFile(root, rel, abs, ins.newText, true,
        DiffUtil.computeFileDiff(oldText, ins.newText, rel, Constants.WORK_EDIT_CONTEXT_LINES),
        context, convId);
    }
    // str_replace 分支(edit 与 str_replace_editor 共用; 匹配/替换/换行自适应在 EditCore)
    let oldStr: string = HarnessTools.strArg(args, 'old_string', '');
    let newStr: string = HarnessTools.strArg(args, 'new_string', '');
    let replaceAll: boolean = HarnessTools.boolArg(args, 'replace_all', false);
    if (oldStr === '') {
      return HarnessTools.fail('缺少参数 old_string(要被替换的原文, 必须与文件内容逐字符一致)');
    }
    if (oldStr === newStr) {
      return HarnessTools.fail('old_string 与 new_string 相同, 无需编辑');
    }
    let outcome: EditOutcome = EditCore.apply(oldText, oldStr, newStr, replaceAll);
    if (outcome.status === 'not_found') {
      return HarnessTools.fail('old_string 在文件中不存在(需逐字符精确匹配, 空白敏感; ' +
        'CRLF/LF 换行会自动对齐; 先用 read_file 核对原文)');
    }
    if (outcome.status === 'multiple') {
      return HarnessTools.fail('old_string 匹配到 ' + outcome.matchCount.toString() +
        ' 处(要求唯一)。补充更多上下文使其唯一, 或传 replace_all=true 全部替换');
    }
    if (outcome.status === 'no_change') {
      return HarnessTools.fail('替换后文件内容无变化(换行风格已与文件一致), 无需编辑');
    }
    if (!outcome.ok) {
      return HarnessTools.fail('编辑失败: ' + outcome.status);
    }
    return HarnessTools.writeTextFile(root, rel, abs, outcome.newText, true,
      DiffUtil.computeFileDiff(oldText, outcome.newText, rel, Constants.WORK_EDIT_CONTEXT_LINES),
      context, convId);
  }

  // 临时文件自增序号(配合时间戳保证 .spill 下不重名)
  private static tmpSeq: number = 0;

  // 写回文本 + 组装带 diff meta 的结果(原子写: 先写 .spill 临时文件再改名, 避免半截写入)
  private static writeTextFile(root: string, rel: string, abs: string, text: string,
    hadBefore: boolean, diff: FileDiff | null, context: common.UIAbilityContext,
    convId: string): ToolExecResult {
    try {
      let encoder: util.TextEncoder = new util.TextEncoder();
      let bytes: Uint8Array = encoder.encode(text);
      if (bytes.length > Constants.WORK_WRITE_MAX_BYTES) {
        return HarnessTools.fail('编辑后的文件超出单次写入上限 ' +
          HarnessTools.formatSize(Constants.WORK_WRITE_MAX_BYTES));
      }
      let parentDir: string = abs.substring(0, abs.lastIndexOf('/'));
      if (parentDir !== root && !fileIo.accessSync(parentDir)) {
        fileIo.mkdirSync(parentDir, true);
      }
      let buffer: ArrayBuffer = bytes.buffer as ArrayBuffer;
      if (bytes.byteOffset !== 0 || bytes.byteLength !== buffer.byteLength) {
        buffer = bytes.slice().buffer as ArrayBuffer;
      }
      // 临时文件放 .spill(glob/grep 已跳过): 即使进程中途被杀也不污染工作区列表。
      // mkdirSync 对已存在目录会抛 File exists, 必须先判存在(同 SpillStore/ensureDir 的守卫)
      let spillDir: string = root + '/' + Constants.WORK_SPILL_DIR;
      if (!fileIo.accessSync(spillDir)) {
        fileIo.mkdirSync(spillDir, true);
      }
      HarnessTools.tmpSeq = HarnessTools.tmpSeq + 1;
      let tmpPath: string = spillDir + '/edit-tmp-' + Date.now().toString() + '-' +
        HarnessTools.tmpSeq.toString();
      let renamed: boolean = false;
      try {
        let tmp: fileIo.File = fileIo.openSync(tmpPath,
          fileIo.OpenMode.READ_WRITE | fileIo.OpenMode.CREATE | fileIo.OpenMode.TRUNC);
        try {
          fileIo.writeSync(tmp.fd, buffer);
        } finally {
          fileIo.closeSync(tmp.fd);
        }
        try {
          fileIo.renameSync(tmpPath, abs);
        } catch (e2) {
          // 部分系统版本 rename 不覆盖已存在目标: 先删旧文件腾出路径再改名
          if (fileIo.accessSync(abs)) {
            fileIo.unlinkSync(abs);
          }
          fileIo.renameSync(tmpPath, abs);
        }
        renamed = true;
      } catch (e3) {
        try {
          fileIo.unlinkSync(tmpPath);
        } catch (e4) {
          // 临时文件可能尚未创建成功
        }
      }
      if (!renamed) {
        // 改名仍失败时退回原地截断重写(该路径即旧实现, 设备上已验证可用)
        let file: fileIo.File = fileIo.openSync(abs,
          fileIo.OpenMode.READ_WRITE | fileIo.OpenMode.CREATE | fileIo.OpenMode.TRUNC);
        try {
          fileIo.writeSync(file.fd, buffer);
        } finally {
          fileIo.closeSync(file.fd);
        }
      }
      let result: ToolExecResult = new ToolExecResult();
      result.ok = true;
      let addsStr: string = diff !== null ? ', +' + diff.adds.toString() + ' -' + diff.dels.toString() : '';
      result.output = '已编辑 ' + rel + addsStr + '(' +
        HarnessTools.formatSize(bytes.length) + ')';
      if (diff !== null) {
        result.meta = JSON.stringify(diff.toJsonObject());
        result.output += '\n' + DiffUtil.renderPlain(diff);
      }
      return result;
    } catch (e) {
      return HarnessTools.fail('写入失败: ' + HarnessTools.errText(e));
    }
  }

  private static readTextFile(abs: string): string | null {
    try {
      let stat: fileIo.Stat = fileIo.statSync(abs);
      if (stat.size === 0) {
        return '';
      }
      if (stat.size > Constants.WORK_READ_FULL_MAX_BYTES) {
        return null;
      }
      let buffer: ArrayBuffer = new ArrayBuffer(stat.size);
      let file: fileIo.File = fileIo.openSync(abs, fileIo.OpenMode.READ_ONLY);
      try {
        fileIo.readSync(file.fd, buffer, { offset: 0 });
      } finally {
        fileIo.closeSync(file.fd);
      }
      let bytes: Uint8Array = new Uint8Array(buffer);
      if (HarnessTools.looksBinary(bytes)) {
        return null;
      }
      let decoder: util.TextDecoder = util.TextDecoder.create('utf-8', { ignoreBOM: true });
      return decoder.decodeToString(bytes, { stream: false });
    } catch (e) {
      return null;
    }
  }

  // ===== web_fetch =====

  // 公开给聊天模式工具循环复用(自包含: 只依赖 args, 不触碰工作区)
  static async toolWebFetch(args: Record<string, Object>): Promise<ToolExecResult> {
    let url: string = HarnessTools.strArg(args, 'url', '');
    if (url === '') {
      return HarnessTools.fail('缺少参数 url');
    }
    let maxChars: number = HarnessTools.intArg(args, 'max_chars', 0);
    let r: ToolExecResult = new ToolExecResult();
    let result = await WebFetchService.fetch(url, maxChars);
    if (!result.ok) {
      r.ok = false;
      r.output = 'ERROR: web_fetch 失败: ' + result.error;
      return r;
    }
    r.ok = true;
    r.output = '[web_fetch] ' + result.finalUrl + '\n类型: ' + result.contentType + ' · ' +
      HarnessTools.formatSize(result.byteSize) + '\n\n' + result.text;
    return r;
  }

  // ===== ask_user_question =====

  private static async toolAskUser(args: Record<string, Object>): Promise<ToolExecResult> {
    let question: string = HarnessTools.strArg(args, 'question', '');
    if (question === '') {
      return HarnessTools.fail('缺少参数 question');
    }
    let options: string[] = HarnessTools.strListArg(args, 'options');
    let multiSelect: boolean = HarnessTools.boolArg(args, 'multi_select', false);
    let noteAllowed: boolean = HarnessTools.boolArg(args, 'allow_note', true);
    // 5 分钟未回答按取消处理, 避免工具永久挂起。
    // 这个等待上限与外层护栏(WORK_ASK_TOOL_GUARD_TIMEOUT_MS)必须成对: 护栏比它短时,
    // 用户在第 3~5 分钟作答会落进一次已经结束的调用 —— 卡片还在, 答案却被丢掉。
    let answer: AskAnswer | null = await AskUserBridge.ask(question, options, multiSelect,
      Constants.WORK_ASK_WAIT_TIMEOUT_MS);
    if (answer === null) {
      return HarnessTools.fail('用户未回答(已取消), 请基于合理假设继续, 并在总结中标注该假设');
    }
    let lines: string[] = [];
    lines.push('[ask_user_question] 用户已回答:');
    lines.push('问题: ' + question);
    if (answer.selections.length > 0) {
      lines.push('选择: ' + answer.selections.join(' | '));
    }
    if (noteAllowed && answer.note !== '') {
      lines.push('补充: ' + answer.note);
    }
    let r: ToolExecResult = new ToolExecResult();
    r.ok = true;
    r.output = lines.join('\n');
    return r;
  }

  // ===== schedule =====

  private static toolScheduleCreate(root: string, args: Record<string, Object>): ToolExecResult {
    let message: string = HarnessTools.strArg(args, 'message', '');
    if (message === '') {
      return HarnessTools.fail('缺少参数 message(提醒内容)');
    }
    let afterSeconds: number = HarnessTools.intArg(args, 'after_seconds', 0);
    let everySeconds: number = HarnessTools.intArg(args, 'every_seconds', 0);
    if (afterSeconds <= 0 && everySeconds <= 0) {
      return HarnessTools.fail('缺少 after_seconds(多少秒后提醒)或 every_seconds(循环间隔秒)');
    }
    let item: ScheduleItem | null = ScheduleService.create(root, message,
      Date.now() + afterSeconds * 1000, everySeconds);
    if (item === null) {
      return HarnessTools.fail('提醒数量已达上限(' + Constants.WORK_SCHEDULE_MAX.toString() + ' 条)');
    }
    let kind: string = item.everySeconds > 0 ?
      '每 ' + item.everySeconds.toString() + ' 秒循环' : '一次性';
    return HarnessTools.ok('已创建提醒 [' + item.id + '] ' + kind + ': ' + message);
  }

  // ===== session_search =====

  private static toolSessionSearch(context: common.UIAbilityContext, convId: string,
    args: Record<string, Object>): ToolExecResult {
    let query: string = HarnessTools.strArg(args, 'query', '');
    if (query === '') {
      return HarnessTools.fail('缺少参数 query');
    }
    let offset: number = HarnessTools.intArg(args, 'offset', 0);
    if (offset < 0) {
      offset = 0;
    }
    let beforeLine: number = HarnessTools.intArg(args, 'before_line', 0);
    if (beforeLine < 0) {
      beforeLine = 0;
    }
    let maxResults: number = HarnessTools.intArg(args, 'max_results',
      SessionLogSearch.DEFAULT_MAX_RESULTS);
    if (maxResults < 1) {
      maxResults = 1;
    }
    let all: string = SessionLogService.readAll(context, convId);
    if (all === '') {
      return HarnessTools.ok('(本会话还没有事件日志)');
    }
    let result: SessionLogSearchResult = SessionLogSearch.search(all, query, maxResults,
      SessionLogSearch.DEFAULT_MAX_SNIPPET_CHARS, offset, beforeLine);
    if (result.hits.length === 0) {
      if (offset > 0 || beforeLine > 0) {
        return HarnessTools.ok('会话日志中 before_line=' + beforeLine.toString() +
          ' / offset=' + offset.toString() + ' 之前已没有更早的 "' + query + '" 匹配');
      }
      return HarnessTools.ok('会话日志中未找到 "' + query + '"');
    }
    let found: string[] = [];
    for (let i: number = 0; i < result.hits.length; i++) {
      found.push('L' + result.hits[i].line.toString() + ': ' + result.hits[i].snippet);
    }
    let output: string = '会话日志中找到 ' + found.length.toString() +
      ' 条(行号升序; JSONL 事件行):\n' + found.join('\n');
    if (result.hasMore) {
      // Prefer the append-safe line cursor over the legacy tail-relative offset.
      output += '\n还有更早匹配; 继续查看请传 before_line=' + result.nextBeforeLine.toString();
    }
    return HarnessTools.ok(output);
  }

  // ===== 工具定义 =====

  static toolDefs(): Record<string, Object>[] {
    let defs: Record<string, Object>[] = [];
    defs.push(HarnessTools.makeTool('glob',
      '按 glob 模式在沙箱工作区查找文件路径, 返回相对路径与大小。支持 **(跨目录)、*(段内任意)、?(单字符)、{a,b} 分支与 [abc] 字符类, 如 "**/*.csv"、"assets/*.svg"、"output/{docx,xlsx}/*"。只匹配路径不读内容; 按内容搜索用 grep/search_files。',
      HarnessTools.props2(
        'pattern', HarnessTools.strProp('glob 模式(相对工作区根), 如 **/*.md'),
        'path', HarnessTools.strProp('可选: 限定搜索的目录相对路径, 留空为整个工作区')),
      ['pattern']));
    defs.push(HarnessTools.makeTool('grep',
      '在沙箱工作区的文本文件中按正则表达式搜索内容, 返回 文件:行号: 内容 命中列表(最多 200 处)。比子串搜索(search_files)更强: 支持 \\d、^、$、单词边界等正则。glob 可选按文件名过滤(如 "*.ts")。ignore_case 默认 true。长文档定位后用 read_file 传 offset 精读该段。',
      HarnessTools.props4(
        'pattern', HarnessTools.strProp('正则表达式, 如 "订单\\d{4}"'),
        'path', HarnessTools.strProp('可选: 限定目录相对路径, 留空为整个工作区'),
        'glob', HarnessTools.strProp('可选: 文件名 glob 过滤, 如 "*.md,*.csv"'),
        'ignore_case', HarnessTools.strProp('可选: 忽略大小写, 默认 true')),
      ['pattern']));
    defs.push(HarnessTools.makeTool('edit',
      '对工作区文本文件做精确编辑: old_string 必须与文件内容逐字符一致(含空白; CRLF/LF 换行与文件风格不一致时自动对齐重试), 默认要求唯一匹配(多处匹配会被拒绝, 补充上下文或传 replace_all=true)。返回 diff(+新增 -删除)。对已有文件的小改动优先用它(比 write_file 全量重写更安全); 新建文件用 write_file。',
      HarnessTools.props4(
        'path', HarnessTools.strProp('目标文件相对路径'),
        'old_string', HarnessTools.strProp('要被替换的原文(逐字符精确匹配)'),
        'new_string', HarnessTools.strProp('替换后的新文本'),
        'replace_all', HarnessTools.strProp('可选: true 时替换全部匹配, 默认 false(要求唯一)')),
      ['path', 'old_string', 'new_string']));
    defs.push(HarnessTools.makeTool('str_replace_editor',
      '多命令文本编辑器(view/create/str_replace/insert)。view: 分页查看(offset+limit); create: 新建文件(file_text); str_replace: 唯一匹配替换(old_string/new_string); insert: 在第 insert_line 行后插入 insert_text。普通编辑用 edit 更简单; 需要"查看"或在指定行插入时用本工具。',
      HarnessTools.props3(
        'command', HarnessTools.strProp('view / create / str_replace / insert 之一'),
        'path', HarnessTools.strProp('目标文件相对路径'),
        'file_text', HarnessTools.strProp('create 时的完整文件内容; str_replace 时改传 old_string/new_string; insert 时传 insert_line/insert_text')),
      ['command', 'path']));
    defs.push(HarnessTools.makeTool(WEB_FETCH_TOOL_NAME,
      '抓取 http(s) 网页/接口原文: GET 请求(≤2MB), HTML 自动剥离为可读文本, JSON/文本原样返回(超长截断)。用于读服务端联网搜索给出的具体来源、抓公开文档/接口数据。不可达或非 2xx 会明确报错; 需要下载文件到工作区用 download_file。',
      HarnessTools.props2(
        'url', HarnessTools.strProp('要抓取的 http(s) 链接'),
        'max_chars', HarnessTools.strProp('可选: 返回文本字符上限, 默认 24000')),
      ['url']));
    defs.push(HarnessTools.makeTool('ask_user_question',
      '向用户提问并等待回答(会暂停执行)。仅当存在影响整体方向的关键缺口(目标格式/范围/口径/确认删除等)且无法用合理默认值时使用; 问题要一次问全(支持多个选项)。**技能强制前置提问(如 ppt/docx/xlsx 新建)优先于本默认**。options 为选项字符串数组(可空=自由回答); multi_select=true 允许多选; 用户也可补充文字。用户回答会作为本工具结果返回。',
      HarnessTools.props3(
        'question', HarnessTools.strProp('问题文本(把背景与影响一次说清)'),
        'options', HarnessTools.strProp('可选: 选项 JSON 字符串数组, 如 ["方案A","方案B"]'),
        'multi_select', HarnessTools.strProp('可选: 是否允许多选, 默认 false')),
      ['question']));
    defs.push(HarnessTools.makeTool('schedule_create',
      '创建会话内定时提醒: after_seconds 秒后触发一次性提醒, 或 every_seconds 秒循环提醒(最小 300 秒)。到期时提醒会作为用户消息注入对话(自动唤醒执行)。适合"10 分钟后提醒我汇总进度"类诉求; 数量上限 10 条。',
      HarnessTools.props3(
        'message', HarnessTools.strProp('提醒内容(到期后你会看到这句话)'),
        'after_seconds', HarnessTools.strProp('多少秒后提醒(一次性, 二选一)'),
        'every_seconds', HarnessTools.strProp('循环间隔秒数(≥300, 与 after_seconds 二选一)')),
      ['message']));
    defs.push(HarnessTools.makeTool('schedule_list',
      '列出当前会话的全部定时提醒(id/类型/剩余时间/内容)。',
      HarnessTools.props0(),
      []));
    defs.push(HarnessTools.makeTool('schedule_delete',
      '取消一条定时提醒(id 见 schedule_list)。',
      HarnessTools.props1('id', HarnessTools.strProp('要取消的提醒 id')),
      ['id']));
    defs.push(HarnessTools.makeTool('goal_create',
      '建立/重置当前会话的自主目标(objective)。目标随运行时快照注入每一轮, 用于长程任务中锚定总意图、防止执行漂移。复杂任务开工前可先立目标; 状态默认 active, 达到轮次上限自动暂停。',
      HarnessTools.props2(
        'objective', HarnessTools.strProp('目标描述(一句话说清要达成什么)'),
        'max_rounds', HarnessTools.strProp('可选: 轮次上限, 默认 40')),
      ['objective']));
    defs.push(HarnessTools.makeTool('goal_get',
      '读取当前会话目标(objective/状态/轮次/备注)。',
      HarnessTools.props0(),
      []));
    defs.push(HarnessTools.makeTool('goal_update',
      '更新当前目标: status 取 active/paused/done/blocked; note 记录关键进展或受阻原因; bump_round=true 时轮次+1。',
      HarnessTools.props3(
        'status', HarnessTools.strProp('可选: active/paused/done/blocked'),
        'note', HarnessTools.strProp('可选: 备注(进展/受阻原因)'),
        'bump_round', HarnessTools.strProp('可选: true 时轮次+1')),
      []));
    defs.push(HarnessTools.makeTool('subagent',
      '派生一个子代理独立完成子任务(共享同一工作区, 独立上下文, 最多 40 步)。适合把可并行的独立调研/批量产出/大块检索外包出去, 主任务保持轻上下文。description 一句话概括子任务; prompt 是给子代理的完整执行指令(自包含, 含验收标准); output_dir 可选——指定产出目录(工作区相对路径), 不传则自动分配独立子目录(默认 subagents/<n>/)以隔离并行子代理的产出, 避免互相覆盖。子代理仍可读取/搜索主工作区全部文件, 但所有写入/新建/移动/删除都会被自动限制到其产出目录内。返回子代理的最终报告; 其产出文件通过工作区路径交接。不要在子代理指令里要求向用户提问(没有交互通道)。',
      HarnessTools.props3(
        'description', HarnessTools.strProp('子任务一句话概括(展示用)'),
        'prompt', HarnessTools.strProp('子代理的完整执行指令(自包含)'),
        'output_dir', HarnessTools.strProp('可选: 产出目录(工作区相对路径, 默认自动分配 subagents/<n>/, 并行隔离用)')),
      ['description', 'prompt']));
    defs.push(HarnessTools.makeTool('session_search',
      '在当前会话的事件日志(JSONL, 含历史用户消息/思考摘要/工具调用与结果)中检索, 从日志尾部向前查找并按页返回命中事件行与 query 附近片段。用于找回早期轮次的关键信息(上下文压缩后历史细节可能已丢), 或核对"之前到底执行过什么"。按大小写不敏感子串匹配, 默认每页最多 40 行; 还有更早匹配时按返回提示传 before_line 继续翻页(追加安全游标, 不会因新日志行重复或漏页; offset 为旧接口保留)。',
      HarnessTools.props4(
        'query', HarnessTools.strProp('检索关键词(子串匹配)'),
        'max_results', HarnessTools.strProp('可选: 本页返回行数上限, 默认 40'),
        'before_line', HarnessTools.strProp('可选: 只看行号小于该值的更早记录; 使用上次返回提示的 before_line'),
        'offset', HarnessTools.strProp('可选旧接口: 跳过最近多少条命中后再查看更早记录; 优先使用 before_line')),
      ['query']));
    defs.push(HarnessTools.makeTool(JsCodeService.TOOL_NAME,
      '在本机的独立 JS 引擎沙箱里执行一段 JavaScript, 用于"写几行代码算一下"的活: 日期/数值/单位换算、正则清洗、JSON 重塑与合并、统计汇总、算法试算与验证, 以及批量生成结构化数据(先用 JS 拼出完整 JSON 写出文件, 再交给 write_docx/write_xlsx/write_pptx 成文)。' +
      '沙箱是纯计算环境: 无网络、无文件系统、无模块加载(不支持 import/require), 文件必须显式进出 —— files 里列出的工作区文件会预载为只读的 inputs(键=去掉 "./" 前缀的相对路径, 结果里会列出实际键名), 脚本里用 inputs["路径"] 或 read("路径") 读取(read 对写法宽容: "./a/b.txt"、"a//b.txt" 都会归一化; 未传 files 时调用 read 会直接报错提示补 files); 脚本内 write(path, content) 声明的输出会在执行成功后写入工作区。' +
      '返回值取脚本最后一条表达式的值(要显式返回就写 (() => { ...; return 结果; })()); console.log/print 的输出随结果一并返回。' +
      '限制: 代码 ≤128KB, 默认执行上限 10 秒(timeout_ms 可放宽到 30 秒), 死循环无法中断(超时会放弃等待并计入上限), 单次输出 ≤16 个文件且单文件 ≤512KB。' +
      '常规表格转换仍优先用 transform_file; 大文件读取仍用 read_file/search_files。',
      HarnessTools.props3(
        'code', HarnessTools.strProp('要执行的 JS 代码; 文件内容用 inputs["路径"] 或 read("路径") 读取, 产出用 write("路径", 内容) 写出'),
        'files', HarnessTools.strProp('可选: 要预载为只读输入的工作区文件相对路径(如 "data/in.csv"), 多个用逗号或 JSON 数组分隔(最多 6 个, 单个 ≤512KB); 不传则脚本里没有可读输入, 需要文件内容时必须传'),
        'timeout_ms', HarnessTools.strProp('可选: 执行超时毫秒数, 默认 10000, 范围 1000~30000')),
      ['code']));
    defs.push(HarnessTools.makeTool(Constants.WORK_SHELL_TOOL_NAME,
      '在设备上**原生执行**一条 shell 命令(IEC 运行核: 命令以 HarmonyOS `.so` 形式 fork 后直接跑, 不经虚拟机、不需要 JIT 权限), 返回退出码与 stdout/stderr。' +
      '**目录与其它工具完全一致**: 命令的工作目录就是本会话工作区 —— 与 read_file/write_file/edit/glob 看到的是同一个目录(同一个文件系统, 不是副本), 所以 `cat data/a.csv` 与 read_file("data/a.csv") 读的是同一份内容, 用 shell 改过的文件立刻能被 read_file 读到。' +
      '适用: 批量重命名/批量转换、sed/awk/grep/find/xargs 流水线、tar/zip/gzip 打包、git 版本管理、ssh/scp、跨文件统计与比对、需要真程序的活(随包命令: mksh、toybox 工具集、tar/unzip/zip/cpio、git、ssh/scp)。' +
      '**不要**用它做 read_file/write_file/search_files/glob/grep/transform_file 已经能做好的事(每次调用都有开销); 也不要逐条 `ls`/`cat` 摸索目录 —— 用 list_files/glob 更快。' +
      '语法: 标准 sh(管道、重定向、通配符、变量、&&/||、for/while、函数)。相对路径以工作区根为基准, cwd 可切到子目录。' +
      '**它是 mksh 不是 bash**: `[[ =~ ]]`、`for ((;;))`、`<()`/`>()`、`**` 都不支持, 且 `[[ =~ ]]` 与 `$((x**2))` 是**解析期**致命错误 —— 整条脚本直接 exit 1, `set +e` 拦不住, 只有放进子 shell `( ... )` 才能捕获; 正则改用 `grep -E`, 幂改用 `bc`/`awk` 或连乘, C 风格循环改 while。另外 `^` 在 mksh 里是**异或不是幂**(`$((2^10))` = 8), 求幂不要写 `^`。' +
      '**工具差异(实测)**: `diff` 后端是 git(输出带 `diff --git`/`index` 头, 按 GNU diff 逐行解析会多出两行, 要简洁比对用 `cmp`; 目录比较可用 `diff -r`); `git submodule` 不可用(随包 git 未带 `git-submodule` 脚本, 用普通 clone/手动管理子仓库); toybox 的 `xargs` 支持 `-I{}`/`-I {}`(逐行替换; 没有占位符时把行追加到命令尾)、`-P` 并行以及 `-0`/`-a FILE`(NUL 分割与文件输入均已可用; 命令自身的 `-c`/`-n` 不会被当成 xargs 选项)、`grep` 不支持 `-P`(用 `-E`)、`gzip` 不支持 `-l`、`wget` 只支持 http(HTTPS 用 `curl`)、`zip` 支持组合短选项(`zip -qr` 可用, `-x "pat"` 排除可用, `-T` 不支持)、`xargs -d` 不支持(用 `-0` 或先 `tr` 转换)、`sort -h`(人类可读大小)、`sed` 的 `1~2p` 步长与 `split -d`(数字后缀)均已支持、`join`/`stat --printf` 不支持、嵌套 `timeout` 会按本地进程树收口(外层限时仍优先用工具参数 `timeout_ms`); 没有 `make`/`cmake`/`gcc`/`cc`/`tree`/`rg`/`expr`/`dc`/`csplit`(构建用现成二进制, 树用 `find`, 搜索用 `grep -r`, 算术用 `$(( ))`/`bc`); `pgrep`/`pkill` 按进程名匹配不到 dlopen 执行的命令(comm 是 `appspawn`), 后台进程用 `$!` + `kill` 或 `ps` + `awk`; `date -d` 只认 `@epoch`/绝对时间, 不支持 `2 days ago`/`+1 hour`(相对时间用 Python 或 `date +%s` 自行加减); python3 的 `os.lstat`/`readlink`/`stat` 看不到 shell 层模拟软链(会报不存在), 覆盖软链的 `os.rename` 会留影子文件, 软链操作走 shell; `exec` 一个不存在的命令会直接终止当前(子)shell, `||`/`set +e` 都接不住; 没有 `uptime`(applet 未启用), `/proc/uptime` 与 `/proc/loadavg` 读取被沙箱拒绝, `free` 可用; 另有少量 GNU 扩展未实现(`cut --complement`、`head -z`、`hexdump -e`), 用等价管道/`od` 替代; `head -n -1`(除最后 N 行)可用; `awk` 的 `system()` 与 `print | "cmd"` 可用; `tar` 的 gzip/bzip2/xz 解包可用(`-z`/`-j`/`-J` 与按扩展名自动识别), 创建 xz 用 `tar cf - dir | xz > f.tar.xz`(`tar cJf` 不支持); `time` 是 mksh 风格(`0m0.21s real ...`, 时间在前), 取值用 `$1` 不是 `$2`; 每条外部命令有约 0.2 秒的进程创建开销, 批量处理用一条 awk/sed, 不要把外部命令放进 shell 循环; `getconf ARG_MAX` 只有 131072(128KB), `rm *` 遇到大量长文件名或 `xargs` 大批量会 E2BIG, 改用 `find ... -exec ... +` 或分组; 沙箱不支持硬链接(`ln a b` 会 Permission denied, 用 `cp` 或 `ln -s`); 没有 `expr`(用 `$(( ))`/bc); 裸 `mktemp` 落在 `$TMPDIR`(工作区外, read_file 看不见), 要回读的临时文件用 `mktemp ./t.XXXXXX`(`-p .` 有模板缺陷)。shell 里 `ln -s` 建的软链现在对 read_file/list_files/glob/grep 也可见(按链接目标解析), 删除/移动作用于链接本身。' +
      '**mksh 其它坑**: fd 只认 0–9, `exec 10>f` 会把 10 当命令(整条脚本 exit 127)、`echo hi 10>f` 更阴(文件里是 `hi 10`); 更多 fd 用 `mkfifo`。`echo` 是内建且默认解释反斜杠转义(单引号也转), 写数据一律 `printf \'%s\\n\'`。花括号只做逗号枚举(`{a,b}`、`pre{a,b}post` 都会展开), `{1..5}` 这种**范围**不展开, 要序列用 `seq`/while。`xargs -n1` 每项起一个进程(约 0.2 秒/项), 批量请用默认合并或单进程 awk。调用返回时会回收该次调用留下的后台进程, `&` 不能跨调用保活; 后台任务 `kill` 后 `wait` 的退出码可能是 0(进程本身会结束), 要确定退出状态用 `kill -9` 或 `timeout` 包一层。' +
      '**沙箱硬边界(实测, 照此写)**: ' +
      '① `:`/`exec` 的重定向失败会**终止整条脚本**(POSIX 特殊内建语义, `set +e`/`if`/`||`/`for` 全拦不住) —— 探测可写性一律用 `printf \'\' > f 2>/dev/null` 再看 `$?`, 关键清理/落盘段放进函数或子 shell; ' +
      '② `umask` 被平台忽略(新文件恒 666、新目录 775), 敏感文件落盘后显式 `chmod 600`, 用 `stat -c %a` 复核; ' +
      '③ `flock` 不可用(锁系统调用被沙箱拒绝, toybox flock 也只收 fd), 互斥用 `mkdir lockdir`(成功即持锁, `rmdir` 释放); ' +
      '④ `ulimit` 是空实现(恒成功、无输出), 不能用来限流/限内存; ' +
      '⑤ `id`/`whoami`/`logname` 都走已补好的 `/etc/passwd`(用户 `guncat`), 正常应返回 `guncat`; 取 uid/gid 用 `stat -c %u/%g` 最稳; ' +
      '⑥ 命令默认已开 UTF-8(`mksh -o utf8-mode`); `/bin/sh` 是统一补 `-U` 的包装器, 所以 `sh -c`、`sh script.sh` 与 `#!/bin/sh` 脚本都按字符处理: `${#中文}`=2、切片按字符。直接 `mksh script.sh` 仍默认按字节, 要字符语义用 `mksh -U` 或脚本开头 `set -U`; 要按字节用 `set +U`。注意 `printf` 是 toybox 外部命令, **字段宽度仍按字节**(`printf \'%5s\' 中文` 不会补空格), 对齐用 awk/python; ' +
      '⑦ `/tmp` 已**刻意移除**(沙箱的路径映射只覆盖 open/opendir, stat/chdir/mkdir 不覆盖, 留着会变成"test -d 为真、cd 失败"的半挂载); 临时文件一律用 `$TMPDIR`(每会话独立、工作区外)或 `mktemp ./x.XXXXXX`(放工作区, read_file 能看见), 不要用 `/tmp`; ' +
      '⑧ 管道退出码默认只取最后一条, 要全链路用 `set -o pipefail`; ' +
      '⑨ `df` 只有容量列可信, "Mounted on" 列是沙箱伪值; 硬链接与 `chown` 都会被拒绝; ' +
      '⑩ 没有 `declare`、`printf -v`、`%q`; `${!x}` 是"变量名"不是 bash 的间接展开; `${x^^}`/`${x,,}` 不支持; `xargs` 支持 `-I`、无 `-d`, `grep` 无 `-P`; ' +
      '⑪ 子 shell 里 `$$` 仍是父 PID, 要拿自身 PID 用 `$BASHPID`; `-nt`/`-ot` 只到秒, 同秒内判不出新旧。' +
      '**stdin**: 不传 `stdin` 时命令的 fd0 固定为 /dev/null(读到 EOF); 传了 `stdin` 时工具会先落成普通文件再重定向, `cat`/`wc`/`read`/`python3` 都能正常看到 EOF 而不是挂到超时; Python 计算仍优先 run_python, `python3` 每次启动约 0.6–0.9 秒。shell 里的 `python3` 也不能 `subprocess.run(["sh", ...])`: `/bin/sh` 是文本 launcher, 会 `Exec format error`; 管道/重定向写在外层 shell, 需要 Python 计算时用 `python3 -c` 接管道。shell 的 python3 对部分 C 扩展(`cryptography`/`cffi`/`pypdf`)会 dlopen 失败, PDF/加密处理用 run_python/parse_document。' +
      '开销: 不需要引导虚拟机; 外部命令有约 0.2 秒的固定进程创建成本(内建命令/参数展开只有微秒级), CPU 密集任务接近原生速度。' +
      '限制: 只能访问本会话工作区(/workspace, 隔离于其它会话); 单条命令默认 60 秒超时(可用 timeout_ms 放宽到 240 秒); 单流超过 20k 字符只回前 20k(引擎上限 60KB), 全文自动存到工作区 .spill/ 目录供 read_file 读回; 退出码非 0 不算工具失败(如 grep 无匹配返回 1), 请按退出码与 stderr 自行判断。',
      HarnessTools.props4(
        'command', HarnessTools.strProp('要执行的 shell 命令(可多行脚本; 引号/管道/重定向按 sh 语义)'),
        'cwd', HarnessTools.strProp('可选: 工作区内的子目录(相对路径, 如 "data"), 默认工作区根'),
        'timeout_ms', HarnessTools.strProp('可选: 超时毫秒数, 默认 60000, 范围 1000~240000'),
        'stdin', HarnessTools.strProp('可选: 传给命令的标准输入文本; 不传时 fd0 为 /dev/null(读到 EOF)')),
      ['command']));
    defs.push(HarnessTools.makeTool(PythonService.TOOL_NAME,
      '在设备上的**原生 CPython 3.12** 解释器里执行一段 Python(应用进程内, 不经虚拟机、无仿真), 速度接近手机原生 —— 算数/统计/正则/JSON/CSV 处理首选它。' +
      '**目录与其它工具完全一致**: 工作目录就是本会话工作区, 脚本里直接 `open("data/a.csv")` 与 read_file("data/a.csv") 读的是同一份文件; 用相对路径即可, 产物写到当前目录也立刻能被 read_file/transform_file 看到。' +
      '与 shell 的分工: 这是原生解释器, 标准库完整(sqlite3/ssl/zlib/bz2/lzma/zipfile/csv/json/re/asyncio/threading)。' +
      '**随包三方库(全部离线可用, 直接用 import)**: ' +
      '数值数据 numpy(矩阵/FFT/linalg)、pandas(DataFrame/groupby/read_csv/时间序列)、**scipy**(linalg/optimize/sparse/integrate/signal/interpolate/stats/special); ' +
      '图像绘图 matplotlib(**必须先 `matplotlib.use("Agg")`**, fig.savefig 出 PNG; **中文开箱可用**, 随包思源黑体已自动注册, 字体族名是 `Source Han Sans SC`——写成 `Source Han Sans CN` 会退回 DejaVu, 中文全变方块)、Pillow(Image.open/save/resize; 中文用 `guncat_fonts.pillow_font(size)`); ' +
      '解析 lxml(etree.fromstring + `.xpath()`, lxml.html + `.cssselect()`)、regex(支持 `\\p{Han}`/`\\p{Emoji}` 等 Unicode 属性, 标准库 re 不支持)、bs4; ' +
      '文档 python-docx、python-pptx、XlsxWriter(带格式/公式/图表)、openpyxl、reportlab(PDF)、pypdf; ' +
      '**Office Studio v4（正式 PPT/Word/Excel 首选）**: 随包 `guncat_office` 提供 Deck/Slide（PPT：自由构图、矢量图表、图标、原生动画/Morph/自动播放、程序化动态 GIF、预览与 QA）、Doc（Word：封面/TOC 域/页眉页脚/统计卡/表格/图表/预览）、Workbook（Excel：KPI 看板/原生图表/条件格式/公式/财务模型/预览）。先 load_skill("ppt"/"docx"/"xlsx") 读对应技能，再用 run_python 或 shell 写构建脚本并 `import guncat_office`；产物写进工作区后调用 select_artifacts 登记。旧 write_* 工具只用于简单草稿/兼容。' +
      '加密 PyCryptodome(Crypto.Cipher.AES / Crypto.PublicKey.RSA / ECC / SHA3); 数学 sympy; ' +
      '系统 psutil(CPU/内存/线程数)、ctypes(调系统库)、watchdog(文件监控); ' +
      '网络 requests(+certifi 根证书, 可直连外网)、guncat_net(分层网络自检 `check()` / `diagnose()` / `get()` / `download()`); ' +
      '其它 jinja2/PyYAML/openpyxl/xlrd/dateutil/pytz/markdown/tabulate/tqdm/qrcode。' +
      '**没有** GUI 后端、运行期 pip install; 需要数值优化/积分/稀疏矩阵时用 scipy。' +
      '设备上**原生解释器所在的进程里没有 sh**(/bin/sh 被权限拒绝), `subprocess` 只能直接 exec 单个程序(设备自带 toybox: echo/ls/cat/grep/sed/sort/head/tail/wc/find/xargs/tar/gzip 等约 40 个, 没有 sh/awk/tr/jq/curl/unzip), 管道要在 Python 里用 Popen 自己接。需要管道语法、重定向、apk 生态或 GNU 工具时用 shell 工具(VM)。' +
      '并发: **纯 Python 计算别用线程/线程池** —— 实测 8 个 CPU 任务串行 162ms, 线程池(2~8 线程)要 1.2~1.4s(慢 7~8 倍, 全是 GIL 争用); 但**会释放 GIL 的 C 运算**(hashlib / zlib / bz2 / lzma / sqlite3 / 编解码)多线程是**真并行**: 实测 sha256 8 线程 2.7 倍、并行度到 8.6, 批量哈希/压缩就该这么干(分块 ≥64KB —— hashlib 单块 <2KB 不释放 GIL); I/O 等待型用线程池同样有效(10 次 sleep(0.05): 502ms → 67ms)。multiprocessing **只有 fork 上下文可用**(Process/Pipe 可以): spawn/forkserver 要重新 exec 解释器(嵌入式解释器没有可执行体, 会直接报错而不是静默 255), Queue/Pool/Lock 要 /dev/shm(沙箱里没有); 真要多进程用 `guncat_mp.map(func, items, workers=4)`(fork+pipe, 函数免 pickle, 单任务 >=100ms 才划算)。' +
      '返回值: 打印到 stdout 的内容随结果返回; 脚本用 `raise SystemExit(2)` 可指定退出码(非 0 不算工具失败); 异常会附 traceback。' +
      '**每次调用是独立的**: 解释器常驻, 但 globals / os.environ / sys.path / 日志级别 / warnings 过滤器 / random 种子 / numpy 打印选项都在调用结束时回滚, 想跨调用传状态就落文件; 标准库与三方库目录是只读的(写它会跨调用、跨会话生效), 要写文件用工作区相对路径或 tempfile.gettempdir()。' +
      '**内存**: 解释器常驻, 已经 import 的库会一直占着(全库加载约 1.1~1.2 GB); 系统可用内存 < 2 GB 或本进程 RSS > 800 MB 时, 结果最前面会多一条内存提醒。大文件分块读、大对象用完 `del` + `gc.collect()` —— 一次分配几百 MB 有被系统直接 SIGKILL 的风险(Python 里捕获不到, 用户看到的是应用闪退)。' +
      '限制与超时: 代码 ≤128KB, 默认 30 秒超时(timeout_ms 可放宽到 180 秒)。**`while` 与 `for` 循环到点都会抛 TimeoutError**(while 逐轮检查; for 每 256 轮采样一次, range 循环每轮只多一次位运算、实测紧凑循环 +5~40%, 真实逐行处理可忽略); 阻塞在 C 调用里的仍无法中断 —— 那种情况工具会返回"超时(未中断)", 任务继续在后台跑, 期间 run_python 直接拒绝(不排队), 它一结束就自动恢复(最多允许 2 个这样的任务同时挂着, 不需要重启)。输出超过 20000 字符会截断并把全文存到工作区 .spill/ 供 read_file 读回; int→str 上限已放宽到 10 万位。',
      HarnessTools.props3(
        'code', HarnessTools.strProp('要执行的 Python 源码(可多行; 相对路径以工作区为基准)'),
        'cwd', HarnessTools.strProp('可选: 工作区内的子目录(相对路径, 如 "data"), 默认工作区根'),
        'timeout_ms', HarnessTools.strProp('可选: 超时毫秒数, 默认 30000, 范围 1000~180000')),
      ['code']));
    return defs;
  }

  // web_fetch 的协议无关定义(聊天模式强制注入时复用, 保持描述单点维护)
  static webFetchDef(): Record<string, Object> {
    return HarnessTools.makeTool(WEB_FETCH_TOOL_NAME,
      '抓取 http(s) 网页/接口原文: GET 请求(≤2MB), HTML 自动剥离为可读文本, JSON/文本原样返回(超长截断)。用于读取联网搜索结果中的具体来源、用户给出的链接、公开文档与接口数据。不可达或非 2xx 会明确报错。',
      HarnessTools.props2(
        'url', HarnessTools.strProp('要抓取的 http(s) 链接'),
        'max_chars', HarnessTools.strProp('可选: 返回文本字符上限, 默认 24000')),
      ['url']);
  }

  // ===== 底层小工具 =====

  static resolveSafe(root: string, rel: string): string | null {
    return WorkFileService.resolveSafePublic(root, rel);
  }

  static isTextFileName(name: string): boolean {
    let dot: number = name.lastIndexOf('.');
    if (dot < 0 || dot === name.length - 1) {
      return name.endsWith('Dockerfile') || name.endsWith('Makefile');
    }
    let ext: string = name.substring(dot + 1).toLowerCase();
    let textExts: string[] = ['txt', 'md', 'markdown', 'json', 'jsonl', 'csv', 'tsv', 'xml',
      'html', 'htm', 'css', 'scss', 'js', 'mjs', 'cjs', 'ts', 'tsx', 'jsx', 'yaml', 'yml',
      'ini', 'cfg', 'conf', 'toml', 'log', 'py', 'java', 'kt', 'kts', 'c', 'h', 'cpp', 'hpp',
      'cs', 'go', 'rs', 'rb', 'php', 'sh', 'bash', 'bat', 'sql', 'svg', 'properties',
      'gradle', 'plist', 'swift', 'dart', 'r', 'vue', 'svelte', 'proto', 'graphql', 'env'];
    return textExts.indexOf(ext) !== -1;
  }

  static looksBinary(bytes: Uint8Array): boolean {
    let scan: number = bytes.length < 4096 ? bytes.length : 4096;
    for (let i: number = 0; i < scan; i++) {
      if (bytes[i] === 0) {
        return true;
      }
    }
    return false;
  }

  static formatSize(bytes: number): string {
    return WorkFileService.formatSize(bytes);
  }

  static errText(e: Object): string {
    if (e instanceof Error) {
      let err: Error = e as Error;
      return err.message !== undefined ? err.message : String(e);
    }
    return String(e);
  }

  private static strArg(args: Record<string, Object>, key: string, defVal: string): string {
    let v: Object = args[key];
    if (typeof v === 'string') {
      return v as string;
    }
    if (typeof v === 'number') {
      return (v as number).toString();
    }
    return defVal;
  }

  static intArg(args: Record<string, Object>, key: string, defVal: number): number {
    let v: Object = args[key];
    if (typeof v === 'number' && !isNaN(v as number)) {
      return Math.floor(v as number);
    }
    if (typeof v === 'string') {
      let n: number = parseInt(v as string, 10);
      if (!isNaN(n)) {
        return n;
      }
    }
    return defVal;
  }

  private static boolArg(args: Record<string, Object>, key: string, defVal: boolean): boolean {
    let v: Object = args[key];
    if (typeof v === 'boolean') {
      return v as boolean;
    }
    if (typeof v === 'string') {
      let s: string = (v as string).toLowerCase();
      if (s === 'true' || s === '1' || s === 'yes') {
        return true;
      }
      if (s === 'false' || s === '0' || s === 'no') {
        return false;
      }
    }
    return defVal;
  }

  // 字符串数组参数: 兼容 JSON 数组字符串 / 实际数组 / 逗号分隔
  private static strListArg(args: Record<string, Object>, key: string): string[] {
    let out: string[] = [];
    let v: Object = args[key];
    if (v === undefined || v === null) {
      return out;
    }
    if (v instanceof Array) {
      let arr: Object[] = v as Object[];
      for (let i: number = 0; i < arr.length; i++) {
        if (typeof arr[i] === 'string') {
          out.push(arr[i] as string);
        }
      }
      return out;
    }
    if (typeof v === 'string') {
      let text: string = v as string;
      let trimmed: string = text.trim();
      if (trimmed.startsWith('[')) {
        try {
          let parsed: Object = JSON.parse(trimmed);
          if (parsed instanceof Array) {
            let arr2: Object[] = parsed as Object[];
            for (let i: number = 0; i < arr2.length; i++) {
              if (typeof arr2[i] === 'string') {
                out.push(arr2[i] as string);
              }
            }
            return out;
          }
        } catch (e) {
          // 退化为逗号分隔
        }
      }
      let parts: string[] = trimmed.split(',');
      for (let i: number = 0; i < parts.length; i++) {
        if (parts[i].trim() !== '') {
          out.push(parts[i].trim());
        }
      }
    }
    return out;
  }

  private static ok(output: string): ToolExecResult {
    let r: ToolExecResult = new ToolExecResult();
    r.ok = true;
    r.output = output;
    return r;
  }

  private static fail(output: string): ToolExecResult {
    let r: ToolExecResult = new ToolExecResult();
    r.ok = false;
    r.output = 'ERROR: ' + output;
    return r;
  }

  private static makeTool(name: string, description: string,
    properties: Record<string, Object>, required: string[]): Record<string, Object> {
    let schema: Record<string, Object> = {
      'type': 'object',
      'properties': properties,
      'required': required
    };
    return {
      'name': name,
      'description': description,
      'parameters': schema
    };
  }

  private static strProp(description: string): Record<string, Object> {
    return {
      'type': 'string',
      'description': description
    };
  }

  private static props0(): Record<string, Object> {
    return {};
  }

  private static props1(name1: string, p1: Record<string, Object>): Record<string, Object> {
    let properties: Record<string, Object> = {};
    properties[name1] = p1;
    return properties;
  }

  private static props2(name1: string, p1: Record<string, Object>,
    name2: string, p2: Record<string, Object>): Record<string, Object> {
    let properties: Record<string, Object> = {};
    properties[name1] = p1;
    properties[name2] = p2;
    return properties;
  }

  private static props3(name1: string, p1: Record<string, Object>,
    name2: string, p2: Record<string, Object>,
    name3: string, p3: Record<string, Object>): Record<string, Object> {
    let properties: Record<string, Object> = {};
    properties[name1] = p1;
    properties[name2] = p2;
    properties[name3] = p3;
    return properties;
  }

  private static props4(name1: string, p1: Record<string, Object>,
    name2: string, p2: Record<string, Object>,
    name3: string, p3: Record<string, Object>,
    name4: string, p4: Record<string, Object>): Record<string, Object> {
    let properties: Record<string, Object> = {};
    properties[name1] = p1;
    properties[name2] = p2;
    properties[name3] = p3;
    properties[name4] = p4;
    return properties;
  }
}
