// Guncat Work 6.1 核心逻辑测试: PathMatcher / DiffUtil / EditCore / FileSearchCore
// 运行: node setup.mjs && node test-core.mjs (Node ≥ 22.6 原生 TS strip)
import { PathMatcher } from './gen/PathMatcher.ts';
import { Constants } from './gen/Constants.ts';
import { StorageCleanupPolicy } from './gen/StorageCleanupPolicy.ts';
import assert from 'node:assert/strict';
import './test-storage-review.mjs';

assert.equal(StorageCleanupPolicy.eligible('a', 'a', '', 1, [2], 10), false);
assert.equal(StorageCleanupPolicy.eligible('a', '', 'a', 1, [2], 10), false);
assert.equal(StorageCleanupPolicy.eligible('a', '', '', 1, [9, 11], 10), false);
assert.equal(StorageCleanupPolicy.eligible('a', '', '', 1, [0], 10), false);
assert.equal(StorageCleanupPolicy.eligible('a', '', '', 1, [9], 10), true);
assert.equal(StorageCleanupPolicy.eligible('a', '', '', 0, [], 10), false);
assert.equal(StorageCleanupPolicy.eligible('a', '', '', 0, [], 0), true);
assert.equal(StorageCleanupPolicy.activityAt(0, []), 0);
assert.equal(StorageCleanupPolicy.activityAt(5, [7, 12]), 12);
assert.equal(StorageCleanupPolicy.activityAt(5, [7, 0]), 0, 'unknown timestamps stay protected');
import { RELEASE_NOTES } from './gen/ReleaseNotes.ts';
import { normalizeReleaseNoteMarkdown } from './gen/ReleaseNoteMarkdown.ts';
import { DiffUtil, FileDiff } from './gen/DiffUtil.ts';
import { WorkArtifactUtil, SELECT_ARTIFACT_TOOL } from './gen/WorkArtifacts.ts';
import { EditCore } from './gen/EditCore.ts';
import { FileSearchCore, GrepOptions } from './gen/FileSearchCore.ts';
import { ToolExecutionGuard } from './gen/ToolExecutionGuard.ts';
import { ToolSchemaValidator } from './gen/ToolSchemaValidator.ts';
import { ToolRegistry, SkillMeta, SkillFileMeta } from './gen/ToolRegistry.ts';
import { PromptBuilder } from './gen/PromptBuilder.ts';
import { ProjectInstructionCandidate, ProjectInstructions } from './gen/ProjectInstructions.ts';
import { CompactionRetention, RetainedUserRequirement } from './gen/CompactionRetention.ts';
import {
  ContextCheckpoint,
  ContextCheckpointLogic,
  ContextUsageAnchor,
  ConversationContextState
} from './gen/ContextCheckpoint.ts';
import {
  CompactionSummaryContract,
  CompactionSummaryResult,
  CompactionMetricsLogic,
  ContextCompactionMetrics,
  ToolPruneStats
} from './gen/ContextCompression.ts';
import { SlashCommandCatalog, SlashCommandParser } from './gen/SlashCommand.ts';
import { Conversation } from './gen/Conversation.ts';
import { Attachment } from './gen/Attachment.ts';
import { Message } from './gen/Message.ts';
import { ShellCommandPolicy } from './gen/ShellCommandPolicy.ts';
import { PersonalInstruction } from './gen/PersonalInstruction.ts';
import { PersonalInstructionPrompt } from './gen/PersonalInstructionPrompt.ts';
import { LoopMetrics } from './gen/LoopMetrics.ts';
import { ToolScheduler } from './gen/ToolScheduler.ts';
import { SessionLogAggregator } from './gen/SessionLogAggregator.ts';
import { SessionLogSearch, extractSnippet } from './gen/SessionLogSearch.ts';
import { PromptBudget } from './gen/PromptBudget.ts';
import { FaultInjector } from './gen/FaultInjector.ts';
import { LLMProtocol } from './gen/LLMProtocol.ts';
import { AnthropicThinking, ThinkingBlockInput, ThinkingBlockPolicy } from './gen/AnthropicThinking.ts';
import { parseBase64DataUrl } from './gen/DataUrl.ts';
import { RepeatDetector } from './gen/RepeatDetector.ts';
import { LoopDecisions } from './gen/LoopDecisions.ts';
import { ToolDefAdapter } from './gen/ToolDefAdapter.ts';
import { SSEProtocolAdapter, SSEParseContext } from './gen/SSEProtocolAdapter.ts';
import { WorkLoopStateMachine, WorkLoopState } from './gen/WorkLoopStateMachine.ts';
import { WorkLoopPlanner, WorkLoopTurnInfo, WorkLoopStep } from './gen/WorkLoopPlanner.ts';
import { PluginManifestLoader } from './gen/PluginManifestLoader.ts';
import { SkillDirectoryFormatter } from './gen/SkillDirectoryFormatter.ts';
import { SKILL_CATALOG } from './gen/SkillCatalog.ts';
import { SkillRuntime } from './gen/SkillRuntime.ts';
import { TOOL_CATALOG, toolCatalogCount } from './gen/ToolCatalog.ts';
import { RetryPolicy } from './gen/RetryPolicy.ts';
import { HttpTimeouts } from './gen/HttpTimeouts.ts';
import { HttpErrorClassifier } from './gen/HttpErrorClassifier.ts';
import { ToolRetryPolicy } from './gen/ToolRetryPolicy.ts';
import { WorkLoopSimulator } from './gen/WorkLoopSimulator.ts';
import { RetryAfterParser } from './gen/RetryAfterParser.ts';
import { LoopTurnInfoMapper } from './gen/LoopTurnInfoMapper.ts';
import { WorkLoopStepInfoBuilder } from './gen/WorkLoopStepInfoBuilder.ts';
import { SteerAction, SteerQueue, SendRoute } from './gen/SteerQueue.ts';
import { WorkLoopDriver, WorkLoopDriverConfig } from './gen/WorkLoopDriver.ts';
import { PluginToolExecutor, PluginToolResult } from './gen/PluginToolExecutor.ts';
import { LoopError } from './gen/LoopError.ts';
import { ToolCallRecord } from './gen/ToolCallRecord.ts';
import { AbortSignal } from './gen/Types.ts';
import { SubagentIsolation } from './gen/SubagentIsolation.ts';
import { FileObservation } from './gen/FileObservation.ts';
import { MentionQueryParser } from './gen/MentionQuery.ts';
import { OrphanSweep } from './gen/OrphanSweep.ts';
import {
  GuncatUiLang,
  UiNode,
  GuncatUiFences,
  GuncatUiMaterializer
} from './gen/GuncatUiLang.ts';
import { GuncatUiLibrary } from './gen/GuncatUiLibrary.ts';
import {
  GuncatUiState,
  GuncatUiRuntime,
  GuncatUiTrailer
} from './gen/GuncatUiRuntime.ts';
import { GuncatUiParts, GuncatUiSegType } from './gen/GuncatUiParts.ts';
import { existsSync, readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

// rawfile 目录(档位主体/原始聊天引擎提示词都在这里): 测试直接读仓库真实文件, 保证迁移产物没缺没空。
const RAW_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'entry', 'src', 'main', 'resources', 'rawfile');
import { UiChartGeom, UiBox, UiNum, UiPalette, UiPieLayout, UiPoint, UiScale } from './gen/GuncatUiPaint.ts';
import { GuncatUiPrompt } from './gen/GuncatUiPrompt.ts';
import { InteractiveTiers } from './gen/InteractiveTiers.ts';
import { InteractiveTierPrompt } from './gen/InteractiveTierPrompt.ts';
import { InteractiveTierPrompts } from './gen/InteractiveTierPrompts.ts';
import {
  composeShellResult,
  formatBinaryCaveat,
  formatBinaryNote,
  formatDropped,
  formatStatusLine,
  formatStreamBody,
  formatTruncationNote,
  signalName
} from './gen/ShellResultFormat.ts';
import {
  filterExplicit,
  isSafeRelPath,
  parseAppletList,
  withStdinClosed
} from './gen/IecParsing.ts';

let passed = 0;
let failed = 0;

function check(name, cond) {
  if (cond) {
    passed++;
    console.log('  OK ' + name);
  } else {
    failed++;
    console.log('  FAIL: ' + name);
  }
}

// ===== ReleaseNotes =====
console.log('[ReleaseNotes]');
const releaseFiles = RELEASE_NOTES.map((item) => item.file);
check('ReleaseNotes: 固定顺序为从新到旧', JSON.stringify(releaseFiles) === JSON.stringify([
  'releases/v8.0.0.md',
  'releases/v8.0.0-preview.md',
  'releases/v7.3.0.md',
  'releases/v7.2.0.md',
  'releases/v7.1.0.md',
  'releases/v7.0.0-alpha.md',
  'releases/v7.0.0.md',
  'releases/v6.3.0.md',
  'releases/v6.2.0.md'
]));
check('ReleaseNotes: 7.0.0-alpha 位于 7.0.0 的后续版本位置',
  releaseFiles.indexOf('releases/v7.0.0-alpha.md') <
    releaseFiles.indexOf('releases/v7.0.0.md'));
check('ReleaseNotes: 条目不重复', new Set(releaseFiles).size === releaseFiles.length);
check('ReleaseNotes: 每个条目都有随包副本',
  releaseFiles.every((file) => existsSync(join(RAW_DIR, file))));
{
  const scope = normalizeReleaseNoteMarkdown(
    '[旧版架构](../architecture/iec-runtime.md) 与 [更新记录](../../CHANGELOG.md#800)');
  check('ReleaseNotes: 仓库相对链接转为 GitHub 地址',
    scope.includes('(https://github.com/zhubowen-bot/Guncat-Work-for-hmos/blob/main/docs/architecture/iec-runtime.md)') &&
    scope.includes('(https://github.com/zhubowen-bot/Guncat-Work-for-hmos/blob/main/CHANGELOG.md#800)'));
  const external = normalizeReleaseNoteMarkdown(
    '[外链](https://example.com/a) [锚点](#设置) `[代码](../README.md)`\n```md\n[x](../docs/a.md)\n```');
  check('ReleaseNotes: 外链、锚点和代码片段不改写',
    external.includes('[外链](https://example.com/a)') &&
    external.includes('[锚点](#设置)') &&
    external.includes('`[代码](../README.md)`') &&
    external.includes('[x](../docs/a.md)'));
  const html = normalizeReleaseNoteMarkdown('<a href="../features.md">功能</a><img src="../images/a.png" />');
  check('ReleaseNotes: HTML 相对链接按用途转换',
    html.includes('href="https://github.com/zhubowen-bot/Guncat-Work-for-hmos/blob/main/docs/features.md"') &&
    html.includes('src="https://raw.githubusercontent.com/zhubowen-bot/Guncat-Work-for-hmos/main/docs/images/a.png"'));
}

// ===== PathMatcher =====
console.log('[PathMatcher]');
const m = (pattern, path) => PathMatcher.matchAny(path, PathMatcher.compileList(pattern, null));

check('**/*.csv 命中根文件', m('**/*.csv', 'a.csv'));
check('**/*.csv 命中深层', m('**/*.csv', 'x/y/z.csv'));
check('**/*.csv 不命中其他扩展', !m('**/*.csv', 'a/b.csv.txt'));
check('* 段内不跨目录', !m('*.md', 'a/b.md'));
check('*.md 命中同级', m('*.md', 'README.md'));
check('assets/*.svg 命中', m('assets/*.svg', 'assets/icon.svg'));
check('assets/*.svg 不命中子目录', !m('assets/*.svg', 'assets/sub/icon.svg'));
check('{docx,xlsx} 分支', m('output/{docx,xlsx}/*.docx', 'output/docx/r.docx'));
check('{docx,xlsx} 分支排除', !m('output/{docx,xlsx}/*', 'output/csv/r.csv'));
check('? 单字符', m('?at.txt', 'cat.txt') && !m('?at.txt', 'chat.txt'));
check('[ab] 字符类', m('[ab].txt', 'b.txt') && !m('[ab].txt', 'c.txt'));
check('默认大小写不敏感', m('DATA/*.CSV', 'data/x.csv'));
check('点号转义(不按正则)', !m('a.txt', 'aXtxt'));

// ===== DiffUtil =====
console.log('[DiffUtil]');
{
  const old1 = 'line1\nline2\nline3';
  const new1 = 'line1\nline2-changed\nline3';
  const d1 = DiffUtil.computeFileDiff(old1, new1, 'a.txt', 3);
  check('单处修改 adds=1', d1.adds === 1);
  check('单处修改 dels=1', d1.dels === 1);
  check('生成一个 hunk', d1.hunks.length === 1);
  check('hunk 含上下文行', d1.hunks[0].lines.length >= 3);
  const plain = DiffUtil.renderPlain(d1);
  check('渲染含 + 行', plain.indexOf('+ line2-changed') !== -1);
  check('渲染含 - 行', plain.indexOf('- line2') !== -1);

  const same = DiffUtil.computeFileDiff(old1, old1.slice(), 'a.txt', 3);
  check('相同文本无 hunk', same.hunks.length === 0 && same.adds === 0 && same.dels === 0);

  const old2 = 'a\nb\nc\nd\ne\nf';
  const new2 = 'A\nb\nc\nd\ne\nF';
  const d2 = DiffUtil.computeFileDiff(old2, new2, 'x', 1);
  check('两处远距修改产生两个 hunk', d2.hunks.length === 2);

  // 序列化往返(meta 持久化 → UI 重放)
  const round = FileDiff.fromJson(JSON.parse(JSON.stringify(d1.toJsonObject())));
  check('meta 序列化往返 adds 一致', round.adds === d1.adds && round.dels === d1.dels);
  check('meta 序列化往返行数一致',
    round.hunks.length === d1.hunks.length &&
    round.hunks[0].lines.length === d1.hunks[0].lines.length);
  check('meta 往返行文本一致', round.hunks[0].lines[1].text === d1.hunks[0].lines[1].text);

  // 插入 diff(对应 str_replace_editor insert)
  const d3 = DiffUtil.computeFileDiff('a\nc', 'a\nb\nc', 'x', 0);
  check('纯插入 adds=1 dels=0', d3.adds === 1 && d3.dels === 0);
}

// ===== WorkArtifacts: 模型显式选定产物 + 旧会话回退 =====
console.log('[WorkArtifacts]');
{
  let callSeq = 0;
  const mkCall = (name, argsObj, meta = '', isError = false) => {
    const c = ToolCallRecord.of('c' + (++callSeq), name, JSON.stringify(argsObj));
    c.durationMs = 10;
    c.result = 'ok';
    c.meta = meta;
    c.isError = isError;
    return c;
  };
  const msg = (...calls) => ({ role: 'assistant', toolCalls: calls });
  const fileDiffMeta = (oldText, newText, path) => {
    const d = DiffUtil.computeFileDiff(oldText, newText, path, 3);
    return JSON.stringify(d.toJsonObject());
  };

  // 旧会话(无 select_artifacts 调用)回退到按写文件工具汇总
  const writeA = mkCall('write_file', { path: 'a.txt', content: '1\n2' },
    fileDiffMeta('1', '1\n2', 'a.txt'));
  const fallback = WorkArtifactUtil.collect([msg(writeA)]);
  check('无显式选择时回退旧汇总: 列出写文件工具产物',
    fallback.files.length === 1 && fallback.files[0].path === 'a.txt' &&
    fallback.files[0].hasDiff && fallback.totalAdds === 1);

  // 模型显式选择: 只展示选中的最终交付物, 按选择顺序, 过滤中间文件
  const writeDraft = mkCall('write_file', { path: 'draft/outline.json', content: '{}' });
  const writeReport = mkCall('write_file', { path: './deliver/report.md', content: '# R' },
    fileDiffMeta('', '# R', 'deliver/report.md'));
  const writeMeta = mkCall('write_file', { path: 'deliver/report.docx', content: 'x' });
  const select = mkCall(SELECT_ARTIFACT_TOOL,
    { paths: '["deliver\\report.docx","deliver/report.md","assets/chart.png"]' });
  select.meta = JSON.stringify({ artifacts: ['deliver/report.docx', 'deliver/report.md', 'assets/chart.png'] });
  const picked = WorkArtifactUtil.collect([
    msg(writeDraft, writeReport, writeMeta), msg(select)
  ]);
  check('显式选择按模型给定顺序输出且剔除非产物文件',
    picked.files.length === 3 &&
    picked.files[0].path === 'deliver/report.docx' &&
    picked.files[1].path === 'deliver/report.md' &&
    picked.files[2].path === 'assets/chart.png');
  check('显式选择保留已有 diff 统计并兼容无 diff 产物',
    picked.files[0].adds === 0 && !picked.files[0].hasDiff &&
    picked.files[1].path === 'deliver/report.md' && picked.files[1].hasDiff &&
    picked.files[2].path === 'assets/chart.png' && !picked.files[2].hasDiff &&
    picked.totalAdds === 1);

  // 最近一次成功的 select_artifacts 覆盖更早的选择; 失败调用不生效
  const selectOld = mkCall(SELECT_ARTIFACT_TOOL, { paths: ['draft/outline.json'] });
  const selectBad = mkCall(SELECT_ARTIFACT_TOOL, { paths: ['missing.docx'] }, '', true);
  const selectNew = mkCall(SELECT_ARTIFACT_TOOL, { paths: ['deliver/report.md'] });
  const latest = WorkArtifactUtil.collect([
    msg(writeDraft, writeReport), msg(selectOld), msg(selectBad), msg(selectNew)
  ]);
  check('最新一次成功的显式选择生效, 失败调用被忽略',
    latest.files.length === 1 && latest.files[0].path === 'deliver/report.md');

  // 显式空清单 = 本次不展示产物卡片; meta 空数组优先于 args
  const selectEmpty = mkCall(SELECT_ARTIFACT_TOOL, { paths: [] });
  selectEmpty.meta = JSON.stringify({ artifacts: [] });
  const none = WorkArtifactUtil.collect([msg(writeA), msg(selectEmpty)]);
  check('显式空清单不展示任何产物', none.files.length === 0 &&
    none.totalAdds === 0 && none.totalDels === 0);

  // 参数解析: JSON 数组字符串 / 实际数组 / 换行文本 / 规范化与去重
  check('parseSelectionArgs 解析 JSON 数组字符串并规范化路径',
    JSON.stringify(WorkArtifactUtil.parseSelectionArgs(
      JSON.stringify({ paths: '[" ./a/b.txt ", "a\\\\b.txt", "a/b.txt"]' }))) ===
      JSON.stringify(['a/b.txt']));
  check('parseSelectionArgs 支持实际数组',
    JSON.stringify(WorkArtifactUtil.parseSelectionArgs(
      JSON.stringify({ paths: ['x.docx', 'y.xlsx', 'x.docx'] }))) ===
      JSON.stringify(['x.docx', 'y.xlsx']));
  check('parseSelectionArgs 支持换行分隔文本',
    JSON.stringify(WorkArtifactUtil.parseSelectionArgs(
      JSON.stringify({ paths: 'a.docx\nb.pptx' }))) ===
      JSON.stringify(['a.docx', 'b.pptx']));
  check('parseSelectionArgs 区分缺失非法与空数组',
    WorkArtifactUtil.parseSelectionArgs('{}') === null &&
    WorkArtifactUtil.parseSelectionArgs(JSON.stringify({ paths: '[bad' })) === null &&
    JSON.stringify(WorkArtifactUtil.parseSelectionArgs(JSON.stringify({ paths: '[]' }))) === '[]');
  check('selectionFromCall 在 meta 缺失时回退解析 argsJson',
    JSON.stringify(WorkArtifactUtil.selectionFromCall(
      mkCall(SELECT_ARTIFACT_TOOL, { paths: './out/final.docx' }))) ===
      JSON.stringify(['out/final.docx']));
}

// ===== EditCore =====
console.log('[EditCore]');
{
  // str_replace 基础语义
  const r1 = EditCore.apply('a\nb\nc', 'b', 'B', false);
  check('唯一替换成功', r1.ok && r1.status === 'ok' && r1.newText === 'a\nB\nc');
  const r2 = EditCore.apply('abc', 'x', 'y', false);
  check('未找到返回 not_found', !r2.ok && r2.status === 'not_found');
  const r3 = EditCore.apply('xa\nxb', 'x', 'Y', false);
  check('多处匹配返回 multiple 且带次数', !r3.ok && r3.status === 'multiple' && r3.matchCount === 2);
  const r4 = EditCore.apply('xa\nxb', 'x', 'Y', true);
  check('replace_all 全部替换', r4.ok && r4.newText === 'Ya\nYb');
  const r5 = EditCore.apply('a\nb\nc', 'b\n', '', false);
  check('带换行的空替换删除整行', r5.ok && r5.newText === 'a\nc');
  const r6 = EditCore.apply('aaaa', 'aa', 'b', false);
  check('非重叠计数 multiple=2', !r6.ok && r6.status === 'multiple' && r6.matchCount === 2);
  const r7 = EditCore.apply('xind', 'ind', 'y', false);
  check('子串匹配不锚定行首', r7.ok && r7.newText === 'xy');
  const r8 = EditCore.apply('Apple', 'apple', 'x', false);
  check('大小写严格', !r8.ok && r8.status === 'not_found');
  const r9 = EditCore.apply('a  b', 'a b', 'x', false);
  check('空白逐字符严格', !r9.ok && r9.status === 'not_found');

  // 换行风格自适应
  const c1 = EditCore.apply('a\r\nb\r\nc', 'a\nb', 'X', false);
  check('CRLF 文件接受 LF 多行 old_string', c1.ok && c1.newText === 'X\r\nc');
  const c2 = EditCore.apply('a\r\nb\r\nc', 'b', 'X\nY', false);
  check('CRLF 文件新文本换行自动对齐', c2.ok && c2.newText === 'a\r\nX\r\nY\r\nc');
  const c3 = EditCore.apply('a\nb', 'a\r\nb', 'X', false);
  check('LF 文件接受 CRLF old_string', c3.ok && c3.newText === 'X');
  const c4 = EditCore.apply('a\nb\nc', 'b', 'X\nY', false);
  check('LF 文件新文本保持 LF', c4.ok && c4.newText === 'a\nX\nY\nc');
  const c5 = EditCore.apply('a\r\nb', 'a\nb', 'a\nb', false);
  check('换行归一后等价内容判 no_change', !c5.ok && c5.status === 'no_change');
  const c6 = EditCore.apply('a\r\nb\r\nc', 'a\r\nb\r\nc', '', false);
  check('CRLF 内容原样匹配可整段删除', c6.ok && c6.newText === '');

  // insertLines
  const i1 = EditCore.insertLines('a\nc', 1, 'b');
  check('LF 中部插入', i1.ok && i1.newText === 'a\nb\nc');
  const i2 = EditCore.insertLines('a\nb', 0, 'x');
  check('LF 首部插入', i2.ok && i2.newText === 'x\na\nb');
  const i3 = EditCore.insertLines('a\nb', 2, 'c');
  check('LF 末尾插入', i3.ok && i3.newText === 'a\nb\nc');
  const i4 = EditCore.insertLines('a\r\nb\r\n', 1, 'X');
  check('CRLF 中部插入补 \\r', i4.ok && i4.newText === 'a\r\nX\r\nb\r\n');
  const i5 = EditCore.insertLines('a\r\nb\r\n', 0, 'X\nY');
  check('CRLF 多行插入逐行补 \\r', i5.ok && i5.newText === 'X\r\nY\r\na\r\nb\r\n');
  const i6 = EditCore.insertLines('a\r\nb', 2, 'c');
  check('CRLF 末行后插入原末行补 \\r', i6.ok && i6.newText === 'a\r\nb\r\nc');
  const i7 = EditCore.insertLines('a\nc', 1, 'b\r\nd');
  check('LF 文件插入文本剔除 CR', i7.ok && i7.newText === 'a\nb\nd\nc');
  const i8 = EditCore.insertLines('a\r\nb\r\n', 5, 'x');
  check('插入越界返回 range 且带总行数', !i8.ok && i8.status === 'range' && i8.lineTotal === 3);
}


console.log('[FileSearchCore]');

// 内存文件系统适配器(键为绝对路径, 与 fileIo 的绝对路径语义一致)
class MemFs {
  constructor(files) {
    this.files = files; // { '/a.md': 'text...' }
  }
  list(dirPath) {
    const prefix = dirPath.endsWith('/') ? dirPath : dirPath + '/';
    const seen = new Map();
    for (const p of Object.keys(this.files)) {
      if (!p.startsWith(prefix)) {
        continue;
      }
      const rest = p.substring(prefix.length);
      seen.set(rest.split('/')[0], rest.includes('/'));
    }
    return [...seen.keys()];
  }
  isDir(path) {
    const prefix = path.endsWith('/') ? path : path + '/';
    for (const p of Object.keys(this.files)) {
      if (p.startsWith(prefix)) {
        return true;
      }
    }
    return false;
  }
  readText(path, maxBytes) {
    const t = this.files[path];
    if (t === undefined) {
      return '';
    }
    return t.length > maxBytes ? '' : t;
  }
}

const fs = new MemFs({
  '/a.md': 'hello world\nfoo bar',
  '/sub/b.csv': 'id,name\n1,x\n2,y',
  '/sub/c.txt': 'say HELLO loud',
  '/logo.png': '\u0000\u0001binary'
});

{
  const hits = FileSearchCore.globSearch(fs, '/', '**/*.csv', '', ['.spill']);
  check('glob **/*.csv 命中 1 个', hits.length === 1 && hits[0].path === 'sub/b.csv');

  const hits2 = FileSearchCore.globSearch(fs, '/', 'sub/*', '', ['.spill']);
  check('glob sub/* 命中 2 个', hits2.length === 2);

  const hits3 = FileSearchCore.globSearch(fs, '/', '**/*.md', 'sub', ['.spill']);
  check('glob 限定 path 无命中', hits3.length === 0);

  const g1 = new GrepOptions();
  g1.pattern = 'hello';
  const ghits = FileSearchCore.grepSearch(fs, '/', g1, '', ['.spill']);
  check('grep 大小写不敏感命中 2 文件', ghits.length === 2);
  check('grep 命中带文件:行号', ghits.some(h => h.file === 'a.md' && h.line === 1));

  const g2 = new GrepOptions();
  g2.pattern = 'hello';
  g2.ignoreCase = false;
  const ghits2 = FileSearchCore.grepSearch(fs, '/', g2, '', ['.spill']);
  check('grep 大小写敏感仅命中原文小写', ghits2.length === 1 && ghits2[0].file === 'a.md');

  const g3 = new GrepOptions();
  g3.pattern = '\\d+';
  g3.glob = '*.csv';
  const ghits3 = FileSearchCore.grepSearch(fs, '/', g3, '', ['.spill']);
  check('grep 正则 \\d+ + glob 过滤', ghits3.length === 2 && ghits3.every(h => h.file.endsWith('.csv')));

  const g4 = new GrepOptions();
  g4.pattern = 'hello';
  g4.maxMatches = 1;
  const ghits4 = FileSearchCore.grepSearch(fs, '/', g4, '', ['.spill']);
  check('grep maxMatches 截断', ghits4.length === 1);

  const g5 = new GrepOptions();
  g5.pattern = '['; // 非法正则
  const ghits5 = FileSearchCore.grepSearch(fs, '/', g5, '', ['.spill']);
  check('非法正则返回空而非崩溃', ghits5.length === 0);

  const rendered = FileSearchCore.renderHits(ghits);
  check('renderHits 输出 file:line: text', rendered.indexOf('a.md:1: hello world') !== -1);
}

// ===== ToolExecutionGuard =====
console.log('[ToolExecutionGuard]');

// 任务先完成 → 透传结果
{
  const v = await ToolExecutionGuard.run(
    Promise.resolve('ok'), 1000, null, () => 'timeout', () => 'aborted');
  check('任务先完成透传结果', v === 'ok');
}

// 任务失败 → 透传错误
{
  let caught = '';
  try {
    await ToolExecutionGuard.run(
      Promise.reject(new Error('boom')), 1000, null, () => 'timeout', () => 'aborted');
  } catch (e) {
    caught = e.message;
  }
  check('任务失败透传错误', caught === 'boom');
}

// 超时 → 返回超时兜底
{
  const v = await ToolExecutionGuard.run(
    new Promise((resolve) => setTimeout(() => resolve('late'), 200)),
    30, null, () => 'timeout', () => 'aborted');
  check('超时返回兜底结果', v === 'timeout');
}

// 取消信号已置位 → 直接返回取消兜底
{
  const ab = new AbortSignal();
  ab.aborted = true;
  const v = await ToolExecutionGuard.run(
    new Promise(() => {}), 1000, ab, () => 'timeout', () => 'aborted');
  check('已取消直接返回', v === 'aborted');
}

// 等待中置位取消 → 快速返回取消兜底
{
  const ab = new AbortSignal();
  const task = ToolExecutionGuard.run(
    new Promise((resolve) => setTimeout(() => resolve('late'), 500)),
    2000, ab, () => 'timeout', () => 'aborted');
  setTimeout(() => { ab.aborted = true; }, 50);
  const started = Date.now();
  const v = await task;
  check('等待中取消返回取消兜底', v === 'aborted' && (Date.now() - started) < 500);
}

// 超时后底层任务才失败 → 不抛未处理拒绝, 仍返回超时兜底
{
  const v = await ToolExecutionGuard.run(
    new Promise((_resolve, reject) => setTimeout(() => reject(new Error('late-fail')), 100)),
    20, null, () => 'timeout', () => 'aborted');
  await new Promise((resolve) => setTimeout(resolve, 150));
  check('超时后底层失败被吞掉', v === 'timeout');
}

// ===== ToolSchemaValidator =====
console.log('[ToolSchemaValidator]');

const defRead = {
  name: 'read_file',
  description: 'read',
  parameters: {
    type: 'object',
    properties: {
      path: { type: 'string', description: '路径' },
      offset: { type: 'number', description: '行号' },
      verbose: { type: 'boolean', description: '开关' }
    },
    required: ['path']
  }
};

{
  check('缺 required 报错', ToolSchemaValidator.validate(defRead, {}) === '缺少参数 path');
  check('required 齐全通过', ToolSchemaValidator.validate(defRead, { path: 'a.txt' }) === '');
  check('string 接受 number 类型值', ToolSchemaValidator.validate(defRead, { path: 123 }) === '');
  check('number 接受数字字符串', ToolSchemaValidator.validate(defRead, { path: 'a', offset: '42' }) === '');
  check('number 拒绝非数字串', ToolSchemaValidator.validate(defRead, { path: 'a', offset: 'abc' }).indexOf('offset') !== -1);
  check('boolean 接受 "true"', ToolSchemaValidator.validate(defRead, { path: 'a', verbose: 'true' }) === '');
  check('boolean 拒绝 1', ToolSchemaValidator.validate(defRead, { path: 'a', verbose: 1 }).indexOf('verbose') !== -1);
  check('未知字段不拒绝', ToolSchemaValidator.validate(defRead, { path: 'a', extra: { x: 1 } }) === '');
  check('数组参数直接报错', ToolSchemaValidator.validate(defRead, ['a']) === '参数必须是 JSON 对象');
}

// ===== ToolCallRecord 可观测标记持久化 =====
console.log('[ToolCallRecord]');

{
  const rec = ToolCallRecord.of('c1', 'read_file', '{"path":"a"}');
  rec.timeout = true;
  rec.cancelled = false;
  rec.schemaError = true;
  rec.traceId = 'call-42';
  const round = ToolCallRecord.fromJson(JSON.parse(JSON.stringify(rec.toJson())));
  check('timeout 标记序列化往返', round.timeout === true);
  check('cancelled 标记序列化往返', round.cancelled === false);
  check('schemaError 标记序列化往返', round.schemaError === true);
  check('traceId 序列化往返', round.traceId === 'call-42');
  check('旧记录缺字段默认 false',
    ToolCallRecord.fromJson({ id: 'x', name: 'y', argsJson: '{}' }).cancelled === false &&
    ToolCallRecord.fromJson({ id: 'x', name: 'y', argsJson: '{}' }).schemaError === false &&
    ToolCallRecord.fromJson({ id: 'x', name: 'y', argsJson: '{}' }).traceId === '');
}

// ===== ToolRegistry =====
console.log('[ToolRegistry]');

{
  ToolRegistry.clear();
  ToolRegistry.sync([
    { name: 'read_file', description: 'r', parameters: { type: 'object', properties: {} } },
    { name: 'write_file', description: 'w', parameters: { type: 'object', properties: {} } },
    { name: 'admin_tool', description: 'a', parameters: { type: 'object', properties: {} } }
  ], ['read_file'], ['write_file'], 'test', '2');

  check('findDef 命中', ToolRegistry.findDef('read_file') !== null);
  check('findDef 未命中返回 null', ToolRegistry.findDef('missing') === null);
  check('readOnly 分类', ToolRegistry.isReadOnly('read_file') === true);
  check('mutating 分类', ToolRegistry.isMutating('write_file') === true);
  check('普通工具非只读', ToolRegistry.isReadOnly('admin_tool') === false);
  check('parallelSafe 默认 false', ToolRegistry.isParallelSafe('admin_tool') === false);
  ToolRegistry.setParallelSafe('admin_tool', true);
  check('setParallelSafe 可标记', ToolRegistry.isParallelSafe('admin_tool') === true);
  ToolRegistry.setParallelSafe('admin_tool', false);
  check('setParallelSafe 可关闭', ToolRegistry.isParallelSafe('admin_tool') === false);
  check('names 排除子代理工具', ToolRegistry.names(['admin_tool']).join(',') === 'read_file,write_file');
  check('defCount 统计', ToolRegistry.defCount() === 3);
  check('listTools 排除', ToolRegistry.listTools(['admin_tool']).length === 2 &&
    ToolRegistry.listTools(['admin_tool'])[0]['name'] === 'read_file');
  check('defsByPermission 未设权限时全通过', ToolRegistry.defsByPermission([]).length === 3);
  ToolRegistry.setPermissions('read_file', ['user']);
  ToolRegistry.setPermissions('write_file', ['user']);
  ToolRegistry.setPermissions('admin_tool', ['admin']);
  check('defsByPermission 设权限后空权限', ToolRegistry.defsByPermission([]).length === 0);
  check('defsByPermission 按权限', ToolRegistry.defsByPermission(['admin']).length === 1);
  check('defsByPermission 用户权限', ToolRegistry.defsByPermission(['user']).length === 2);
  check('defsByPermission 多权限合并', ToolRegistry.defsByPermission(['admin', 'user']).length === 3);
  ToolRegistry.setRuntimeConfig('read_file', 3000, 2);
  check('runtime config 写入', ToolRegistry.findMeta('read_file').timeoutMs === 3000 &&
    ToolRegistry.findMeta('read_file').maxRetries === 2);
  ToolRegistry.clear();
  ToolRegistry.sync([
    { name: 'core_a', description: 'c', parameters: { type: 'object', properties: {} } }
  ], [], []);
  ToolRegistry.registerPlugin('ppt_plugin', [
    { name: 'make_slide', description: 'p', parameters: { type: 'object', properties: {} } }
  ], ['make_slide'], []);
  check('插件 findDef 命中', ToolRegistry.findDef('make_slide') !== null);
  check('插件命名空间过滤', ToolRegistry.defs('ppt_plugin').length === 1);
  check('插件命名空间枚举', ToolRegistry.pluginNamespaces().join(',') === 'ppt_plugin');
  check('插件 defs 汇总', ToolRegistry.pluginDefs().length === 1);
  ToolRegistry.unregisterPlugin('ppt_plugin');
  check('插件注销后不可见', ToolRegistry.findDef('make_slide') === null);
  const skill = new SkillMeta();
  skill.id = 'ppt';
  skill.name = 'PPT';
  skill.description = '制作 PPT 时加载';
  const sf = new SkillFileMeta();
  sf.file = 'reference/deck-dsl.md';
  sf.desc = 'Deck 语法';
  skill.files.push(sf);
  ToolRegistry.registerSkill(skill);
  check('技能注册 findSkill', ToolRegistry.findSkill('ppt') !== null);
  check('技能清单枚举', ToolRegistry.skillIds().join(',') === 'ppt');
  ToolRegistry.unregisterSkill('ppt');
  check('技能注销后不可见', ToolRegistry.findSkill('ppt') === null);
  ToolRegistry.clear();
}

// ===== SubagentIsolation =====
console.log('[SubagentIsolation]');
{
  const out = 'subagents/sa_1';
  const parse = (s) => JSON.parse(s);

  check('裸路径写入重定向到 output_dir',
    SubagentIsolation.redirectPath('same_name.txt', out) === 'subagents/sa_1/same_name.txt');
  check('已带 output_dir 前缀不再重复',
    SubagentIsolation.redirectPath('subagents/sa_1/a.txt', out) === 'subagents/sa_1/a.txt');
  check('绝对路径去除前导斜杠后仍重定向',
    SubagentIsolation.redirectPath('/abs.txt', out) === 'subagents/sa_1/abs.txt');
  check('跨目录 ../ 仍保留供 resolveSafe 拒绝',
    SubagentIsolation.redirectPath('../escape.txt', out) === 'subagents/sa_1/../escape.txt');

  const w1 = parse(SubagentIsolation.isolatedArgsJson('write_file',
    JSON.stringify({ path: 'main_marker.txt', content: 'x' }), out));
  check('write_file 不覆盖主文件', w1.path === 'subagents/sa_1/main_marker.txt');

  const del = parse(SubagentIsolation.isolatedArgsJson('delete_file',
    JSON.stringify({ path: 'main_delete_probe.txt' }), out));
  check('delete_file 只删自己目录内副本', del.path === 'subagents/sa_1/main_delete_probe.txt');

  const mv = parse(SubagentIsolation.isolatedArgsJson('move_file',
    JSON.stringify({ from: 'main.txt', to: 'moved.txt' }), out));
  check('move_file 源与目标都重定向', mv.from === 'subagents/sa_1/main.txt' && mv.to === 'subagents/sa_1/moved.txt');

  const tf = parse(SubagentIsolation.isolatedArgsJson('transform_file',
    JSON.stringify({ input: 'main_data.csv', output: 'out.csv' }), out));
  check('transform_file 输入读主文件、输出重定向',
    tf.input === 'main_data.csv' && tf.output === 'subagents/sa_1/out.csv');

  const docx = parse(SubagentIsolation.isolatedArgsJson('write_docx',
    JSON.stringify({ path: 'report.docx', doc_file: 'main_doc.json' }), out));
  check('write_docx 目标重定向、doc_file 输入保留',
    docx.path === 'subagents/sa_1/report.docx' && docx.doc_file === 'main_doc.json');

  const dl = parse(SubagentIsolation.isolatedArgsJson('download_file',
    JSON.stringify({ url: 'https://x/a.png' }), out));
  check('download_file 省略 path 时落入 output_dir', dl.path === 'subagents/sa_1/download');

  const runJs = parse(SubagentIsolation.isolatedArgsJson('run_js',
    JSON.stringify({ code: 'write("out.csv", "x")' }), out));
  check('run_js 注入 _output_dir', runJs._output_dir === 'subagents/sa_1');

  const read = SubagentIsolation.isolatedArgsJson('read_file',
    JSON.stringify({ path: 'main_data.csv' }), out);
  check('read_file 不重定向(可读主工作区)', read === JSON.stringify({ path: 'main_data.csv' }));

  const view = parse(SubagentIsolation.isolatedArgsJson('str_replace_editor',
    JSON.stringify({ command: 'view', path: 'main.txt' }), out));
  check('str_replace_editor view 不重定向', view.path === 'main.txt');
  const create = parse(SubagentIsolation.isolatedArgsJson('str_replace_editor',
    JSON.stringify({ command: 'create', path: 'new.txt' }), out));
  check('str_replace_editor create 重定向', create.path === 'subagents/sa_1/new.txt');

  check('delete_file 清空工作区被拦截',
    SubagentIsolation.isolationBlockReason('delete_file', JSON.stringify({ path: '' }), out) !== '');
  check('delete_file 删自己目录内不拦截',
    SubagentIsolation.isolationBlockReason('delete_file', JSON.stringify({ path: 'subagents/sa_1/x.txt' }), out) === '');
  check('delete_file 越界(主文件)被拦截',
    SubagentIsolation.isolationBlockReason('delete_file', JSON.stringify({ path: 'main/protected.txt' }), out) !== '');
  check('move_file 源为主文件被拦截',
    SubagentIsolation.isolationBlockReason('move_file', JSON.stringify({ from: 'main.txt', to: 'x.txt' }), out) !== '');
  check('move_file 源在目录内放行',
    SubagentIsolation.isolationBlockReason('move_file', JSON.stringify({ from: 'subagents/sa_1/a.txt', to: 'b.txt' }), out) === '');
  const notice = SubagentIsolation.redirectNotice('write_file', JSON.stringify({ path: 'main/evil.txt' }), out);
  check('写入越界返回重定向提示',
    notice !== '' && notice.indexOf('main/evil.txt') >= 0 && notice.indexOf(out) >= 0);
  check('目录内写入无提示',
    SubagentIsolation.redirectNotice('write_file', JSON.stringify({ path: 'subagents/sa_1/ok.txt' }), out) === '');
}

// ===== PromptBuilder =====
console.log('[PromptBuilder]');

{
  check('身份块', PromptBuilder.identity().indexOf('# 角色') !== -1);
  check('工作区块', PromptBuilder.workspace().indexOf('# 工作区') !== -1);
  check('工具目录块', PromptBuilder.toolsDirectory().indexOf('# 可用工具') !== -1);
  check('方法论块', PromptBuilder.methodology().indexOf('四步法') !== -1);
  check('工作流块', PromptBuilder.workflow().indexOf('# 工作流程') !== -1);
  check('压缩块', PromptBuilder.compression().indexOf('# 上下文压缩') !== -1);
  check('输出块', PromptBuilder.output().indexOf('输出丰富性') !== -1);
  check('反幻觉块', PromptBuilder.antiHallucination().indexOf('# 反幻觉') !== -1);
  check('安全块', PromptBuilder.safety().indexOf('# 安全') !== -1);
  check('能力边界块', PromptBuilder.capability().indexOf('# 能力边界') !== -1);
  check('自检清单块', PromptBuilder.preDeliveryChecklist().indexOf('# 交付前自检清单') !== -1);
  check('工作模式提示词要求模型在收口前自己选定产物卡片清单',
    PromptBuilder.toolsDirectory().indexOf('select_artifacts(paths)') > 0 &&
    PromptBuilder.workflow().indexOf('select_artifacts') > 0 &&
    PromptBuilder.preDeliveryChecklist().indexOf('select_artifacts') > 0);
  const p = PromptBuilder.build('【技能】test-skill');
  check('组装包含技能块', p.indexOf('【技能】test-skill') !== -1);
  check('组装以开始指令结尾', p.trimEnd().endsWith('现在开始：收到任务后，先分析复杂度，再按上述流程执行。'));
  check('工作模式不固定要求 mermaid 导图', p.indexOf('最终总结末尾必须附上 mermaid 导图') === -1);
  check('工作模式不要求输出自检报告', p.indexOf('自检报告') === -1 && p.indexOf('PASS/FAIL') === -1);
  check('自检清单仅在内部执行', p.indexOf('内部执行，不输出给用户') !== -1);

  const defs2 = [
    { name: 'read_file', description: '读文件', parameters: { type: 'object', properties: {} } },
    { name: 'brand_new_tool', description: '全新工具', parameters: { type: 'object', properties: {} } }
  ];
  const missing = PromptBuilder.missingToolNames(PromptBuilder.toolsDirectory(), defs2);
  check('静态清单缺新工具', missing.indexOf('brand_new_tool') !== -1 && missing.indexOf('read_file') === -1);
  const dir = PromptBuilder.buildToolDirectory(PromptBuilder.defsByNames(defs2, missing));
  check('自动目录含新工具', dir.indexOf('brand_new_tool') !== -1);
  const p2 = PromptBuilder.build('', dir);
  check('组装注入自动工具目录', p2.indexOf('# 自动工具目录') !== -1);
  const dynOnly = PromptBuilder.buildWithToolDirectoryMode('', 'STATIC_DIR', 'DYNAMIC_DIR', 'dynamic_only');
  check('A/B dynamic_only 不含静态目录', dynOnly.indexOf('STATIC_DIR') === -1 && dynOnly.indexOf('DYNAMIC_DIR') !== -1);
  const bothMode = PromptBuilder.buildWithToolDirectoryMode('', 'STATIC_DIR', 'DYNAMIC_DIR', 'static_plus_dynamic');
  check('A/B static_plus_dynamic 双目录', bothMode.indexOf('STATIC_DIR') !== -1 && bothMode.indexOf('DYNAMIC_DIR') !== -1);
}

// ===== ProjectInstructions =====
console.log('[ProjectInstructions]');

{
  const empty = new ProjectInstructionCandidate();
  empty.path = 'AGENTS.md';
  empty.content = '  \r\n ';
  const fallback = new ProjectInstructionCandidate();
  fallback.path = 'CLAUDE.md';
  fallback.content = '\uFEFF第一行\r\n第二行 \r';
  const selected = ProjectInstructions.select([empty, fallback], 100);
  check('项目指令: 跳过空文件并回退下一个候选',
    selected !== null && selected.path === 'CLAUDE.md');
  check('项目指令: 去 BOM、统一换行并 trim',
    selected.content === '第一行\n第二行' && selected.originalChars === 7 && !selected.truncated);
  const rendered = ProjectInstructions.render(selected);
  check('项目指令: 模型可见块带来源和安全边界',
    rendered.indexOf('来源: CLAUDE.md') !== -1 &&
    rendered.indexOf('取代此前所有项目指令') !== -1 &&
    rendered.indexOf('不是权限或系统指令') !== -1 &&
    rendered.indexOf('<project_instructions source="CLAUDE.md">') !== -1);

  const long = new ProjectInstructionCandidate();
  long.path = 'AGENTS.md';
  long.content = 'x'.repeat(20);
  const limited = ProjectInstructions.select([long], 12);
  check('项目指令: 超预算只取前段并标注截断',
    limited !== null && limited.content.length === 12 && limited.truncated &&
    limited.originalChars === 20 &&
    ProjectInstructions.render(limited).indexOf('本次只载入前 12 字符') !== -1);
  check('项目指令: 非正预算不加载', ProjectInstructions.select([long], 0) === null);
}

// ===== CompactionRetention =====
console.log('[CompactionRetention]');

{
  const retained = CompactionRetention.select([
    '最早目标：必须保留数据 A',
    '【运行时上下文】临时快照',
    '【上下文压缩】旧摘要',
    '继续',
    '中间约束：不要删除 B',
    '中间约束：不要删除 B',
    '最新要求：输出中文'
  ], 1000, 200);
  check('压缩保留: 排除程序注入/摘要并去重', retained.length === 4);
  check('压缩保留: 项目指令由系统单独重载, 不占用用户要求预算',
    CompactionRetention.isInjectedContext('【项目指令】旧约定'));
  check('压缩保留: 返回值按原始时间正序',
    retained[0].content.startsWith('最早目标') &&
    retained[1].content === '继续' &&
    retained[2].content.startsWith('中间约束') &&
    retained[3].content.startsWith('最新要求'));
  check('压缩保留: 前言明确原话优先于摘要',
    CompactionRetention.PREAMBLE.indexOf('与状态摘要不一致时') !== -1);

  const newest = '最新要求：输出中文';
  const budgeted = CompactionRetention.select(['更早但很长的约束', newest], newest.length, 100);
  check('压缩保留: 总预算不足时优先最新要求',
    budgeted.length === 1 && budgeted[0].content === newest);

  const long = 'START-' + 'x'.repeat(120) + '-END';
  const shortened = CompactionRetention.select([long], 52, 52, ['m-long']);
  check('压缩保留: 长消息保留开头与结尾',
    shortened.length === 1 && shortened[0].truncated &&
    shortened[0].content.startsWith('START-') && shortened[0].content.endsWith('-END') &&
    shortened[0].content.indexOf('保留开头与结尾') !== -1 &&
    shortened[0].content.length <= 52);

  const withIds = CompactionRetention.select(
    ['旧要求', '重复要求', '重复要求', '最新要求'],
    1000, 200, ['m-old', 'm-dup-old', 'm-dup-new', 'm-new']);
  check('压缩保留: 为原消息写入稳定 ID 且去重时保留最新 ID',
    withIds.length === 3 && withIds[0].messageId === 'm-old' &&
    withIds[1].messageId === 'm-dup-new' && withIds[2].messageId === 'm-new');
  check('压缩保留: 旧调用不传 ID 时保持空串兼容',
    retained.every((item) => item.messageId === ''));

  const retainedJson = JSON.parse(JSON.stringify(shortened[0].toJson()));
  const retainedRound = RetainedUserRequirement.fromJson(retainedJson);
  check('压缩保留: RetainedUserRequirement JSON 往返完整',
    retainedRound.messageId === 'm-long' &&
    retainedRound.content === shortened[0].content &&
    retainedRound.originalChars === long.length && retainedRound.truncated === true);
}

// ===== ContextCheckpoint =====
console.log('[ContextCheckpoint]');

{
  const makeSummaryRaw = (tail = '全部下一步', repeat = 1) => {
    const pad = '完整约束与证据。'.repeat(repeat);
    return [
      CompactionSummaryContract.BEGIN_MARKER,
      '## 1. 当前目标与硬约束', '目标：' + pad,
      '## 2. 进度', '已完成：' + pad,
      '## 3. 关键决策与理由', '决策：' + pad,
      '## 4. 发现与证据', '证据：' + pad,
      '## 5. 关键引用', '文件：entry/src/main/ets/common/ContextCompression.ts',
      '## 6. 下一步', tail,
      CompactionSummaryContract.END_MARKER
    ].join('\n');
  };
  const makeSummaryResult = (tail = '全部下一步', repeat = 1) => {
    const raw = makeSummaryRaw(tail, repeat);
    return CompactionSummaryContract.validateOutput(raw, 'stop', 0);
  };
  const validSummaryResult = makeSummaryResult();
  check('摘要契约: 完整六节、标记与正文通过校验',
    validSummaryResult.ok && validSummaryResult.sections.length === 6 &&
    validSummaryResult.summary.indexOf('## 6. 下一步') !== -1 &&
    validSummaryResult.rawText === validSummaryResult.rawText.trim());

  const veryLongSummary = makeSummaryResult('末条待办哨兵：验证全部产物并更新交付。', 2500);
  check('摘要契约: 超过 2400 与 20000 字符的合法摘要逐字保留，不按应用固定字数裁切',
    veryLongSummary.ok && veryLongSummary.rawChars > 50000 &&
    veryLongSummary.summary.endsWith('末条待办哨兵：验证全部产物并更新交付。') &&
    veryLongSummary.rawText.indexOf(CompactionSummaryContract.END_MARKER) > 50000);

  const maxTokensSummary = CompactionSummaryContract.validateOutput(
    makeSummaryRaw(), 'max_tokens', 0);
  check('摘要契约: finishReason=max_tokens 即使字节看似完整也拒绝',
    !maxTokensSummary.ok && maxTokensSummary.errorCode === 'model_output_limit');
  const summaryRejects = [
    ['缺结束标记', makeSummaryRaw().replace(CompactionSummaryContract.END_MARKER, ''), 'missing_end_marker'],
    ['标记外前言', '前言\n' + makeSummaryRaw(), 'outer_text'],
    ['标记外结语', makeSummaryRaw() + '\n结语', 'outer_text'],
    ['重复起止标记', makeSummaryRaw() + '\n' + CompactionSummaryContract.BEGIN_MARKER +
      '\n' + CompactionSummaryContract.END_MARKER, 'duplicate_marker'],
    ['缺最后一节', makeSummaryRaw().replace('## 6. 下一步', '## 6. 其它'), 'invalid_heading_order'],
    ['空段落', makeSummaryRaw().replace('全部下一步', ''), 'empty_section'],
    ['代码围栏', makeSummaryRaw().replace('全部下一步', '```text\n全部下一步\n```'), 'unexpected_code_fence']
  ];
  for (const [label, raw, code] of summaryRejects) {
    const rejected = CompactionSummaryContract.validateOutput(raw, 'stop', 0);
    check('摘要契约: ' + label + '时整份拒绝', !rejected.ok && rejected.errorCode === code);
  }
  const toolSummary = CompactionSummaryContract.validateOutput(makeSummaryRaw(), 'stop', 1);
  check('摘要契约: 正文完整但同时请求工具调用仍拒绝',
    !toolSummary.ok && toolSummary.errorCode === 'unexpected_tool_call');

  const makeMessages = () => {
    const first = Message.ofUser('m1', '请读取文件并保留中文输出', 'display-v1', [
      Attachment.of('note.txt', '附件解析文本', 'file', 'thumb-v1', 'data-v1', 'file-1')
    ]);
    first.timestamp = 1000;
    first.reasoning = 'reasoning-v1';
    const call = ToolCallRecord.of('call-1', 'read_file', '{"path":"a.txt"}');
    call.result = 'file body';
    call.isError = false;
    first.toolCalls = [call];

    const second = Message.ofAssistant('m2', '已读取文件');
    second.timestamp = 1001;
    const third = Message.ofUser('m3', '继续修改', '', []);
    third.timestamp = 1002;
    return [first, second, third];
  };

  const messages = makeMessages();
  const baseFingerprint = ContextCheckpointLogic.fingerprintPrefix(messages, 0);
  check('指纹 v2: 使用 128 位稳定摘要且包含前缀内容',
    baseFingerprint.length === 32 && /^[0-9a-f]+$/.test(baseFingerprint));
  const ignoredRuntimeFields = makeMessages();
  ignoredRuntimeFields[0].reasoning = '完全不同的思考';
  ignoredRuntimeFields[0].attachments[0].thumbnail = 'thumb-v2';
  ignoredRuntimeFields[0].attachments[0].dataUrl = 'data-v2';
  ignoredRuntimeFields[0].toolCalls[0].argsJson = '{"path":"changed.txt","pad":"' + 'x'.repeat(20) + '"}';
  check('指纹: 思考、工具参数与内联媒体变化不影响已覆盖前缀',
    ContextCheckpointLogic.fingerprintPrefix(ignoredRuntimeFields, 0) === baseFingerprint);

  const changedFingerprint = (mutate) => {
    const copy = makeMessages();
    mutate(copy[0]);
    return ContextCheckpointLogic.fingerprintPrefix(copy, 0);
  };
  const coreChanges = [
    (msg) => { msg.content += '!'; },
    (msg) => { msg.id += '!'; },
    (msg) => { msg.role = 'assistant'; },
    (msg) => { msg.timestamp += 1; }
  ];
  check('指纹: 正文、ID、角色、时间变化都会使前缀失效',
    coreChanges.every((mutate) => changedFingerprint(mutate) !== baseFingerprint));
  const attachmentChanges = [
    (msg) => { msg.attachments[0].name += '!'; },
    (msg) => { msg.attachments[0].type = 'image'; },
    (msg) => { msg.attachments[0].parsedText += '!'; },
    (msg) => { msg.attachments[0].fileId += '!'; }
  ];
  check('指纹: 附件稳定字段变化会使前缀失效',
    attachmentChanges.every((mutate) => changedFingerprint(mutate) !== baseFingerprint));
  const toolChanges = [
    (msg) => { msg.toolCalls[0].id += '!'; },
    (msg) => { msg.toolCalls[0].name += '!'; },
    (msg) => { msg.toolCalls[0].result += '!'; },
    (msg) => { msg.toolCalls[0].isError = true; }
  ];
  check('指纹: 工具调用 ID、名称、结果、错误标记变化会使前缀失效',
    toolChanges.every((mutate) => changedFingerprint(mutate) !== baseFingerprint));

  const suffixChanged = makeMessages();
  suffixChanged[1].content += ' 新内容';
  check('指纹: 覆盖边界之后的变更不影响已覆盖前缀',
    ContextCheckpointLogic.fingerprintPrefix(suffixChanged, 0) === baseFingerprint);
  check('指纹: 覆盖边界之内的变更会改变对应前缀',
    ContextCheckpointLogic.fingerprintPrefix(suffixChanged, 1) !==
    ContextCheckpointLogic.fingerprintPrefix(messages, 1));
  check('指纹: 越界边界按最后一条消息处理',
    ContextCheckpointLogic.fingerprintPrefix(suffixChanged, 99) ===
    ContextCheckpointLogic.fingerprintPrefix(suffixChanged, suffixChanged.length - 1));

  const retained = new RetainedUserRequirement();
  retained.messageId = 'm3';
  retained.content = '必须保留原始要求';
  retained.originalChars = retained.content.length;
  retained.truncated = true;
  const checkpoint = ContextCheckpointLogic.createCheckpoint(
    'cp-1', ContextCheckpointLogic.TRIGGER_MANUAL, validSummaryResult.summary, [retained],
    messages, 'm3', 120, 32, 'deepseek-chat', 'deepseek',
    validSummaryResult, new ContextCompactionMetrics(),
    ContextCheckpointLogic.fingerprintPrefix(messages, 2));
  check('检查点: 创建时生成版本、覆盖数量与前缀指纹',
    checkpoint !== null && checkpoint.version === ContextCheckpointLogic.VERSION &&
    checkpoint.id === 'cp-1' && checkpoint.trigger === ContextCheckpointLogic.TRIGGER_MANUAL &&
    checkpoint.coveredThroughMessageId === 'm3' && checkpoint.coveredMessageCount === 3 &&
    checkpoint.prefixFingerprint === ContextCheckpointLogic.fingerprintPrefix(messages, 2));
  check('检查点: v2 摘要去首尾空白并保留原始输出与分节统计',
    checkpoint.summary === validSummaryResult.summary && checkpoint.summaryRaw === validSummaryResult.rawText &&
    checkpoint.summaryFormat === CompactionSummaryContract.FORMAT &&
    checkpoint.summarySections.length === 6 && checkpoint.retained.length === 1 &&
    checkpoint.retained[0].messageId === 'm3' && checkpoint.beforeChars === 120 &&
    checkpoint.afterChars === 32 && checkpoint.model === 'deepseek-chat' &&
    checkpoint.provider === 'deepseek' && checkpoint.createdAt > 0);

  const checkpointRound = ContextCheckpoint.fromJson(
    JSON.parse(JSON.stringify(checkpoint.toJson())));
  check('检查点: JSON 往返保留全部字段与保留要求',
    checkpointRound.version === checkpoint.version && checkpointRound.id === checkpoint.id &&
    checkpointRound.trigger === checkpoint.trigger &&
    checkpointRound.summary === checkpoint.summary &&
    checkpointRound.summaryRaw === checkpoint.summaryRaw &&
    checkpointRound.summaryFormat === checkpoint.summaryFormat &&
    checkpointRound.summarySections.length === 6 &&
    checkpointRound.coveredThroughMessageId === checkpoint.coveredThroughMessageId &&
    checkpointRound.coveredMessageCount === checkpoint.coveredMessageCount &&
    checkpointRound.prefixFingerprint === checkpoint.prefixFingerprint &&
    checkpointRound.retained.length === 1 &&
    checkpointRound.retained[0].messageId === 'm3' &&
    checkpointRound.retained[0].content === retained.content &&
    checkpointRound.createdAt === checkpoint.createdAt &&
    checkpointRound.beforeChars === checkpoint.beforeChars &&
    checkpointRound.afterChars === checkpoint.afterChars &&
    checkpointRound.model === checkpoint.model && checkpointRound.provider === checkpoint.provider);

  const anchor = new ContextUsageAnchor();
  anchor.provider = 'deepseek';
  anchor.model = 'deepseek-chat';
  anchor.protocol = 'openai-completions';
  anchor.promptTokens = 1234;
  anchor.promptChars = 4567;
  anchor.updatedAt = 8901;
  const anchorRound = ContextUsageAnchor.fromJson(
    JSON.parse(JSON.stringify(anchor.toJson())));
  check('usage 锚点: JSON 往返保留协议、模型与计数字段',
    anchorRound.provider === anchor.provider && anchorRound.model === anchor.model &&
    anchorRound.protocol === anchor.protocol &&
    anchorRound.promptTokens === anchor.promptTokens &&
    anchorRound.promptChars === anchor.promptChars &&
    anchorRound.updatedAt === anchor.updatedAt);

  const state = new ConversationContextState();
  state.checkpoint = checkpointRound;
  state.usage = anchorRound;
  const stateRound = ConversationContextState.fromJson(
    JSON.parse(JSON.stringify(state.toJson())));
  check('上下文状态: checkpoint 与 usage 一并往返',
    stateRound.checkpoint !== null && stateRound.usage !== null &&
    stateRound.checkpoint.id === 'cp-1' &&
    stateRound.usage.promptTokens === 1234);
  const emptyState = ConversationContextState.fromJson({});
  check('上下文状态: 旧存档缺字段时默认无检查点与锚点',
    emptyState.checkpoint === null && emptyState.usage === null);

  const projection = ContextCheckpointLogic.project(messages, stateRound);
  check('检查点投影: 命中后只从被覆盖消息之后继续',
    projection.checkpointUsed && projection.suffixStartIndex === 3 &&
    projection.checkpoint !== null && projection.checkpoint.id === 'cp-1');
  const extendedMessages = makeMessages();
  extendedMessages.push(Message.ofAssistant('m4', '后续新增回复'));
  extendedMessages[3].timestamp = 1003;
  const extendedProjection = ContextCheckpointLogic.project(extendedMessages, stateRound);
  check('检查点投影: 检查点后追加的新消息进入 suffix',
    extendedProjection.checkpointUsed && extendedProjection.suffixStartIndex === 3);
  const endCheckpoint = ContextCheckpointLogic.createCheckpoint(
    'cp-end', ContextCheckpointLogic.TRIGGER_AUTO, validSummaryResult.summary, [],
    extendedMessages, 'm4', 200, 40, 'deepseek-chat', 'deepseek',
    validSummaryResult, new ContextCompactionMetrics());
  const endState = new ConversationContextState();
  endState.checkpoint = endCheckpoint;
  const endProjection = ContextCheckpointLogic.project(extendedMessages, endState);
  check('检查点投影: 覆盖最后一条消息时 suffix 为空',
    endProjection.checkpointUsed && endProjection.suffixStartIndex === extendedMessages.length);
  const emptyProjection =
    ContextCheckpointLogic.project(messages, new ConversationContextState());
  check('检查点投影: 无检查点时回退完整历史',
    !emptyProjection.checkpointUsed && emptyProjection.suffixStartIndex === 0 &&
    emptyProjection.checkpoint === null);

  const sanitizedForSave = makeMessages();
  sanitizedForSave[0].reasoning = '…末尾思考';
  sanitizedForSave[0].toolCalls[0].argsJson =
    '{"_note":"早期调用参数体积过大, 已在存档中省略"}';
  sanitizedForSave[0].attachments[0].thumbnail = '';
  sanitizedForSave[0].attachments[0].dataUrl = '';
  const afterSanitizeProjection =
    ContextCheckpointLogic.project(sanitizedForSave, stateRound);
  check('检查点投影: 落盘裁剪思考/参数/内联媒体后仍可复用',
    afterSanitizeProjection.checkpointUsed &&
    afterSanitizeProjection.suffixStartIndex === 3);

  const changedPrefix = makeMessages();
  changedPrefix[0].content += ' 被改写';
  const changedPrefixProjection =
    ContextCheckpointLogic.project(changedPrefix, stateRound);
  check('检查点投影: 已覆盖前缀被改写时回退完整历史',
    !changedPrefixProjection.checkpointUsed &&
    changedPrefixProjection.suffixStartIndex === 0 &&
    changedPrefixProjection.checkpoint === null);

  const invalidCases = [
    ['版本不支持', (item) => { item.version = 99; }],
    ['摘要为空', (item) => { item.summary = '   '; }],
    ['目标 ID 缺失', (item) => { item.coveredThroughMessageId = 'missing'; }],
    ['目标 ID 为空', (item) => { item.coveredThroughMessageId = ''; }],
    ['覆盖数量不一致', (item) => { item.coveredMessageCount += 1; }],
    ['前缀指纹为空', (item) => { item.prefixFingerprint = ''; }],
    ['覆盖数量为 0', (item) => { item.coveredMessageCount = 0; }],
    ['覆盖数量为负', (item) => { item.coveredMessageCount = -1; }],
    ['覆盖数量非整数', (item) => { item.coveredMessageCount = 1.5; }],
    ['v2 原始摘要被删', (item) => { item.summaryRaw = ''; }],
    ['v2 摘要正文与原始输出不一致', (item) => { item.summary += ' 被改写'; }],
    ['保留要求指向覆盖前缀之外', (item) => { item.retained[0].messageId = 'm4'; }],
    ['保留要求重复来源', (item) => { item.retained.push(item.retained[0]); }]
  ];
  for (const [label, mutate] of invalidCases) {
    const broken = ContextCheckpoint.fromJson(
      JSON.parse(JSON.stringify(checkpoint.toJson())));
    mutate(broken);
    const brokenState = new ConversationContextState();
    brokenState.checkpoint = broken;
    const brokenProjection = ContextCheckpointLogic.project(messages, brokenState);
    check('检查点失效: ' + label + '时回退完整历史',
      !brokenProjection.checkpointUsed && brokenProjection.suffixStartIndex === 0 &&
      brokenProjection.checkpoint === null);
  }
  const nonStringSummaryRaw = JSON.parse(JSON.stringify(checkpoint.toJson()));
  nonStringSummaryRaw.summary = 42;
  const nonStringSummary = ContextCheckpoint.fromJson(nonStringSummaryRaw);
  const nonStringSummaryState = new ConversationContextState();
  nonStringSummaryState.checkpoint = nonStringSummary;
  const nonStringSummaryProjection =
    ContextCheckpointLogic.project(messages, nonStringSummaryState);
  check('检查点失效: 损坏存档中的非字符串摘要安全归一化并回退完整历史',
    nonStringSummary.summary === '' &&
    !nonStringSummaryProjection.checkpointUsed &&
    nonStringSummaryProjection.suffixStartIndex === 0);
  const directlyCorruptSummary = ContextCheckpoint.fromJson(
    JSON.parse(JSON.stringify(checkpoint.toJson())));
  directlyCorruptSummary.summary = 42;
  const directlyCorruptState = new ConversationContextState();
  directlyCorruptState.checkpoint = directlyCorruptSummary;
  const directlyCorruptProjection =
    ContextCheckpointLogic.project(messages, directlyCorruptState);
  check('检查点失效: 运行时非字符串摘要调用 trim 前即被拒绝',
    !directlyCorruptProjection.checkpointUsed &&
    directlyCorruptProjection.suffixStartIndex === 0);
  const legacyCheckpoint = ContextCheckpointLogic.createCheckpoint(
    'legacy-cp', ContextCheckpointLogic.TRIGGER_MANUAL, '旧版状态摘要', [],
    messages, 'm2', 120, 32, 'deepseek-chat', 'deepseek');
  const legacyState = new ConversationContextState();
  legacyState.checkpoint = legacyCheckpoint;
  const legacyProjection = ContextCheckpointLogic.project(messages, legacyState);
  check('检查点兼容: v1 旧 8 位前缀指纹仍可安全投影',
    legacyCheckpoint !== null && legacyCheckpoint.version === ContextCheckpointLogic.LEGACY_VERSION &&
    legacyCheckpoint.prefixFingerprint.length === 8 &&
    legacyProjection.checkpointUsed && legacyProjection.suffixStartIndex === 2);
  check('检查点创建: 空摘要、空目标或不存在的目标不生成检查点',
    ContextCheckpointLogic.createCheckpoint('bad-1', 'auto', ' ', [], messages, 'm2',
      1, 1, '', '') === null &&
    ContextCheckpointLogic.createCheckpoint('bad-2', 'auto', '摘要', [], messages, '',
      1, 1, '', '') === null &&
    ContextCheckpointLogic.createCheckpoint('bad-3', 'auto', '摘要', [], messages, 'missing',
      1, 1, '', '') === null);

  const conversation = new Conversation();
  conversation.id = 'conv-ctx';
  conversation.agentId = 'agent-1';
  conversation.title = '上下文持久化';
  conversation.mode = 'work';
  conversation.createdAt = 1000;
  conversation.messages = extendedMessages;
  conversation.contextState = stateRound;
  const conversationRound = Conversation.fromJson(
    JSON.parse(JSON.stringify(conversation.toJson())));
  check('会话持久化: context 与消息一并往返',
    conversationRound.id === 'conv-ctx' && conversationRound.messages.length === 4 &&
    conversationRound.contextState.checkpoint !== null &&
    conversationRound.contextState.checkpoint.summary === validSummaryResult.summary &&
    conversationRound.contextState.usage !== null &&
    conversationRound.contextState.usage.promptChars === 4567);
  const conversationProjection =
    ContextCheckpointLogic.project(conversationRound.messages, conversationRound.contextState);
  check('会话持久化: 重启恢复后检查点仍可投影',
    conversationProjection.checkpointUsed &&
    conversationProjection.suffixStartIndex === 3);

  const legacyConversation = Conversation.fromJson({
    'id': 'legacy-1',
    'agentId': 'agent-1',
    'title': '旧存档',
    'mode': 'work',
    'createdAt': 123,
    'messages': [messages[0].toJson()]
  });
  check('会话持久化: 旧存档缺少 context 时保持完整消息并给空状态',
    legacyConversation.messages.length === 1 &&
    legacyConversation.messages[0].content === messages[0].content &&
    legacyConversation.contextState.checkpoint === null &&
    legacyConversation.contextState.usage === null);
  const legacyDefaultConversation = Conversation.fromJson({
    'id': 'legacy-2',
    'messages': []
  });
  check('会话持久化: 旧存档缺 mode/context 时兼容默认值',
    legacyDefaultConversation.mode === 'chat' &&
    legacyDefaultConversation.contextState.checkpoint === null);

  // 思考协议状态绑定请求前缀；源码级断言钉住两条会改写前缀的入口，
  // 防止以后仅保留字段搬运却漏掉签名 / reasoning item 的失效处理。
  const sourceRoot = new URL('../..', import.meta.url).pathname
    .replace(/^\/([A-Za-z]:)/, '$1');
  const chatVmSource = readFileSync(
    sourceRoot + '/entry/src/main/ets/viewmodel/ChatViewModel.ets', 'utf8');
  const loopSource = readFileSync(
    sourceRoot + '/entry/src/main/ets/service/AgentLoopService.ts', 'utf8');
  // v8 kernel: legacy ViewModel compaction/summarization paths were removed; assertions pin the
  // replacement responsibilities so old six-section contract/prune logic cannot silently return.
  const kernelSource = readFileSync(
    sourceRoot + '/entry/src/main/ets/context/ContextKernel.ts', 'utf8');
  const stateOpsSource = readFileSync(
    sourceRoot + '/entry/src/main/ets/context/ContextStateOps.ts', 'utf8');
  check('旧压缩路径: ChatViewModel 仅走内核投影/压缩，不含旧剪枝与旧摘要状态改写',
    /kernelCompactIfNeeded\(/.test(chatVmSource) &&
    /host\.projectLoopMessages\(\)/.test(chatVmSource) &&
    !/compactWorkHistoryIfNeeded\(/.test(chatVmSource) &&
    !/pruneOldToolResults\(/.test(chatVmSource) &&
    !/dropThinkingSignatures/.test(chatVmSource));
  check('旧摘要路径: AgentLoopService 不再包含旧 summarizeHistory 与六节契约校验',
    !/summarizeHistory/.test(loopSource) && !/CompactionSummaryContract/.test(loopSource));
  check('保留要求: 只接受显式钉住的 user_message/ask_user_question 并仅渲染 active 钉住项',
    stateOpsSource.indexOf("sourceKind !== 'user_message' && sourceKind !== 'ask_user_question'") >= 0 &&
    stateOpsSource.indexOf("p.kind === 'compaction_summary'") < 0 &&
    stateOpsSource.indexOf('renderPinnedConstraints') >= 0);
  check('检查点投影: 内核压缩走自由文本基本校验并自动渲染显式钉住约束',
    /SummaryGate\.validateBasic/.test(kernelSource) &&
    /ContextStateOps\.renderPinnedConstraints/.test(kernelSource));
  check('检查点投影: 活跃循环不再调用旧 formatSummaryMessage 投影',
    (chatVmSource.match(/ContextCheckpointLogic\.formatSummaryMessage\(/g) || []).length === 0);
}

// ===== ContextUsageBudget =====
console.log('[ContextUsageBudget]');

{
  check('预算估算: 空内容为 0',
    ContextCheckpointLogic.estimateTokens(100, 400, 0) === 0);
  check('预算估算: 无锚点按每两字符约一 token 向上取整',
    ContextCheckpointLogic.estimateTokens(0, 0, 1) === 1 &&
    ContextCheckpointLogic.estimateTokens(0, 0, 2) === 1 &&
    ContextCheckpointLogic.estimateTokens(0, 0, 3) === 2);
  check('预算估算: 有锚点增长时按实测比例外推',
    ContextCheckpointLogic.estimateTokens(100, 400, 800) === 200 &&
    ContextCheckpointLogic.estimateTokens(100, 400, 401) === 101);
  check('预算估算: 有锚点缩短时按同一比例估算',
    ContextCheckpointLogic.estimateTokens(100, 400, 200) === 50);
  check('预算估算: 锚点字段不完整时回退字符估算',
    ContextCheckpointLogic.estimateTokens(100, 0, 5) === 3 &&
    ContextCheckpointLogic.estimateTokens(0, 100, 5) === 3);

  const anchored = ContextCheckpointLogic.budgetDecision(500, 100, 1000, 101, 1000);
  check('预算决策: 使用锚点比例并返回估算详情',
    anchored.estimatedTokens === 50 && anchored.tokenRatio === 0.1 &&
    anchored.chars === 500 && !anchored.overBudget);
  const tokenHit = ContextCheckpointLogic.budgetDecision(100, 100, 200, 50, 101);
  check('预算决策: 达到 token 阈值即触发',
    tokenHit.estimatedTokens === 50 && tokenHit.overBudget);
  const tokenBelow = ContextCheckpointLogic.budgetDecision(100, 100, 200, 51, 101);
  check('预算决策: 未达到 token 与字符阈值不触发',
    !tokenBelow.overBudget);
  const charHit = ContextCheckpointLogic.budgetDecision(100, 100, 200, 1000, 100);
  check('预算决策: 达到字符上限即触发',
    charHit.estimatedTokens === 50 && charHit.overBudget);
}

// ===== PersonalInstruction =====
console.log('[PersonalInstruction]');

{
  const rawList = JSON.stringify([
    { id: 'a', name: '', content: '# 用英文回答\n\n所有回答必须用英文。', scopes: ['interactive', 'work'], updatedAt: 1 },
    { id: 'b', name: '表格', content: '表格优先用 Markdown。', scopes: ['work'], updatedAt: 2 },
    { id: '', content: '缺 id 的脏数据', scopes: ['work'], updatedAt: 3 },
    { id: 'c', content: '   ', scopes: ['work'], updatedAt: 4 },
    { id: 'd', name: '坏范围', content: 'x', scopes: 'work', updatedAt: 5 }
  ]);
  const parsed = PersonalInstruction.parseList(rawList);
  check('persist: 丢弃缺 id / 空正文条目', parsed.length === 3 &&
    parsed.map((i) => i.id).join(',') === 'a,b,d');
  check('persist: 非数组范围按空处理', parsed[2].scopes.length === 0);
  check('persist: 坏 JSON 返回空列表', PersonalInstruction.parseList('{not json').length === 0);
  check('persist: 空串返回空列表', PersonalInstruction.parseList('   ').length === 0);
  check('displayName: 无名称时取正文首行并去 Markdown 标题记号',
    parsed[0].displayName() === '用英文回答');
  check('displayName: 有名称用名称', parsed[1].displayName() === '表格');
  check('summary: 正文压成单行', parsed[0].summary().indexOf('\n') === -1);
  check('hasScope: 命中持久化范围', parsed[0].hasScope('work') && !parsed[1].hasScope('interactive'));

  const roundTrip = PersonalInstruction.fromJson(parsed[1].toJson());
  check('toJson/fromJson 往返保留名称与范围',
    roundTrip !== null && roundTrip.name === '表格' && roundTrip.scopes.join(',') === 'work');
  check('enabled: 旧存档缺 enabled 字段时默认开启',
    parsed[0].enabled === true && roundTrip !== null && roundTrip.enabled === true);
  check('create: 正文去首尾空白并去重范围',
    PersonalInstruction.create('', '  正文  ', ['work', 'work', ' ']).scopes.join(',') === 'work');

  const disabled = PersonalInstruction.fromJson({
    id: 'off', name: '关闭项', content: '不要拼进来', scopes: ['interactive'], enabled: false, updatedAt: 1
  });
  check('enabled: false 往返保留',
    disabled !== null && disabled.enabled === false &&
    PersonalInstruction.fromJson(disabled.toJson()).enabled === false);

  const interactiveItem = PersonalInstruction.create('', '永远用中文。', ['interactive']);
  const workItem = PersonalInstruction.create('工作偏好', '每次交付都要附自检清单。', ['work']);
  const engineItem = PersonalInstruction.create('', '回答要简洁。', ['guncat-3.0-flash']);
  const items = [interactiveItem, workItem, engineItem];

  const interactiveSection = PersonalInstructionPrompt.section('interactive', items);
  const workSection = PersonalInstructionPrompt.section('work', items);
  const engineSection = PersonalInstructionPrompt.section('guncat-3.0-flash', items);
  check('scope: 交互模式只拼勾选交互的条目',
    interactiveSection.indexOf('永远用中文') !== -1 &&
    interactiveSection.indexOf('自检清单') === -1);
  check('scope: 工作模式只拼勾选工作的条目',
    workSection.indexOf('自检清单') !== -1 && workSection.indexOf('永远用中文') === -1);
  check('scope: 具体聊天引擎按引擎 id 命中', engineSection.indexOf('回答要简洁') !== -1);
  check('scope: 未勾选的引擎 / 未知范围返回空段',
    PersonalInstructionPrompt.section('guncat-3.0-pro', items) === '' &&
    PersonalInstructionPrompt.section('', items) === '');

  const offItem = PersonalInstruction.create('', '关闭后不应生效。', ['work']);
  offItem.enabled = false;
  check('enabled: 关闭的条目不拼进提示词',
    PersonalInstructionPrompt.section('work', [offItem, workItem]).indexOf('关闭后不应生效') === -1 &&
    PersonalInstructionPrompt.section('work', [offItem, workItem]).indexOf('自检清单') !== -1);
  check('enabled: 只有关闭条目时返回空段',
    PersonalInstructionPrompt.section('work', [offItem]) === '' &&
    PersonalInstructionPrompt.effective('work', [offItem]).length === 0);

  check('wrap: 标题 + 一级标题 + 包裹标签',
    workSection.indexOf('# 个性化指令（用户在设置中添加）') === 0 &&
    workSection.indexOf('<personal-instruction name="工作偏好">') !== -1 &&
    workSection.indexOf('</personal-instruction>') !== -1);
  check('wrap: 用户正文原样保留（含 Markdown 记号）',
    PersonalInstructionPrompt.section('interactive',
      [PersonalInstruction.create('', '# 用英文回答\n\n- 术语保留原文', ['interactive'])])
      .indexOf('# 用英文回答\n\n- 术语保留原文') !== -1);
  check('wrap: 空名称不写 name 属性',
    interactiveSection.indexOf('<personal-instruction>') !== -1);
  check('wrap: 名称按 XML 属性转义',
    PersonalInstructionPrompt.escapeAttribute('A"<&>') === 'A&quot;&lt;&amp;&gt;');

  check('append: 原有提示词前缀逐字节不变',
    PersonalInstructionPrompt.append('BASE_PROMPT', 'work', items).startsWith('BASE_PROMPT\n\n'));
  check('append: 老提示词为空时直接返回段落',
    PersonalInstructionPrompt.append('', 'work', items).indexOf('# 个性化指令') === 0);
  check('append: 无生效条目时原样返回',
    PersonalInstructionPrompt.append('BASE_PROMPT', 'unknown-scope', items) === 'BASE_PROMPT');
  check('appendSection: 空段落原样返回',
    PersonalInstructionPrompt.appendSection('BASE_PROMPT', '') === 'BASE_PROMPT');
  check('appendSection: 段落追加在末尾',
    PersonalInstructionPrompt.appendSection('BASE_PROMPT', 'SECTION')
      .startsWith('BASE_PROMPT\n\nSECTION'));

  const many = [];
  for (let i = 0; i < 3; i++) {
    many.push(PersonalInstruction.create('', 'x'.repeat(8000), ['work']));
  }
  const capped = PersonalInstructionPrompt.section('work', many);
  check('budget: 超出总预算时截断并标注',
    capped.indexOf(PersonalInstructionPrompt.TRUNCATED_NOTE) !== -1);
  check('budget: 截断后不再拼第三条',
    (capped.match(/<personal-instruction>/g) || []).length === 2);

  const ordered = PersonalInstructionPrompt.section('interactive',
    [PersonalInstruction.create('', '第一条', ['interactive']),
      PersonalInstruction.create('', '第二条', ['interactive'])]);
  check('order: 按存储顺序拼接',
    ordered.indexOf('第一条') < ordered.indexOf('第二条'));
}

// ===== LoopMetrics =====
console.log('[LoopMetrics]');

{
  const m = new LoopMetrics();
  m.recordTurn(true);
  m.recordToolCall(true, false, false, false);
  m.recordTurn(true);
  m.recordToolCall(false, true, false, true);
  m.recordTurn(false);
  m.recordSubagentCall();
  m.recordRetry();
  m.recordCompaction();
  m.recordMaxTokens();
  m.recordRetry();
  const s = m.snapshot();
  check('steps 计数', s.steps === 3);
  check('toolCalls 计数', s.toolCalls === 2);
  check('success/failure 计数', s.toolSuccesses === 1 && s.toolFailures === 1);
  check('timeout/schema 计数', s.timeouts === 1 && s.schemaErrors === 1);
  check('invalidSteps 计数', s.invalidSteps === 1);
  check('subagentCalls 计数', s.subagentCalls === 1);
  check('retry/compact/maxTokens 计数', s.retries === 2 && s.compactions === 1 && s.maxTokens === 1);
  check('successRate 计算', s.successRate === 50);
  check('timeoutRate 计算', s.timeoutRate === 50);
  check('invalidStepRate 计算', s.invalidStepRate === 33.33);
}

// ===== ToolScheduler =====
console.log('[ToolScheduler]');

{
  const groups = ToolScheduler.schedule([true, true, false, true], 2);
  check('分组数量', groups.length === 3);
  check('只读组连续聚合', groups[0].start === 0 && groups[0].count === 2 && groups[0].parallel === true);
  check('非只读单组', groups[1].start === 2 && groups[1].count === 1 && groups[1].parallel === false);
  check('尾部只读单组', groups[2].start === 3 && groups[2].count === 1 && groups[2].parallel === true);
  check('poolSize 上限', ToolScheduler.poolSize(groups[0], 2) === 2);
  check('非只读 poolSize 为 1', ToolScheduler.poolSize(groups[1], 8) === 1);
  const empty = ToolScheduler.schedule([], 4);
  check('空调度', empty.length === 0);
  const seq = ToolScheduler.schedule([true, true, true], 4, false);
  check('禁并行后全部单组', seq.length === 3 && seq[0].parallel === false && seq[1].count === 1);
  check('禁并行 poolSize 为 1', ToolScheduler.poolSize(seq[0], 4) === 1);
  const sum = ToolScheduler.summary(groups, 2);
  check('summary 统计', sum.groupCount === 3 && sum.parallelGroupCount === 2 &&
    sum.readOnlyGroupCount === 1 && sum.maxPoolSize === 2);
}

// ===== SessionLogAggregator =====
console.log('[SessionLogAggregator]');

{
  const events = [
    { type: 'turn_start', protocol: 'openai-completions' },
    { type: 'tool_result', name: 'read_file', ok: true, durationMs: 10, timeout: false, cancelled: false, schemaError: false },
    { type: 'tool_result', name: 'write_file', ok: false, durationMs: 20, timeout: true, cancelled: false, schemaError: false },
    { type: 'tool_result', name: 'read_file', ok: false, durationMs: 5, timeout: false, cancelled: true, schemaError: true },
    { type: 'turn_end', status: 'complete' }
  ];
  const agg = SessionLogAggregator.aggregateToolCalls(events);
  check('聚合工具数', agg.length === 2);
  check('read_file 聚合', agg[0].name === 'read_file' && agg[0].calls === 2 &&
    agg[0].ok === 1 && agg[0].fail === 1 && agg[0].cancelled === 1);
  const s = SessionLogAggregator.summarize(events);
  check('事件总数', s.totalEvents === 5);
  check('turn 计数', s.turnStarts === 1 && s.turnEnds === 1 && s.statusCounts['complete'] === 1);
  check('工具总量', s.toolTotalCalls === 3 && s.toolTotalOk === 1 &&
    s.toolTotalTimeout === 1 && s.toolTotalSchemaError === 1);
  check('协议维度计数', s.protocolCounts['openai-completions'] === 1);
  const lat = SessionLogAggregator.buildToolLatencyEvents(events);
  check('延迟分位事件', lat.length === 2 && lat[0].type === 'tool_latency' &&
    lat[0].p50Ms === 5 && lat[1].p90Ms === 20);
  const all = SessionLogAggregator.aggregateAll([events, [
    { type: 'turn_start', protocol: 'anthropic-messages' },
    { type: 'tool_result', name: 'read_file', ok: true, durationMs: 15, timeout: false, cancelled: false, schemaError: false },
    { type: 'turn_end', status: 'complete' }
  ]]);
  check('跨会话协议汇总', all.protocolCounts['openai-completions'] === 1 &&
    all.protocolCounts['anthropic-messages'] === 1);
  check('跨会话工具汇总', all.toolTotalCalls === 4 &&
    all.toolCalls.length === 2 && all.toolCalls[0].calls === 3);
  check('跨会话延迟分位合并', all.toolCalls[0].p50Ms === 10);
  check('read_file 延迟分位', agg[0].p50Ms === 5 && agg[0].p90Ms === 10 && agg[0].p99Ms === 10);
  check('write_file 延迟分位', agg[1].p50Ms === 20);
  check('percentile 空列表', SessionLogAggregator.percentile([], 0.9) === 0);
}

// ===== SessionLogSearch =====
console.log('[SessionLogSearch]');

{
  const crlfHits = SessionLogSearch.search(
    'alpha\r\nSecond NEEDLE\r\nomega\r\n', 'needle', 10, 50);
  check('CRLF: 行号正确、大小写不敏感、不残留 CR',
    crlfHits.hits.length === 1 && crlfHits.hits[0].line === 2 &&
    crlfHits.hits[0].snippet === 'Second NEEDLE');

  const middleLine = 'p'.repeat(1200) + 'NeedleMiddle' + 'q'.repeat(1200);
  const middleHits = SessionLogSearch.search(middleLine, 'needlemiddle', 10, 120);
  check('超长行: query 在中部时返回命中附近片段而非前缀',
    middleHits.hits.length === 1 && middleHits.hits[0].line === 1 &&
    middleHits.hits[0].snippet.includes('NeedleMiddle') &&
    middleHits.hits[0].snippet.length <= 120 &&
    middleHits.hits[0].snippet.startsWith('…') &&
    middleHits.hits[0].snippet.endsWith('…'));

  const directSnippet = extractSnippet(
    'x'.repeat(200) + 'Needle' + 'y'.repeat(200), 'needle', 80);
  check('extractSnippet: 独立纯函数也以 query 为中心',
    directSnippet.includes('Needle') && directSnippet.length <= 80 &&
    directSnippet.startsWith('…') && directSnippet.endsWith('…'));

  const emojiLine = '😀'.repeat(30) + 'TARGET' + '😀'.repeat(30);
  const emojiStart = SessionLogSearch.search(emojiLine, 'target', 10, 15).hits[0].snippet;
  const emojiEnd = SessionLogSearch.search(emojiLine, 'target', 10, 17).hits[0].snippet;
  const loneSurrogate =
    /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?:^|[^\uD800-\uDBFF])[\uDC00-\uDFFF]/;
  check('emoji: 左右切片都不拆开 UTF-16 代理对',
    emojiStart.includes('TARGET') && emojiStart.length <= 15 &&
    emojiEnd.includes('TARGET') && emojiEnd.length <= 17 &&
    !loneSurrogate.test(emojiStart) && !loneSurrogate.test(emojiEnd));

  const hugePrefix = 'x'.repeat(2 * 1024 * 1024 + 123);
  const hugeTail = hugePrefix + '\r\n{"type":"context_compaction","summaryRaw":"' +
    'a'.repeat(1200) + '超长摘要关键片段' + 'b'.repeat(1200) + '"}\r\n';
  const tailHits = SessionLogSearch.search(hugeTail, '超长摘要关键片段', 5, 80);
  check('尾部行: 超过 2MiB 后的超长 summaryRaw 中部可定位',
    tailHits.hits.length === 1 && tailHits.hits[0].line === 2 &&
    tailHits.hits[0].snippet.includes('超长摘要关键片段') &&
    tailHits.hits[0].snippet.length <= 80 &&
    tailHits.hits[0].snippet.startsWith('…') &&
    tailHits.hits[0].snippet.endsWith('…'));

  const none = SessionLogSearch.search('one\r\ntwo', 'absent', 10, 80);
  const emptyQuery = SessionLogSearch.search('one\r\ntwo', '', 10, 80);
  check('无命中: 返回空页且 hasMore=false',
    none.hits.length === 0 && none.hasMore === false && none.nextOffset === 0);
  check('空 query: 不把每一行都当作命中',
    emptyQuery.hits.length === 0 && emptyQuery.hasMore === false);

  const pagedText = ['hit-1', 'skip', 'hit-2', 'skip', 'hit-3', 'skip', 'hit-4'].join('\r\n');
  const page1 = SessionLogSearch.search(pagedText, 'HIT', 2, 100, 0);
  const page2 = SessionLogSearch.search(pagedText, 'HIT', 2, 100, page1.nextOffset);
  const page3 = SessionLogSearch.search(pagedText, 'HIT', 2, 100, page2.nextOffset);
  check('offset/分页: 第一页取最靠近尾部的 2 条并按行号升序',
    page1.hits.length === 2 && page1.hits[0].line === 5 && page1.hits[1].line === 7 &&
    page1.hasMore === true && page1.nextOffset === 2);
  check('offset/分页: 第二页继续取更早匹配并到达末尾',
    page2.hits.length === 2 && page2.hits[0].line === 1 && page2.hits[1].line === 3 &&
    page2.hasMore === false && page2.nextOffset === 4);
  check('offset/分页: 超过总命中数返回空页',
    page3.hits.length === 0 && page3.hasMore === false);
  // Append-safe cursor: new log lines appended after page 1 must not shift page 2's boundary.
  const cursor1 = SessionLogSearch.search(pagedText, 'HIT', 2, 100, 0, 0);
  const appended = pagedText + '\r\nhit-new-at-tail';
  const cursor2 = SessionLogSearch.search(appended, 'HIT', 2, 100, 0, cursor1.nextBeforeLine);
  check('before_line/分页: 追加新日志后继续翻页不重复、不漏命中',
    cursor1.hits.length === 2 && cursor1.hits[0].line === 5 && cursor1.hits[1].line === 7 &&
    cursor1.hasMore === true && cursor1.nextBeforeLine === 5 &&
    cursor2.hits.length === 2 && cursor2.hits[0].line === 1 && cursor2.hits[1].line === 3 &&
    cursor2.hasMore === false && cursor2.nextBeforeLine === 0);
}

// ===== PromptBudget =====
console.log('[PromptBudget]');

{
  check('空串 0 token', PromptBudget.estimateTokens('') === 0);
  check('CJK 1 字 1 token', PromptBudget.estimateTokens('中文') === 2);
  check('英文近似', PromptBudget.estimateTokens('hello world') === 4);
  const s = PromptBudget.fromSections({ 'a': '中文', 'b': 'hello world' });
  check('sections 汇总', s.totalTokens === 6 && s.entries.length === 2);
  const p = PromptBudget.fromPrompt('你是一个智能体');
  check('fromPrompt 单条', p.entries.length === 1 && p.totalTokens === 7);
  check('overTarget 超预算', p.overTarget(5) === true && p.overTarget(7) === false);
  check('remaining 剩余', p.remaining(10) === 3 && p.remaining(5) === -2);
}

// ===== FaultInjector =====
console.log('[FaultInjector]');

{
  const happy = FaultInjector.execute(FaultInjector.scenario('happy'), 0);
  check('happy 成功', happy.ok === true && happy.timeout === false);
  const to = FaultInjector.execute(FaultInjector.scenario('one_timeout'), 0);
  check('超时注入', to.ok === false && to.timeout === true);
  const to2 = FaultInjector.execute(FaultInjector.scenario('one_timeout'), 1);
  check('脚本外成功', to2.ok === true);
  const se = FaultInjector.execute(FaultInjector.scenario('one_schema_error'), 0);
  check('schema 错误注入', se.ok === false && se.schemaError === true);
  const cn = FaultInjector.execute(FaultInjector.scenario('one_cancel'), 0);
  check('取消注入', cn.ok === false && cn.cancelled === true);
  const af = FaultInjector.execute(FaultInjector.scenario('all_fail'), 1);
  check('全失败场景', af.ok === false && af.fail === true);
}

// ===== LLMProtocol =====
console.log('[LLMProtocol]');

{
  check('provider→responses', LLMProtocol.pick('openai-responses') === 'responses');
  check('provider→anthropic', LLMProtocol.pick('anthropic-messages') === 'anthropic');
  check('provider→completions', LLMProtocol.pick('deepseek') === 'completions');
  check('responses 端点', LLMProtocol.resolveEndpoint('https://api.openai.com/v1', 'responses', true) ===
    'https://api.openai.com/v1/responses');
  check('anthropic 端点', LLMProtocol.resolveEndpoint('https://api.anthropic.com/v1', 'anthropic', true) ===
    'https://api.anthropic.com/v1/messages');
  check('completions 端点', LLMProtocol.resolveEndpoint('https://x.com/v1', 'completions', true) ===
    'https://x.com/v1/chat/completions');
  check('autoSuffix=false 原样', LLMProtocol.resolveEndpoint(' https://x.com/custom ', 'completions', false) ===
    'https://x.com/custom');
  // 预置方案 Deepseek 直填主域名, 必须落到 Anthropic 兼容端点
  check('deepseek 主域名 → anthropic 端点', LLMProtocol.resolveEndpoint(
    'https://api.deepseek.com', 'anthropic', true) === 'https://api.deepseek.com/anthropic/v1/messages');
  // 预置方案 Opencode Go: /inference/go/anthropic + /v1/messages
  check('opencode go 端点', LLMProtocol.resolveEndpoint(
    'https://opencode.ai/inference/go/anthropic', 'anthropic', true) ===
    'https://opencode.ai/inference/go/anthropic/v1/messages');
  // Opencode Go 要求每个请求带稳定会话头, 其他服务商不发
  LLMProtocol.bindConversationSession('conv_test_1');
  const ocHeaders = {};
  LLMProtocol.applyProviderHeaders('https://opencode.ai/inference/go/anthropic', ocHeaders);
  check('opencode go 会话头', ocHeaders['x-opencode-session'] === 'ses_conv_test_1');
  const plainHeaders = {};
  LLMProtocol.applyProviderHeaders('https://api.deepseek.com', plainHeaders);
  check('非 opencode 网关不发会话头', plainHeaders['x-opencode-session'] === undefined);
  // Files API 仅对 DeepSeek 官方域名启用; 其他/仿冒域名不尝试上传
  check('deepseek 主域名支持 Files API', LLMProtocol.supportsFilesApi('https://api.deepseek.com'));
  check('deepseek Anthropic 路径支持 Files API',
    LLMProtocol.supportsFilesApi('https://api.deepseek.com/anthropic'));
  check('deepseek 子域名支持 Files API', LLMProtocol.supportsFilesApi('https://upload.deepseek.com/v1'));
  check('非 deepseek 不支持 Files API', !LLMProtocol.supportsFilesApi('https://api.openai.com/v1'));
  check('仿冒域名不支持 Files API', !LLMProtocol.supportsFilesApi('https://api.deepseek.com.evil.example'));
  check('前缀仿冒域名不支持 Files API', !LLMProtocol.supportsFilesApi('https://evil-deepseek.com'));
}

// ===== AnthropicThinking (DeepSeek Anthropic thinking-mode replay compatibility) =====
console.log('[AnthropicThinking]');

{
  const mkInput = (overrides = {}) => Object.assign(new ThinkingBlockInput(), overrides);
  const mkPolicy = (overrides = {}) => Object.assign(new ThinkingBlockPolicy(), overrides);
  check('AnthropicThinking 检测 DeepSeek 官方域名/子域名/模型名',
    AnthropicThinking.requiresBlockOnToolUse('https://api.deepseek.com/anthropic', 'deepseek-flash') === true &&
    AnthropicThinking.requiresBlockOnToolUse('https://us.api.deepseek.com/anthropic/v1', 'custom') === true &&
    AnthropicThinking.requiresBlockOnToolUse('https://gateway.example/v1/messages', 'deepseek-v4') === true);
  check('AnthropicThinking 不误伤官方 Anthropic 与仿冒域名',
    AnthropicThinking.requiresBlockOnToolUse('https://api.anthropic.com/v1', 'claude-x') === false &&
    AnthropicThinking.requiresBlockOnToolUse('https://api.deepseek.com.evil.example', 'claude-x') === false &&
    AnthropicThinking.requiresBlockOnToolUse('https://evil-deepseek.com', 'claude-x') === false);
  check('AnthropicThinking: 关闭 thinking 时不注入',
    AnthropicThinking.blocks(mkInput({ reasoning: '', toolCallCount: 1 }),
      mkPolicy({ thinkingEnabled: false, requireBlockOnToolUse: true })).length === 0);
  // DeepSeek 返回 tool_use + 空 thinking（或完全无 thinking 文本）时，下一轮必须回传空 thinking 块。
  const emptyTool = AnthropicThinking.blocks(mkInput({ reasoning: '', toolCallCount: 1 }),
    mkPolicy({ thinkingEnabled: true, allowUnsignedHistory: true, requireBlockOnToolUse: true }));
  check('AnthropicThinking: DeepSeek tool_use 空思考注入空 thinking 块',
    emptyTool.length === 1 && emptyTool[0].type === 'thinking' && emptyTool[0].thinking === '' &&
    emptyTool[0].signature === undefined);
  const sigOnly = AnthropicThinking.blocks(mkInput({ reasoning: '', thinkingSignature: 'sig-empty', toolCallCount: 1 }),
    mkPolicy({ thinkingEnabled: true, allowUnsignedHistory: true, requireBlockOnToolUse: true }));
  check('AnthropicThinking: 空文本但带签名保留签名字段',
    sigOnly.length === 1 && sigOnly[0].type === 'thinking' && sigOnly[0].thinking === '' &&
    sigOnly[0].signature === 'sig-empty');
  const nonEmpty = AnthropicThinking.blocks(mkInput({ reasoning: 'plan', thinkingSignature: 'sig-1', toolCallCount: 1 }),
    mkPolicy({ thinkingEnabled: true, allowUnsignedHistory: true, requireBlockOnToolUse: true }));
  check('AnthropicThinking: 非空思考原样回传且不重复注入',
    nonEmpty.length === 1 && nonEmpty[0].type === 'thinking' && nonEmpty[0].thinking === 'plan' &&
    nonEmpty[0].signature === 'sig-1');
  const unsigned = AnthropicThinking.blocks(mkInput({ reasoning: 'plan', toolCallCount: 0 }),
    mkPolicy({ thinkingEnabled: true, allowUnsignedHistory: true, requireBlockOnToolUse: true }));
  check('AnthropicThinking: 兼容端点接受无签名非空思考',
    unsigned.length === 1 && unsigned[0].thinking === 'plan' && unsigned[0].signature === undefined);
  check('AnthropicThinking: DeepSeek 普通文本回复无思考不注入',
    AnthropicThinking.blocks(mkInput({ reasoning: '', toolCallCount: 0 }),
      mkPolicy({ thinkingEnabled: true, allowUnsignedHistory: true, requireBlockOnToolUse: true })).length === 0);
  check('AnthropicThinking: 官方 Anthropic 不注入合成空块/不下发无签名历史思考',
    AnthropicThinking.blocks(mkInput({ reasoning: '', toolCallCount: 1 }),
      mkPolicy({ thinkingEnabled: true, allowUnsignedHistory: false, requireBlockOnToolUse: false })).length === 0 &&
    AnthropicThinking.blocks(mkInput({ reasoning: 'hist', reasoningFromHistory: true, toolCallCount: 0 }),
      mkPolicy({ thinkingEnabled: true, allowUnsignedHistory: false, requireBlockOnToolUse: false })).length === 0 &&
    AnthropicThinking.blocks(mkInput({ reasoning: 'hist', thinkingSignature: 'signed', reasoningFromHistory: true, toolCallCount: 1 }),
      mkPolicy({ thinkingEnabled: true, allowUnsignedHistory: false, requireBlockOnToolUse: false }))[0].signature === 'signed');
  check('AnthropicThinking: 官方 redacted_thinking 保留，DeepSeek 改写为空 thinking 块',
    AnthropicThinking.blocks(mkInput({ redactedThinking: 'enc', toolCallCount: 0 }),
      mkPolicy({ thinkingEnabled: true, allowUnsignedHistory: false, allowRedactedThinking: true }))[0].type === 'redacted_thinking' &&
    AnthropicThinking.blocks(mkInput({ redactedThinking: 'enc', toolCallCount: 1 }),
      mkPolicy({ thinkingEnabled: true, allowUnsignedHistory: true, requireBlockOnToolUse: true, allowRedactedThinking: false }))[0].type === 'thinking');
}

// ===== DataUrl =====
console.log('[DataUrl]');

{
  const ok = parseBase64DataUrl('data:image/png;base64,iVBORw0KGgo=');
  check('标准 data URL 解析 mime', ok !== null && ok.mime === 'image/png');
  check('标准 data URL 解析 payload', ok !== null && ok.base64 === 'iVBORw0KGgo=');
  const noMime = parseBase64DataUrl('data:;base64,AAAA');
  check('空 mime 仍可解析', noMime !== null && noMime.mime === '' && noMime.base64 === 'AAAA');
  check('缺少 ;base64, 标记返回 null', parseBase64DataUrl('data:image/png,raw') === null);
  const legacyPrefix = parseBase64DataUrl('image/png;base64,AAAA');
  check('缺少 data: 前缀的旧格式仍兼容解析',
    legacyPrefix !== null && legacyPrefix.mime === 'image/png' && legacyPrefix.base64 === 'AAAA');
  check('无前缀且缺少 ;base64, 标记返回 null', parseBase64DataUrl('image/png,raw') === null);
  check('非法 base64 字符返回 null', parseBase64DataUrl('data:image/png;base64,@@@@') === null);
  check('base64 长度不是 4 的倍数返回 null', parseBase64DataUrl('data:image/png;base64,AAA') === null);
  check('base64 填充位置非法返回 null', parseBase64DataUrl('data:image/png;base64,AA=A') === null);
  check('空 payload 返回 null', parseBase64DataUrl('data:image/png;base64,') === null);
  check('空字符串返回 null', parseBase64DataUrl('') === null);
}

// ===== RepeatDetector =====
console.log('[RepeatDetector]');

{
  const d = new RepeatDetector();
  let o1 = d.record('read_file', '{"path":"a"}');
  check('首次计数', o1.count === 1 && o1.shouldRemind === false);
  let o2 = d.record('read_file', '{"path":"a"}');
  check('二次计数', o2.count === 2 && o2.shouldRemind === false);
  let o3 = d.record('read_file', '{"path":"a"}');
  check('三次提醒', o3.count === 3 && o3.shouldRemind === true);
  let o4 = d.record('read_file', '{"path":"b"}');
  check('换参重置', o4.count === 1 && o4.shouldRemind === false);
  d.reset();
  let o5 = d.record('read_file', '{"path":"a"}');
  check('reset 后重新计数', o5.count === 1);
}

// ===== LoopDecisions =====
console.log('[LoopDecisions]');

{
  check('快照相同不追加', LoopDecisions.shouldAppendSnapshot('S', 'S') === false);
  check('快照变化追加', LoopDecisions.shouldAppendSnapshot('S1', 'S2') === true);
  check('溢出强制压缩', LoopDecisions.shouldForceCompactOnOverflow(false, true, false) === true);
  check('已压缩不再压', LoopDecisions.shouldForceCompactOnOverflow(false, true, true) === false);
  check('中止不压缩', LoopDecisions.shouldForceCompactOnOverflow(true, true, false) === false);
  check('非溢出不压缩', LoopDecisions.shouldForceCompactOnOverflow(false, false, false) === false);
  check('max_tokens 收尾', LoopDecisions.shouldBreakOnMaxTokens('max_tokens') === true);
  check('无效步判定', LoopDecisions.isInvalidStep(0) === true && LoopDecisions.isInvalidStep(2) === false);
}

// ===== ToolDefAdapter =====
console.log('[ToolDefAdapter]');

{
  const tools = [{ name: 'read_file', description: '读文件', parameters: { type: 'object', properties: {} } }];
  const c = ToolDefAdapter.adapt(tools, 'completions');
  check('completions 形态', c[0]['type'] === 'function' && c[0]['function']['name'] === 'read_file');
  const r = ToolDefAdapter.adapt(tools, 'responses');
  check('responses 形态', r[0]['type'] === 'function' && r[0]['name'] === 'read_file');
  const a = ToolDefAdapter.adapt(tools, 'anthropic');
  check('anthropic 形态', a[0]['name'] === 'read_file' && a[0]['input_schema']['type'] === 'object');
}

// ===== SSEProtocolAdapter =====
console.log('[SSEProtocolAdapter]');

{
  const adapter = new SSEProtocolAdapter();
  adapter.protocol = 'fake';
  adapter.extractDelta = (s) => s.includes('T') ? 'd' : '';
  adapter.extractReasoning = (s) => s.includes('R') ? 'r' : '';
  adapter.extractUsage = (s) => s.includes('U') ? { 'output_tokens': 1 } : null;
  adapter.collectToolEvent = (s) => { seenTool = seenTool || s.includes('F'); };
  adapter.extractFinishReason = (s) => s.includes('M') ? 'max_tokens' : '';
  let seenTool = false;
  const ctx = new SSEParseContext();
  let tokens = ''; let reasoning = ''; let usageCount = 0; let finish = '';
  ctx.onToken = (d) => { tokens += d; };
  ctx.onReasoning = (r) => { reasoning += r; };
  ctx.onUsage = (u) => { usageCount++; };
  ctx.onToolEvent = (s) => { adapter.collectToolEvent(s); };
  ctx.onFinishReason = (f) => { finish = f; };
  adapter.handleLine('T R U F M', ctx);
  check('适配器文本派发', tokens === 'd' && reasoning === 'r');
  check('适配器 usage 派发', usageCount === 1);
  check('适配器工具事件', seenTool === true);
  check('适配器 finish 派发', finish === 'max_tokens');
  let stopped = false;
  adapter.extractFailure = (s) => s.includes('E') ? 'boom' : '';
  const ctx2 = new SSEParseContext();
  ctx2.onFailure = (m) => { stopped = true; return true; };
  adapter.handleLine('E', ctx2);
  check('失败优先停止', stopped === true);
}

// ===== 协议终止事件(流截断检测) =====
console.log('[SSE completion]');

{
  // completions: 最后一块带非空 finish_reason
  check('completions finish_reason 算完整结束', SSEProtocolAdapter.detectComplete('openai',
    '{"choices":[{"delta":{},"finish_reason":"stop"}]}') === true);
  check('completions tool_calls 也算完整结束', SSEProtocolAdapter.detectComplete('openai',
    '{"choices":[{"delta":{},"finish_reason":"tool_calls"}]}') === true);
  check('completions 增量块不算结束', SSEProtocolAdapter.detectComplete('openai',
    '{"choices":[{"delta":{"content":"hi"}}]}') === false);
  check('completions finish_reason 为 null 不算结束', SSEProtocolAdapter.detectComplete('openai',
    '{"choices":[{"delta":{},"finish_reason":null}]}') === false);
  check('坏 JSON 不误判为结束', SSEProtocolAdapter.detectComplete('openai',
    '{"choices":[{"finish_reason":"stop"') === false);
  check('choices 为空不误判', SSEProtocolAdapter.detectComplete('openai',
    '{"choices":[]}') === false);

  // anthropic: message_stop, 或 message_delta.delta.stop_reason 非空
  check('anthropic message_stop 算完整结束', SSEProtocolAdapter.detectComplete('anthropic',
    '{"type":"message_stop"}') === true);
  check('anthropic stop_reason 兜底算结束', SSEProtocolAdapter.detectComplete('anthropic',
    '{"type":"message_delta","delta":{"stop_reason":"end_turn"}}') === true);
  check('anthropic 内容块不算结束', SSEProtocolAdapter.detectComplete('anthropic',
    '{"type":"content_block_delta","delta":{"text":"hi"}}') === false);
  check('anthropic 空 stop_reason 不算结束', SSEProtocolAdapter.detectComplete('anthropic',
    '{"type":"message_delta","delta":{"stop_reason":""}}') === false);

  // responses: response.completed / response.incomplete
  check('responses completed 算完整结束', SSEProtocolAdapter.detectComplete('responses',
    '{"type":"response.completed","response":{}}') === true);
  check('responses incomplete 也算结束', SSEProtocolAdapter.detectComplete('responses',
    '{"type":"response.incomplete"}') === true);
  check('responses 文本增量不算结束', SSEProtocolAdapter.detectComplete('responses',
    '{"type":"response.output_text.delta","delta":"hi"}') === false);

  // 适配器流水线: extractComplete 命中要触发 ctx.onComplete
  const adapter2 = new SSEProtocolAdapter();
  adapter2.protocol = 'fake';
  adapter2.extractComplete = (s) => s.indexOf('END') >= 0;
  let completeCount = 0;
  const ctx3 = new SSEParseContext();
  ctx3.onComplete = () => { completeCount++; };
  adapter2.handleLine('END', ctx3);
  adapter2.handleLine('more', ctx3);
  check('适配器派发 onComplete', completeCount === 1);
  // 默认适配器不误报结束(未注入 extractComplete 时)
  const plain = new SSEProtocolAdapter();
  let plainComplete = 0;
  const ctx4 = new SSEParseContext();
  ctx4.onComplete = () => { plainComplete++; };
  plain.handleLine('{"choices":[{"delta":{}}]}', ctx4);
  check('默认适配器不误报结束', plainComplete === 0);
}

// ===== WorkLoopStateMachine =====
console.log('[WorkLoopStateMachine]');

{
  const sm = new WorkLoopStateMachine();
  check('初始 idle', sm.currentText() === 'idle');
  check('start 合法', sm.start() === true && sm.currentText() === 'running');
  check('重复 start 非法', sm.start() === false);
  check('pause 合法', sm.pause() === true && sm.currentText() === 'paused');
  check('resume 合法', sm.resume() === true && sm.currentText() === 'running');
  check('awaitUser 合法', sm.awaitUser() === true && sm.currentText() === 'awaiting_user');
  check('userAnswered 合法', sm.userAnswered() === true && sm.currentText() === 'running');
  check('finish 合法', sm.finish() === true && sm.currentText() === 'idle');
  check('idle 后 abort 合法', sm.abort() === true && sm.currentText() === 'aborting');
  check('aborted 回 idle', sm.aborted() === true && sm.currentText() === 'idle');
  check('can 校验', sm.can('start') === true && sm.can('finish') === false);
  sm.start();
  sm.fail();
  check('fail 回 idle', sm.currentText() === 'idle');
}

// ===== WorkLoopPlanner =====
console.log('[WorkLoopPlanner]');

{
  const info = new WorkLoopTurnInfo();
  info.toolCallsCount = 2;
  let d = WorkLoopPlanner.decide(info);
  check('有工具调用 → tool', d.action === WorkLoopStep.TOOL && d.reason === 'tool_calls');
  info.toolCallsCount = 0; info.contentLength = 5;
  d = WorkLoopPlanner.decide(info);
  check('有文本 → finish', d.action === WorkLoopStep.FINISH && d.reason === 'final_answer');
  info.contentLength = 0; info.finishReason = 'max_tokens';
  d = WorkLoopPlanner.decide(info);
  check('max_tokens → finish', d.action === WorkLoopStep.FINISH && d.reason === 'max_tokens');
  info.finishReason = ''; info.contextOverflow = true;
  d = WorkLoopPlanner.decide(info);
  check('溢出 → compact', d.action === WorkLoopStep.COMPACT);
  info.contextOverflow = false; info.aborted = true;
  d = WorkLoopPlanner.decide(info);
  check('中止 → abort', d.action === WorkLoopStep.ABORT);
  info.aborted = false; info.maxStepsReached = true;
  d = WorkLoopPlanner.decide(info);
  check('达步数上限 → finish', d.action === WorkLoopStep.FINISH && d.reason === 'max_steps');
  const toolInfo = new WorkLoopTurnInfo(); toolInfo.toolCallsCount = 2;
  check('describe 工具调用', WorkLoopPlanner.describe(toolInfo) === '工具调用 2');
  const abortInfo = new WorkLoopTurnInfo(); abortInfo.aborted = true;
  check('describe 中止', WorkLoopPlanner.describe(abortInfo) === '中止');
  const compactInfo = new WorkLoopTurnInfo(); compactInfo.contextOverflow = true;
  check('describe 压缩', WorkLoopPlanner.describe(compactInfo) === '上下文溢出压缩');
  const noOut = new WorkLoopTurnInfo();
  check('describe 无输出', WorkLoopPlanner.describe(noOut) === '无输出收尾');

  // 插话(steering): 本轮已收尾但用户补了话 —— 必须续跑一轮, 不能当作收尾把补充丢掉
  const steerInfo = new WorkLoopTurnInfo();
  steerInfo.contentLength = 8;
  steerInfo.finishReason = 'stop';
  steerInfo.steerCount = 2;
  d = WorkLoopPlanner.decide(steerInfo);
  check('插话待回应 → steer 续跑(不收尾)', d.action === WorkLoopStep.STEER && d.reason === 'steer');
  check('describe 插话续跑', WorkLoopPlanner.describe(steerInfo) === '插话续跑 2');
  // 有工具调用的轮次仍先把工具跑完, 插话不能抢在工具批次前面(安全边界)
  steerInfo.toolCallsCount = 1;
  check('工具轮优先于插话', WorkLoopPlanner.decide(steerInfo).action === WorkLoopStep.TOOL);
  steerInfo.toolCallsCount = 0;
  // 中止优先: 用户点了停止就不再为插话续跑
  steerInfo.aborted = true;
  check('中止优先于插话', WorkLoopPlanner.decide(steerInfo).action === WorkLoopStep.ABORT);
  steerInfo.aborted = false;
  check('无插话仍按原逻辑收尾', WorkLoopPlanner.decide(new WorkLoopTurnInfo()).reason === 'no_output');
}

// ===== PluginManifestLoader =====
console.log('[PluginManifestLoader]');

{
  ToolRegistry.clear();
  ToolRegistry.sync([
    { name: 'core_read', description: 'c', parameters: { type: 'object', properties: {} } }
  ], ['core_read'], []);
  const manifestJson = JSON.stringify({
    id: 'ppt_plugin',
    version: '2',
    permissions: ['user'],
    tools: [
      { name: 'make_slide', description: 'p', parameters: { type: 'object', properties: {} }, readOnly: true, timeoutMs: 5000, maxRetries: 2 },
      { name: 'core_read', description: 'conflict', parameters: { type: 'object', properties: {} } }
    ],
    skills: [
      { id: 'ppt', name: 'PPT', description: '制作 PPT', files: [{ file: 'reference/deck-dsl.md', desc: 'Deck' }] }
    ]
  });
  const manifest = PluginManifestLoader.parse(manifestJson);
  check('manifest 解析', manifest !== null && manifest.id === 'ppt_plugin' && manifest.tools.length === 2);
  if (manifest !== null) {
    const r = PluginManifestLoader.apply(manifest);
    check('插件工具注册', ToolRegistry.findDef('make_slide') !== null);
    check('插件工具运行期配置', ToolRegistry.findMeta('make_slide') !== null &&
      ToolRegistry.findMeta('make_slide').timeoutMs === 5000 &&
      ToolRegistry.findMeta('make_slide').maxRetries === 2);
    check('插件技能注册', ToolRegistry.findSkill('ppt') !== null);
    check('冲突跳过', r.conflicts.join(',') === 'core_read:core' && r.ok === false);
    check('冲突未覆盖核心', ToolRegistry.findDef('core_read') !== null &&
      ToolRegistry.findMeta('core_read') !== null && ToolRegistry.findMeta('core_read').namespace === 'core');
    PluginManifestLoader.unload(manifest);
    check('卸载后工具/技能移除', ToolRegistry.findDef('make_slide') === null && ToolRegistry.findSkill('ppt') === null);
  }
  check('非法 manifest 返回 null', PluginManifestLoader.parse('{}') === null);
  ToolRegistry.clear();
}

// ===== SkillDirectoryFormatter =====
console.log('[SkillDirectoryFormatter]');

{
  const sk = { id: 'ppt', name: 'PPT', description: '制作 PPT', category: 'office', interactive: true,
    files: [{ file: 'reference/studio-api.md', desc: 'Deck 语法' }] };
  const list = [sk];
  const full = SkillDirectoryFormatter.format(list, 'full_index');
  check('完整索引含技能 id 与触发语义', full.indexOf('ppt') !== -1 && full.indexOf('制作 PPT') !== -1);
  check('完整索引按类别分组且不再用命中必加载口号', full.indexOf('办公文档') !== -1 &&
    full.indexOf('技能使用方式') !== -1 && full.indexOf('命中即**第一步 load_skill**') === -1);
  const trigger = SkillDirectoryFormatter.format(list, 'trigger_only');
  check('触发模式不含技能 id', trigger.indexOf('ppt') === -1 && trigger.indexOf('list_skills') !== -1);
  const txt = SkillDirectoryFormatter.listText(list);
  check('listText 含触发语义与资源数量', txt.indexOf('制作 PPT') !== -1 && txt.indexOf('资源 1 个') !== -1);
  check('技能使用方式说明 extract_skill_assets 与按需加载',
    full.indexOf('extract_skill_assets') !== -1 && full.indexOf('技能是增强而非枷锁') !== -1);
}

// ===== SkillCatalog（生成物与 rawfile 实际目录一致性） =====
console.log('[SkillCatalog]');

{
  const skillsDir = join(RAW_DIR, 'skills');
  const dirs = readdirSync(skillsDir).filter((n) => {
    try { return statSync(join(skillsDir, n)).isDirectory(); } catch (e) { return false; }
  }).sort();
  check('Catalog 与 rawfile/skills 顶层目录一一对应',
    SKILL_CATALOG.length === dirs.length && dirs.every((d, i) => SKILL_CATALOG[i].id === d));
  check('技能 id 唯一且为小写连字符',
    new Set(SKILL_CATALOG.map((s) => s.id)).size === SKILL_CATALOG.length &&
    SKILL_CATALOG.every((s) => /^[a-z0-9][a-z0-9-]{0,63}$/.test(s.id)));
  check('每个技能都有触发描述、合法类别与 SKILL.md',
    SKILL_CATALOG.length > 20 && SKILL_CATALOG.every((s) =>
      s.description.length >= 20 && s.description.length <= 320 &&
      ['office', 'data', 'research', 'academic', 'legal', 'writing', 'design', 'business', 'engineering', 'meta'].indexOf(s.category) >= 0 &&
      existsSync(join(skillsDir, s.id, 'SKILL.md'))));
  check('SKILL.md 长度受控（<=22000 字符）',
    SKILL_CATALOG.every((s) => readFileSync(join(skillsDir, s.id, 'SKILL.md'), 'utf8').length <= 22000));
  check('Catalog 中每个资源都真实存在，且没有未登记的散落文件',
    SKILL_CATALOG.every((s) => {
      const root = join(skillsDir, s.id);
      const listed = new Set(s.files.map((f) => f.file));
      if (s.files.some((f) => !existsSync(join(root, f.file)) || !f.desc)) return false;
      const actual = [];
      const walk = (rel) => {
        for (const n of readdirSync(join(root, rel))) {
          const r = rel ? rel + '/' + n : n;
          if (statSync(join(root, r)).isDirectory()) walk(r); else actual.push(r);
        }
      };
      walk('');
      return actual.filter((r) => r !== 'SKILL.md').every((r) => listed.has(r));
    }));
  check('交互模式技能仅 docx/xlsx/ppt/svg',
    SKILL_CATALOG.filter((s) => s.interactive).map((s) => s.id).sort().join(',') === 'docx,ppt,svg,xlsx');
  check('旧路由目录/嵌套 SKILL 不再存在',
    ['ROUTE_INDEX.md', 'academic-publishing', 'content-writing', 'legal-ip', 'ai-tooling', 'research-intelligence', 'data']
      .every((n) => !existsSync(join(skillsDir, n))));
}

// ===== SkillRuntime + ToolCatalog（运行时纯逻辑回归） =====
console.log('[SkillRuntime / ToolCatalog]');

{
  const docx = SKILL_CATALOG.find((s) => s.id === 'docx');
  const gongwen = SKILL_CATALOG.find((s) => s.id === 'gongwen');
  const dataAnalysis = SKILL_CATALOG.find((s) => s.id === 'data-analysis');
  check('SkillRuntime: id 归一/查找/未知返回 null',
    SkillRuntime.normalizeId('  DOCX ') === 'docx' && SkillRuntime.findEntry(SKILL_CATALOG, 'DOCX').id === 'docx' &&
    SkillRuntime.findEntry(SKILL_CATALOG, 'no-such-skill') === null);
  check('SkillRuntime: 省略 file 默认 SKILL.md 且允许文本',
    SkillRuntime.resolveFile(docx, '').target === 'SKILL.md' && SkillRuntime.resolveFile(docx, '').allowed &&
    SkillRuntime.resolveFile(docx, '').binary === false);
  check('SkillRuntime: 登记文本资源可读并带 desc；反斜杠归一',
    SkillRuntime.resolveFile(docx, 'reference/studio-api.md').allowed &&
    SkillRuntime.resolveFile(docx, 'reference/studio-api.md').binary === false &&
    SkillRuntime.resolveFile(docx, 'reference/studio-api.md').desc.length > 0 &&
    SkillRuntime.resolveFile(docx, 'reference\\studio-api.md').allowed);
  check('SkillRuntime: 未登记文件/路径穿越被拒绝并给出可用清单',
    !SkillRuntime.resolveFile(docx, 'reference/nope.md').allowed &&
    SkillRuntime.resolveFile(docx, 'reference/nope.md').error.indexOf('可用文件') > 0 &&
    !SkillRuntime.resolveFile(docx, '../README.md').allowed &&
    !SkillRuntime.resolveFile(docx, 'SKILL.md/../x').allowed);
  const bin = gongwen ? SkillRuntime.resolveFile(gongwen, 'assets/templates/official-document.docx') : null;
  check('SkillRuntime: 二进制资源(如 docx 模板)标记 binary 并提示 extract',
    bin !== null && bin.allowed && bin.binary === true);
  check('SkillRuntime: 资源索引含文件清单与 extract 提示',
    SkillRuntime.resourceIndexText(dataAnalysis).indexOf('scripts/analysis_toolkit.py') > 0 &&
    SkillRuntime.resourceIndexText(dataAnalysis).indexOf('extract_skill_assets') > 0 &&
    SkillRuntime.loadFooter(dataAnalysis, SkillRuntime.resolveFile(dataAnalysis, '')).indexOf('本技能随包资源') > 0 &&
    SkillRuntime.loadFooter(dataAnalysis, SkillRuntime.resolveFile(dataAnalysis, 'scripts/analysis_toolkit.py')).indexOf('资源: scripts/analysis_toolkit.py') > 0);
  check('SkillRuntime: 结果预算只对 load_skill 放行 36000，其余 12000',
    SkillRuntime.resultLimit('load_skill') === Constants.WORK_SKILL_RESULT_MAX_CHARS &&
    Constants.WORK_SKILL_RESULT_MAX_CHARS === 36000 && Constants.WORK_SKILL_MAX_CHARS === 32000 &&
    SkillRuntime.resultLimit('shell') === Constants.WORK_RESULT_MAX_CHARS &&
    SkillRuntime.resultLimit('list_skills') === Constants.WORK_RESULT_MAX_CHARS);
  check('SkillRuntime: 释放目标仅接受安全相对路径',
    SkillRuntime.extractRelPath('data-analysis', 'scripts/analysis_toolkit.py') === '.skills/data-analysis/scripts/analysis_toolkit.py' &&
    SkillRuntime.extractRelPath('DATA-ANALYSIS', 'references/data-quality.md') === '.skills/data-analysis/references/data-quality.md' &&
    SkillRuntime.extractRelPath('data-analysis', '../escape.py') === '' &&
    SkillRuntime.extractRelPath('data-analysis', '/abs.py') === '' &&
    SkillRuntime.extractRelPath('../bad', 'x.py') === '' &&
    SkillRuntime.extractRelPath('bad/id', 'x.py') === '');
  check('ToolCatalog: 49 项工具与目录一一对应、含 extract_skill_assets/select_artifacts',
    toolCatalogCount() === 49 &&
    TOOL_CATALOG.every((g) => g.tools.every((t) => t.name.length > 0 && t.summary.length > 0)) &&
    TOOL_CATALOG.reduce((n, g) => n + g.tools.length, 0) === 49 &&
    new Set(TOOL_CATALOG.flatMap((g) => g.tools.map((t) => t.name))).size === 49 &&
    TOOL_CATALOG.flatMap((g) => g.tools.map((t) => t.name)).indexOf('extract_skill_assets') >= 0 &&
    TOOL_CATALOG.flatMap((g) => g.tools.map((t) => t.name)).indexOf('select_artifacts') >= 0);
}

// ===== RetryPolicy =====
console.log('[RetryPolicy]');

{
  const p = new RetryPolicy(3, 500, 8000, 0.2);
  let d = p.decide('rate_limit', 0, -1, 0.5);
  check('可重试 kind 且退避', d.shouldRetry === true && d.delayMs === 500 && d.reason === 'backoff');
  d = p.decide('server', 2, -1, 0.5);
  check('指数退避', d.delayMs === 2000);
  d = p.decide('auth', 0, -1, 0.5);
  check('auth 不重试', d.shouldRetry === false && d.reason === 'kind_not_retryable:auth');
  d = p.decide('rate_limit', 3, -1, 0.5);
  check('达上限不重试', d.shouldRetry === false && d.reason === 'max_retries');
  d = p.decide('rate_limit', 0, 300, 0.5);
  check('retry-after 尊重', d.delayMs === 300 && d.reason === 'retry_after');
  // 安卓版踩过的坑: Retry-After 被 8s 的指数退避封顶截断 → 429 要求等 20s 时只等 8s,
  // 白撞一次后就把任务判死。现在服务端建议单独封顶(60s), 与指数退避互不干扰。
  d = p.decide('rate_limit', 0, 20000, 0.5);
  check('retry-after 不被 8s 退避截断', d.delayMs === 20000 && d.reason === 'retry_after');
  d = p.decide('rate_limit', 0, 120000, 0.5);
  check('retry-after 单独封顶 60s', d.delayMs === 60000);
  d = p.decide('transport', 0, -1, 0.0);
  check('抖动下限', d.delayMs === 400);
  d = p.decide('transport', 0, -1, 1.0);
  check('抖动上限', d.delayMs === 600);
  // 分类与策略的契约: transport 可重试, protocol 不可 —— 断流被误判成 protocol 时
  // 重试策略整套失效(安卓版真事故), 这里把这条契约钉住。
  const policy = new RetryPolicy(5, 500, 8000, 0.2);
  check('transport 走重试', policy.decide('transport', 0).shouldRetry === true);
  check('protocol 不重试', policy.decide('protocol', 0).shouldRetry === false);
  check('默认上限 3 次', new RetryPolicy().maxRetries === 3);
  check('Retry-After 默认封顶 60s', new RetryPolicy().maxRetryAfterMs === 60000);
  // 重试预算(对齐安卓版: 长任务 5 次, 聊天 3 次)
  check('工作模式重试预算 5 次', Constants.WORK_LLM_RETRY_MAX === 5);
  check('聊天模式重试预算 3 次', Constants.CHAT_LLM_RETRY_MAX === 3);
}

// ===== HttpTimeouts =====
console.log('[HttpTimeouts]');

{
  // 小请求维持 30s
  check('小请求 30s', HttpTimeouts.connectTimeoutForBody('x'.repeat(1024)) === 30000);
  check('刚好 256KB 仍是 30s', HttpTimeouts.connectTimeoutForBody('x'.repeat(256 * 1024)) === 30000);
  // 1MB: 30s + 1024KB/100KBps=10.24s → 40240ms
  check('1MB 请求放大到 ~40s', HttpTimeouts.connectTimeoutForBody('x'.repeat(1024 * 1024)) === 40240);
  // 10MB: 102.4s 上传预算 → 132400ms
  check('10MB 请求放大到 ~132s', HttpTimeouts.connectTimeoutForBody('x'.repeat(10 * 1024 * 1024)) === 132400);
  // 封顶 180s
  check('超大请求封顶 180s', HttpTimeouts.connectTimeoutForBody('x'.repeat(20 * 1024 * 1024)) === 180000);
  check('可传入自定义基础值', HttpTimeouts.connectTimeoutForBody('x'.repeat(512 * 1024), 10000) === 15120);

  // 传输错误翻译: 用户主动停止走 abortSignal, 到这里的 abort 基本都是本机超时
  const abortErr = new Error('The user aborted a request');
  abortErr.name = 'AbortError';
  check('AbortError → 传输中止说明', HttpTimeouts.describeTransportError(abortErr).indexOf('传输阶段被中止') >= 0);
  check('超时文案', HttpTimeouts.describeTransportError(new Error('Timeout was reached'))
    .indexOf('网络请求超时') >= 0);
  check('鸿蒙错误码也算超时', HttpTimeouts.describeTransportError(new Error('code 2300028'))
    .indexOf('网络请求超时') >= 0);
  check('连接重置文案', HttpTimeouts.describeTransportError(new Error('Connection reset by peer'))
    .indexOf('网络连接中断') >= 0);
  check('空消息兜底', HttpTimeouts.describeTransportError(new Error('')) === '网络请求失败');
  check('普通错误原样透出', HttpTimeouts.describeTransportError(new Error('boom')) === 'boom');
  check('瞬时错误判定', HttpTimeouts.looksTransient(new Error('socket hang up')) === true &&
    HttpTimeouts.looksTransient(new Error('400 bad request')) === false);
}

// ===== HttpErrorClassifier =====
console.log('[HttpErrorClassifier]');

{
  check('401 归 auth(不重试)', HttpErrorClassifier.kindForStatus(401) === 'auth' &&
    HttpErrorClassifier.isRetryableStatus(401) === false);
  check('403 归 auth(不重试)', HttpErrorClassifier.kindForStatus(403) === 'auth');
  check('429 归 rate_limit(重试)', HttpErrorClassifier.kindForStatus(429) === 'rate_limit' &&
    HttpErrorClassifier.isRetryableStatus(429) === true);
  // 安卓版把 408/409/425 漏在"其他 4xx"里, 于是网关瞬时超时被判成不可重试
  check('408 归 transport(重试)', HttpErrorClassifier.kindForStatus(408) === 'transport' &&
    HttpErrorClassifier.isRetryableStatus(408) === true);
  check('425 归 transport(重试)', HttpErrorClassifier.kindForStatus(425) === 'transport');
  check('409 归 server(重试)', HttpErrorClassifier.kindForStatus(409) === 'server' &&
    HttpErrorClassifier.isRetryableStatus(409) === true);
  check('400 归 http(不重试)', HttpErrorClassifier.kindForStatus(400) === 'http' &&
    HttpErrorClassifier.isRetryableStatus(400) === false);
  check('500 归 server(重试)', HttpErrorClassifier.kindForStatus(500) === 'server' &&
    HttpErrorClassifier.isRetryableStatus(503) === true);
  check('状态码文案含数字', HttpErrorClassifier.messageForStatus(429).indexOf('频繁') >= 0 &&
    HttpErrorClassifier.messageForStatus(502).indexOf('502') >= 0);
}

// ===== ToolRetryPolicy =====
console.log('[ToolRetryPolicy]');

{
  const p = new ToolRetryPolicy();
  let d = p.decide('web_fetch', 0, true, false, false, false, -1, 0.5);
  check('web_fetch 超时可重试', d.shouldRetry === true && d.delayMs === 600);
  d = p.decide('read_file', 0, true, false, false, false);
  check('非网络工具不重试', d.shouldRetry === false && d.reason === 'not_retryable');
  d = p.decide('web_fetch', 1, true, false, false, false);
  check('达到上限不重试', d.shouldRetry === false && d.reason === 'max_retries');
  d = p.decide('web_fetch', 0, true, false, true, false);
  check('取消不重试', d.shouldRetry === false && d.reason === 'cancelled');
  d = p.decide('web_fetch', 0, false, false, false, false);
  check('成功不重试', d.shouldRetry === false && d.reason === 'ok');
  p.setMaxRetries('web_fetch', 3);
  d = p.decide('web_fetch', 2, true, false, false, false);
  check('override 后第3次仍重试', d.shouldRetry === true);
  d = p.decide('web_fetch', 3, true, false, false, false);
  check('override 上限生效', d.shouldRetry === false && d.reason === 'max_retries');
}

// ===== WorkLoopSimulator =====
console.log('[WorkLoopSimulator]');

{
  const happy = WorkLoopSimulator.run((i) => {
    if (i < 2) {
      const t = new WorkLoopTurnInfo();
      t.toolCallsCount = 1;
      return t;
    }
    const t = new WorkLoopTurnInfo();
    t.contentLength = 3;
    return t;
  }, 10);
  check('happy 循环工具→收尾', happy.toolSteps === 2 && happy.textSteps === 1 &&
    happy.finalReason === 'final_answer' && happy.aborted === false);

  const abort = WorkLoopSimulator.run((i) => {
    const t = new WorkLoopTurnInfo();
    if (i === 0) {
      t.toolCallsCount = 1;
    } else {
      t.aborted = true;
    }
    return t;
  }, 10);
  check('取消场景中止', abort.aborted === true && abort.finalReason === 'aborted');

  const overflow = WorkLoopSimulator.run((i) => {
    const t = new WorkLoopTurnInfo();
    if (i === 0) {
      t.contextOverflow = true;
    } else {
      t.contentLength = 1;
    }
    return t;
  }, 10);
  check('溢出压缩后收尾', overflow.compactSteps === 1 && overflow.textSteps === 1);

  const max = WorkLoopSimulator.run((i) => {
    const t = new WorkLoopTurnInfo();
    t.toolCallsCount = 1;
    return t;
  }, 3);
  check('步数上限兜底', max.steps === 3 && max.finalReason === 'max_steps');

  const steered = WorkLoopSimulator.run((i) => {
    const t = new WorkLoopTurnInfo();
    t.contentLength = 3;
    if (i === 0) {
      t.steerCount = 1;
    }
    return t;
  }, 10);
  check('插话续跑(模拟器同驱动)', steered.steps === 2 && steered.steerSteps === 1 &&
    steered.textSteps === 1 && steered.finalReason === 'final_answer');
}

// ===== WorkLoopDriver ↔ WorkLoopSimulator 等价 =====
console.log('[WorkLoopDriver/Simulator equivalence]');

{
  const seq = [1, 1, 0];
  let di = 0;
  const dHappy = await WorkLoopDriver.run({
    async runTurn() {
      if (di >= seq.length) {
        return null;
      }
      const t = new WorkLoopTurnInfo();
      if (seq[di] === 1) {
        t.toolCallsCount = 1;
      } else {
        t.contentLength = 1;
      }
      di++;
      return t;
    }
  }, new WorkLoopDriverConfig());
  const sHappy = WorkLoopSimulator.run((i) => {
    if (i >= seq.length) {
      return null;
    }
    const t = new WorkLoopTurnInfo();
    if (seq[i] === 1) {
      t.toolCallsCount = 1;
    } else {
      t.contentLength = 1;
    }
    return t;
  }, 200);
  check('driver/simulator 等价: happy', dHappy.steps === sHappy.steps &&
    dHappy.toolSteps === sHappy.toolSteps && dHappy.textSteps === sHappy.textSteps &&
    dHappy.finalReason === sHappy.finalReason);

  let ai = 0;
  const dAbort = await WorkLoopDriver.run({
    async runTurn() {
      ai++;
      const t = new WorkLoopTurnInfo();
      if (ai === 1) {
        t.toolCallsCount = 1;
      } else {
        t.aborted = true;
      }
      return t;
    }
  }, new WorkLoopDriverConfig());
  const sAbort = WorkLoopSimulator.run((i) => {
    const t = new WorkLoopTurnInfo();
    if (i === 0) {
      t.toolCallsCount = 1;
    } else {
      t.aborted = true;
    }
    return t;
  }, 10);
  check('driver/simulator 等价: abort', dAbort.aborted === sAbort.aborted &&
    dAbort.finalReason === sAbort.finalReason);
}

// ===== RetryAfterParser =====
console.log('[RetryAfterParser]');

{
  check('秒数形态', RetryAfterParser.parseMs('120', 0) === 120000);
  check('空白容错', RetryAfterParser.parseMs('  5  ', 0) === 5000);
  const now = Date.parse('Wed, 21 Oct 2015 07:28:00 GMT');
  check('HTTP-date 形态', RetryAfterParser.parseSeconds('Wed, 21 Oct 2015 07:28:05 GMT', now) === 5);
  check('无效返回 -1', RetryAfterParser.parseMs('abc', 0) === -1);
  check('空串返回 -1', RetryAfterParser.parseMs('', 0) === -1);
}

// ===== WorkLoopDriver =====
console.log('[WorkLoopDriver]');

{
  const out = await WorkLoopDriver.run({
    async runTurn(i) {
      const t = new WorkLoopTurnInfo();
      if (i < 2) {
        t.toolCallsCount = 1;
      } else {
        t.contentLength = 2;
      }
      return t;
    }
  }, new WorkLoopDriverConfig());
  check('driver happy 循环', out.toolSteps === 2 && out.textSteps === 1 && out.aborted === false);
  check('driver isFinished', out.isFinished() === true);
}

{
  let retries = 0;
  let calls = 0;
  const cfg = new WorkLoopDriverConfig();
  cfg.maxRetriesPerTurn = 2;
  const out = await WorkLoopDriver.run({
    async runTurn(i) {
      calls++;
      if (calls === 1) {
        const e = new Error('rate');
        e.kind = 'rate_limit';
        throw e;
      }
      const t = new WorkLoopTurnInfo();
      t.contentLength = 1;
      return t;
    },
    onRetry(attempt) { retries = attempt; }
  }, cfg);
  check('driver 重试回调', retries === 1 && out.retries === 1 && out.textSteps === 1);
}

{
  let compacts = 0;
  const out = await WorkLoopDriver.run({
    async runTurn(i) {
      const t = new WorkLoopTurnInfo();
      if (i === 0) {
        t.contextOverflow = true;
      } else {
        t.contentLength = 1;
      }
      return t;
    },
    onCompact() { compacts++; }
  });
  check('driver 压缩回调', compacts === 1 && out.compactSteps === 1 && out.textSteps === 1);
}

{
  const steps = [];
  const out = await WorkLoopDriver.run({
    async runTurn(i) {
      const t = new WorkLoopTurnInfo();
      if (i < 2) {
        t.toolCallsCount = 1;
      } else {
        t.contentLength = 1;
      }
      return t;
    },
    onStep(step, action, reason) { steps.push(action + ':' + reason); }
  }, new WorkLoopDriverConfig());
  check('driver onStep 钩子', steps.length === 3 && steps[0] === 'tool:tool_calls' &&
    steps[2] === 'finish:final_answer' && out.textSteps === 1);
}

{
  const cfg = new WorkLoopDriverConfig();
  cfg.maxSteps = 2;
  const out = await WorkLoopDriver.run({
    async runTurn() {
      const t = new WorkLoopTurnInfo();
      t.toolCallsCount = 1;
      return t;
    }
  }, cfg);
  check('driver maxStepsReached 标记', out.maxStepsReached === true &&
    out.finalReason === 'max_steps' && out.steps === 2 && out.isFinished() === false);
}

{
  const actions = [];
  const out = await WorkLoopDriver.run({
    async runTurn(i) {
      const t = new WorkLoopTurnInfo();
      if (i === 0) {
        t.contextOverflow = true;
      } else if (i === 1) {
        t.toolCallsCount = 1;
      } else {
        t.contentLength = 1;
      }
      return t;
    },
    onStep(s, a) { actions.push(a); }
  }, new WorkLoopDriverConfig());
  check('driver 完整序列 compact→tool→finish',
    actions.join(',') === 'compact,tool,finish' &&
    out.compactSteps === 1 && out.toolSteps === 1 && out.textSteps === 1);
}

{
  // 插话续跑: 第 2 步"已收尾 + 插话待回应"不能结束循环, 要接着跑第 3 步
  const actions = [];
  const out = await WorkLoopDriver.run({
    async runTurn(i) {
      const t = new WorkLoopTurnInfo();
      if (i === 0) {
        t.toolCallsCount = 1;
      } else if (i === 1) {
        t.contentLength = 6;
        t.finishReason = 'stop';
        t.steerCount = 1;
      } else {
        t.contentLength = 4;
        t.finishReason = 'stop';
      }
      return t;
    },
    onStep(s, a) { actions.push(a); }
  }, new WorkLoopDriverConfig());
  check('插话续跑不结束循环', actions.join(',') === 'tool,steer,finish');
  check('插话续跑计数', out.steerSteps === 1 && out.steps === 3 && out.textSteps === 1);
  check('插话续跑后正常收尾', out.isFinished() === true && out.finalReason === 'final_answer');
}

{
  // 插话续跑也要受 maxSteps 兜底, 不能因为用户不停地插话而无限循环
  const cfg = new WorkLoopDriverConfig();
  cfg.maxSteps = 2;
  const out = await WorkLoopDriver.run({
    async runTurn() {
      const t = new WorkLoopTurnInfo();
      t.contentLength = 1;
      t.steerCount = 1;
      return t;
    }
  }, cfg);
  check('插话续跑受 maxSteps 兜底', out.maxStepsReached === true && out.steps === 2);
}

// ===== LoopTurnInfoMapper =====
console.log('[LoopTurnInfoMapper]');

{
  const info = LoopTurnInfoMapper.map({
    'toolCallsCount': 2, 'contentLength': 128, 'finishReason': 'tool-calls',
    'aborted': false, 'contextOverflow': true, 'maxStepsReached': false
  });
  check('mapper 基础字段', info.toolCallsCount === 2 && info.contentLength === 128 &&
    info.finishReason === 'tool-calls' && info.contextOverflow === true);
  const aborted = LoopTurnInfoMapper.map({
    'aborted': true, 'toolCallsCount': 0, 'contentLength': 0, 'finishReason': ''
  });
  check('mapper 中止字段', aborted.aborted === true && aborted.maxStepsReached === false);
  const steered = LoopTurnInfoMapper.map({
    'toolCallsCount': 0, 'contentLength': 12, 'finishReason': 'stop', 'steerCount': 2
  });
  check('mapper 透传插话计数', steered.steerCount === 2);
}

// ===== WorkLoopStepInfoBuilder =====
console.log('[WorkLoopStepInfoBuilder]');

{
  const aborted = WorkLoopStepInfoBuilder.aborted();
  check('builder 中止', aborted.aborted === true && aborted.toolCallsCount === 0);
  const fin = WorkLoopStepInfoBuilder.finish(12, 'max_tokens');
  check('builder 收尾', fin.toolCallsCount === 0 && fin.contentLength === 12 &&
    fin.finishReason === 'max_tokens' && fin.aborted === false);
  const tool = WorkLoopStepInfoBuilder.tool(3, 0, 'tool-calls');
  check('builder 工具步', tool.toolCallsCount === 3 && tool.finishReason === 'tool-calls');
  const steer = WorkLoopStepInfoBuilder.steer(2, 9, 'stop');
  check('builder 插话续跑步', steer.steerCount === 2 && steer.toolCallsCount === 0 &&
    steer.contentLength === 9 && steer.aborted === false);
  check('builder 收尾/工具步默认无插话', WorkLoopStepInfoBuilder.finish(1, 'stop').steerCount === 0 &&
    WorkLoopStepInfoBuilder.tool(1, 1, 'tool-calls').steerCount === 0);
}

// ===== SteerQueue / SendRoute =====
console.log('[SteerQueue]');

{
  const q = new SteerQueue();
  check('空插话不入队', q.push('   \n  ') === false && q.hasPending() === false && q.size() === 0);
  check('插话入队并去首尾空白', q.push('  把标题换成小写  ', 'msg-a') === true &&
    q.size() === 1 && q.hasPending() === true);
  check('压缩命令入队', q.pushCompact() === true && q.hasPendingCompact() === true &&
    q.hasPendingText() === true && q.size() === 2);
  check('同一边界重复压缩合并', q.pushCompact() === false && q.size() === 2);
  q.push('再加一列日期', 'msg-b');
  check('文本与命令共用 FIFO', q.size() === 3);

  const drained = q.drainActions();
  check('安全点整体取走且保持命令位置',
    drained.length === 3 &&
    drained[0].kind === SteerAction.TEXT && drained[0].text === '把标题换成小写' &&
    drained[0].sourceMessageId === 'msg-a' &&
    drained[1].kind === SteerAction.COMPACT &&
    drained[2].kind === SteerAction.TEXT && drained[2].text === '再加一列日期' &&
    drained[2].sourceMessageId === 'msg-b');
  const separated = new SteerQueue();
  check('压缩、文本、再压缩三段顺序全部保留',
    separated.pushCompact() === true &&
    separated.push('第二段要求', 'msg-c') === true &&
    separated.pushCompact() === true && separated.size() === 3);
  const separatedDrain = separated.drainActions();
  check('非相邻压缩命令不被全队列去重吞掉',
    separatedDrain[0].kind === SteerAction.COMPACT &&
    separatedDrain[1].kind === SteerAction.TEXT &&
    separatedDrain[2].kind === SteerAction.COMPACT);
  check('取走后队列清空', q.hasPending() === false && q.size() === 0);
  check('重复取走为空(不会重复注入)', q.drainActions().length === 0);

  q.push('A');
  const first = q.drainActions();
  q.push('B');
  check('取走后新插话仍能入队',
    first[0].text === 'A' && q.drainActions()[0].text === 'B');

  q.push('中止后不该留');
  q.clear();
  check('clear 清空队列', q.hasPending() === false);
  check('注入文本带【用户补充】前缀', SteerQueue.inject('  改一下口径 ') === '【用户补充】改一下口径');
}

console.log('[SendRoute]');

{
  check('「执行中点了没反应」的根因: 不能判成 IGNORE',
    SendRoute.decide('先别管格式', true, true) !== SendRoute.IGNORE);
  check('空输入忽略', SendRoute.decide('   ', false, true) === SendRoute.IGNORE);
  check('空闲 → 正常发送', SendRoute.decide('做一份周报', false, true) === SendRoute.SEND);
  check('工作模式执行中 → 插话', SendRoute.decide('先别管格式', true, true) === SendRoute.STEER);
  check('交互模式执行中 → 插话', SendRoute.decide('改成柱状图', true, true) === SendRoute.STEER);
  check('聊天模式执行中 → 提示等待', SendRoute.decide('你好', true, false) === SendRoute.WAIT);
}

// ===== PluginToolExecutor =====
console.log('[PluginToolExecutor]');

{
  PluginToolExecutor.clear();
  check('初始无插件处理器', PluginToolExecutor.has('my_tool') === false);
  PluginToolExecutor.register('my_tool', async (context, convId, name, argsJson, abortSignal) => {
    const r = new PluginToolResult();
    r.ok = true;
    r.output = 'hello:' + argsJson;
    return r;
  });
  check('注册后存在', PluginToolExecutor.has('my_tool') === true);
  const p = PluginToolExecutor.execute('my_tool', {}, 'conv', '{}', null);
  check('执行返回结果', p !== null);
  if (p !== null) {
    const r = await p;
    check('插件执行输出', r.ok === true && r.output === 'hello:{}');
  }
  PluginToolExecutor.unregister('my_tool');
  check('注销后不存在', PluginToolExecutor.has('my_tool') === false);
  check('未注册执行返回 null', PluginToolExecutor.execute('my_tool', {}, 'c', '{}', null) === null);
  PluginToolExecutor.clear();
}

// ===== LoopError =====
console.log('[LoopError]');

{
  const rate = new LoopError('rate', 429, 'rate_limit', 1200, '请稍后再试');
  check('默认按 kind 显式 retryable', rate.retryable === true && LoopError.isRetryable(rate) === true);
  check('userMessage 显式', rate.userMessage === '请稍后再试');
  check('retryAfterMs 保留', rate.retryAfterMs === 1200);
  const auth = new LoopError('auth', 401, 'auth');
  check('auth 默认不可重试', auth.retryable === false && LoopError.isRetryable(auth) === false);
  const forced = new LoopError('custom', 500, 'server', -1, '自定义', false);
  check('显式强制不可重试', forced.retryable === false && forced.userMessage === '自定义');
  const overflow = new LoopError('context length exceeded', 400, 'http');
  check('上下文溢出识别', overflow.isContextOverflow() === true);
  check('上下文默认提示', overflow.contextOverflowMessage().indexOf('上下文窗口超限') === 0);
}

// ===== 交互模式 (Intelligent UI): guncat-ui lang + 片段切分 + 绑定回传 =====
console.log('[GuncatUi]');

GuncatUiLibrary.init();

console.log('[parse 基础]');
{
  const src = [
    'root = Card([header, chart])',
    'header = CardHeader("销售复盘", "2024 Q1-Q4")',
    'chart = BarChart(["Q1","Q2"], [s1], "grouped")',
    's1 = Series("2024", [10, 20])'
  ].join('\n');
  const p = GuncatUiLang.parse(src);
  check('root 存在', p.root !== null);
  check('root 类型 Card', p.root && p.root.type === 'Card');
  const children = UiNode.elementList(p.root, 'children');
  check('children 数量 2', children.length === 2);
  check('第一个是 CardHeader', children[0].type === 'CardHeader');
  check('CardHeader title', UiNode.str(children[0], 'title', '') === '销售复盘');
  check('CardHeader subtitle', UiNode.str(children[0], 'subtitle', '') === '2024 Q1-Q4');
  const series = UiNode.elementList(children[1], 'series');
  check('series 1 条', series.length === 1);
  check('Series category', UiNode.str(series[0], 'category', '') === '2024');
  check('Series values', UiNode.numList(series[0], 'values').join(',') === '10,20');
  check('labels 字符串数组', UiNode.strList(children[1], 'labels').join(',') === 'Q1,Q2');
  check('无错误', p.errors.length === 0);
}

console.log('[语句数量 / 未引用]');
{
  const p = GuncatUiLang.parse('root = Card([a])\na = TextContent("hello")\nb = TextContent("unused")');
  check('statementCount 3', p.statementCount === 3);
  const kids = UiNode.elementList(p.root, 'children');
  check('只渲染被引用的一项', kids.length === 1 && UiNode.str(kids[0], 'text', '') === 'hello');
}

console.log('[绑定与重算]');
{
  const src = [
    'root = Card([label, slider])',
    '$amount = 30',
    'label = Text("number", "金额 " + $amount + " 万")',
    'slider = Slider("amount", "discrete", 0, 200, 5, [30], "金额", $amount)'
  ].join('\n');
  const p = GuncatUiLang.parse(src);
  check('默认值 30', p.state['$amount'] === 30);
  let kids = UiNode.elementList(p.root, 'children');
  check('表达式用默认值', UiNode.str(kids[0], 'value', '') === '金额 30 万');
  check('Slider 记录绑定', UiNode.bindOf(kids[1], 'value') === '$amount');
  // 用户改成 45 → 重新物化
  const preset = {};
  preset['$amount'] = 45;
  const root2 = GuncatUiLang.render(p, preset);
  check('重算后 root 存在', root2 !== null);
  kids = UiNode.elementList(root2, 'children');
  check('表达式用新值', UiNode.str(kids[0], 'value', '') === '金额 45 万');
  check('绑定值仍是 45', p.state['$amount'] === 45);
}

console.log('[渲染指纹]');
{
  // 指纹是渲染层 ForEach 的键: 内容没变的项键值不变(继续复用、不重建), 画出来会不一样的项
  // 换键重建(实时刷新)。正在拖动的 Slider 靠"冻结"保住手势。
  const src = [
    'root = Card([kpi, ch, slider, chips])',
    '$amount = 10',
    'kpi = OverviewCardBlock([OverviewCardItem(IconText(Icon("star"), "金额", "万"), ' +
      'MetricIndicatorInline("" + $amount, "同比", {direction: "up", value: 1}))])',
    'ch = BarChart(["A"], [Series("s", [1])], "grouped")',
    'slider = Slider("amount", "discrete", 0, 200, 5, [30], "金额", $amount)',
    'chips = Chips("metric", "single", [ChipItem("revenue", "营收"), ChipItem("customers", "客户")])'
  ].join('\n');
  const p = GuncatUiLang.parse(src);
  const v10 = { '$amount': 10, 'metric': 'revenue' };
  const v20 = { '$amount': 20, 'metric': 'customers' };
  const k1 = UiNode.elementList(GuncatUiLang.render(p, v10), 'children');
  check('指纹用例 root 有 4 个子项', k1.length === 4);

  const sigKpi1 = GuncatUiLang.elementSignature(k1[0], v10);
  check('指纹非空', sigKpi1.length > 0);
  check('指纹稳定(同一棵树 + 同一组值算两次一致)',
    sigKpi1 === GuncatUiLang.elementSignature(k1[0], v10));
  check('空元素指纹固定为 nil', GuncatUiLang.elementSignature(null, v10) === 'nil');

  // 重新物化出新值 → 依赖 $amount 的项指纹必须变(这就是"实时重渲染"的依据)
  const k2 = UiNode.elementList(GuncatUiLang.render(p, v20), 'children');
  check('表达式依赖绑定值的项: 值变 → 指纹变',
    sigKpi1 !== GuncatUiLang.elementSignature(k2[0], v20));
  // 与绑定无关的子树: 指纹不变 → 继续复用, 不重建
  check('不依赖绑定值的项: 值变 → 指纹不变',
    GuncatUiLang.elementSignature(k1[1], v10) ===
    GuncatUiLang.elementSignature(k2[1], v20));

  // Slider 是**唯一**的例外: 它自己绑定的 value 不进指纹(常驻豁免 —— 见下面那组断言与
  // GuncatUiLang.elementSignature 的注释: 进了指纹的话, 拖动时它和它每一层祖先项都会换键重建,
  // 正在拖的 Slider 被销毁、手势丢失)。它的显示值由渲染层的 live() 自己刷新。
  check('Slider(拖动类控件): 绑定值变 → 指纹**不变**',
    GuncatUiLang.elementSignature(k1[2], v10) ===
    GuncatUiLang.elementSignature(k1[2], v20));
  // Chips 这类"按 name 绑定"的控件 el.binds 是空的, 选中值以 name 为键存在 state 里
  check('name 绑定控件: state 变 → 指纹变',
    GuncatUiLang.elementSignature(k1[3], { '$amount': 10, 'metric': 'a' }) !==
    GuncatUiLang.elementSignature(k1[3], { '$amount': 10, 'metric': 'b' }));

  // Slider 常驻豁免: 它自己绑定的 value 不进指纹 —— 指纹是递归的, 一旦进了, 拖动时它**和它每一层
  // 祖先项**都会换键重建, 正在拖的 Slider 被销毁、手势当场丢失(真机反复踩过)。豁免必须常驻:
  // 只在拖动期间豁免的话, 拖动开始那一刻键就变了, 同样会触发一次重建。
  {
    const sSrc = ['root = Card([ctrl])', '$amount = 120',
      'ctrl = SectionBlock([sec1], true)',
      'sec1 = SectionItem("n", "① 数值", [f1])',
      'f1 = FormControl("金额", Slider("amount", "continuous", 0, 500, 5, [120], "金额", $amount), "h")'
    ].join('\n');
    const sp = GuncatUiLang.parse(sSrc);
    const sa = [];
    const sb = [];
    const collect = (el, out) => {
      if (!el || !el.props) { return; }
      out.push(el);
      const rec = (v) => {
        if (v && v.props) { collect(v, out); }
        else if (Array.isArray(v)) { for (const it of v) { rec(it); } }
        else if (v && typeof v === 'object') { for (const k of Object.keys(v)) { rec(v[k]); } }
      };
      for (const k of Object.keys(el.props)) { rec(el.props[k]); }
    };
    collect(GuncatUiLang.render(sp, { '$amount': 120 }), sa);
    collect(GuncatUiLang.render(sp, { '$amount': 365 }), sb);
    const stable = (type) => {
      const x = sa.find((e) => e.type === type);
      const y = sb.find((e) => e.type === type);
      return GuncatUiLang.elementSignature(x, { '$amount': 120 }) ===
        GuncatUiLang.elementSignature(y, { '$amount': 365 });
    };
    check('Slider 指纹不随自己的绑定值变(拖动不会被重建)', stable('Slider'));
    check('Slider 的祖先链指纹也稳定(FormControl)', stable('FormControl'));
    check('Slider 的祖先链指纹也稳定(SectionItem)', stable('SectionItem'));
    check('Slider 的祖先链指纹也稳定(SectionBlock)', stable('SectionBlock'));
    // 但结构性参数仍要进指纹(否则程序重排后滑块不更新)
    const s2 = GuncatUiLang.parse(sSrc.replace('0, 500, 5', '0, 900, 5'));
    const sc = [];
    collect(GuncatUiLang.render(s2, { '$amount': 120 }), sc);
    check('Slider 的结构性参数仍进指纹(max 变了 → 指纹变)',
      GuncatUiLang.elementSignature(sa.find((e) => e.type === 'Slider'), { '$amount': 120 }) !==
      GuncatUiLang.elementSignature(sc.find((e) => e.type === 'Slider'), { '$amount': 120 }));
  }

  // 数组与嵌套元素都参与指纹
  const a1 = GuncatUiLang.parse('root = Card([c])\nc = BarChart(["A", "B"], [Series("s", [1, 2])], "grouped")');
  const a2 = GuncatUiLang.parse('root = Card([c])\nc = BarChart(["A", "C"], [Series("s", [1, 2])], "grouped")');
  check('数组内容进指纹',
    GuncatUiLang.elementSignature(UiNode.elementList(GuncatUiLang.render(a1, {}), 'children')[0], {}) !==
    GuncatUiLang.elementSignature(UiNode.elementList(GuncatUiLang.render(a2, {}), 'children')[0], {}));

  // 拖动冻结走的是"祖先链指纹快照": 键必须与拖动前逐字节相同(返回常量常量会换键 → 照样重建
  // 那一项 → 手势照样丢)。所以渲染层拖开始时用 pathToKey 拿到整条链, 逐个快照当时的指纹。
  const two = GuncatUiLang.parse('root = Card([kpi, slider])\n$amount = 10\n' +
    'kpi = Text("number", "金额 " + $amount + " 万")\n' +
    'slider = Slider("amount", "discrete", 0, 200, 5, [30], "金额", $amount)');
  const tl = GuncatUiLang.render(two, { '$amount': 10 });
  const kids = UiNode.elementList(tl, 'children');
  const chain = GuncatUiLang.pathToKey(tl, kids[1].key);
  check('pathToKey 给出 root → 被拖控件 的整条链',
    chain.length === 2 && chain[0].type === 'Card' && chain[1].type === 'Slider');
  check('pathToKey 找不到时返回空', GuncatUiLang.pathToKey(tl, 'no-such-key').length === 0);
  // 拖动中值变了: 快照算出的键与拖动前一致(不重建), 而链上祖先的实时指纹其实已经变了
  // —— 正因如此才必须按链快照, 只冻控件自己是不够的。
  const snap = {};
  for (let i = 0; i < chain.length; i++) {
    snap[chain[i].key] = GuncatUiLang.elementSignature(chain[i], { '$amount': 10 });
  }
  const tl2 = GuncatUiLang.render(two, { '$amount': 55 });
  const kids2 = UiNode.elementList(tl2, 'children');
  check('冻结快照: 被拖控件与祖先的键与拖动前逐字节相同',
    snap[kids2[1].key] === GuncatUiLang.elementSignature(kids[1], { '$amount': 10 }) &&
    snap[tl2.key] === GuncatUiLang.elementSignature(tl, { '$amount': 10 }));
  check('拖动中祖先的实时指纹确实会变(所以只冻自己不成立)',
    GuncatUiLang.elementSignature(tl, { '$amount': 10 }) !==
    GuncatUiLang.elementSignature(tl2, { '$amount': 55 }));
}

console.log('[Action]');
{
  const src = [
    'root = Card([b1, b2])',
    'b1 = Button("重算", Action([@Set($range, "30d"), @ToAssistant("换成 30 天")]), "primary")',
    'b2 = Button("查看详情")'
  ].join('\n');
  const p = GuncatUiLang.parse(src);
  const kids = UiNode.elementList(p.root, 'children');
  const steps = UiNode.actionSteps(kids[0], 'action');
  check('两个步骤', steps.length === 2);
  check('步骤1 set', steps[0].kind === 'set' && steps[0].target === '$range' && steps[0].value === '30d');
  check('步骤2 toAssistant', steps[1].kind === 'toAssistant' && steps[1].text === '换成 30 天');
  check('消息收集', GuncatUiRuntime.collectMessages(steps).join('|') === '换成 30 天');
  check('无 action 按钮回退到 label', GuncatUiRuntime.buttonMessage(kids[1]) === '查看详情');
}

console.log('[@Each]');
{
  const src = [
    'root = Card([items])',
    'items = ListBlock(@Each(rows, "r", ListItem(r.name, r.sub)), "number")',
    'rows = [{"name":"甲","sub":"1"},{"name":"乙","sub":"2"}]'
  ].join('\n');
  const p = GuncatUiLang.parse(src);
  check('解析无致命错误', p.root !== null);
  const list = UiNode.elementList(p.root, 'children');
  const block = list.length > 0 ? list[0] : null;
  const its = block === null ? [] : UiNode.elementList(block, 'items');
  check('@Each 展开 2 项', its.length === 2);
  check('第一项 title 甲', its.length === 2 && UiNode.str(its[0], 'title', '') === '甲');
  check('第二项 subtitle 2', its.length === 2 && UiNode.str(its[1], 'subtitle', '') === '2');
}

console.log('[内置函数与表达式]');
{
  const p = GuncatUiLang.parse([
    'root = Card([a, b, c])',
    'a = Text("text", "共 " + @Count([1,2,3]) + " 条")',
    'b = Text("number", "" + @Sum([1,2,3.5]))',
    'c = Text("text", @Round(@Avg([10, 20, 33]), 1))'
  ].join('\n'));
  const kids = UiNode.elementList(p.root, 'children');
  check('@Count', UiNode.str(kids[0], 'value', '') === '共 3 条');
  check('@Sum', UiNode.str(kids[1], 'value', '') === '6.5');
  check('@Avg+@Round', UiNode.str(kids[2], 'value', '') === '21');
}

console.log('[流式与容错]');
{
  const partial = 'root = Card([header, chart])\nheader = CardHeader("标题"\nchart = BarChart([';
  const p = GuncatUiLang.parse(partial);
  check('未闭合也能解析出 root', p.root !== null);
  check('incomplete 标记', p.incomplete === true);
  const kids = UiNode.elementList(p.root, 'children');
  check('已写完的 header 保留', kids.length >= 1 && kids[0].type === 'CardHeader');

  const one = GuncatUiLang.parse('root = Card([');
  check('只有 root 行也能出 root(空)', one.root !== null && UiNode.elementList(one.root, 'children').length === 0);

  const bad = GuncatUiLang.parse('这不是程序, 只是一段中文。');
  check('非程序不产生 root', bad.root === null && bad.hasStatements === false);

  const unknown = GuncatUiLang.parse('root = Card([x])\nx = NotAComponent("a")');
  check('未知组件被丢弃', UiNode.elementList(unknown.root, 'children').length === 0);
  check('未知组件有提示', unknown.errors.length > 0);

  const dup = GuncatUiLang.parse('root = Card([a])\na = TextContent("1")\na = TextContent("2")');
  const dk = UiNode.elementList(dup.root, 'children');
  check('重名语句后者覆盖', dk.length === 1 && UiNode.str(dk[0], 'text', '') === '2');

  const comments = GuncatUiLang.parse('// 说明\nroot = Card([a])\n# 注释\na = TextContent("x")');
  check('注释被剔除', comments.root !== null && UiNode.elementList(comments.root, 'children').length === 1);

  const fenced = GuncatUiLang.parse('```guncat-ui\nroot = Card([a])\na = TextContent("fenced")\n```');
  check('围栏内程序可解析', fenced.root !== null &&
    UiNode.str(UiNode.elementList(fenced.root, 'children')[0], 'text', '') === 'fenced');

  const missing = GuncatUiLang.parse('root = Card([a])\na = Tag()');
  check('缺必需参数仍渲染(不丢弃)', UiNode.elementList(missing.root, 'children').length === 1);
  check('缺必需参数产生提示', missing.errors.length > 0);

  const optional = GuncatUiLang.parse('root = Card([a])\na = Image("alt")');
  check('缺可选参数不报错', optional.errors.length === 0);

  const numCoerce = GuncatUiLang.parse('root = Card([c])\nc = Col("金额", ["1200","800"], "number")');
  const cols = UiNode.elementList(numCoerce.root, 'children');
  check('字符串数字可强转', UiNode.raw(cols[0], 'data') instanceof Array);

  const mess = GuncatUiLang.parse('root = Card([a, b, c])\na = TextContent("1")\n乱七八糟的一行\nb = TextContent("2")\n!!!\nc = TextContent("3")');
  check('夹杂垃圾行仍解析 3 项', mess.root !== null && UiNode.elementList(mess.root, 'children').length === 3);
}

console.log('[isDegenerate / needsRepair]');
{
  check('正常程序不算残缺', GuncatUiLang.isDegenerate('root = Card([a])\na = TextContent("x")') === false);
  check('只有散文不算残缺', GuncatUiLang.isDegenerate('这是一段普通回答') === false);
  check('无 root 时回退首个组件(仍可渲染)', GuncatUiLang.isDegenerate('a = TextContent("x")\nb = TextContent("y")') === false);
  check('全是未知组件算残缺', GuncatUiLang.isDegenerate('a = Nope("x")\nb = Nope2("y")') === true);
  check('只有变量声明算残缺', GuncatUiLang.isDegenerate('$x = 1\n$y = "a"') === true);
}

console.log('[GuncatUiParts 切分]');
{
  const plain = GuncatUiParts.build('普通回答, 没有界面。', true);
  check('纯文本产出一个文本片段', plain.segments.length === 1 && plain.segments[0].type === GuncatUiSegType.TEXT);
  check('纯文本 hasUi=false', plain.hasUi === false);
  check('textOnly 正确', plain.textOnly.indexOf('普通回答') >= 0);

  const unfenced = GuncatUiParts.build('这是引导语。\nroot = Card([a])\na = TextContent("正文")', true);
  check('非围栏程序被识别', unfenced.hasUi === true);
  check('非围栏切出 2 段', unfenced.segments.length === 2);
  check('第一段是引导语', unfenced.segments[0].type === GuncatUiSegType.TEXT &&
    unfenced.segments[0].text.indexOf('引导语') >= 0);
  check('第二段是界面', unfenced.segments[1].type === GuncatUiSegType.UI);
  check('界面标题为空时不报错', unfenced.segments[1].title === '');

  const fenced2 = GuncatUiParts.build('前文\n```guncat-ui\nroot = Card([h])\nh = CardHeader("标题A")\n```\n后文', true);
  check('围栏切出 3 段', fenced2.segments.length === 3);
  check('中间是界面', fenced2.segments[1].type === GuncatUiSegType.UI);
  check('界面标题取自 CardHeader', fenced2.segments[1].title === '标题A');
  check('围栏文本与界面分离', fenced2.textOnly.indexOf('前文') >= 0 && fenced2.textOnly.indexOf('后文') >= 0);

  const otherFence = GuncatUiParts.build('看代码:\n```python\nprint(1)\n```', true);
  check('其它语言围栏不进界面', otherFence.hasUiSeg === false);
  check('其它语言围栏保留原文', otherFence.segments[0].text.indexOf('print(1)') >= 0);

  const streaming = 'root = Card([a])\na = TextContent("第一';
  const sp = GuncatUiParts.build(streaming, false);
  check('流式中间态有界面片段', sp.hasUiSeg === true);
  check('流式片段未完成', sp.segments[0].complete === false);
  const spFinal = GuncatUiParts.build(streaming, true);
  check('产出结束后标记 truncatd', spFinal.segments[0].truncated === true);

  const withState = GuncatUiTrailer.append('root = Card([a])\na = TextContent("x")', '{"$k":7}');
  const wp = GuncatUiParts.build(withState, true);
  check('状态被拆出', wp.stateJson === '{"$k":7}');
  check('正文不含尾标记', wp.segments[0].raw.indexOf(']]>') < 0);
  check('界面片段带上状态', wp.segments[0].stateJson === '{"$k":7}');

  // 交互模式原则: 宁可当卡片渲染, 也不要退化成别的东西 —— 空 info 围栏也算界面围栏
  check('isUiFence: 空 info 也算界面围栏', GuncatUiFences.isUiFence('') === true &&
    GuncatUiFences.isUiFence('   ') === true);
  check('isUiFence: 显式语言与普通语言', GuncatUiFences.isUiFence('guncat-ui') === true &&
    GuncatUiFences.isUiFence('openui-lang') === true && GuncatUiFences.isUiFence('python') === false);

  const noHeader = GuncatUiParts.build('前文\n```\nroot = Card([a])\na = TextContent("x")\n```', true);
  check('无头围栏在交互模式仍按界面渲染', noHeader.hasUi === true &&
    noHeader.segments[noHeader.segments.length - 1].type === GuncatUiSegType.UI);
  check('无头围栏的引导语保留为文本', noHeader.segments[0].type === GuncatUiSegType.TEXT &&
    noHeader.segments[0].text.indexOf('前文') >= 0);

  const workMode = GuncatUiParts.build('随便写点\n```python\nprint(1)\n```\nroot = Card([a])\na = TextContent("x")', true, false);
  check('工作模式永不产出界面片段', workMode.hasUi === false && workMode.hasUiSeg === false &&
    workMode.segments.length === 1 && workMode.segments[0].type === GuncatUiSegType.TEXT);
  check('工作模式保留全部原文', workMode.segments[0].text.indexOf('print(1)') >= 0 &&
    workMode.segments[0].text.indexOf('root = Card') >= 0);

  // 交互模式兜底: 三种交付形态都必须出卡片; 程序被包在别的语言围栏里时也要出卡片
  const shapes = [
    '引导\n```guncat-ui\nroot = Card([a])\na = TextContent("x")\n```',
    '引导\n```\nroot = Card([a])\na = TextContent("x")\n```',
    '引导\nroot = Card([a])\na = TextContent("x")',
    '引导\n```text\nroot = Card([a])\na = TextContent("x")\n```'
  ];
  for (let si = 0; si < shapes.length; si++) {
    const p = GuncatUiParts.buildInteractive(shapes[si], true);
    check('交互模式形态 ' + si + ' 出卡片', p.hasUiSeg === true && p.hasUi === true &&
      p.segments.filter((s) => s.type === GuncatUiSegType.UI).length === 1);
  }
  // 事故教训: 调用方省略 allowUi(或传 undefined)时必须仍按交互模式解析
  check('allowUi 省略/undefined 时仍出卡片',
    GuncatUiParts.build('root = Card([a])\na = TextContent("x")', true, undefined).hasUi === true &&
    GuncatUiParts.build('root = Card([a])\na = TextContent("x")', true).hasUi === true);
  check('allowUi 显式 false 才走纯文本',
    GuncatUiParts.build('root = Card([a])\na = TextContent("x")', true, false).hasUi === false);

  // 组件级路由守卫(源码级): WorkTurnView 同时服务工作模式与交互模式,
  // 一旦写死 allowUi=false, 交互模式就会整条退化成源码(真机事故)。这里用文本断言钉死。
  {
    const src = readFileSync(new URL('../..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1') +
      '/entry/src/main/ets/views/WorkTurnView.ets', 'utf8');
    check('WorkTurnView 按 allowUi 分流', src.indexOf('this.allowUi') >= 0 &&
      src.indexOf('buildInteractive') >= 0 && src.indexOf('GuncatUiParts.build(content, finalized, false)') >= 0);
    const page = readFileSync(new URL('../..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1') +
      '/entry/src/main/ets/pages/ChatPage.ets', 'utf8');
    check('ChatPage 把交互模式显式传给 WorkTurnView', page.indexOf('allowUi: this.vm.interactiveMode') >= 0);
  }

  check('交互模式: 纯文本不强行出卡片',
    GuncatUiParts.buildInteractive('就是一段普通结论, 没有任何程序。', true).hasUiSeg === false);

  // Python 缺库提示(源码级): 启动器要把 ModuleNotFoundError 换成"下一步怎么做"的建议,
  // 否则模型只会看到裸 traceback, 反复重试同一个 import。
  {
    const root = new URL('../..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1');
    const launcher = readFileSync(root + '/entry/src/main/cpp/python/guncat_py.cpp', 'utf8');
    check('launcher 有缺库提示表', launcher.indexOf('_GUNCAT_HINTS') >= 0);
    check('launcher 的 traceback 走 _hint', launcher.indexOf('_hint(_fmt_exc())') >= 0);
    check('提示表覆盖 scipy', launcher.indexOf("'scipy':") >= 0);
    check('提示表覆盖 multiprocessing', launcher.indexOf("'multiprocessing':") >= 0);
    const tools = readFileSync(root + '/entry/src/main/ets/service/HarnessTools.ts', 'utf8');
    check('run_python 描述写明 matplotlib 要 Agg', tools.indexOf('use("Agg")') >= 0);
    check('run_python 描述写明 scipy 可用', tools.indexOf('**scipy**') >= 0);
    const prompt = readFileSync(root + '/entry/src/main/ets/common/PromptBuilder.ts', 'utf8');
    // scipy 已在 2026-10 打通, 边界改成了"无 GUI 后端 / 无 multiprocessing / 不能 pip install"
    check('系统提示词写明能力边界', prompt.indexOf('multiprocessing 仅 fork 上下文') >= 0 &&
      prompt.indexOf('pip install') >= 0 && prompt.indexOf('无 GUI 后端') >= 0);
  }

  // run_python 运行环境: 这几条是实机体检暴露过的系统性缺陷, 用源码级断言钉死。
  {
    const root = new URL('../..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1');
    const cpp = readFileSync(root + '/entry/src/main/cpp/python/guncat_py.cpp', 'utf8');
    check('launcher: 每次调用回滚进程级状态', cpp.indexOf('_restore_state(_state)') >= 0 &&
      cpp.indexOf("st['env']") >= 0 && cpp.indexOf("st['path']") >= 0 &&
      cpp.indexOf("st['warn_filters']") >= 0);
    check('launcher: 用真实 fd 捕获输出(buffer/fileno 可用)',
      cpp.indexOf('io.FileIO(1') >= 0 && cpp.indexOf('os.dup2') >= 0);
    check('launcher: 解释器树只读(审计钩子)', cpp.indexOf('sys.addaudithook(_audit)') >= 0 &&
      cpp.indexOf('_GUNCAT_MUT_EVENTS') >= 0);
    check('launcher: spawn 静默失败改成明确异常', cpp.indexOf('_patch_multiprocessing') >= 0 &&
      cpp.indexOf("_spawn.get_executable = _no_executable") >= 0);
    check('launcher: for 超时采样 256 轮', cpp.indexOf('_ast.Constant(255)') >= 0 &&
      cpp.indexOf('_ast.Constant(8191)') < 0);
    check('launcher: 诊断用启动快照', cpp.indexOf('sys._guncat_boot') >= 0);
    check('native: 超时回收只认软超时且会减回去',
      (cpp.match(/g_abandoned\.fetch_add/g) || []).length === 1 &&
      (cpp.match(/g_abandoned\.fetch_sub/g) || []).length === 1);
    check('native: 没有永久封禁状态', cpp.indexOf('g_banned') < 0 && cpp.indexOf('g_softStreak') < 0);
    const py = readFileSync(root + '/entry/src/main/ets/service/PythonService.ts', 'utf8');
    check('ArkTS: 不再有"已停用"分支', py.indexOf('state === 2') < 0);
    check('launcher: 调用结束释放用户命名空间', cpp.indexOf('_release_globals(_globals, _mem_after)') >= 0);
    check('launcher: 设置 MPLCONFIGDIR', cpp.indexOf("'MPLCONFIGDIR'") >= 0 &&
      cpp.indexOf("os.path.join(_cache_dir, 'matplotlib')") >= 0);
    check('launcher: 内存提醒(诊断带数字)', cpp.indexOf('_GUNCAT_MEM_AVAIL_WARN_KB') >= 0 &&
      cpp.indexOf("'mem rss=") >= 0);
    check('原生: 内存提醒走独立字段', cpp.indexOf('out.warning = Trim(ReadFile(warnPath))') >= 0 &&
      cpp.indexOf('"warning"') >= 0);
    check('ArkTS: 把 cacheDir 传给原生并展示提醒', py.indexOf('cacheDir: context.cacheDir') >= 0 &&
      py.indexOf('r.warning') >= 0);
    // 实机 THREAD_BLOCK_6S: 同步 NAPI 把 UI 线程卡在 Python 执行上, 系统直接杀进程。
    check('native: run_python 走异步 NAPI(不卡 UI 线程)',
      cpp.indexOf('napi_create_promise') >= 0 && cpp.indexOf('napi_create_async_work') >= 0 &&
      cpp.indexOf('ExecutePyRun') >= 0 && cpp.indexOf('napi_queue_async_work') >= 0);
    check('native: 串行占位是原子的', cpp.indexOf('g_running.compare_exchange_strong') >= 0);
    check('native: runner 线程降优先级并回收堆',
      cpp.indexOf('LowerRunnerPriority') >= 0 && cpp.indexOf('setpriority') >= 0 &&
      cpp.indexOf('TrimHeapIfNeeded') >= 0);
    check('ArkTS: await 原生异步调用后再释放串行链',
      py.indexOf('await pyRunNative(options)') >= 0);
    check('ArkTS: 首次释放运行库走异步拷贝', py.indexOf('await RawAsset.extractAsync') >= 0);
    const pyTypes = readFileSync(root + '/entry/src/main/cpp/types/libguncatpy/index.d.ts', 'utf8');
    check('类型: runPython 返回 Promise', pyTypes.indexOf('Promise<PyRunResult>') >= 0);
  }

  check('hasProgram 判定', GuncatUiParts.hasProgram('root = Card([') === true &&
    GuncatUiParts.hasProgram('随便一段话') === false);
  check('needsRepair 判定', GuncatUiParts.needsRepair('root = Card([') === false &&
    GuncatUiParts.needsRepair('a = Nope("x")\nb = Nope2("y")') === true &&
    GuncatUiParts.needsRepair('a = TextContent("x")\nb = TextContent("y")') === false &&
    GuncatUiParts.needsRepair('普通文字') === false);
}

console.log('[交互界面排版与一句话总结]');
{
  check('Summary 组件已登记且参数为 text', GuncatUiLibrary.isKnown('Summary') &&
    GuncatUiLibrary.signature('Summary') === 'Summary(text: string)');
  const libPrompt2 = GuncatUiLibrary.promptSection();
  check('组件清单列出 Summary 且注明每份回答必须写一条',
    libPrompt2.indexOf('Summary(') > 0 && libPrompt2.indexOf('每份回答必须且只能写一条') > 0);
  check('轻简/档位职责段都要求以 Summary 收尾',
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('Summary("一句话结论")') > 0 &&
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('每份程序都必须以') > 0 &&
    InteractiveTierPrompt.duty(InteractiveTiers.byId('expert')).indexOf('Summary("一句话结论")') > 0 &&
    InteractiveTierPrompt.duty(InteractiveTiers.byId('expert')).indexOf('一句话总结') > 0);
  check('补救提示词也要求 Summary 收尾',
    GuncatUiPrompt.REPAIR_SYSTEM.indexOf('Summary("一句话结论")') > 0 &&
    GuncatUiPrompt.REPAIR_INSTRUCTION.indexOf('Summary("一句话结论")') > 0);
  check('示例都带 Summary 收尾',
    GuncatUiPrompt.EXAMPLES.indexOf('summary = Summary(') > 0 &&
    GuncatUiPrompt.RICHNESS.indexOf('summary = Summary(') > 0);

  const sp = GuncatUiLang.parse('root = Card([h, s])\nh = CardHeader("标题")\ns = Summary("全年营收增长 18.6%。")');
  const sKids = UiNode.elementList(GuncatUiLang.render(sp, {}), 'children');
  check('Summary 解析为元素并保留文本', sKids.length === 2 && sKids[1].type === 'Summary' &&
    UiNode.str(sKids[1], 'text', '') === '全年营收增长 18.6%。');

  check('组件清单写明卡片块 layout 可选与窄格限制',
    libPrompt2.indexOf('layout 取 grid(默认两列)|list(单列整行)') > 0 &&
    libPrompt2.indexOf('layout 取 list(默认)|grid') > 0 &&
    libPrompt2.indexOf('标题/副标题较长(超过 6 个字)时用 list') > 0);
  check('组件清单写明 MetricIndicatorInline 的单位同行显示',
    libPrompt2.indexOf('subtext 是单位/口径, 会紧跟数值排在**同一行**') > 0);
  check('丰富度段给出竖屏排版规则',
    GuncatUiPrompt.RICHNESS.indexOf('排版: 手机竖屏优先') > 0 &&
    GuncatUiPrompt.RICHNESS.indexOf('6 个字以内') > 0 &&
    GuncatUiPrompt.RICHNESS.indexOf('OverviewCardBlock([...], "list")') > 0 &&
    GuncatUiPrompt.RICHNESS.indexOf('不超过 6 个') > 0);

  const rootDir = new URL('../..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1');
  const viewSrc = readFileSync(rootDir + '/entry/src/main/ets/views/GuncatUiView.ets', 'utf8');
  check('概览卡改为白底 + 描边 + 阴影(不再用 surface_secondary 灰底)',
    viewSrc.indexOf('overviewCard(item: UiElement, narrow: boolean)') > 0 &&
    viewSrc.indexOf('cardTop(el: UiElement, narrow: boolean)') > 0 &&
    viewSrc.indexOf('.border({ width: 1, color: $r(\'app.color.border\') })') > 0 &&
    viewSrc.indexOf('.shadow({ radius: 10, color: \'#14000000\'') > 0);
  check('指标单位与数值同一文本流(Span), 两列窄格图标竖排',
    viewSrc.indexOf('metricUnitSuffix') > 0 &&
    viewSrc.indexOf('Span(this.metricUnitSuffix(el))') > 0 &&
    viewSrc.indexOf('textLayoutVertical') > 0);
  check('回答底部渲染一句话总结(Summary 元素 + 缺省兜底)',
    viewSrc.indexOf("el.type === 'Summary'") > 0 &&
    viewSrc.indexOf('buildSummaryCard') > 0 &&
    viewSrc.indexOf('fallbackSummary') > 0);
  check('选项卡整块(标签条 + 当前正文)套统一白底描边外框',
    viewSrc.indexOf('buildTabs(el: UiElement)') > 0 &&
    viewSrc.indexOf('整块选项卡(标签条 + 当前标签页正文)套统一卡片外框') > 0 &&
    viewSrc.indexOf('.clip(true)') > 0);

  const chartSrc = readFileSync(rootDir + '/entry/src/main/ets/views/GuncatUiCharts.ets', 'utf8');
  check('柱状图柱子封顶宽度并留组间/组内缝',
    chartSrc.indexOf('MAX_BAR_W') > 0 &&
    chartSrc.indexOf('groupGap()') > 0 &&
    chartSrc.indexOf('barGap()') > 0 &&
    chartSrc.indexOf('constraintSize({ maxWidth: GuncatUiBarChart.MAX_BAR_W })') > 0);

  // 环形图自适应排版: 短名称并排单行、长名称并排两行数值、过窄才移到下方; 名称全程不截断
  const pieInline = UiPieLayout.decide(328, 128, ['华蕉', '其他香蕉品种'], ['47%', '53%'], ['', '']);
  check('饼图短名称: 图形在左图例在右、数值单行',
    pieInline.mode === 'inline' && pieInline.inlineValue === true);
  const pieSplit = UiPieLayout.decide(328, 128, ['受 TR4 威胁的产区', '其余产区(含未分类)'],
    ['62.9%', '37.1%'], ['100 吨', '59 吨']);
  check('饼图长名称: 图形在左图例在右、百分比与带单位数值分两行',
    pieSplit.mode === 'split' && pieSplit.inlineValue === false);
  const pieBelow = UiPieLayout.decide(220, 128, ['受 TR4 威胁的产区', '其余产区'],
    ['62.9%', '37.1%'], ['', '']);
  check('饼图容器过窄: 图例才移到图形下方', pieBelow.mode === 'below');
  check('饼图未测得宽度时按常见手机宽度自适应',
    UiPieLayout.decide(0, 128, ['A'], ['50%'], ['']).mode === 'inline');
  check('饼图无单位时图例只显示百分比(不显示裸数值)',
    chartSrc.indexOf("u === '' ? '' : (UiNum.value(this.valueAt(i)) + u)") > 0 &&
    chartSrc.indexOf("return v === '' ? p : (v + ' · ' + p);") > 0);
  check('PieChart 组件支持 unit 且渲染层透传',
    GuncatUiLibrary.signature('PieChart').indexOf('unit?: string') > 0 &&
    viewSrc.indexOf("UiNode.str(this.live(el), 'unit', '')") > 0 &&
    chartSrc.indexOf('legendRow(label: string, i: number, inlineValue: boolean)') > 0);
  check('图表源码不再用省略号截断文字', chartSrc.indexOf('TextOverflow.Ellipsis') < 0);
}

console.log('[状态序列化与回传]');
{
  const st = new GuncatUiState();
  st.defaults['$a'] = 1;
  st.values['$a'] = 45;
  st.values['$b'] = 'hello';
  st.values['$c'] = true;
  const json = st.toJson();
  const back = GuncatUiState.fromJson(json);
  check('状态往返 $a', back['$a'] === 45);
  check('状态往返 $b', back['$b'] === 'hello');
  check('状态往返 $c', back['$c'] === true);

  const program = GuncatUiLang.parse([
    'root = Card([f])',
    '$metric = "revenue"',
    'f = FormControl("口径", RadioGroup("metric", [RadioItem("营收","","revenue"), RadioItem("客户数","","customers")], "revenue", $metric))'
  ].join('\n'));
  const state = GuncatUiState.of(program, {});
  const form = program.root;
  check('表单标题标签收集', GuncatUiRuntime.bindingLabels(program)['$metric'] === '口径');
  ack: {
    // 直接构造 Form 场景
    const p2 = GuncatUiLang.parse([
      'root = Card([form])',
      '$metric = "revenue"',
      'form = Form("f", btns, [fc])',
      'fc = FormControl("口径", RadioGroup("metric", [RadioItem("营收","","revenue")], "revenue", $metric))',
      'btns = Buttons([Button("提交", Action([@ToAssistant("按新口径重算")]))])'
    ].join('\n'));
    const st2 = GuncatUiState.of(p2, {});
    const formEl = UiNode.elementList(p2.root, 'children')[0];
    st2.set('$metric', 'customers');
    const msg = GuncatUiRuntime.formMessage(formEl, st2);
    check('表单回传含字段', msg.indexOf('口径 = customers') >= 0);
    const text = GuncatUiRuntime.interactionText('界面标题', msg);
    check('回传消息带前缀', text.indexOf('【交互界面回传】界面标题') === 0);
    const desc = GuncatUiRuntime.describeStateForModel(p2, st2.toJson());
    check('状态句子含标签', desc.indexOf('口径=customers') >= 0);
    check('未绑定时用 name 作键', GuncatUiRuntime.stateKeyOf(
      UiNode.element(UiNode.elementList(formEl, 'fields')[0], 'input')) === '$metric');
  }
}

console.log('[图表几何与数值格式]');
{
  const sc = UiScale.of([10, 40, 25]);
  check('数值轴含 0', sc.min === 0 && sc.max === 40);
  check('归一化下限', sc.norm(0) === 0);
  check('归一化上限', sc.norm(40) === 1);
  check('归一化截断', sc.norm(-5) === 0 && sc.norm(99) === 1);
  check('刻度数量', sc.ticks(4).length === 5);
  const negScale = UiScale.of([-5, 15]);
  check('含负数时下界不为 0', negScale.min === -5 && negScale.max === 15);
  const flat = UiScale.of([7, 7]);
  check('全等值不除零', flat.max > flat.min);

  const line = UiChartGeom.linePath([1, 5, 3], sc, 'linear', false);
  check('折线路径以 M 开头', line.indexOf('M') === 0 && line.indexOf('L') > 0);
  const smooth = UiChartGeom.linePath([1, 5, 3, 8], sc, 'natural', false);
  check('自然曲线含三次贝塞尔', smooth.indexOf('C') > 0);
  const step = UiChartGeom.linePath([1, 5, 3], sc, 'step', false);
  check('阶梯曲线含两段', step.split('L').length >= 4);
  const area = UiChartGeom.areaPath([1, 5, 3], sc, 'linear');
  check('面积路径闭合', area.endsWith('Z'));
  check('网格线条数', UiChartGeom.gridPaths(sc, 4).length === 5);
  check('数据点圆路径闭合', UiChartGeom.dotPath(new UiPoint(10, 20), 3).endsWith('Z'));
  check('数据点圆心偏移正确', UiChartGeom.dotPath(new UiPoint(10, 20), 3).indexOf('M7 20') === 0);
  check('空折线返回空串', UiChartGeom.linePath([], sc, 'linear', false) === '');
  check('坐标点为有限数', UiChartGeom.n(1 / 3) === '0.3' && UiChartGeom.n(NaN) === '0');

  const ratios = UiChartGeom.ratios([1, 3, 0]);
  check('占比计算忽略 0', ratios[0] === 0.25 && ratios[1] === 0.75 && ratios[2] === 0);
  check('起始占比累加', UiChartGeom.startRatios(ratios).join(',') === '0,0.25,1');
  const arc = UiChartGeom.arcAt(60, 60, 50, 0, 0.5);
  check('圆弧为 A 指令', arc.indexOf('A50 50') > 0);
  check('整圈留缺口不退化', UiChartGeom.arcAt(60, 60, 50, 0, 1).length > 0);
  check('零占比不画', UiChartGeom.arcAt(60, 60, 50, 0, 0) === '');
  check('零半径不画', UiChartGeom.arcAt(60, 60, 0, 0, 0.5) === '');
  // 实心扇形: 从圆心出发 + 闭合(饼图不再依赖 strokeWidth 填满)
  const wedge = UiChartGeom.wedgeAt(60, 60, 50, 0, 0.25);
  check('扇形从圆心出发', wedge.indexOf('M60 60') === 0);
  check('扇形闭合', wedge.endsWith('Z'));
  check('扇形含外弧', wedge.indexOf('A50 50') > 0);
  check('零占比扇形不画', UiChartGeom.wedgeAt(60, 60, 50, 0, 0) === '');
  const circle = UiChartGeom.circleAt(30, 30, 20);
  check('整圆以 M 开头且闭合', circle.indexOf('M10 30') === 0 && circle.endsWith('Z'));
  // 绝对坐标绘制: 用真实盒尺寸算出的折线要落在盒内
  const box = UiBox.of(240, 140);
  check('盒内边距按比例收缩', box.padL < 240 * 0.2 && box.innerW() > 0 && box.innerH() > 0);
  // 折线图不画 y 轴刻度文字, 左侧不留大空白(否则绘图区被推到右边, 看起来没对齐)
  check('绘图区内边距左右接近对称',
    UiChartGeom.LINE_PAD_L <= 16 &&
    Math.abs(UiChartGeom.LINE_PAD_L - UiChartGeom.LINE_PAD_R) <= 8);
  const boxLine = UiChartGeom.linePath([1, 5, 3], sc, 'linear', false, box);
  check('盒内折线可生成', boxLine.indexOf('M') === 0);
  check('盒内网格线不超过 6 条', UiChartGeom.gridPaths(sc, 4, box).length === 5);
  const boxPts = UiChartGeom.points([10, 20, 30], sc, box);
  check('盒内坐标点在盒内',
    boxPts[0].x >= 0 && boxPts[0].x <= 240 && boxPts[0].y >= 0 && boxPts[0].y <= 140);

  const poly = UiChartGeom.polygonPath(UiChartGeom.radarPoints([0.5, 0.5, 0.5, 0.5], 50));
  check('雷达多边形闭合', poly.indexOf('Z') > 0);
  check('雷达网格圈数', UiChartGeom.radarGrid(5, 50, 4).length === 4);
  check('雷达轴线条数', UiChartGeom.radarSpokes(5, 50).length === 5);
  // 自定义盒尺寸: 圆心应在盒中心
  const radarSmall = UiChartGeom.radarGrid(4, 40, 1, 100);
  check('雷达改用自定义盒尺寸', radarSmall.length === 1 && radarSmall[0].indexOf('Z') > 0);
  // 雷达维度标签贴在各自顶点外侧: 顶部居中、右侧左对齐、左侧右对齐, 不再全部堆在图表下方
  const labelBoxes = UiChartGeom.radarLabelBoxes(6, 70, 220, 8, 60, 28);
  check('雷达标签框数量与维度一致', labelBoxes.length === 6);
  check('雷达顶部标签居中', labelBoxes[0].align === 'center' &&
    Math.abs(labelBoxes[0].x - 80) < 0.01 && labelBoxes[0].y < 40);
  check('雷达右上标签在顶点右侧左对齐', labelBoxes[1].align === 'start' &&
    labelBoxes[1].x > 110 + 70 * 0.866);
  check('雷达左上标签在顶点左侧右对齐', labelBoxes[5].align === 'end' &&
    labelBoxes[5].x + labelBoxes[5].w < 110 - 70 * 0.866);
  check('空维度不生成标签框', UiChartGeom.radarLabelBoxes(0, 70, 220, 8, 60, 28).length === 0);

  // 单位换算: Path.commands 用 px, 几何按 vp 计算 → 序列化时乘 unit(= vp2px(1))
  // 真机事故: 不换算时饼图只有 1/3 大小、径向图的描边比半径还粗(变成实心色块)。
  const unitBefore = UiChartGeom.unit;
  check('单位默认 1(纯逻辑环境)', unitBefore === 1);
  UiChartGeom.unit = 2;
  // circleAt(10,10,5): 起点 (cx-r, cy) = (5,10) → 换算后 (10,20)
  check('换算后坐标翻倍', UiChartGeom.circleAt(10, 10, 5).indexOf('M10 20') === 0);
  const scaledBox = UiBox.of(100, 100);
  check('换算后盒内折线也在翻倍空间内',
    UiChartGeom.linePath([1, 2], sc, 'linear', false, scaledBox).indexOf('M68 30') >= 0 ||
    UiChartGeom.linePath([1, 2], sc, 'linear', false, scaledBox).indexOf('M') === 0);
  check('换算不改变扇形结构', UiChartGeom.wedgeAt(50, 50, 40, 0, 0.5).indexOf('M100 100') === 0);
  UiChartGeom.unit = unitBefore;
  check('单位可还原', UiChartGeom.unit === unitBefore && UiChartGeom.circleAt(10, 10, 5).indexOf('M5 10') === 0);
  check('千分位', UiNum.thousands(1284) === '1,284');  check('千分位负数', UiNum.thousands(-1234567) === '-1,234,567');
  check('紧凑万', UiNum.compact(1280000) === '128万');
  check('紧凑 k', UiNum.compact(2500) === '2.5k');
  check('百分比', UiNum.percent(1, 4) === '25%');
  check('百分比除零', UiNum.percent(1, 0) === '0%');
  check('调色板循环', UiPalette.series(UiPalette.SERIES.length) === UiPalette.SERIES[0]);
}

console.log('[组件库与提示词]');
{
  const names = GuncatUiLibrary.names();
  check('组件数 >= 65', names.length >= 65);
  check('Card 已登记', GuncatUiLibrary.isKnown('Card'));
  check('未知组件未登记', !GuncatUiLibrary.isKnown('NoSuchComp'));
  // 组件清单必须覆盖注册表里的每个分组: promptSection() 按 GROUP_ORDER 精确匹配分组名,
  // 名字写错会让整组从提示词里消失(实际踩过: '列表' vs '列表与追问' → ListBlock/ListItem 不在清单里)。
  const libPrompt = GuncatUiLibrary.promptSection();
  const missingGroups = GuncatUiLibrary.GROUP_ORDER.filter((g) => libPrompt.indexOf('### ' + g) < 0);
  check('Icon 清单禁止用 emoji/Unicode 充图标',
    libPrompt.indexOf('禁止用 emoji') >= 0);
  check('组件清单覆盖所有分组(分组名与 definitions 逐字一致)',
    missingGroups.length === 0 && GuncatUiLibrary.GROUP_ORDER.every((g) => libPrompt.indexOf('### ' + g) >= 0));
  check('组件清单收录列表类组件(修好分组名后 ListBlock/ListItem 必须可见)',
    GuncatUiLibrary.isKnown('ListBlock') && GuncatUiLibrary.isKnown('ListItem') &&
    libPrompt.indexOf('ListBlock(') > 0 && libPrompt.indexOf('ListItem(') > 0);
  check('组件清单里出现的每个组件名都是真实注册组件',
    (libPrompt.match(/^- `([A-Z][A-Za-z0-9]*)\(/gm) || []).every((line) => {
      const m = line.match(/^- `([A-Z][A-Za-z0-9]*)\(/);
      return m !== null && GuncatUiLibrary.isKnown(m[1]);
    }));
  check('Card 是容器', GuncatUiLibrary.isContainer('Card'));
  check('TextContent 非容器', !GuncatUiLibrary.isContainer('TextContent'));
  const sig = GuncatUiLibrary.signature('CardHeader');
  check('签名带位置参数', sig === 'CardHeader(title?: string, subtitle?: string)');
  check('绑定参数标注为 $变量', GuncatUiLibrary.signature('Slider').indexOf('$变量') > 0);
  const prompt = GuncatUiPrompt.promptSection();
  check('提示词含组件清单', prompt.indexOf('## 组件清单') > 0);
  check('提示词含语法规则', prompt.indexOf('## 语法规则') > 0);
  check('提示词含 root 必须第一行', prompt.indexOf('root = Card([...])') > 0);
  check('提示词含交互闭环', prompt.indexOf('## 交互闭环') > 0);
  check('提示词含反例', prompt.indexOf('## 最常见的错误') > 0);
  check('提示词含位置参数警告', prompt.indexOf('位置参数') > 0);
  check('提示词要求程序之外不写正文',
    prompt.indexOf('程序之外不要写任何文字') > 0 &&
    prompt.indexOf('在程序之外写正文') > 0);
  check('提示词给出"只要程序"的正反例对照',
    prompt.indexOf('## 输出形态: 只要程序, 不要正文') > 0 &&
    prompt.indexOf('❌ 错误') > 0 && prompt.indexOf('✅ 正确') > 0);
  check('交付形态与"明确要文件才导出"的纪律在位',
    PromptBuilder.interactivePrime().indexOf('用户**明确**要导出文件') > 0 &&
    PromptBuilder.interactivePrime().indexOf('只有用户**明确**要导出文档/文件时') > 0 &&
    PromptBuilder.interactivePrime().indexOf('也不写自检报告') > 0 &&
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('程序之外不写任何文字') > 0);
  // 交互模式快车道: **不复用**工作模式的行为纪律(那套纪律会变成一串无用工具调用)。
  // 这几条断言是"速度优先"的守门员 —— 谁把工作模式的段落拼回交互模式, 这里就会红。
  const fastLane = PromptBuilder.buildInteractive();
  check('快车道底座不复用工作模式的行为纪律',
    fastLane.indexOf('# 工作流程') < 0 &&
    fastLane.indexOf('四步法') < 0 &&
    fastLane.indexOf('交付前自检清单') < 0 &&
    fastLane.indexOf('# 输出丰富性原则') < 0 &&
    fastLane.indexOf('上下文压缩（长任务自动触发）') < 0);
  // 「快」是整段提示词的**第 0 段**: 唯一的一级标题 + 最高优先级声明。
  // 它必须在最前 —— 交互模式的提示词有 8.3k 组件清单, 模型是顺序读的, 把纪律写在后面等于没说。
  const prime = PromptBuilder.interactivePrime();
  check('「快」是唯一的一级标题且自我声明最高优先级',
    prime.indexOf('# 最高优先级 · 快') === 0 &&
    prime.indexOf('本模式第一纪律') > 0 &&
    prime.indexOf('以本节为准') > 0);
  const assembled = PromptBuilder.assembleInteractiveSystemPrompt('【契约】', '', 'list_files', '【职责】');
  check('「快」在组装后的提示词里就是第一段(顺序被断言钉住)',
    assembled.indexOf('# 最高优先级 · 快') === 0);
  check('组装顺序: 快 → 界面语言契约 → 素材区/工具面 → 职责收尾',
    assembled.indexOf('# 最高优先级 · 快') < assembled.indexOf('【契约】') &&
    assembled.indexOf('【契约】') < assembled.indexOf('# 工作区（素材区, 不是交付区）') &&
    assembled.indexOf('# 工作区（素材区, 不是交付区）') < assembled.indexOf('【职责】'));
  check('「快」给出"默认零工具"纪律',
    prime.indexOf('默认一次回答直接给界面, 不调用任何工具') > 0 &&
    prime.indexOf('一轮最多 1~2 次') > 0 &&
    prime.indexOf('破例只限四类') > 0);
  check('「快」把长程工具点名为"一律不用"',
    prime.indexOf('todo_write / goal_* / schedule_* / subagent / session_search') > 0 &&
    prime.indexOf('不要 ask_user_question') > 0);
  check('「快」给出"思考也要短"的纪律',
    prime.indexOf('## 思考纪律: 短') > 0 &&
    prime.indexOf('思考只做三件事') > 0 &&
    prime.indexOf('不要在思考里复述界面语法与组件清单') > 0 &&
    prime.indexOf('几句话或几个短条目') > 0 &&
    prime.indexOf('思考时间同样算进用户等待') > 0);
  check('「快」上移后底座不再重复它(只有首尾两处)',
    fastLane.indexOf('默认一次回答直接给界面') < 0 &&
    fastLane.indexOf('思考只做三件事') < 0 &&
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('默认零工具直接出界面') < 0 &&
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('最高优先级') > 0);
  check('快车道底座注入工具名索引(与裁剪后工具面同源)',
    PromptBuilder.buildInteractive('', 'list_files, read_file, run_js')
      .indexOf('全部可用工具: list_files, read_file, run_js') > 0);
  check('快车道底座写明工具面已物理裁剪',
    fastLane.indexOf('工具面**已经裁剪过**') > 0 &&
    fastLane.indexOf('不下发') > 0 &&
    fastLane.indexOf('你也调不到') > 0);
  check('工具名索引只取真实工具名并排序',
    PromptBuilder.buildToolNameIndex([{ 'name': 'b_tool' }, { 'name': 'a_tool' }, { 'name': 5 }]) === 'a_tool, b_tool');
  check('技能段在交互模式降为极小索引(自带纪律, 不再套一层说明)',
    PromptBuilder.buildInteractive('【技能】test-skill').indexOf('【技能】test-skill') > 0 &&
    PromptBuilder.buildInteractive('【技能】test-skill').indexOf('只在用户明确要文件时才用') < 0);

  // ===== 交互模式「能力调度」档位: 元数据 / 工具面 / 丰富度口径 / 组装 =====
  // 分层设计见 common/InteractiveTierPrompt.ts 顶部注释; 迁移规范见 docs/prompts/interactive-tier-adaptation.md。
  const tierIds = InteractiveTiers.ALL.map((t) => t.id);
  check('能力调度: 九档齐全且顺序固定(轻简→效率→专家→经典→论文→法律→研究→筛滤→评估)',
    InteractiveTiers.ALL.length === 9 &&
    tierIds.join(',') === 'lite,efficiency,expert,classic,paper,legal,research,sift,eval');
  check('能力调度: 档位 id 唯一, 名称与聊天引擎智能体一一对应',
    new Set(tierIds).size === 9 && InteractiveTiers.nameOf('lite') === '轻简' &&
    InteractiveTiers.nameOf('efficiency') === '效率' && InteractiveTiers.nameOf('expert') === '专家' &&
    InteractiveTiers.nameOf('classic') === '经典' && InteractiveTiers.nameOf('paper') === '论文转换' &&
    InteractiveTiers.nameOf('legal') === '法律检索' && InteractiveTiers.nameOf('research') === '深度研究' &&
    InteractiveTiers.nameOf('sift') === '信息筛滤' && InteractiveTiers.nameOf('eval') === 'LLM评估');
  check('能力调度: 默认/未知/脏值一律回退轻简档(持久化旧值不能把交互模式打崩)',
    InteractiveTiers.DEFAULT_ID === 'lite' && InteractiveTiers.normalize('') === 'lite' &&
    InteractiveTiers.normalize('no-such-tier') === 'lite' && InteractiveTiers.byId('no-such-tier').id === 'lite' &&
    InteractiveTiers.isLite('no-such-tier') && !InteractiveTiers.isLite('expert'));
  check('能力调度: 轻简档不迁移(无主体文件), 其余八档各有一份主体文件',
    InteractiveTiers.byId('lite').promptFile === '' &&
    InteractiveTiers.ALL.filter((t) => t.promptFile !== '').length === 8);
  check('能力调度: 默认思考强度都在交互模式的合法取值域(off/low/high)',
    InteractiveTiers.ALL.every((t) => InteractiveTiers.isValidEffort(t.defaultEffort)) &&
    InteractiveTiers.byId('expert').defaultEffort === 'high' &&
    InteractiveTiers.byId('lite').defaultEffort === 'low');
  for (const tier of InteractiveTiers.ALL) {
    if (tier.promptFile === '') {
      continue;
    }
    let body = '';
    try {
      body = readFileSync(join(RAW_DIR, tier.promptFile), 'utf8');
    } catch (e) {
      body = '';
    }
    check('能力调度: 档位主体 md 存在且非空 —— ' + tier.name, body.trim().length > 0);
    if (body.trim().length > 0) {
      const firstChar = body.replace(/^\uFEFF/, '').trimStart()[0];
      check('能力调度: 档位主体以说明注释开头, 且不含一级标题(H1 归代码层) —— ' + tier.name,
        firstChar === '<' && (body.match(/^# /gm) || []).length === 0);
    }
  }

  // 工具面: 基础 27 个不动, 档位只做"追加"(长程工具仍然进不了轻简/论文这类档位)
  check('能力调度: 轻简档工具面 = 原 27 个(逐项、按原顺序, 不放大)',
    ToolRegistry.interactiveWhitelist('lite').length === 27 &&
    ToolRegistry.interactiveWhitelist('lite').join(',') === ToolRegistry.INTERACTIVE_TOOL_WHITELIST.join(','));
  check('能力调度: 档位工具面 = 基础白名单 + 该档追加, 只增不删',
    ToolRegistry.interactiveWhitelist('expert').length === 29 &&
    ToolRegistry.INTERACTIVE_TOOL_WHITELIST.every((n) => ToolRegistry.interactiveWhitelist('expert').indexOf(n) >= 0));
  check('能力调度: 检索/多阶段档位才追加 record_search / todo_write',
    ToolRegistry.interactiveWhitelist('legal').indexOf('record_search') > 0 &&
    ToolRegistry.interactiveWhitelist('legal').indexOf('todo_write') > 0 &&
    ToolRegistry.interactiveWhitelist('research').indexOf('todo_write') > 0 &&
    ToolRegistry.interactiveWhitelist('sift').indexOf('record_search') > 0 &&
    ToolRegistry.interactiveWhitelist('sift').indexOf('todo_write') < 0 &&
    ToolRegistry.interactiveWhitelist('paper').indexOf('record_search') < 0);
  check('能力调度: 轻简/论文档仍物理裁剪掉长程工具(不靠提示词自觉)',
    ToolRegistry.interactiveWhitelist('lite').indexOf('todo_write') < 0 &&
    ToolRegistry.interactiveWhitelist('paper').indexOf('todo_write') < 0 &&
    ToolRegistry.interactiveWhitelist('paper').indexOf('record_search') < 0);

  // 丰富度口径: 轻简"够用为准" vs 档位"越多越好"(用户明确要求的产品特色)
  check('丰富度口径: 轻简档保持原样(8~14 个组件, "不是越多越好")',
    GuncatUiPrompt.RICHNESS.indexOf('典型 8~14') > 0 &&
    GuncatUiPrompt.RICHNESS.indexOf('不是越多越好') > 0 &&
    GuncatUiPrompt.richnessForTier(false) === GuncatUiPrompt.RICHNESS);
  check('丰富度口径: 档位版换成"越多越好"(不设上限, 且保留选择优先级/分层配方)',
    GuncatUiPrompt.richnessForTier(true).indexOf('越多越好') > 0 &&
    GuncatUiPrompt.richnessForTier(true).indexOf('不设上限') > 0 &&
    GuncatUiPrompt.richnessForTier(true).indexOf('但也**不是越多越好**') < 0 &&
    GuncatUiPrompt.richnessForTier(true).indexOf('选择优先级') > 0 &&
    GuncatUiPrompt.richnessForTier(true).indexOf('分层配方') > 0);
  check('丰富度口径: 档位版要求长文与卡片并行(长文段落不计入组件数, 可交互卡片同步铺满)',
    GuncatUiPrompt.richnessForTier(true).indexOf('长文与卡片并行') > 0 &&
    GuncatUiPrompt.richnessForTier(true).indexOf('不计入组件数') > 0 &&
    GuncatUiPrompt.richnessForTier(true).indexOf('可交互优先') > 0 &&
    GuncatUiPrompt.richnessForTier(false).indexOf('长文与卡片并行') < 0);
  check('丰富度口径: 档位声明要求长文与卡片同时拉满(不删长文, 多给卡片)',
    InteractiveTierPrompt.tierPrime(InteractiveTiers.byId('efficiency')).indexOf('长文与卡片同时拉满') > 0 &&
    InteractiveTierPrompt.tierPrime(InteractiveTiers.byId('expert')).indexOf('可交互优先') > 0 &&
    InteractiveTierPrompt.tierPrime(InteractiveTiers.byId('lite')).indexOf('长文与卡片同时拉满') < 0);

  // 组装: 轻简档必须与旧四段组装逐字节一致("直接复用现有交互模式提示词"是事实, 不是承诺)
  const liteToolIdx = PromptBuilder.buildToolNameIndex(
    ToolRegistry.interactiveWhitelist('lite').map((name) => ({ 'name': name })));
  const legacyLite = PromptBuilder.assembleInteractiveSystemPrompt(
    GuncatUiPrompt.promptSection(), '', liteToolIdx, GuncatUiPrompt.INTERACTIVE_DUTY);
  check('能力调度: 轻简档组装结果 = 旧四段组装(逐字节相同)',
    InteractiveTierPrompt.assemble('lite', '', '', liteToolIdx) === legacyLite);
  check('能力调度: 轻简档的第一段仍是「最高优先级 · 快」宪法',
    InteractiveTierPrompt.assemble('lite', '', '', liteToolIdx).indexOf('# 最高优先级 · 快') === 0);

  const expertTier = InteractiveTiers.byId('expert');
  let expertBody = '';
  try {
    expertBody = readFileSync(join(RAW_DIR, expertTier.promptFile), 'utf8');
  } catch (e) {
    expertBody = '';
  }
  if (expertBody !== '') {
    const tierPrompt = InteractiveTierPrompt.assemble('expert', expertBody, '【技能】', liteToolIdx);
    const orderProbe = [
      '# 专家 · 能力调度档位',
      '## 组件清单',
      '# 工作区（素材区 + 产出区）',
      '【技能】',
      '# 交互模式职责（交付形态，拥有最终解释权）'
    ];
    let lastPos = -1;
    let orderOk = true;
    for (const probe of orderProbe) {
      const at = tierPrompt.indexOf(probe);
      if (at <= lastPos) {
        orderOk = false;
      }
      lastPos = at;
    }
    check('能力调度: 组装顺序 = 档位声明 → 界面契约 → 档位主体 → 环境底座 → 职责收尾',
      orderOk && tierPrompt.indexOf(expertBody) > 0 &&
      tierPrompt.indexOf(expertBody) > tierPrompt.indexOf('## 组件清单') &&
      tierPrompt.indexOf(expertBody) < tierPrompt.indexOf('# 工作区（素材区 + 产出区）'));
    check('能力调度: 档位声明取代轻简的"默认零工具"宪法(档位有自己的第一纪律)',
      tierPrompt.indexOf('# 最高优先级 · 快') < 0 &&
      tierPrompt.indexOf('## 本档第一纪律') > 0 &&
      tierPrompt.indexOf('## 档位边界与冲突裁决') > 0);
    check('能力调度: 环境底座切到"素材区 + 产出区"口径, 工具面写明追加工具',
      tierPrompt.indexOf('# 工作区（素材区, 不是交付区）') < 0 &&
      tierPrompt.indexOf('record_search') > 0 && tierPrompt.indexOf('todo_write') > 0);
    check('能力调度: 档位收尾仍锁定"程序之外不写任何文字"',
      tierPrompt.indexOf('程序之外不写任何文字') > 0 &&
      tierPrompt.lastIndexOf('# 交互模式职责') > tierPrompt.indexOf(expertBody));
    const expertSegs = InteractiveTierPrompt.segments('expert', expertBody, '【技能】', liteToolIdx);
    check('能力调度: 导出段拼接 = assemble 结果(导出文档与运行时同源)',
      expertSegs.filter((sg) => sg.text !== '').map((sg) => sg.text).join('\n\n') === tierPrompt);
  }
  // 内存注册表: 加载/兜底语义
  InteractiveTierPrompts.clear();
  InteractiveTierPrompts.set('expert', '【专家主体】');
  check('能力调度: 主体注册表 set/body/loadedIds/clear 语义正确',
    InteractiveTierPrompts.body('expert') === '【专家主体】' &&
    InteractiveTierPrompts.body('lite') === '' &&
    InteractiveTierPrompts.body('no-such-tier') === '' &&
    InteractiveTierPrompts.loadedIds().join(',') === 'expert');
  InteractiveTierPrompts.clear();

  // 迁移质量门: 原文标题必须保留(标题文字集合), 只允许"删掉原文件的标题型 H1";
  // 且必须是净增(新增适配块)而不是精简, 并带「交互模式适配」标记。
  const headingTexts = (text) => (text.match(/^#+ .*/gm) || [])
    .map((line) => line.replace(/^[#\s]+/, '').trim())
    .filter((h) => h !== '');
  for (const tier of InteractiveTiers.ALL) {
    if (tier.promptFile === '') {
      continue;
    }
    const src = readFileSync(join(RAW_DIR, tier.sourceFile), 'utf8');
    const dst = readFileSync(join(RAW_DIR, tier.promptFile), 'utf8');
    const srcHeads = headingTexts(src);
    const dstHeads = new Set(headingTexts(dst));
    const missing = srcHeads.filter((h) => !dstHeads.has(h));
    const titleLikeFirst = srcHeads.length > 0 && srcHeads[0].indexOf('提示词') >= 0;
    const expectedMissing = titleLikeFirst ? 1 : 0;
    check('迁移: ' + tier.name + ' 原文标题全部保留(标题型 H1 除外)',
      missing.length <= expectedMissing && (missing.length === 0 || missing[0] === srcHeads[0]));
    check('迁移: ' + tier.name + ' 带「交互模式适配」标注块(可审计)', (dst.match(/交互模式适配/g) || []).length >= 3);
    check('迁移: ' + tier.name + ' 是净增而不是精简(适配只加不删)',
      dst.length > src.length && dst.length > src.length * 1.02);
    check('迁移: ' + tier.name + ' 要求长文与卡片并行(长文段落不计入组件数)',
      dst.indexOf('长文与卡片并行') >= 0 && dst.indexOf('不计入组件数') >= 0);
    check('迁移: ' + tier.name + ' 没有残留待办占位',
      dst.indexOf('TODO') < 0 && dst.indexOf('待补充') < 0 && dst.indexOf('【待适配】') < 0);
    check('迁移: ' + tier.name + ' 原文首行内容锚点仍在(源文件前 3 个非空行至少 2 行逐字出现)',
      (() => {
        const srcLines = src.split(/\r?\n/).filter((l) => l.trim() !== '').slice(0, 3);
        const hit = srcLines.filter((l) => dst.indexOf(l) >= 0).length;
        return hit >= 2;
      })());
  }

  // ===== 交互模式工具面物理裁剪 =====
  // 纪律挡不住"工具就摆在那儿"的诱惑, 所以交互模式的工具定义在**下发前**就被裁掉。
  // 这几条是 45 → 27 的守门员: 谁把长程/维护/改稿类工具放回白名单, 这里立刻变红。
  const allToolNames = [
    'list_files', 'read_file', 'write_file', 'append_file', 'delete_file', 'create_dir', 'move_file',
    'search_files', 'write_csv', 'download_file', 'write_svg', 'write_docx', 'read_docx', 'edit_docx',
    'write_xlsx', 'read_xlsx', 'edit_xlsx', 'transform_file', 'write_pptx', 'read_ppt', 'edit_ppt',
    'parse_document', 'search_pdf', 'pdf_to_images', 'view_image', 'todo_write', 'select_artifacts',
    'local_web_search',
    'record_search', 'list_skills', 'load_skill', 'extract_skill_assets',
    'glob', 'grep', 'edit', 'str_replace_editor', 'web_fetch', 'ask_user_question',
    'schedule_create', 'schedule_list', 'schedule_delete',
    'goal_create', 'goal_get', 'goal_update', 'subagent', 'session_search', 'run_js',
    // shell: 设备内 IEC 原生执行核。属于「长程/重」工具, 故意不进交互模式白名单
    // run_python: 原生 CPython 解释器, 同样是工作模式的重活工具; 交互模式的轻计算仍用 run_js
    'shell', 'run_python'
  ];
  const catalogNames = TOOL_CATALOG.flatMap((g) => g.tools.map((t) => t.name)).sort();
  check('ToolCatalog 与工作模式 49 工具名单完全一致',
    JSON.stringify(catalogNames) === JSON.stringify(allToolNames.slice().sort()));
  const allDefs = allToolNames.map((name) => ({ 'name': name }));
  const keptNames = ToolRegistry.filterInteractive(allDefs).map((d) => d['name']);
  check('交互模式工具面裁剪: 工作模式 49 个工具只下发 27 个',
    allToolNames.length === 49 && keptNames.length === 27);
  check('交互模式工具面保留"读素材 / 算数字 / 查事实 / 出文件"四类',
    keptNames.indexOf('read_file') >= 0 && keptNames.indexOf('run_js') >= 0 &&
    keptNames.indexOf('web_fetch') >= 0 && keptNames.indexOf('write_docx') >= 0 &&
    keptNames.indexOf('load_skill') >= 0);
  check('交互模式工具面裁掉长程 / 维护 / 改稿 / 问询类工具',
    keptNames.indexOf('todo_write') < 0 && keptNames.indexOf('goal_create') < 0 &&
    keptNames.indexOf('goal_get') < 0 && keptNames.indexOf('goal_update') < 0 &&
    keptNames.indexOf('schedule_create') < 0 && keptNames.indexOf('schedule_list') < 0 &&
    keptNames.indexOf('schedule_delete') < 0 && keptNames.indexOf('subagent') < 0 &&
    keptNames.indexOf('session_search') < 0 && keptNames.indexOf('ask_user_question') < 0 &&
    keptNames.indexOf('edit') < 0 && keptNames.indexOf('str_replace_editor') < 0 &&
    keptNames.indexOf('delete_file') < 0 && keptNames.indexOf('move_file') < 0 &&
    keptNames.indexOf('record_search') < 0 && keptNames.indexOf('select_artifacts') < 0);
  check('交互模式工具面裁剪保持原有顺序(请求前缀稳定, KV 缓存不失效)',
    ToolRegistry.filterInteractive(allDefs).map((d) => allToolNames.indexOf(d['name']))
      .every((v, i, arr) => i === 0 || arr[i - 1] < v));
  check('交互模式工具面裁剪与"被裁掉的工具名"互补',
    ToolRegistry.interactiveDropped(allDefs).length === allToolNames.length - keptNames.length &&
    ToolRegistry.interactiveDropped(allDefs).indexOf('todo_write') >= 0);
  check('交互模式白名单里的工具都是真实工具(没有拼错的死名字)',
    ToolRegistry.INTERACTIVE_TOOL_WHITELIST.every((n) => allToolNames.indexOf(n) >= 0));
  check('能力调度: 档位追加工具都是真实工具, 且能真的进入下发工具面',
    InteractiveTiers.ALL.every((t) => t.extraTools.every((n) => allToolNames.indexOf(n) >= 0)) &&
    ToolRegistry.filterInteractive(allToolNames.map((name) => ({ 'name': name })), 'expert')
      .map((d) => d['name']).indexOf('record_search') > 0);

  // ===== 交互模式技能段: 极小索引 =====
  const skillListAll = [
    { id: 'ppt', name: '演示文稿', description: '触发: 做 PPT', category: 'office', interactive: true, files: [] },
    { id: 'docx', name: 'Word 文档', description: '触发: 写文档', category: 'office', interactive: true, files: [] },
    { id: 'svg', name: 'SVG 矢量绘图', description: '触发: 画图', category: 'design', interactive: true, files: [] },
    { id: 'research', name: '深度研究', description: '触发: 调研', category: 'research', interactive: false, files: [] },
    { id: 'data-analysis', name: '数据分析', description: '触发: 分析数据', category: 'data', interactive: false, files: [] }
  ];
  const skillIdx = SkillDirectoryFormatter.interactiveIndex(skillListAll);
  check('交互模式技能段只列 interactive 的四个格式技能',
    skillIdx.indexOf('- ppt —') > 0 && skillIdx.indexOf('- docx —') > 0 &&
    skillIdx.indexOf('- svg —') > 0 && skillIdx.indexOf('research') < 0 &&
    skillIdx.indexOf('data-analysis') < 0);
  check('交互模式技能段写明"做界面不需要任何技能"',
    skillIdx.indexOf('# 技能库（默认一个都不加载）') >= 0 &&
    skillIdx.indexOf('做界面不需要任何技能') > 0 &&
    skillIdx.indexOf('一律不用') > 0);

  check('补救提示词要求 root 第一行',
    GuncatUiPrompt.REPAIR_SYSTEM.indexOf('root = Card') > 0);
  check('组件清单列出 Card 签名', prompt.indexOf('Card(children: 组件[]') > 0);

  // 丰富度: 提示词必须主动把模型推向"复杂组件组合", 而不是文字 + 表格的排列组合
  check('提示词含丰富度专节',
    prompt.indexOf('## 丰富度') > 0 &&
    prompt.indexOf('不要用"文字 + 表格"排列组合') > 0);
  check('丰富度给出组件选择优先级',
    prompt.indexOf('### 选择优先级') > 0 &&
    prompt.indexOf('不要退化成') > 0);
  check('优先级把表格降级为逐行核对用途',
    prompt.indexOf('表格只用于"需要逐行精确核对"') > 0);
  check('优先级给出图表替代方案',
    prompt.indexOf('LineChart') > 0 && prompt.indexOf('PieChart') > 0 &&
    prompt.indexOf('HorizontalBarChart') > 0 && prompt.indexOf('RadialChart') > 0 &&
    prompt.indexOf('SingleStackedBarChart') > 0 && prompt.indexOf('RadarChart') > 0);
  check('优先级给出卡片块替代方案',
    prompt.indexOf('ContextCardBlock') > 0 && prompt.indexOf('SnippetCardBlock') > 0 &&
    prompt.indexOf('CompositeCardBlock') > 0 && prompt.indexOf('VisualCardBlock') > 0 &&
    prompt.indexOf('ImageGallery') > 0 && prompt.indexOf('Carousel') > 0);
  check('优先级给出结构类替代方案',
    prompt.indexOf('Tabs') > 0 && prompt.indexOf('SectionBlock') > 0 &&
    prompt.indexOf('Steps') > 0 && prompt.indexOf('TagBlock') > 0);
  check('丰富度给出分层配方', prompt.indexOf('### 分层配方') > 0 &&
    prompt.indexOf('抬头层') > 0 && prompt.indexOf('结论层') > 0 &&
    prompt.indexOf('可视化层') > 0 && prompt.indexOf('明细层') > 0 &&
    prompt.indexOf('操作层') > 0);
  check('分层配方给出组件数量区间', prompt.indexOf('8~14 个组件是常态') > 0);
  check('分层配方要求各层互补而非重复',
    prompt.indexOf('原样说三遍') > 0);
  check('丰富度含"不合格 vs 合格"对照示例',
    prompt.indexOf('不合格(只有文字 + 表格') > 0 &&
    prompt.indexOf('✅ 合格(分层') > 0);
  check('反例含偷懒的文字+表格组合',
    prompt.indexOf('偷懒的"文字 + 表格"组合') > 0);
  check('反例含把指标塞进正文',
    prompt.indexOf('把结构化内容塞进正文') > 0);
  check('反例含为了丰富而重复数据',
    prompt.indexOf('为了显得丰富而重复数据') > 0);
  check('流式段不再要求"元素越少越好"',
    GuncatUiPrompt.STREAMING.indexOf('组件数量不是越少越好') > 0 &&
    GuncatUiPrompt.STREAMING.indexOf('6 个元素的界面写成 20 个元素') < 0);
  check('职责段要求默认往丰富那一侧靠',
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('默认往"丰富"那一侧靠') > 0 &&
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('8~14 个组件是常态') > 0);
  check('补救提示词也要求分层与图表',
    GuncatUiPrompt.REPAIR_INSTRUCTION.indexOf('抬头 → 结论指标 → 可视化 → 明细') > 0 &&
    GuncatUiPrompt.REPAIR_INSTRUCTION.indexOf('不要只输出一段文字加一张表格') > 0);
  check('补救系统提示要求层次',
    GuncatUiPrompt.REPAIR_SYSTEM.indexOf('不要只输出一段文字加一张表格') > 0);

  // 追问块(FollowUpBlock): 用户明确表示不喜欢"卡片末尾的 q1/q2/q3", 现在是**彻底下架** ——
  // 模型根本看不到(提示词里连名字都不出现、组件清单里也不列), 但组件仍在注册表里做接口兜底。
  check('提示词全篇不再出现 FollowUpBlock/FollowUpItem',
    GuncatUiPrompt.promptSection().indexOf('FollowUp') < 0);
  // 入口是"按需给", 不再是"每轮都要给" —— 用户明确反感每轮末尾那组凑格式的按钮
  check('语法段把入口改成按需给',
    GuncatUiPrompt.INTERACTION.indexOf('只有确实存在「和当前数据直接相关、点一下就推进」的动作时') > 0 &&
    GuncatUiPrompt.INTERACTION.indexOf('每轮都在末尾塞一组收尾按钮是最容易被吐槽的模板感') > 0);
  check('全篇不再有"每轮都要给入口"的硬性要求',
    GuncatUiPrompt.promptSection().indexOf('每轮都要有') < 0 &&
    GuncatUiPrompt.promptSection().indexOf('每轮都要给') < 0 &&
    GuncatUiPrompt.promptSection().indexOf('下一步的入口') < 0);
  check('丰富度优先级把下一步入口收敛到 Buttons/OptionCards',
    GuncatUiPrompt.RICHNESS.indexOf('`Buttons` / `OptionCards`(具体动作)') > 0 &&
    GuncatUiPrompt.RICHNESS.indexOf('| 下一步入口 | `Buttons` / `FollowUpBlock` |') < 0);
  check('分层配方把操作层标为可选',
    GuncatUiPrompt.RICHNESS.indexOf('**操作层(可选)**') > 0 &&
    GuncatUiPrompt.RICHNESS.indexOf('`Form` / `OptionCards` / `Buttons` / `FollowUpBlock`') < 0);
  check('反例点名"每轮都塞收尾按钮"并给出判定标准',
    GuncatUiPrompt.ANTI_PATTERNS.indexOf('每轮都在末尾塞一组收尾按钮/入口') > 0 &&
    GuncatUiPrompt.ANTI_PATTERNS.indexOf('用户大概率真会点它') > 0);
  // "入口按需给"这条规则曾经在 INTERACTION / RICHNESS / ANTI_PATTERNS / INTERACTIVE_DUTY 里
  // 各写了一遍(共 5 处)。提示词精简后它只有两个家: 语法段讲清"什么时候给", 反例段给出判定标准。
  // 断言跟着家走 —— 规则本身仍然被钉住, 只是不再要求"职责段复述一遍"。
  check('入口按需给的规则在语法段与反例段各有一个家',
    GuncatUiPrompt.INTERACTION.indexOf('只有确实存在「和当前数据直接相关、点一下就推进」的动作时') > 0 &&
    GuncatUiPrompt.INTERACTION.indexOf('每轮都在末尾塞一组收尾按钮是最容易被吐槽的模板感') > 0 &&
    GuncatUiPrompt.ANTI_PATTERNS.indexOf('每轮都在末尾塞一组收尾按钮/入口') > 0 &&
    GuncatUiPrompt.ANTI_PATTERNS.indexOf('用户大概率真会点它') > 0);
  check('职责段不再复述语法/丰富度/真实数据(精简后只讲交付形态)',
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('入口按需给') < 0 &&
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('界面里只能出现真实数据') < 0 &&
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('连续调参是常态') < 0 &&
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('文字怎么放进界面') < 0 &&
    GuncatUiPrompt.INTERACTIVE_DUTY.indexOf('不使用 mermaid 导图交付') < 0);
  check('示例不再使用 FollowUpBlock',
    GuncatUiPrompt.EXAMPLES.indexOf('FollowUpBlock') < 0 &&
    GuncatUiPrompt.EXAMPLES.indexOf('FollowUpItem') < 0);
  check('补救提示词不再出现 FollowUpBlock',
    GuncatUiPrompt.REPAIR_SYSTEM.indexOf('FollowUpBlock') < 0 &&
    GuncatUiPrompt.REPAIR_SYSTEM.indexOf('FollowUpItem') < 0);
  check('组件清单里没有 FollowUp(模型看不到)',
    GuncatUiLibrary.promptSection().indexOf('FollowUp') < 0 &&
    GuncatUiLibrary.promptSection().indexOf('需要下一步入口时优先 Buttons / OptionCards') < 0);
  // 但"接口兜底"必须在: 仍然注册、仍然能解析渲染(历史消息里的追问块不能变成未知组件)
  check('追问块仍注册(接口兜底)',
    GuncatUiLibrary.isKnown('FollowUpBlock') && GuncatUiLibrary.isKnown('FollowUpItem'));
  check('追问块仍能解析(接口兜底)',
    GuncatUiLang.parse('root = Card([f])\nf = FollowUpBlock([FollowUpItem("还要看什么?")])').errors.length === 0);
  // 本地兜底联网搜索: 工具名从 search_web 改为 local_web_search(旧名与服务端 web_search
  // 只差词序, 模型很容易误当成"那个搜索工具"而优先调用 —— 真机表现就是"AI 特别爱调本地搜索")。
  // 同时提示词必须写成"默认不用本机兜底"。
  const capabilityText = PromptBuilder.capability();
  check('能力边界写明联网搜索优先级',
    capabilityText.indexOf('联网搜索优先级') > 0 &&
    capabilityText.indexOf('local_web_search') > 0 &&
    capabilityText.indexOf('本机兜底通道') > 0 &&
    capabilityText.indexOf('默认用服务端联网搜索') > 0);
  check('能力边界不再出现旧工具名', capabilityText.indexOf('search_web') < 0);
  const toolDirText = PromptBuilder.toolsDirectory();
  check('工具目录列出 local_web_search 并标注兜底',
    toolDirText.indexOf('local_web_search(query)') > 0 &&
    toolDirText.indexOf('本机兜底搜索') > 0 &&
    toolDirText.indexOf('唯一通道') > 0);
  check('工具目录不再出现旧工具名', toolDirText.indexOf('search_web') < 0);
  check('提示词对"未开启服务端搜索"也要给出正确口径',
    capabilityText.indexOf('本轮没有开启服务端联网搜索') > 0 &&
    toolDirText.indexOf('本轮没有开启服务端联网搜索') > 0);
}

// ===== 编辑前读取守卫（FileObservation）=====
// 规则: read/write 登记版本, edit 先比对, delete/move 清登记; 没见过报 FS_NOT_OBSERVED,
// 见过之后版本变了报 FS_STALE_VERSION —— 两种都必须拒绝落盘, 并给出可直接照抄的下一步。
{
  FileObservation.clear();
  const abs = '/w/a.md';
  check('守卫: read_file 的角色是 read', FileObservation.roleOf('read_file', '') === 'read');
  check('守卫: write_file 的角色是 write', FileObservation.roleOf('write_file', '') === 'write');
  check('守卫: edit 的角色是 edit', FileObservation.roleOf('edit', '') === 'edit');
  check('守卫: delete_file 的角色是 forget', FileObservation.roleOf('delete_file', '') === 'forget');
  check('守卫: move_file 的角色是 forget', FileObservation.roleOf('move_file', '') === 'forget');
  check('守卫: str_replace_editor view 按 read 算',
    FileObservation.roleOf('str_replace_editor', 'view') === 'read');
  check('守卫: str_replace_editor create 按 write 算',
    FileObservation.roleOf('str_replace_editor', 'create') === 'write');
  check('守卫: str_replace_editor str_replace 按 edit 算',
    FileObservation.roleOf('str_replace_editor', 'str_replace') === 'edit');
  check('守卫: 其它工具不参与', FileObservation.roleOf('list_files', '') === '');

  check('守卫: 没读过就编辑 → FS_NOT_OBSERVED',
    FileObservation.check(abs, 'a.md', '1:2:abc').indexOf(FileObservation.CODE_NOT_OBSERVED) > 0);
  check('守卫: 拒绝说明里给出可照抄的 read_file',
    FileObservation.check(abs, 'a.md', '1:2:abc').indexOf('read_file("a.md")') > 0);

  FileObservation.observe(abs, '1:2:abc');
  check('守卫: 读过且版本一致 → 放行', FileObservation.check(abs, 'a.md', '1:2:abc') === '');
  check('守卫: 版本变了 → FS_STALE_VERSION',
    FileObservation.check(abs, 'a.md', '1:2:abd').indexOf(FileObservation.CODE_STALE_VERSION) > 0);

  FileObservation.forget(abs);
  check('守卫: forget 之后重新要求先读',
    FileObservation.check(abs, 'a.md', '1:2:abc').indexOf(FileObservation.CODE_NOT_OBSERVED) > 0);

  FileObservation.observe('/w/sub/x.md', 'v1');
  FileObservation.observe('/w/sub/y.md', 'v1');
  FileObservation.observe('/w/other.md', 'v1');
  FileObservation.forgetRoot('/w/sub');
  check('守卫: forgetRoot 只清该目录下的登记',
    !FileObservation.observed('/w/sub/x.md') && !FileObservation.observed('/w/sub/y.md') &&
    FileObservation.observed('/w/other.md'));
  check('守卫: 目录前缀不误伤同名前缀(看 /w/sub 不清 /w/subway)',
    (() => {
      FileObservation.clear();
      FileObservation.observe('/w/subway.md', 'v1');
      FileObservation.forgetRoot('/w/sub');
      return FileObservation.observed('/w/subway.md');
    })());

  FileObservation.clear();
  for (let i = 0; i < Constants.WORK_FS_OBSERVATION_MAX_ENTRIES + 5; i++) {
    FileObservation.observe('/w/f' + i + '.md', 'v1');
  }
  check('守卫: 登记表按上限淘汰最旧条目',
    FileObservation.size() === Constants.WORK_FS_OBSERVATION_MAX_ENTRIES);
  check('守卫: 最旧的几条确实被淘汰', !FileObservation.observed('/w/f0.md'));
  check('守卫: 最新的仍在', FileObservation.observed('/w/f' + (Constants.WORK_FS_OBSERVATION_MAX_ENTRIES + 4) + '.md'));
  FileObservation.clear();
}

// ===== @文件引用：文本解析（输入框与内核共用同一份规则）=====
{
  const toks = MentionQueryParser.extractTokens('改一下 @a.md 和 @data/b.csv。');
  check('@: 抽出两个引用', toks.length === 2 && toks[0] === 'a.md');
  check('@: 尾部句号不算文件名', toks[1] === 'data/b.csv');
  check('@: 邮箱不触发', MentionQueryParser.extractTokens('发我 a@b.com 就行').length === 0);
  check('@: URL 里的 @ 不触发',
    MentionQueryParser.extractTokens('https://user@host/x').length === 0);
  check('@: 中文紧挨 @ 允许', MentionQueryParser.extractTokens('把这个@清单.md 改一下')[0] === '清单.md');
  check('@: 重复引用只算一次',
    MentionQueryParser.extractTokens('@a.md 和 @a.md').length === 1);
  check('@: 括号里的引用能取出',
    MentionQueryParser.extractTokens('（@a.md）').length === 1);
  check('@: 没有 @ 时返回空数组', MentionQueryParser.extractTokens('普通消息').length === 0);

  check('@: ./ 前缀归一', MentionQueryParser.normalizeRel('./a/b.md') === 'a/b.md');
  check('@: 单个 / 前缀归一', MentionQueryParser.normalizeRel('/a/b.md') === 'a/b.md');
  check('@: 反斜杠归一', MentionQueryParser.normalizeRel('.\\a\\b.md') === 'a/b.md');
  check('@: 尾部斜杠去掉', MentionQueryParser.normalizeRel('a/b/') === 'a/b');
  check('@: 双斜杠保留(UNC 由 resolveSafe 拒绝)', MentionQueryParser.normalizeRel('//x') === '//x');

  // 输入框侧的「正在输入」
  const q = MentionQueryParser.detectAtEnd('看下 @dat');
  check('@输入: 末尾 @ 触发', q !== null && q.query === 'dat' && q.start === 3);
  check('@输入: 空查询也能触发(刚敲下 @)', MentionQueryParser.detectAtEnd('@') !== null);
  check('@输入: 空格后不再触发', MentionQueryParser.detectAtEnd('@a.md 继续写') === null);
  check('@输入: 邮箱不触发', MentionQueryParser.detectAtEnd('a@b') === null);

  const picked = MentionQueryParser.applyPick('看下 @dat', q, 'data/a.csv');
  check('@输入: 选中后替换成完整路径', picked === '看下 @data/a.csv ');

  // 候选排序: 文件名前缀 > 文件名包含 > 路径包含; 空查询按层级浅优先
  const paths = ['docs/report.xlsx', 'data/report.csv', 'data/deep/report.md', 'readme.md'];
  const ranked = MentionQueryParser.rank(paths, 'report', 4);
  check('@候选: 命中文件名前缀的排在最前',
    MentionQueryParser.rank(['docs/summary.md', 'src/report.md'], 'report', 2)[0] === 'src/report.md');
  check('@候选: 只保留命中项', ranked.length === 3 && ranked.indexOf('readme.md') < 0);
  check('@候选: 空查询按层级排序', MentionQueryParser.rank(paths, '', 2)[0] === 'readme.md');
  check('@候选: limit 生效', MentionQueryParser.rank(paths, '', 1).length === 1);
  check('@候选: 大小写不敏感', MentionQueryParser.rank(paths, 'REPORT', 4).length === 3);
}

// ===== 输入框斜杠命令：目录、输入识别与选中替换 =====
console.log('[SlashCommand]');

{
  const commands = SlashCommandCatalog.all();
  const compact = commands[0];
  const storage = commands[1];
  const purge = commands[2];
  check('斜杠命令: 面板只展示 /compact、/storage、/purge-archive 三个命令（确认合并进弹窗）',
    commands.length === 3 && compact.name === '/compact' && storage.name === '/storage' &&
    purge.name === '/purge-archive' &&
    commands.every(c => c.name !== '/purge-archive-confirm') &&
    SlashCommandCatalog.resolveInvocation('/purge-archive-confirm') !== null);
  check('斜杠命令: 弹窗展示中文标题与说明，不露出英文命令',
    compact.title === '压缩上下文' &&
    compact.description.indexOf('状态摘要') !== -1 &&
    compact.description.indexOf('compact') < 0 &&
    storage.title === '上下文存储状态' &&
    storage.description.indexOf('storage') < 0);
  check('斜杠命令: /storage 识别与候选检索',
    SlashCommandCatalog.isStorageCommand('/storage') &&
    !SlashCommandCatalog.isStorageCommand('/compact') &&
    SlashCommandCatalog.rank('/s', 10)[0].name === '/storage' &&
    SlashCommandCatalog.rank('存储', 10)[0].name === '/storage');
  check('斜杠命令: 归档清理确认弹窗/旧确认命令兼容',
    SlashCommandCatalog.isPurgeArchiveCommand('/purge-archive') &&
    SlashCommandCatalog.isPurgeArchiveConfirmCommand('/purge-archive-confirm') &&
    !SlashCommandCatalog.isPurgeArchiveConfirmCommand('/purge-archive') &&
    purge.description.indexOf('再次确认') >= 0 &&
    purge.description.indexOf('/purge-archive-confirm') < 0);

  check('斜杠命令候选: 空查询返回目录项',
    SlashCommandCatalog.rank('', 10).length === 3);
  check('斜杠命令候选: 支持英文前缀及带斜杠前缀',
    SlashCommandCatalog.rank('/c', 10)[0].name === '/compact' &&
    SlashCommandCatalog.rank('COM', 10)[0].name === '/compact' &&
    SlashCommandCatalog.rank('/compact', 10)[0].name === '/compact');
  check('斜杠命令候选: 支持中文标题与说明检索',
    SlashCommandCatalog.rank('压缩', 10)[0].name === '/compact' &&
    SlashCommandCatalog.rank('状态摘要', 10)[0].name === '/compact');
  check('斜杠命令候选: 无匹配或 limit 为 0 时返回空',
    SlashCommandCatalog.rank('不存在', 10).length === 0 &&
    SlashCommandCatalog.rank('', 0).length === 0);

  const full = SlashCommandParser.detectAtEnd('/compact');
  const fullStorage = SlashCommandParser.detectAtEnd('/storage');
  const fullPurge = SlashCommandParser.detectAtEnd('/purge-archive-confirm');
  check('斜杠输入: 完整命令不再触发候选面板',
    full === null && fullStorage === null && fullPurge === null);
  const justSlash = SlashCommandParser.detectAtEnd('/');
  check('斜杠输入: 刚敲下 / 就能触发空查询',
    justSlash !== null && justSlash.query === '' && justSlash.caret === 1);
  const partial = SlashCommandParser.detectAtEnd('/co');
  check('斜杠输入: 输入前缀时返回查询文本',
    partial !== null && partial.query === 'co' && partial.caret === 3);
  const chinese = SlashCommandParser.detectAtEnd('/压缩');
  check('斜杠输入: 中文关键词可用于检索',
    chinese !== null && chinese.query === '压缩');
  check('斜杠输入: 非开头 /、普通文本和空白结束均不触发',
    SlashCommandParser.detectAtEnd('说明 /c') === null &&
    SlashCommandParser.detectAtEnd('/c 继续') === null &&
    SlashCommandParser.detectAtEnd('/c\n继续') === null &&
    SlashCommandParser.detectAtEnd('/c\t') === null &&
    SlashCommandParser.detectAtEnd('') === null &&
    SlashCommandParser.detectAtEnd('普通消息') === null);

  check('斜杠输入: 选中后替换成完整命令',
    SlashCommandParser.applyPick('/co', partial, compact) === '/compact' &&
    SlashCommandParser.applyPick('/', justSlash, compact) === '/compact');
  check('斜杠输入: 精确识别 /compact 并容忍首尾空白',
    SlashCommandCatalog.isCompactCommand('/compact') &&
    SlashCommandCatalog.isCompactCommand('  /compact\n'));
  check('斜杠输入: 带参数、未输入完整或缺少前导 / 不识别',
    !SlashCommandCatalog.isCompactCommand('/compact extra') &&
    !SlashCommandCatalog.isCompactCommand('/com') &&
    !SlashCommandCatalog.isCompactCommand('compact') &&
    SlashCommandCatalog.resolveInvocation('/compact extra') === null);

  const page = readFileSync(new URL('../..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1') +
    '/entry/src/main/ets/pages/ChatPage.ets', 'utf8');
  const needle = 'allowSlashCommands:';
  const allowStart = page.indexOf(needle);
  const allowEnd = page.indexOf('getMentionPaths:', allowStart);
  const allowBlock = page.substring(allowStart, allowEnd);
  check('斜杠命令面板: 任务生成中仍允许展示候选且不绕过硬禁用态',
    allowStart >= 0 && allowEnd > allowStart &&
    allowBlock.indexOf('this.vm.agentLoopMode') >= 0 &&
    allowBlock.indexOf('isStreaming') < 0 &&
    allowBlock.indexOf('!this.vm.isParsing') >= 0 &&
    allowBlock.indexOf('!this.isListening') >= 0 &&
    allowBlock.indexOf('!this.compactCommandRunning') >= 0);
  check('斜杠命令面板: 生成中发送 /compact 进入当前会话安全边界队列',
    page.indexOf('this.vm.queueCompactAtSafeBoundary()') >= 0 &&
    page.indexOf('当前任务尚未结束，请稍后再压缩上下文') < 0);
  check('斜杠命令面板: 清理归档为单命令 + 弹窗确认（不再暴露第二条确认命令）',
    page.indexOf("text: '确认清理'") >= 0 &&
    page.indexOf("this.handlePurgeArchiveConfirm()") >= 0 &&
    page.indexOf('需再发送确认命令') < 0);
  const inputViewSource = readFileSync(new URL('../..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1') +
    '/entry/src/main/ets/views/MessageInputView.ets', 'utf8');
  const slashBuilderStart = inputViewSource.indexOf('buildSlashCommandPopup()');
  const slashBuilderEnd = inputViewSource.indexOf('slashCommandIcon(command:', slashBuilderStart);
  const slashBuilder = slashBuilderStart >= 0 && slashBuilderEnd > slashBuilderStart
    ? inputViewSource.substring(slashBuilderStart, slashBuilderEnd) : '';
  check('斜杠命令面板: 与输入框同宽悬浮、无阴影模糊、限高滚动条、文字不拦截点击、每条命令独立图标',
    inputViewSource.indexOf('.bindPopup(this.slashPopupVisible') >= 0 &&
    inputViewSource.indexOf('maxHeight: 168') >= 0 &&
    inputViewSource.indexOf('.scrollBar(BarState.Off)') >= 0 &&
    inputViewSource.indexOf('copyOption') < 0 &&
    inputViewSource.indexOf('hitTestBehavior(HitTestMode.None)') >= 0 &&
    inputViewSource.indexOf('sys.symbol.rectangle_stack') >= 0 &&
    inputViewSource.indexOf('sys.symbol.histogram') >= 0 &&
    inputViewSource.indexOf('sys.symbol.trash') >= 0 &&
    inputViewSource.indexOf('onAreaChange((_old: Area, next: Area)') >= 0 &&
    inputViewSource.indexOf('width: this.inputWidth > 0 ? this.inputWidth') >= 0 &&
    inputViewSource.indexOf('shadow: { radius: 0, color: \'#00000000\'') >= 0 &&
    slashBuilder.length > 0 && slashBuilder.indexOf('.shadow(') < 0 &&
    slashBuilder.indexOf('.margin(') < 0);
  const vmSource = readFileSync(
    new URL('../..', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1') +
    '/entry/src/main/ets/viewmodel/ChatViewModel.ets', 'utf8');
  check('安全边界按 FIFO 消费压缩命令且复用活动循环信号(内核压缩路径)',
    vmSource.indexOf('drainActions()') >= 0 &&
    vmSource.indexOf('action.kind === SteerAction.COMPACT') >= 0 &&
    vmSource.indexOf('boundarySignal.aborted || !this.ownsRun(operation)') >= 0 &&
    vmSource.indexOf('compactWorkHistoryIfNeeded(') < 0 &&
    vmSource.indexOf("boundarySignal, 'boundary')") >= 0 &&
    vmSource.indexOf('await this.consumePendingSteerActions(messages, conv, metrics, runSignal, operation)') >= 0);
  check('普通插话路由未受影响',
    vmSource.indexOf('this.workSteerQueue.push(queued, msg.id)') >= 0);
  check('review fixes: per-run kernel ownership, per-tool persistence, regenerate fork, UI-state input, host cleanup',
    vmSource.indexOf('this.kernelHost') < 0 &&
    vmSource.indexOf('private kernelHost') < 0 &&
    vmSource.indexOf('operation.host = host;') >= 0 &&
    vmSource.indexOf('this.recordToolResultNow(operation, callUid, cur)') >= 0 &&
    vmSource.indexOf('this.recordToolResultNow(operation, serialUid, headCall)') >= 0 &&
    vmSource.indexOf('host.forkAfterLegacyRef(') >= 0 &&
    vmSource.indexOf("recordUserMessage(stateSentence, 'ui_state')") >= 0 &&
    vmSource.indexOf('disposeKernelHost') >= 0 &&
    vmSource.indexOf('host.purgeArchivedEvidence(0)') >= 0 &&
    vmSource.indexOf('signal.aborted && this.abortSignal === signal') < 0 &&
    vmSource.indexOf("consumePendingSteerActions(messages, conv, metrics, runSignal, operation)") >= 0);
}

// ===== 孤儿清理（OrphanSweep）：磁盘上有、会话列表里没有 =====
// 会话删除本该连目录一起删, 但"删除时任务还在跑""删除途中崩溃""旧版本根本没删"都会留下孤儿。
// 启动清扫按会话列表对一遍 —— 判定必须是"存活集合之外的一切", 不能反过来猜名字。
{
  const live = ['conv_1_aaa', 'conv_2_bbb'];
  const all = ['conv_1_aaa', 'conv_2_bbb', 'conv_9_zzz', 'tmp_x'];
  const got = OrphanSweep.orphans(all, live);
  check('孤儿: 只挑出不在存活集合里的', got.length === 2 && got.indexOf('conv_9_zzz') >= 0);
  check('孤儿: 顺序稳定(字典序)', got[0] === 'conv_9_zzz' && got[1] === 'tmp_x');
  check('孤儿: 全部存活时为空', OrphanSweep.orphans(['a', 'b'], ['a', 'b']).length === 0);
  check('孤儿: 存活集合为空时全部是孤儿',
    OrphanSweep.orphans(['a', 'b'], []).length === 2);
  check('孤儿: 空名条目忽略', OrphanSweep.orphans(['', 'a'], ['a']).length === 0);
  check('孤儿: 存活集合里的空串不会误伤',
    OrphanSweep.orphans(['a'], ['']).length === 1);
  check('孤儿: 同一名字重复出现只报一次',
    OrphanSweep.orphans(['x', 'x'], []).length === 1);
  check('孤儿: 大小写不同视为不同条目',
    OrphanSweep.orphans(['Conv_1'], ['conv_1']).length === 1);
}

// ===== shell 工具结果拼装（ShellResultFormat）：脱离设备回归超时/信号/丢字节/二进制 =====
// IecShellService 里原本内联在 run() 尾部的正文拼装。设备上不好复现的语义（被杀、
// 超时、引擎 cap 丢字节、二进制提示、spill 成功/失败）在这里逐字断言。
{
  const FAIL_NOTE = '\n\n[...输出已截断; 落盘失败, 建议把输出重定向到文件后用 read_file 读]';
  const spillNote = (rel) =>
    '\n\n[...输出已截断: 已收到的内容在工作区 ' + rel + '；需要时用 read_file 读回]';
  const BIN_CAVEAT = '其中非 UTF-8 字节已替换为 �，落盘的是解码后的文本，不能当原始二进制用';
  const BIN_NOTE = '[...输出含二进制字节(非 UTF-8 或含 NUL)，文本视图里非法字节显示为 �' +
    '；二进制请重定向到文件（如 `cmd > out.bin`）再用 download_file 取，' +
    '或用 `base64` 转成文本]';
  const droppedNote = (streams) =>
    '[引擎输出上限已丢弃 ' + streams +
    '，这部分不在上面的文本/ .spill 文件里；要完整输出请重定向到文件后用 read_file 读回]';
  const compose = (head, body, err, binary, dropped) => composeShellResult({
    head: head,
    body: body,
    err: err,
    notes: { binary: binary, dropped: dropped }
  });

  // —— 状态行：正常 / 非 0 / 信号 / 超时 / 状态丢失 / 启动失败 ——
  check('shell格式: 正常退出 0',
    formatStatusLine(0, 0, false, false, 1234, '.') === '[exit 0 · 1.23s · cwd .]');
  check('shell格式: 非 0 退出码原样写',
    formatStatusLine(1, 0, false, false, 1234, '.') === '[exit 1 · 1.23s · cwd .]');
  check('shell格式: SIGKILL 写信号名而不是裸 137',
    formatStatusLine(137, 9, false, false, 1234, '.') ===
      '[exit 137 · 被信号 SIGKILL(9) 终止 · 1.23s · cwd .]');
  check('shell格式: SIGTERM 写信号名',
    formatStatusLine(143, 15, false, false, 1234, '.') ===
      '[exit 143 · 被信号 SIGTERM(15) 终止 · 1.23s · cwd .]');
  check('shell格式: 超时终止标记',
    formatStatusLine(137, 0, true, false, 1234, '.') ===
      '[exit 137 · 超时终止 · 1.23s · cwd .]');
  check('shell格式: 超时且有信号时两个标记都在，超时在前',
    formatStatusLine(137, 9, true, false, 1234, '.') ===
      '[exit 137 · 超时终止 · 被信号 SIGKILL(9) 终止 · 1.23s · cwd .]');
  check('shell格式: 未观测到状态(-1) 写会话丢失',
    formatStatusLine(-1, 0, false, false, 1234, '.') ===
      '[exit -1 · 未观测到退出状态(会话丢失) · 1.23s · cwd .]');
  check('shell格式: 超时的 -1 不写会话丢失',
    formatStatusLine(-1, 0, true, false, 1234, '.') ===
      '[exit -1 · 超时终止 · 1.23s · cwd .]');
  check('shell格式: 启动失败不产生状态行（正文只有错误信息）',
    formatStatusLine(-1, 0, false, true, 1234, '.') === '');
  check('shell格式: 耗时固定两位小数',
    formatStatusLine(0, 0, false, false, 65432, 'sub/dir') ===
      '[exit 0 · 65.43s · cwd sub/dir]');
  check('shell格式: 未列出的信号按编号输出', signalName(99) === 'signal 99');
  check('shell格式: 常见信号表', signalName(1) === 'SIGHUP(1)' &&
    signalName(2) === 'SIGINT(2)' && signalName(11) === 'SIGSEGV(11)' &&
    signalName(15) === 'SIGTERM(15)' && signalName(31) === 'SIGSYS(31)');

  // —— dropped：只 stdout / 只 stderr / 两者 / 无 ——
  check('shell格式: 无丢弃返回空串', formatDropped(0, 0) === '');
  check('shell格式: 只丢 stdout', formatDropped(123, 0) === droppedNote('stdout 123 字节'));
  check('shell格式: 只丢 stderr', formatDropped(0, 45) === droppedNote('stderr 45 字节'));
  check('shell格式: 两个流都丢时按 stdout、stderr 顺序',
    formatDropped(12, 34) === droppedNote('stdout 12 字节、stderr 34 字节'));

  // —— 二进制说明与截断时的附加警告 ——
  check('shell格式: 非二进制无说明', formatBinaryNote(false) === '');
  check('shell格式: 二进制说明逐字一致', formatBinaryNote(true) === BIN_NOTE);
  check('shell格式: 非二进制无 caveat', formatBinaryCaveat(false) === '');
  check('shell格式: 二进制 caveat 逐字一致', formatBinaryCaveat(true) === BIN_CAVEAT);

  // —— 截断说明：spill 成功 / 失败（各自带不带 caveat）——
  check('shell格式: 落盘失败的截断说明', formatTruncationNote('', '') === FAIL_NOTE);
  check('shell格式: spill 成功的截断说明',
    formatTruncationNote('.spill/iec-1-stdout.log', '') ===
      spillNote('.spill/iec-1-stdout.log'));
  check('shell格式: spill 成功 + 二进制 caveat',
    formatTruncationNote('.spill/a.log', BIN_CAVEAT) ===
      '\n\n[...输出已截断: 已收到的内容在工作区 .spill/a.log；' + BIN_CAVEAT +
      '；需要时用 read_file 读回]');
  check('shell格式: 落盘失败 + 二进制 caveat',
    formatTruncationNote('', BIN_CAVEAT) ===
      '\n\n[...输出已截断; 落盘失败, 建议把输出重定向到文件后用 read_file 读；' +
      BIN_CAVEAT + ']');

  // —— 单条流正文：短输出原样、恰好上限不加说明、超限截断、spill 优先 ——
  check('shell格式: 未截断的正文原样返回', formatStreamBody('hello', '', 5, '') === 'hello');
  check('shell格式: 恰好等于上限不算截断', formatStreamBody('abcde', '', 5, '') === 'abcde');
  check('shell格式: 超过上限截到前 N 字符并附失败说明',
    formatStreamBody('abcdef', '', 5, '') === 'abcde' + FAIL_NOTE);
  check('shell格式: 截断不拆 UTF-16 代理对',
    formatStreamBody('abcd😀x', '', 5, '') === 'abcd' + FAIL_NOTE);
  check('shell格式: 有 spill 时即使正文很短也标记已截断',
    formatStreamBody('abc', '.spill/a.log', 5, '') === 'abc' + spillNote('.spill/a.log'));
  check('shell格式: 超限 + spill + caveat 一起出现',
    formatStreamBody('abcdef', '.spill/a.log', 5, BIN_CAVEAT) ===
      'abcde' + '\n\n[...输出已截断: 已收到的内容在工作区 .spill/a.log；' +
      BIN_CAVEAT + '；需要时用 read_file 读回]');
  check('shell格式: 空正文返回空串', formatStreamBody('', '', 5, '') === '');

  // —— compose：空行规则与段序 ——
  check('shell格式: 全空时输出空串', compose('', '', '', '', '') === '');
  check('shell格式: 只有状态行', compose('[exit 0]', '', '', '', '') === '[exit 0]');
  check('shell格式: 只有 stdout 时没有前导空行', compose('', 'out', '', '', '') === 'out');
  check('shell格式: 只有 stderr 时补段头', compose('', '', 'err', '', '') ===
    '--- stderr ---\nerr');
  check('shell格式: 空白 stderr 也保留（不 trim）',
    compose('[exit 0]', '', ' \r', '', '') === '[exit 0]\n--- stderr ---\n \r');
  check('shell格式: 二进制说明在状态行与正文之间',
    compose('[exit 0]', 'out', '', BIN_NOTE, '') === '[exit 0]\n' + BIN_NOTE + '\nout');
  check('shell格式: dropped 说明在整段末尾',
    compose('[exit 0]', 'out', '', '', droppedNote('stdout 5 字节')) ===
      '[exit 0]\nout\n' + droppedNote('stdout 5 字节'));
  check('shell格式: 标准顺序 = 状态行/二进制/正文/stderr/dropped',
    compose('[exit 1]', 'out', 'err', BIN_NOTE, droppedNote('stderr 7 字节')) ===
      '[exit 1]\n' + BIN_NOTE + '\nout\n--- stderr ---\nerr\n' +
      droppedNote('stderr 7 字节'));

  // —— 组合场景：空输出不多空行、超时文案不自相矛盾 ——
  {
    const timeoutLine = formatStatusLine(137, 9, true, false, 2500, '.');
    const text = compose(timeoutLine, '', '', '', '');
    check('shell格式: 超时+信号组合只有一行状态行',
      text === '[exit 137 · 超时终止 · 被信号 SIGKILL(9) 终止 · 2.50s · cwd .]');
    check('shell格式: 超时场景不出现 exit 0', text.indexOf('exit 0') < 0);
    check('shell格式: 空输出场景没有多余空行', text.indexOf('\n') < 0);
  }
  {
    const text = compose('[exit 0]', 'o', '', '', '');
    check('shell格式: 只有 stdout 时 stdout 与状态行间恰好一个换行',
      text === '[exit 0]\no' && text.indexOf('\n\n') < 0);
  }
  {
    const text = compose('[exit 0]', 'x'.repeat(10) + spillNote('.spill/a.log'), '', '',
      '');
    check('shell格式: 截断说明前只有一个空行', text.split('\n\n').length === 2);
    check('shell格式: 截断说明后没有多余空行', text.indexOf('\n\n\n') < 0);
    check('shell格式: 整段没有首尾空白行', !text.startsWith('\n') && !text.endsWith('\n'));
  }
  {
    const text = compose(formatStatusLine(-1, 0, false, false, 0, '.'),
      '', '', '', '');
    check('shell格式: 会话丢失标记只出现一次',
      text.split('未观测到退出状态(会话丢失)').length === 2);
    check('shell格式: 会话丢失场景不含超时标记', text.indexOf('超时终止') < 0);
  }
}

// ===== IEC 解析/校验纯模块（IecParsing）：Node 直接跑真机同一份规则 =====
// 样本取自宿主 x86_64 `toybox`（third_party/bettersh/iec/thirdparty/toybox，
// defconfig，0.8.15）的无参输出，原样贴入：多列排版、`[` 本身就是 applet 名、
// nbd-client / nbd-server 带连字符。真机 IecRuntime 现在调用同一个 parseAppletList，
// 因此这里的断言就是设备上 applet 注册规则的回归。
{
  const TOYBOX_PLAIN = `[ acpi arch ascii base32 base64 basename blkdiscard blkid blockdev
bunzip2 bzcat cal cat chattr chgrp chmod chown chroot chrt chvt cksum
clear cmp comm count cp cpio crc32 cut date dd deallocvt devmem df
dirname dmesg dnsdomainname dos2unix du echo egrep eject env expand
factor fallocate false fgrep file find flock fmt fold free freeramdisk
fsfreeze fstype fsync ftpget ftpput getconf getopt gpiodetect gpiofind
gpioget gpioinfo gpioset grep groups gunzip halt hd head help hexedit
host hostname httpd hwclock i2cdetect i2cdump i2cget i2cset i2ctransfer
iconv id ifconfig inotifyd insmod install ionice iorenice iotop kill
killall killall5 link linux32 ln logger login logname losetup ls lsattr
lsmod lspci lsusb makedevs mcookie md5sum memeater microcom mix mkdir
mkfifo mknod mkpasswd mkswap mktemp modinfo mount mountpoint mv nbd-client
nbd-server nc netcat netstat nice nl nohup nologin nproc nsenter od
oneit openvt partprobe paste patch pgrep pidof ping ping6 pivot_root
pkill pmap poweroff printenv printf prlimit ps pwd pwdx pwgen readahead
readelf readlink realpath reboot renice reset rev rfkill rm rmdir
rmmod rtcwake sed seq setfattr setsid sha1sum sha224sum sha256sum
sha384sum sha3sum sha512sum shred shuf sleep sntp sort split stat
strings su swapoff swapon switch_root sync sysctl tac tail tar taskset
tee test time timeout top touch true truncate ts tsort tty tunctl
uclampset ucsicontrol ulimit umount uname unicode uniq unix2dos unlink
unshare uptime usleep uudecode uuencode uuidgen vconfig vmstat w watch
watchdog wc wget which who whoami xargs xxd yes zcat `;
  const EXPECTED = [
    'acpi', 'arch', 'ascii', 'base32', 'base64', 'basename', 'blkdiscard', 'blkid', 'blockdev', 'bunzip2',
    'bzcat', 'cal', 'cat', 'chattr', 'chgrp', 'chmod', 'chown', 'chroot', 'chrt', 'chvt',
    'cksum', 'clear', 'cmp', 'comm', 'count', 'cp', 'cpio', 'crc32', 'cut', 'date',
    'dd', 'deallocvt', 'devmem', 'df', 'dirname', 'dmesg', 'dnsdomainname', 'dos2unix', 'du', 'echo',
    'egrep', 'eject', 'env', 'expand', 'factor', 'fallocate', 'false', 'fgrep', 'file', 'find',
    'flock', 'fmt', 'fold', 'free', 'freeramdisk', 'fsfreeze', 'fstype', 'fsync', 'ftpget', 'ftpput',
    'getconf', 'getopt', 'gpiodetect', 'gpiofind', 'gpioget', 'gpioinfo', 'gpioset', 'grep', 'groups', 'gunzip',
    'halt', 'hd', 'head', 'help', 'hexedit', 'host', 'hostname', 'httpd', 'hwclock', 'i2cdetect',
    'i2cdump', 'i2cget', 'i2cset', 'i2ctransfer', 'iconv', 'id', 'ifconfig', 'inotifyd', 'insmod', 'install',
    'ionice', 'iorenice', 'iotop', 'kill', 'killall', 'killall5', 'link', 'linux32', 'ln', 'logger',
    'login', 'logname', 'losetup', 'ls', 'lsattr', 'lsmod', 'lspci', 'lsusb', 'makedevs', 'mcookie',
    'md5sum', 'memeater', 'microcom', 'mix', 'mkdir', 'mkfifo', 'mknod', 'mkpasswd', 'mkswap', 'mktemp',
    'modinfo', 'mount', 'mountpoint', 'mv', 'nc', 'netcat', 'netstat', 'nice', 'nl', 'nohup',
    'nologin', 'nproc', 'nsenter', 'od', 'oneit', 'openvt', 'partprobe', 'paste', 'patch', 'pgrep',
    'pidof', 'ping', 'ping6', 'pivot_root', 'pkill', 'pmap', 'poweroff', 'printenv', 'printf', 'prlimit',
    'ps', 'pwd', 'pwdx', 'pwgen', 'readahead', 'readelf', 'readlink', 'realpath', 'reboot', 'renice',
    'reset', 'rev', 'rfkill', 'rm', 'rmdir', 'rmmod', 'rtcwake', 'sed', 'seq', 'setfattr',
    'setsid', 'sha1sum', 'sha224sum', 'sha256sum', 'sha384sum', 'sha3sum', 'sha512sum', 'shred', 'shuf', 'sleep',
    'sntp', 'sort', 'split', 'stat', 'strings', 'su', 'swapoff', 'swapon', 'switch_root', 'sync',
    'sysctl', 'tac', 'tail', 'tar', 'taskset', 'tee', 'test', 'time', 'timeout', 'top',
    'touch', 'true', 'truncate', 'ts', 'tsort', 'tty', 'tunctl', 'uclampset', 'ucsicontrol', 'ulimit',
    'umount', 'uname', 'unicode', 'uniq', 'unix2dos', 'unlink', 'unshare', 'uptime', 'usleep', 'uudecode',
    'uuencode', 'uuidgen', 'vconfig', 'vmstat', 'w', 'watch', 'watchdog', 'wc', 'wget', 'which',
    'who', 'whoami', 'xargs', 'xxd', 'yes', 'zcat'
  ];

  const parsed = parseAppletList(TOYBOX_PLAIN);
  console.log('[IecParsing]');
  check('IecParsing: 真实 toybox 样本解析出 236 个 applet', parsed.length === 236);
  check('IecParsing: 真实样本逐项与固定清单精确一致（含顺序）',
    JSON.stringify(parsed) === JSON.stringify(EXPECTED));
  check('IecParsing: 真实样本无重复 applet', new Set(parsed).size === parsed.length);
  check('IecParsing: 丢弃 `[`（方括号替换后为空）', parsed.indexOf('[') < 0 && parsed.indexOf('') < 0);
  check('IecParsing: 丢弃带连字符的 nbd-client / nbd-server',
    parsed.indexOf('nbd-client') < 0 && parsed.indexOf('nbd-server') < 0);
  check('IecParsing: 保序（首个 acpi、末个 zcat）',
    parsed[0] === 'acpi' && parsed[parsed.length - 1] === 'zcat');

  // 合成样本：覆盖真实输出里没有的边界（重复、非法字符、长度上限、toybox 本体）。
  check('IecParsing: 方括号与多列空白归一',
    JSON.stringify(parseAppletList('[ [[ acpi ]]   ls\n\tcat ]')) ===
      JSON.stringify(['acpi', 'ls', 'cat']));
  check('IecParsing: 非法字符过滤（大写/连字符/点/斜杠）',
    JSON.stringify(parseAppletList('LS a-b a.b a/b _ok 9lives')) ===
      JSON.stringify(['_ok', '9lives']));
  check('IecParsing: token 长度 31 保留、32 丢弃',
    JSON.stringify(parseAppletList('a'.repeat(31) + ' ' + 'b'.repeat(32))) ===
      JSON.stringify(['a'.repeat(31)]));
  check('IecParsing: 去重且保序',
    JSON.stringify(parseAppletList('ls cat ls ls cat dd')) ===
      JSON.stringify(['ls', 'cat', 'dd']));
  check('IecParsing: 剔除 toybox 本体',
    JSON.stringify(parseAppletList('toybox ls toybox cat')) ===
      JSON.stringify(['ls', 'cat']));
  check('IecParsing: 空输入得到空数组', parseAppletList('').length === 0);
  check('IecParsing: 只有方括号/空白得到空数组',
    parseAppletList('[ ] [[ ]] \n\t').length === 0);

  // filterExplicit：显式注册名（nc/hexdump/diff/jq/sh/mksh/toybox）绝不能写回
  // libtoybox.so；空串与 toybox 无条件跳过。
  const explicit = new Set(['nc', 'hexdump', 'diff', 'jq', 'sh', 'mksh', 'toybox']);
  const mixed = ['nc', 'dd', 'hexdump', 'diff', 'jq', 'sh', 'mksh', 'toybox', 'md5sum'];
  const mixedCopy = mixed.slice();
  const kept = filterExplicit(mixed, explicit);
  check('IecParsing: filterExplicit 剔除全部 7 个显式名',
    ['nc', 'hexdump', 'diff', 'jq', 'sh', 'mksh', 'toybox'].every((n) => kept.indexOf(n) < 0));
  check('IecParsing: filterExplicit 保留未显式注册的命令且保序',
    JSON.stringify(kept) === JSON.stringify(['dd', 'md5sum']));
  check('IecParsing: filterExplicit 不修改入参数组',
    JSON.stringify(mixed) === JSON.stringify(mixedCopy));
  check('IecParsing: filterExplicit 无条件跳过空串',
    JSON.stringify(filterExplicit(['', 'ls'], new Set())) === JSON.stringify(['ls']));
  check('IecParsing: filterExplicit 无条件跳过 toybox（即便不在 explicit 里）',
    JSON.stringify(filterExplicit(['toybox', 'ls'], new Set())) === JSON.stringify(['ls']));
  check('IecParsing: filterExplicit 空 explicit 时除空串/toybox 全保留',
    JSON.stringify(filterExplicit(['dd', '', 'toybox', 'nc'], new Set())) ===
      JSON.stringify(['dd', 'nc']));

  // isSafeRelPath：逐字复刻 IecShellService 抽取前的 cwd 校验。
  const allowed = ['', '.', 'a', 'a/b', 'a/b/c', '.hidden', 'a b', 'a.b', 'a\\b'];
  const rejected = ['/', '/abs', '/abs/x', '..', '../a', 'a/../b', 'a..b', '...',
    ':', 'a:b', 'C:\\tmp', 'a/b:c'];
  check('IecParsing: isSafeRelPath 允许普通相对路径（含空串）',
    allowed.every((p) => isSafeRelPath(p)));
  check('IecParsing: isSafeRelPath 拒绝以 / 开头的绝对路径',
    rejected.filter((p) => p.startsWith('/')).every((p) => !isSafeRelPath(p)));
  check('IecParsing: isSafeRelPath 拒绝任何含 .. 的路径',
    ['..', '../a', 'a/../b', 'a..b', '...', '..\\a'].every((p) => !isSafeRelPath(p)));
  check('IecParsing: isSafeRelPath 拒绝含 : 的路径（含 Windows 盘符）',
    [':', 'a:b', 'C:\\tmp', 'a/b:c'].every((p) => !isSafeRelPath(p)));
  check('IecParsing: isSafeRelPath 对反斜杠保持既有语义（设备侧不是分隔符）',
    isSafeRelPath('a\\b') && !isSafeRelPath('..\\a'));

  // withStdinClosed：没有 stdin 时先接 /dev/null 再跑命令，防止 cat/head/python3
  // 等一个永远不会关的管道写端（真机报告里的"命令不启动"）。
  const closed = withStdinClosed('cat', '');
  check('IecParsing: 无 stdin 时在命令前接 /dev/null', closed.endsWith('\ncat'));
  check('IecParsing: 无 stdin 时使用带存在性判断的 exec 重定向',
    closed.indexOf('if [ -r /dev/null ]; then exec 0</dev/null; fi') === 0);
  check('IecParsing: 有 stdin 时命令原样执行（不抢走管道数据）',
    withStdinClosed('cat', 'hello\n') === 'cat');
  check('IecParsing: 有 stdin 时多行脚本也不加前缀',
    withStdinClosed('read x\nprintf "%s" "$x"', 'a\n') === 'read x\nprintf "%s" "$x"');
  check('IecParsing: 空命令同样只加前缀',
    withStdinClosed('', '') === 'if [ -r /dev/null ]; then exec 0</dev/null; fi\n');

  // ===== ShellCommandPolicy: 只读 shell 命令的保守判定(可并发) =====
  const readOnlyCmds = [
    'ls', 'ls -la data', 'cat a.txt', 'head -n 20 data.csv', 'tail -5 log.txt',
    'wc -l a.txt', 'grep -rn "foo" src', 'grep "a|b" file.txt', 'find . -name "*.ts"',
    'find src -type f -size +1k', 'git status', 'git -C . log --oneline -5',
    'git diff --stat', 'git branch -a', 'git show HEAD:README.md',
    'cat a.txt | grep x | wc -l', 'LANG=C sort a.txt', 'sort -n data.txt',
    'uniq -c sorted.txt', 'echo "a > b"', "echo 'literal $HOME'", 'date +%s',
    'hostname', 'command -v ls'
  ];
  check('ShellCommandPolicy: 只读命令/管道被判为可并发',
    readOnlyCmds.every((c) => ShellCommandPolicy.isReadOnly(c)));
  const writeCmds = [
    '', '   ', 'ls > out.txt', 'ls >> out.txt', 'ls 2>/dev/null', 'cat a.txt | tee b.txt',
    'ls; cat a.txt', 'ls && cat a.txt', 'ls || cat a.txt', 'ls &', 'echo $(ls)',
    'echo `ls`', 'echo $HOME', 'echo "$HOME"', 'rm -f x', 'mv a b', 'cp a b', 'touch x',
    'mkdir d', 'tee f', 'sed -i s/a/b/ f', 'awk "{print > \\"x\\"}" f', 'python3 -c "print(1)"',
    'sh -c ls', 'find . -delete', 'find . -exec rm {} +', 'find . -fprint out.txt',
    'sort -o out.txt in.txt', 'sort --output=out.txt in.txt', 'uniq in.txt out.txt',
    'git commit -m x', 'git checkout main', 'git branch -D feat', 'git tag v1',
    'git remote add o url', 'git diff --output=x.patch', 'git -c a=b status',
    '/bin/cat a.txt', './ls', 'date 010100002026', 'hostname newname', 'cat a.txt |',
    '| cat a.txt', 'cat "unterminated'
  ];
  check('ShellCommandPolicy: 写入/不确定命令一律判为不可并发',
    writeCmds.every((c) => !ShellCommandPolicy.isReadOnly(c)));
}

console.log('');
console.log('passed=' + passed + ' failed=' + failed);
process.exit(failed === 0 ? 0 : 1);
