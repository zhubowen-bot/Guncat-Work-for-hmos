// AnthropicThinking: shared Anthropic Messages thinking-block replay policy.
//
// Official Anthropic and generic Anthropic-compatible endpoints accept the historical rule:
// thinking blocks are replayed when thinking text exists (with signature on official endpoints).
// DeepSeek's Anthropic-compatible endpoint (/anthropic) additionally requires a thinking block on
// every assistant turn that carries tool_use while thinking mode is enabled — including when the
// provider returned a thinking block with empty text (or returned tool_use without thinking text).
// Otherwise the next request fails with HTTP 400:
//   "The content[].thinking in the thinking mode must be passed back to the API."
// DeepSeek also rejects redacted_thinking blocks it does not know, so for that endpoint a tool_use
// turn carrying only redacted/absent thinking is normalized to a synthetic empty thinking block.
export class ThinkingBlockInput {
  reasoning: string = '';
  thinkingSignature: string = '';
  redactedThinking: string = '';
  reasoningFromHistory: boolean = false;
  toolCallCount: number = 0;
}

export class ThinkingBlockPolicy {
  thinkingEnabled: boolean = false;
  allowUnsignedHistory: boolean = false;
  requireBlockOnToolUse: boolean = false;
  allowRedactedThinking: boolean = true;
}

export class AnthropicThinking {
  // DeepSeek Anthropic compatibility: detect official DeepSeek hosts (including subdomains) or
  // model names containing "deepseek" (covers gateways/proxies serving DeepSeek models).
  static requiresBlockOnToolUse(baseUrl: string, model: string): boolean {
    const url: string = (baseUrl || '').trim().toLowerCase();
    if (url.indexOf('api.anthropic.com') >= 0) {
      return false;
    }
    const match: RegExpMatchArray | null = url.match(/^https?:\/\/([^\/?#:]+)/);
    if (match !== null) {
      const host: string = match[1];
      if (host === 'deepseek.com' || host.endsWith('.deepseek.com')) {
        return true;
      }
    }
    return (model || '').trim().toLowerCase().indexOf('deepseek') >= 0;
  }

  static blocks(input: ThinkingBlockInput, policy: ThinkingBlockPolicy): Object[] {
    if (!policy.thinkingEnabled) {
      return [];
    }
    // Official/generic endpoints keep the legacy redacted block shape; strict DeepSeek endpoints
    // must not receive unknown redacted_thinking blocks (fall through to normalized thinking).
    if (input.redactedThinking !== '' && policy.allowRedactedThinking) {
      return [{ type: 'redacted_thinking', data: input.redactedThinking }];
    }
    const hasThinkingPayload: boolean = input.reasoning !== '' || input.thinkingSignature !== '';
    if (hasThinkingPayload) {
      if (input.thinkingSignature === '' && input.reasoningFromHistory && !policy.allowUnsignedHistory) {
        // Official Anthropic rejects unsigned history thinking blocks; preserve old behavior.
      } else {
        const block: Record<string, Object> = { type: 'thinking', thinking: input.reasoning };
        if (input.thinkingSignature !== '') {
          block['signature'] = input.thinkingSignature;
        }
        return [block];
      }
    }
    if (policy.requireBlockOnToolUse && input.toolCallCount > 0) {
      // DeepSeek legitimately returns tool_use with no/empty thinking text, but still requires the
      // thinking block to be replayed on the following tool-result request.
      return [{ type: 'thinking', thinking: '' }];
    }
    return [];
  }
}
