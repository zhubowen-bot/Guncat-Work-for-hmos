// ContextProfileFactory: builds the immutable kernel request profile from app API config + prompts/tools.
// Keeps the cache-first profileHash covering everything that changes request bytes.
import { ApiConfig } from '../model/ApiConfig';
import { LLMProtocol } from '../common/LLMProtocol';
import { ContextProfile } from '../context/ContextTypes';
import { CanonicalJson } from '../context/ContextJson';
import { ContextSha256 } from '../context/ContextSha256';

export class ContextProfileFactory {
  static endpointClass(cfg: ApiConfig): string {
    if (LLMProtocol.supportsFilesApi(cfg.baseUrl)) {
      return 'deepseek-official';
    }
    if (LLMProtocol.isOfficialAnthropic(cfg.baseUrl)) {
      return 'anthropic-official';
    }
    if (LLMProtocol.isOfficialOpenAI(cfg.baseUrl)) {
      return 'openai-official';
    }
    return 'compatible';
  }

  static toolRegistryHash(tools: Record<string, Object>[] | null, mode: string, webSearch: boolean,
    extraFlags: string = ''): string {
    const payload: Object = {
      mode: mode,
      webSearch: webSearch,
      extra: extraFlags,
      tools: tools !== null ? tools : 'ALL_TOOLS',
    };
    return 'tools:' + ContextSha256.hexOfUtf8(CanonicalJson.encode(payload));
  }

  static build(cfg: ApiConfig, systemPrompt: string, fixedUiPrompt: string, toolRegistryHash: string): ContextProfile {
    const p: ContextProfile = new ContextProfile();
    p.provider = cfg.provider;
    p.model = cfg.model;
    p.protocol = LLMProtocol.pick(cfg.provider);
    p.baseUrl = cfg.baseUrl;
    p.endpointClass = ContextProfileFactory.endpointClass(cfg);
    p.systemPrompt = systemPrompt;
    p.fixedUiPrompt = fixedUiPrompt;
    p.toolRegistryHash = toolRegistryHash;
    p.supportsFilesApi = LLMProtocol.supportsFilesApi(cfg.baseUrl);
    p.uploadAllImagesViaFilesApi = p.supportsFilesApi;
    p.imageFilesApiThresholdBytes = 4 * 1024 * 1024;
    p.anthropicCompatibleBase64Only = p.protocol === LLMProtocol.ANTHROPIC && !LLMProtocol.isOfficialAnthropic(cfg.baseUrl);
    // Account-scoped binding identity: hash the API key (never persist raw key); API key switches at the
    // same endpoint must get a new binding/upload before file_id reuse.
    p.accountScope = cfg.apiKey !== '' ? ContextSha256.hexOfUtf8('account:' + cfg.apiKey).substring(0, 16) : '';
    return p;
  }
}
