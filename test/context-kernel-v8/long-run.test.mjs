import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';
import { ContextProfile, HashProvider } from './gen-prod/ContextTypes.ts';
import { ContextProjection } from './gen-prod/ContextProjection.ts';
import { ContextLoopProjection } from './gen-prod/ContextLoopProjection.ts';
import { ContextDigest } from './gen-prod/ContextDigest.ts';
import { BudgetLedger } from './gen-prod/ContextSummary.ts';
import { ContextSqlStore, SqlDriver } from './gen-prod/ContextSqlStore.ts';
import { ContextActor } from './gen-prod/ContextActor.ts';
import { ContextSessionService } from './gen-prod/ContextSessionService.ts';
import { LegacyMessageView } from './gen-prod/ContextLegacyIngest.ts';

class NodeHashProvider extends HashProvider {
  sha256Hex(text) { return createHash('sha256').update(text, 'utf8').digest('hex'); }
}
const hash = new NodeHashProvider();

class NodeSqliteDriver extends SqlDriver {
  constructor() { super(); this.db = new DatabaseSync(':memory:'); }
  execute(sql, binds = []) { if (sql.startsWith('CREATE')) { this.db.exec(sql); return; } this.db.prepare(sql).run(...binds); }
  query(sql, binds = []) { return this.db.prepare(sql).all(...binds); }
  begin() { this.db.exec('BEGIN IMMEDIATE'); }
  commit() { this.db.exec('COMMIT'); }
  rollback() { try { this.db.exec('ROLLBACK'); } catch (e) {} }
}
function profile(model = 'deepseek-v4', protocol = 'openai-completions') {
  const p = new ContextProfile();
  p.provider = 'deepseek'; p.model = model; p.protocol = protocol;
  p.baseUrl = 'https://api.deepseek.com'; p.endpointClass = 'deepseek-official';
  p.systemPrompt = 'STATIC SYSTEM'; p.fixedUiPrompt = 'STATIC UI'; p.toolRegistryHash = 'tools-v1';
  p.supportsFilesApi = true; p.uploadAllImagesViaFilesApi = true;
  return p;
}
const P = (o) => JSON.parse(o.resultJson);

test('long-run system simulation: 300 steps, repeated compactions, rejected summaries, failed/crashed attempts and batches, restarts, model/profile switch, pins preserved, append-only cache prefix enforced', () => {
  const started = Date.now();
  const driver = new NodeSqliteDriver();
  let actor = new ContextActor(driver, hash, 1);
  let svc = new ContextSessionService(actor, hash, profile());
  let currentProfile = profile();
  assert.ok(svc.initSession('init-lr', currentProfile).ok);

  const PIN_TEXT = 'HARD PIN: never drop user evidence; cache prefix must stay byte-identical.';
  const u0 = new LegacyMessageView(); u0.id = 'LR-U0'; u0.role = 'user'; u0.content = 'Do a 300-step task. ' + PIN_TEXT;
  assert.ok(svc.ingestConversation('ing-lr0', [u0], null).ok);
  const pinOut = svc.pinItem('pin-lr1', 'user_message', 'item-u0', 'LR-U0', PIN_TEXT);
  assert.ok(pinOut.ok, pinOut.resultJson);

  let prevFrame = '';
  let prevDigest = '';
  let prefixBreaks = 0;
  let missingPinAfterCompaction = 0;
  let invalidWithoutRecord = 0;
  let prepareFailures = 0;
  let compactionsInstalled = 0;
  let compactionsRejected = 0;
  let failedAttempts = 0;
  let abortedBatches = 0;
  let restarts = 0;
  let profileSwitches = 0;
  let rejectNext = false;

  for (let step = 0; step < 300; step++) {
    // periodic restart (same SQLite connection as durable store)
    if (step > 0 && step % 37 === 0) {
      const beforeDigest = ContextDigest.stateDigest(svc.getState(), hash);
      const beforeBytes = ContextProjection.composeFrame(svc.getState(), hash).bytes;
      actor = new ContextActor(driver, hash, actor.getEpoch() + 1);
      assert.equal(ContextDigest.stateDigest(actor.state, hash), beforeDigest, 'restart digest at step ' + step);
      assert.equal(ContextProjection.composeFrame(actor.state, hash).bytes, beforeBytes, 'restart frame at step ' + step);
      svc = new ContextSessionService(actor, hash, currentProfile);
      const rec = svc.recoverAfterRestart('recover-lr-' + step);
      assert.ok(rec.ok, rec.resultJson);
      restarts++;
      prevFrame = beforeBytes;
      prevDigest = beforeDigest;
    }

    // model/profile switch mid-run (requires explicit profile_change invalidation)
    if (step === 150) {
      currentProfile = profile('deepseek-v5', 'openai-completions');
      const up = svc.updateProfile('profile-lr', currentProfile);
      assert.ok(up.ok, up.resultJson);
      assert.equal(P(up).changed, true);
      profileSwitches++;
    }

    // kernel-owned budget evaluation on pure composed frame
    const frameNow = ContextProjection.composeFrame(svc.getState(), hash);
    const budget = BudgetLedger.evaluate(Math.ceil(frameNow.bytes.length / 4), svc.getState().budgetLedger);
    if (budget.needsCompact || budget.overHard) {
      const creq = svc.requestCompaction('creq-lr-' + step);
      assert.ok(creq.ok, 'compaction request step ' + step + ': ' + creq.resultJson + ' ' + creq.message);
      const creqObj = P(creq);
      if (creqObj.ok !== false) {
        const arm = svc.armAttempt('carm-lr-' + step, creqObj.attemptId, 0);
        assert.ok(arm.ok, 'compaction arm step ' + step + ': ' + arm.resultJson);
        let summaryText = 'Free-form handoff @step ' + step + ': goal preserved; decisions: kernel ledger authoritative; next: continue tool loop.';
        let complete = true, reason = 'stop', hasTools = false;
        if (rejectNext) {
          // inject one rejected summary once, then next step retries and installs
          summaryText = '   ';
          rejectNext = false;
        }
        const cres = svc.recordCompactionResult('cres-lr-' + step, creqObj.attemptId, {
          summaryText, complete, finishReason: reason, estimatedOutputTokens: 24, maxOutputTokens: 32768,
          promptTokens: 400, completionTokens: 24, hasToolCalls: hasTools, responseHash: hash.sha256Hex('sum-' + step),
        }, '', 'auto', 12);
        assert.ok(cres.ok, cres.resultJson);
        const cresObj = P(cres);
        if (cresObj.status === 'INSTALLED') {
          compactionsInstalled++;
          if (!rejectNext && compactionsInstalled === 1) {
            rejectNext = true;
          }
        } else {
          compactionsRejected++;
          assert.ok(cresObj.ok === false);
        }
      }
    }

    // prefix continuity check: prepareTurn + arm + model turn
    const invBefore = svc.getState().invalidations.length;
    const prep = svc.prepareTurn('prep-lr-' + step, {});
    if (!prep.ok) {
      prepareFailures++;
      assert.fail('prepareTurn failed step ' + step + ': ' + prep.resultJson + ' ' + prep.message);
    }
    const plan = P(prep);
    const frameAfterPrep = svc.requestFrameJson();
    const invAfter = svc.getState().invalidations.length;
    const appendOk = prevFrame === '' || frameAfterPrep.startsWith(prevFrame);
    if (!appendOk) {
      if (invAfter <= invBefore) {
        prefixBreaks++;
      }
    }
    assert.equal(prefixBreaks, 0, 'prefix broke without explicit invalidation at step ' + step);
    prevFrame = frameAfterPrep;

    const arm = svc.armAttempt('arm-lr-' + step, plan.attemptId, 0);
    assert.ok(arm.ok, 'arm actor failed step ' + step + ': ' + arm.resultJson);
    assert.equal(P(arm).ok, true, 'arm kernel failed step ' + step + ': ' + arm.resultJson);

    // inject request failure / crash-mid-request / crash-mid-batch deterministically
    if (step % 41 === 7) {
      const failed = svc.failAttempt('fail-lr-' + step, plan.attemptId, 'simulated_request_failure');
      assert.ok(failed.ok, failed.resultJson);
      failedAttempts++;
      continue;
    }
    if (step % 41 === 11) {
      // crash while attempt armed: reopen + recover abandons it, history unchanged
      actor = new ContextActor(driver, hash, actor.getEpoch() + 1);
      svc = new ContextSessionService(actor, hash, currentProfile);
      const rec = svc.recoverAfterRestart('recover-mid-' + step);
      assert.ok(rec.ok, rec.resultJson);
      assert.equal(P(rec).status, 'RECOVERED');
      restarts++;
      prevFrame = ContextProjection.composeFrame(svc.getState(), hash).bytes;
      continue;
    }

    const useTool = (step % 40) !== 39;
    const resp = {
      text: useTool ? '' : 'Checkpoint answer at step ' + step + '.',
      complete: true, finishReason: useTool ? 'tool_calls' : 'stop',
      reasoning: 'step reasoning ' + step,
      thinkingSignature: 'sig-' + step, redactedThinking: '', reasoningItems: '[{"step":' + step + '}]',
      toolCalls: useTool ? [{ name: 'read_file', argsJson: '{"path":"src/f' + (step % 13) + '.ets"}' }] : [],
      promptTokens: Math.max(100, Math.ceil(frameAfterPrep.length / 4) * 3),
      completionTokens: 30,
      responseHash: hash.sha256Hex('resp-' + step),
      legacyRef: 'legacy:Live-' + step,
    };
    const done = svc.completeTurn('done-lr-' + step, plan.attemptId, resp);
    assert.ok(done.ok, 'completeTurn failed step ' + step + ': ' + done.resultJson + ' ' + done.message);
    const doneObj = P(done);
    if (useTool) {
      assert.equal(doneObj.status, 'TOOL_CALLS_PENDING', 'step ' + step + ' done=' + done.resultJson + ' plan=' + JSON.stringify(plan) + ' active=' + svc.getState().attempts.map(a => a.attemptId + ':' + a.state).join(','));
      assert.equal(doneObj.callUids.length, 1);
      // crash-mid-batch: leave batch open and reopen; recovery must seal unknown, not block
      if (step % 41 === 23) {
        actor = new ContextActor(driver, hash, actor.getEpoch() + 1);
        svc = new ContextSessionService(actor, hash, currentProfile);
        const rec = svc.recoverAfterRestart('recover-batch-' + step);
        assert.ok(rec.ok, rec.resultJson);
        assert.equal(P(rec).status, 'RECOVERED');
        const st = svc.getState();
        const batch = st.toolBatches[st.toolBatches.length - 1];
        assert.equal(batch.state, 'sealed');
        assert.equal(batch.calls[0].state, 'unknown');
        restarts++;
        prevFrame = ContextProjection.composeFrame(st, hash).bytes;
        continue;
      }
      const callUid = doneObj.callUids[0];
      const b = svc.beginToolExecution('tb-lr-' + step, doneObj.batchId, callUid);
      assert.ok(b.ok, b.resultJson);
      if (step % 41 === 31) {
        const ab = svc.abortToolBatch('tabort-lr-' + step, doneObj.batchId, '(执行被中断, 无结果)');
        assert.ok(ab.ok, ab.resultJson);
        assert.equal(P(ab).status, 'TOOL_BATCH_SEALED');
        abortedBatches++;
      } else {
        // large-ish tool outputs drive repeated auto compactions over 300 steps
        const out = ('tool output step ' + step + ': file evidence cache-prefix stable ').repeat(240);
        const rr = svc.recordToolResult('tr-lr-' + step, doneObj.batchId, callUid, out, step % 29 === 0);
        assert.ok(rr.ok, rr.resultJson);
        assert.equal(P(rr).status, 'TOOL_BATCH_SEALED');
      }
    }

    // every installed compaction must preserve pins in projected messages
    const proj = ContextLoopProjection.project(svc.getState(), hash);
    const joined = proj.messages.map(m => m.text + ' ' + m.attachments.map(a => a.name).join(' ')).join('\n');
    if (svc.getState().checkpoints.length > 0) {
      const hasExplicitPin = joined.includes('pin pin_1') && joined.includes(PIN_TEXT);
      if (!hasExplicitPin) missingPinAfterCompaction++;
    }
    assert.equal(missingPinAfterCompaction, 0, 'pins lost after compaction at step ' + step);

    // digest deterministic after reopen at end of each step? sample every 50 steps
    if (step % 50 === 49) {
      const d = ContextDigest.stateDigest(svc.getState(), hash);
      const a2 = new ContextActor(driver, hash, actor.getEpoch() + 1);
      assert.equal(ContextDigest.stateDigest(a2.state, hash), d, 'digest mismatch at step ' + step);
      assert.equal(ContextProjection.composeFrame(a2.state, hash).bytes, ContextProjection.composeFrame(svc.getState(), hash).bytes);
      prevDigest = d;
    }
  }

  const st = svc.getState();
  const elapsed = Date.now() - started;
  // Summary inventory assertions
  assert.equal(prefixBreaks, 0);
  assert.equal(prepareFailures, 0);
  assert.equal(missingPinAfterCompaction, 0);
  assert.ok(compactionsInstalled >= 2, 'expected repeated compactions, got ' + compactionsInstalled);
  assert.ok(compactionsRejected >= 1, 'expected rejected summary attempts, got ' + compactionsRejected);
  assert.ok(failedAttempts >= 5, 'expected failed attempts, got ' + failedAttempts);
  assert.ok(abortedBatches >= 5, 'expected aborted batches, got ' + abortedBatches);
  assert.ok(restarts >= 10, 'expected restarts, got ' + restarts);
  assert.equal(profileSwitches, 1);
  assert.ok(st.compactionRecords.filter(r => r.installed).length >= 2);
  assert.ok(st.compactionRecords.filter(r => !r.installed).length >= 1);
  assert.ok(st.compactionRecords.some(r => r.installed && r.savedTokens > 0));
  assert.ok(st.budgetLedger.length >= compactionsInstalled + compactionsRejected + 50);
  assert.ok(st.budgetLedger.some(b => b.kind === 'turn' && b.providerPromptTokens > 0));
  assert.ok(st.invalidations.some(i => i.reason === 'compaction'));
  assert.ok(st.invalidations.some(i => i.reason === 'profile_change'));
  assert.ok(st.checkpoints.length >= 2);
  assert.ok(st.events.some(e => e.eventType === 'recovered_after_restart'));
  // active pins preserved and frame has no base64 blobs
  assert.equal(st.pins.filter(p => p.active).length, 1);
  const finalProj = ContextLoopProjection.project(st, hash);
  assert.ok(finalProj.messages.some(m => m.kind === 'memory_context' && m.text.includes('pin pin_1') && m.text.includes(PIN_TEXT)));
  const finalFrame = ContextProjection.composeFrame(st, hash).bytes;
  assert.equal(finalFrame.includes('base64,'), false);
  // final durable reopen consistency
  const aFinal = new ContextActor(driver, hash, actor.getEpoch() + 1);
  assert.equal(ContextDigest.stateDigest(aFinal.state, hash), ContextDigest.stateDigest(st, hash));
  assert.equal(ContextProjection.composeFrame(aFinal.state, hash).bytes, finalFrame);
  console.log('LONG-RUN-STATS steps=300 compactionsInstalled=' + compactionsInstalled +
    ' rejected=' + compactionsRejected + ' failed=' + failedAttempts + ' abortedBatches=' + abortedBatches +
    ' restarts=' + restarts + ' items=' + st.items.length + ' checkpoints=' + st.checkpoints.length +
    ' budgetEntries=' + st.budgetLedger.length + ' ms=' + elapsed);
});
