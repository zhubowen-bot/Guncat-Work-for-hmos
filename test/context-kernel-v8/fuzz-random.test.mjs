import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';
import { ContextProfile, HashProvider } from './gen-prod/ContextTypes.ts';
import { ContextProjection } from './gen-prod/ContextProjection.ts';
import { ContextLoopProjection } from './gen-prod/ContextLoopProjection.ts';
import { ContextDigest } from './gen-prod/ContextDigest.ts';
import { ContextSqlStore, SqlDriver } from './gen-prod/ContextSqlStore.ts';
import { ContextActor } from './gen-prod/ContextActor.ts';
import { ContextSessionService } from './gen-prod/ContextSessionService.ts';
import { ContextLegacyIngest, LegacyMessageView } from './gen-prod/ContextLegacyIngest.ts';

class NodeHashProvider extends HashProvider {
  sha256Hex(text) { return createHash('sha256').update(text, 'utf8').digest('hex'); }
}
const hash = new NodeHashProvider();

class FaultDriver extends SqlDriver {
  constructor() { super(); this.db = new DatabaseSync(':memory:'); this.watch = false; this.execCount = 0; this.failAt = 0; }
  execute(sql, binds = []) {
    if (this.watch) {
      this.execCount++;
      if (this.failAt > 0 && this.execCount === this.failAt) {
        throw new Error('RANDOM_FUZZ_SQL_FAULT_' + this.execCount);
      }
    }
    if (sql.startsWith('CREATE')) { this.db.exec(sql); return; }
    this.db.prepare(sql).run(...binds);
  }
  query(sql, binds = []) { return this.db.prepare(sql).all(...binds); }
  begin() { this.db.exec('BEGIN IMMEDIATE'); }
  commit() { this.db.exec('COMMIT'); }
  rollback() { try { this.db.exec('ROLLBACK'); } catch (e) {} }
}
function mkProfile(protocol, model) {
  const p = new ContextProfile();
  p.provider = protocol === 'responses' ? 'openai-responses' : (protocol === 'anthropic' ? 'anthropic-messages' : 'deepseek');
  p.model = model; p.protocol = protocol;
  p.baseUrl = protocol === 'responses' ? 'https://api.openai.com/v1' : (protocol === 'anthropic' ? 'https://api.anthropic.com/v1' : 'https://api.deepseek.com');
  p.endpointClass = protocol === 'responses' ? 'openai-official' : (protocol === 'anthropic' ? 'anthropic-official' : 'deepseek-official');
  p.systemPrompt = 'STATIC SYSTEM'; p.fixedUiPrompt = 'STATIC UI'; p.toolRegistryHash = 'tools-v1';
  p.supportsFilesApi = protocol === 'openai-completions'; p.uploadAllImagesViaFilesApi = p.supportsFilesApi;
  p.anthropicCompatibleBase64Only = false;
  return p;
}
const P = (o) => JSON.parse(o.resultJson);

test('randomized state-machine + fault fuzz: mixed valid/invalid transitions, occasional SQL commit faults, restarts, compactions, pins, protocol switches preserve digest/frame/pins/audit invariants', () => {
  let seed = 0x5eed1234;
  const rnd = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  const pick = (n) => Math.floor(rnd() * n);
  const driver = new FaultDriver();
  let epoch = 1;
  let profile = mkProfile('openai-completions', 'deepseek-v4');
  let actor = new ContextActor(driver, hash, epoch);
  let svc = new ContextSessionService(actor, hash, profile);
  assert.ok(svc.initSession('init-fuzz', profile).ok);

  const PIN_TEXT = 'FUZZ-PIN: explicit user hard constraint preserved through compaction';
  const u0 = new LegacyMessageView(); u0.id = 'FUZZ-U0'; u0.role = 'user'; u0.content = 'fuzz task root. ' + PIN_TEXT;
  assert.ok(svc.ingestConversation('ing-fuzz-0', [u0], null).ok);
  assert.ok(svc.pinItem('fuzz-pin-root', 'user_message', 'item-fuzz-0', 'FUZZ-U0', PIN_TEXT).ok);

  let prevFrame = ContextProjection.composeFrame(svc.getState(), hash).bytes;
  let prevInv = svc.getState().invalidations.length;
  let txnSeq = 1;
  const txn = (tag) => 'fuzz-' + tag + '-' + (txnSeq++);
  let servedSteps = 0, turns = 0, toolCalls = 0, compactionsInstalled = 0, compactionsRejected = 0;
  let injectedFaults = 0, restarts = 0, protocolSwitches = 0, pinnedExtra = 0;
  const protocols = ['openai-completions', 'responses', 'anthropic'];

  const checkReopen = (step) => {
    const liveDigest = ContextDigest.stateDigest(svc.getState(), hash);
    const liveFrame = ContextProjection.composeFrame(svc.getState(), hash).bytes;
    epoch++;
    const opened = new ContextActor(driver, hash, epoch);
    assert.equal(ContextDigest.stateDigest(opened.state, hash), liveDigest, 'digest drift at step ' + step);
    assert.equal(ContextProjection.composeFrame(opened.state, hash).bytes, liveFrame, 'frame drift at step ' + step);
    // no base64 payload in active items/transcript
    for (const it of opened.state.items) {
      assert.equal(it.text.includes('base64,'), false, 'base64 leaked in item at step ' + step);
    }
    assert.ok(opened.state.checkpoints.length <= 8, 'checkpoint retention exceeded at step ' + step);
    // explicit root pin must be rendered once a checkpoint exists
    if (opened.state.checkpoints.length > 0) {
      const joined = ContextLoopProjection.project(opened.state, hash).messages.map(m => m.text).join('\n');
      assert.ok(joined.includes(PIN_TEXT), 'root pin lost in projection at step ' + step);
    }
    const invDelta = opened.state.invalidations.length - prevInv;
    const appendOnly = liveFrame === prevFrame || liveFrame.startsWith(prevFrame);
    if (!appendOnly) {
      assert.ok(invDelta > 0 || opened.state.pendingInvalidationReason !== '',
        'prefix broke without explicit invalidation/pending at step ' + step);
    }
    prevFrame = liveFrame;
    prevInv = opened.state.invalidations.length;
    return opened;
  };

  const runTurn = (step, toolCount) => {
    const acc = svc.acceptInput(txn('acc'), 'client-fuzz-' + step, 'payload-' + step);
    if (!acc.ok || P(acc).ok === false) return false;
    const inputId = P(acc).inputId;
    const prep = svc.prepareTurn(txn('prep'), { [inputId]: 'fuzz user message ' + step });
    if (!prep.ok || P(prep).ok === false) return false;
    const plan = P(prep);
    const arm = svc.armAttempt(txn('arm'), plan.attemptId, 0);
    if (!arm.ok || P(arm).ok === false) return false;
    const calls = [];
    for (let i = 0; i < toolCount; i++) calls.push({ name: i === 0 ? 'read_file' : 'bash', argsJson: '{"path":"f' + step + '_' + i + '"}' });
    const done = svc.completeTurn(txn('done'), plan.attemptId, {
      text: toolCount === 0 ? 'fuzz answer ' + step : '', complete: true,
      finishReason: toolCount === 0 ? 'stop' : 'tool_calls', reasoning: 'fuzz reasoning ' + step,
      reasoningItems: toolCount === 0 ? '' : '[{"step":' + step + '}]', toolCalls: calls,
      promptTokens: 200 + step, completionTokens: 20, responseHash: hash.sha256Hex('resp-' + step),
      legacyRef: 'legacy:LiveFuzz-' + step,
    });
    assert.ok(done.ok, done.resultJson + ' ' + done.message);
    const d = P(done);
    if (toolCount > 0 && d.ok !== false) {
      assert.equal(d.status, 'TOOL_CALLS_PENDING');
      for (let i = 0; i < d.callUids.length; i++) {
        const begin = svc.beginToolExecution(txn('tb'), d.batchId, d.callUids[i]);
        assert.ok(begin.ok && P(begin).ok, 'begin tool failed step ' + step);
        if (rnd() < 0.25) {
          assert.ok(svc.abortToolBatch(txn('tab'), d.batchId, '(随机取消)').ok);
          toolCalls++;
          break;
        }
        const rec = svc.recordToolResult(txn('tr'), d.batchId, d.callUids[i],
          ('random tool evidence step ' + step + ' item ' + i + ' ').repeat(20), rnd() < 0.2);
        assert.ok(rec.ok, rec.resultJson);
        toolCalls++;
      }
    }
    turns++;
    return true;
  };

  const compact = (step, valid) => {
    const req = svc.requestCompaction(txn('creq'));
    if (!req.ok) return false;
    const ca = P(req);
    if (ca.ok === false) return false;
    const arm = svc.armAttempt(txn('carm'), ca.attemptId, 0);
    if (!arm.ok || P(arm).ok === false) return false;
    const summaryText = valid ? 'random fuzz handoff summary step ' + step + ' keeping goal/evidence/next steps' : '   ';
    const cres = svc.recordCompactionResult(txn('cres'), ca.attemptId, {
      summaryText, complete: true, finishReason: 'stop', estimatedOutputTokens: 20, maxOutputTokens: 32768,
      promptTokens: 120, completionTokens: 20, hasToolCalls: false, responseHash: hash.sha256Hex('sumf-' + step),
    }, '', 'auto', 5, 0);
    assert.ok(cres.ok, cres.resultJson);
    if (P(cres).status === 'INSTALLED') compactionsInstalled++; else compactionsRejected++;
    prevInv = svc.getState().invalidations.length;
    return true;
  };

  for (let step = 0; step < 90; step++) {
    const r = rnd();
    if (r < 0.40) {
      // normal turn, sometimes with tools; ensure clean state first via recovery if stale
      const st = svc.getState();
      if (st.toolBatches.some(b => b.state === 'open')) {
        const ob = st.toolBatches.find(b => b.state === 'open');
        svc.abortToolBatch(txn('cleanab'), ob.batchId, '(fuzz cleanup)');
      }
      runTurn(step, pick(3));
      // chance to retry after tool turn in same scenario for next turn
      if (rnd() < 0.3) runTurn(step + 0.5, 0);
    } else if (r < 0.58) {
      // compaction cycle (valid mostly, sometimes rejected), preceded by a turn if needed
      const valid = rnd() > 0.25;
      compact(step, valid);
      if (!valid) compact(step + 0.5, true);
    } else if (r < 0.68) {
      // failed attempt or crash mid-attempt + recovery
      const acc = svc.acceptInput(txn('acc-fail'), 'client-fail-' + step, 'p');
      if (acc.ok && P(acc).ok !== false) {
        const prep = svc.prepareTurn(txn('prep-fail'), { [P(acc).inputId]: 'fuzz fail input ' + step });
        if (prep.ok && P(prep).ok !== false) {
          const plan = P(prep);
          svc.armAttempt(txn('arm-fail'), plan.attemptId, 0);
          if (rnd() < 0.5) {
            const f = svc.failAttempt(txn('fail'), plan.attemptId, 'fuzz simulated failure');
            assert.ok(f.ok && P(f).ok);
          } else {
            epoch++;
            actor = new ContextActor(driver, hash, epoch);
            svc = new ContextSessionService(actor, hash, profile);
            const rec = svc.recoverAfterRestart(txn('rec'));
            assert.ok(rec.ok);
            assert.equal(P(rec).status, 'RECOVERED');
            restarts++;
          }
        }
      }
    } else if (r < 0.80) {
      // maintenance: steer message, extra pin, unpin, protocol switch
      const kind = pick(4);
      if (kind === 0) {
        const rm = svc.recordUserMessage(txn('steer'), '[随机插话] fuzz steer ' + step, 'steer', 'legacy:FuzzSteer' + step);
        assert.ok(rm.ok && P(rm).ok);
      } else if (kind === 1) {
        const p = svc.pinItem(txn('pin'), 'ask_user_question', 'tool-' + step, '', 'fuzz answer pin ' + step + ' ' + step);
        if (p.ok && P(p).ok) pinnedExtra++;
      } else if (kind === 2) {
        const st = svc.getState();
        const active = st.pins.filter(p => p.active && p.sourceMessageId !== 'FUZZ-U0');
        if (active.length > 0) {
          const u = svc.unpinItem(txn('unpin'), active[0].pinId);
          assert.ok(u.ok);
        }
      } else if (step > 5) {
        const proto = protocols[(protocolSwitches + 1) % protocols.length];
        const model = proto === 'responses' ? 'gpt-5' : (proto === 'anthropic' ? 'claude-sonnet-4' : 'deepseek-v5');
        profile = mkProfile(proto, model);
        const up = svc.updateProfile(txn('prof'), profile);
        assert.ok(up.ok);
        protocolSwitches++;
      }
    } else if (r < 0.94) {
      // random SQL write-statement fault inside a mutating command: must fail rollback, then retry
      const beforeDigest = ContextDigest.stateDigest(svc.getState(), hash);
      const beforeFrame = ContextProjection.composeFrame(svc.getState(), hash).bytes;
      driver.watch = true; driver.execCount = 0; driver.failAt = 1 + pick(30);
      const tId = txn('fault');
      const out = svc.recordUserMessage(tId, '[fault-injected] ' + step, 'harness');
      driver.watch = false; driver.failAt = 0;
      if (!out.ok) {
        injectedFaults++;
        assert.match(out.message, /RANDOM_FUZZ_SQL_FAULT/);
        assert.equal(ContextDigest.stateDigest(svc.getState(), hash), beforeDigest, 'rollback digest mismatch step ' + step);
        assert.equal(ContextProjection.composeFrame(svc.getState(), hash).bytes, beforeFrame, 'rollback frame mismatch step ' + step);
        assert.equal(ContextSqlStore.lookupLedger(driver, tId), null);
        // retry with a new txn succeeds
        const retry = svc.recordUserMessage(txn('fault-retry'), '[fault-retried] ' + step, 'harness');
        assert.ok(retry.ok && P(retry).ok, 'retry after injected fault failed step ' + step);
      } else {
        // fault index exceeded statements; command committed normally
        assert.ok(P(out).ok);
      }
    } else {
      // restart + recover
      epoch++;
      actor = new ContextActor(driver, hash, epoch);
      svc = new ContextSessionService(actor, hash, profile);
      const rec = svc.recoverAfterRestart(txn('rec2'));
      assert.ok(rec.ok);
      restarts++;
    }
    // periodic reopen consistency check
    if (step % 7 === 0 || step === 89) {
      const opened = checkReopen(step);
      // keep using live actor/service; opened verified only
    }
  }
  // final reopen + invariants
  checkReopen(999);
  const st = svc.getState();
  assert.ok(turns >= 10, 'fuzz must execute real turns, got ' + turns);
  assert.ok(toolCalls >= 5, 'fuzz must execute tools, got ' + toolCalls);
  assert.ok(compactionsInstalled >= 1, 'fuzz must install compactions, got ' + compactionsInstalled);
  assert.ok(compactionsRejected >= 1, 'fuzz must reject at least one summary, got ' + compactionsRejected);
  assert.ok(injectedFaults >= 1, 'fuzz must inject SQL faults, got ' + injectedFaults);
  assert.ok(restarts >= 1);
  assert.ok(protocolSwitches >= 1, 'fuzz must switch protocols, got ' + protocolSwitches);
  assert.ok(st.budgetLedger.length > 10);
  assert.ok(st.attempts.some(a => a.kind === 'compaction'));
  assert.ok(st.events.some(e => e.eventType === 'checkpoint_installed'));
  // root pin remains active, extra pins may have been toggled
  assert.equal(st.pins.find(p => p.sourceMessageId === 'FUZZ-U0').active, true);
  const rootPin = st.pins.find(p => p.sourceMessageId === 'FUZZ-U0');
  assert.ok(ContextLoopProjection.project(st, hash).messages.map(m => m.text).join('\n').includes(PIN_TEXT) || st.checkpoints.length === 0);
  // final durable reopen digest equals live state
  const finalActor = new ContextActor(driver, hash, epoch + 1);
  assert.equal(ContextDigest.stateDigest(finalActor.state, hash), ContextDigest.stateDigest(st, hash));
  console.log('FUZZ-STATS turns=' + turns + ' toolCalls=' + toolCalls + ' compactionsInstalled=' + compactionsInstalled +
    ' rejected=' + compactionsRejected + ' injectedFaults=' + injectedFaults + ' restarts=' + restarts +
    ' protocolSwitches=' + protocolSwitches + ' extraPins=' + pinnedExtra +
    ' items=' + st.items.length + ' attempts=' + st.attempts.length + ' archived=' + st.archivedItemCount);
});
