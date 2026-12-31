// Guncat Work 6.1 核心逻辑验证环境: 把纯逻辑模块移植为 Node 可运行的 .ts
// - PathMatcher / DiffUtil / FileSearchCore / Constants 不依赖任何 HarmonyOS API, 直接复制;
// - FileSearchCore 通过 FsAdapter 注入文件系统, 测试里用内存实现。
// 用法: node setup.mjs && node test-core.mjs
import { rmSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const srcDir = join(here, '..', '..', 'entry', 'src', 'main', 'ets');
const genDir = join(here, 'gen');
rmSync(genDir, { recursive: true, force: true });
mkdirSync(genDir, { recursive: true });

// 给无扩展名的相对 import 补 .ts(Node ESM 要求显式扩展名)
function withTs(spec) {
  if (spec.endsWith('.ts') || spec.endsWith('.mjs') || spec.endsWith('.js')) {
    return spec;
  }
  return spec + '.ts';
}

function port(relSrc, relDst, replaces) {
  let text = readFileSync(join(srcDir, relSrc), 'utf8');
  for (const [from, to] of replaces) {
    text = text.split(from).join(to);
  }
  text = text.replace(/(from\s+['"])(\.[^'"]*)(['"])/g, (_m, a, spec, b) => a + withTs(spec) + b);
  writeFileSync(join(genDir, relDst), text);
  console.log('port', relSrc, '->', relDst);
}

port('common/Constants.ts', 'Constants.ts', []);
port('common/ReleaseNotes.ts', 'ReleaseNotes.ts', []);
port('common/ReleaseNoteMarkdown.ts', 'ReleaseNoteMarkdown.ts', []);
port('common/DataUrl.ts', 'DataUrl.ts', []);
port('common/PathMatcher.ts', 'PathMatcher.ts', []);
port('common/DiffUtil.ts', 'DiffUtil.ts', []);
port('common/EditCore.ts', 'EditCore.ts', []);
port('common/FileObservation.ts', 'FileObservation.ts', []);
port('common/MentionQuery.ts', 'MentionQuery.ts', []);
port('common/OrphanSweep.ts', 'OrphanSweep.ts', []);
port('common/StorageCleanupPolicy.ts', 'StorageCleanupPolicy.ts', []);
port('common/FileSearchCore.ts', 'FileSearchCore.ts', []);
port('common/ToolExecutionGuard.ts', 'ToolExecutionGuard.ts', []);
port('common/ToolSchemaValidator.ts', 'ToolSchemaValidator.ts', []);
port('common/ToolRegistry.ts', 'ToolRegistry.ts', []);
port('common/PromptBuilder.ts', 'PromptBuilder.ts', []);
port('common/ProjectInstructions.ts', 'ProjectInstructions.ts', []);
port('common/CompactionRetention.ts', 'CompactionRetention.ts', []);
port('common/ContextCheckpoint.ts', 'ContextCheckpoint.ts', [
  ["from '../model/Message'", "from './Message.ts'"],
  ["from '../model/ToolCallRecord'", "from './ToolCallRecord.ts'"]
]);
port('common/SlashCommand.ts', 'SlashCommand.ts', []);
port('common/ShellCommandPolicy.ts', 'ShellCommandPolicy.ts', []);
port('model/PersonalInstruction.ts', 'PersonalInstruction.ts', []);
port('model/ToolCatalog.ts', 'ToolCatalog.ts', []);
port('common/PersonalInstructionPrompt.ts', 'PersonalInstructionPrompt.ts',
  [["from '../model/PersonalInstruction'", "from './PersonalInstruction.ts'"]]);
port('common/InteractiveTiers.ts', 'InteractiveTiers.ts', []);
port('common/InteractiveTierPrompts.ts', 'InteractiveTierPrompts.ts', []);
port('common/InteractiveTierPrompt.ts', 'InteractiveTierPrompt.ts', []);
port('common/LoopMetrics.ts', 'LoopMetrics.ts', []);
port('common/ToolScheduler.ts', 'ToolScheduler.ts', []);
port('common/SessionLogAggregator.ts', 'SessionLogAggregator.ts', []);
port('common/SessionLogSearch.ts', 'SessionLogSearch.ts', []);
port('common/AnthropicThinking.ts', 'AnthropicThinking.ts', []);
port('common/PromptBudget.ts', 'PromptBudget.ts', []);
port('common/ContextCompression.ts', 'ContextCompression.ts', []);
port('common/FaultInjector.ts', 'FaultInjector.ts', []);
port('common/LLMProtocol.ts', 'LLMProtocol.ts', []);
port('common/RepeatDetector.ts', 'RepeatDetector.ts', []);
port('common/LoopDecisions.ts', 'LoopDecisions.ts', []);
port('common/ToolDefAdapter.ts', 'ToolDefAdapter.ts', []);
port('common/SSEProtocolAdapter.ts', 'SSEProtocolAdapter.ts', []);
port('common/WorkLoopStateMachine.ts', 'WorkLoopStateMachine.ts', []);
port('common/WorkLoopPlanner.ts', 'WorkLoopPlanner.ts', []);
port('common/PluginManifestLoader.ts', 'PluginManifestLoader.ts', []);
port('common/SkillCatalog.ts', 'SkillCatalog.ts', []);
port('common/SkillRuntime.ts', 'SkillRuntime.ts', []);
port('common/SkillDirectoryFormatter.ts', 'SkillDirectoryFormatter.ts', []);
port('common/RetryPolicy.ts', 'RetryPolicy.ts', []);
port('common/ToolRetryPolicy.ts', 'ToolRetryPolicy.ts', []);
port('common/HttpTimeouts.ts', 'HttpTimeouts.ts', []);
port('common/HttpErrorClassifier.ts', 'HttpErrorClassifier.ts', []);
port('common/WorkLoopSimulator.ts', 'WorkLoopSimulator.ts', []);
port('common/RetryAfterParser.ts', 'RetryAfterParser.ts', []);
port('common/WorkLoopDriver.ts', 'WorkLoopDriver.ts', []);
port('common/PluginToolExecutor.ts', 'PluginToolExecutor.ts', []);
port('common/LoopError.ts', 'LoopError.ts', []);
port('common/SubagentIsolation.ts', 'SubagentIsolation.ts', []);
port('common/GuncatUiLang.ts', 'GuncatUiLang.ts', []);
port('common/GuncatUiLibrary.ts', 'GuncatUiLibrary.ts', []);
port('common/GuncatUiRuntime.ts', 'GuncatUiRuntime.ts', []);
port('common/GuncatUiPaint.ts', 'GuncatUiPaint.ts', []);
port('common/GuncatUiPrompt.ts', 'GuncatUiPrompt.ts', []);
port('common/GuncatUiParts.ts', 'GuncatUiParts.ts', []);;
port('common/LoopTurnInfoMapper.ts', 'LoopTurnInfoMapper.ts', []);
port('common/WorkLoopStepInfoBuilder.ts', 'WorkLoopStepInfoBuilder.ts', []);
port('common/SteerQueue.ts', 'SteerQueue.ts', []);
port('model/ToolCallRecord.ts', 'ToolCallRecord.ts', []);
port('model/Attachment.ts', 'Attachment.ts', []);
port('model/Message.ts', 'Message.ts', [['@Observed', '']]);
writeFileSync(join(genDir, 'ConversationId.ts'),
  `export function generateConversationId(): string {\n` +
  `  return 'conv_' + Date.now() + '_' + Math.floor(Math.random() * 1000000);\n` +
  `}\n`);
port('model/Conversation.ts', 'Conversation.ts',
  [
    ["from '../common/Utils'", "from './ConversationId.ts'"],
    ["from '../common/ContextCheckpoint'", "from './ContextCheckpoint.ts'"]
  ]);
port('common/WorkArtifacts.ts', 'WorkArtifacts.ts', [
  ["from '../model/Message'", "from './Message.ts'"],
  ["from '../model/ToolCallRecord'", "from './ToolCallRecord.ts'"],
  ["from './DiffUtil'", "from './DiffUtil.ts'"]
]);
port('service/ShellResultFormat.ts', 'ShellResultFormat.ts', []);
port('service/IecParsing.ts', 'IecParsing.ts', []);
port('common/Types.ts', 'Types.ts', [["from '../model/ToolCallRecord'", "from './ToolCallRecord.ts'"]]);
console.log('done');
