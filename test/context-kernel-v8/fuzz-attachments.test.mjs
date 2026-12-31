import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { createHash } from 'node:crypto';
import { ContextProfile, ContextState, HashProvider } from './gen-prod/ContextTypes.ts';
import { ContextProjection } from './gen-prod/ContextProjection.ts';
import { ContextLoopProjection } from './gen-prod/ContextLoopProjection.ts';
import { ContextDigest } from './gen-prod/ContextDigest.ts';
import { ContextSqlStore, SqlDriver } from './gen-prod/ContextSqlStore.ts';
import { ContextActor } from './gen-prod/ContextActor.ts';
import { ContextSessionService } from './gen-prod/ContextSessionService.ts';
import { ContextLegacyIngest, LegacyMessageView, LegacyBinarySink, LegacyAttachmentView, LegacyToolCallView } from './gen-prod/ContextLegacyIngest.ts';
import { ContextStorageGuard } from './gen-prod/ContextStorage.ts';

class NodeHashProvider extends HashProvider {
  sha256Hex(text) { return createHash('sha256').update(text, 'utf8').digest('hex'); }
}
const hash = new NodeHashProvider();

class FaultDriver extends SqlDriver {
  constructor() { super(); this.db = new DatabaseSync(':memory:'); this.watch = false; this.execCount = 0; this.failAt = 0; }
  execute(sql, binds = []) {
    if (this.watch) {
      this.execCount++;
      if (this.failAt > 0 && this.execCount === this.failAt) throw new Error('FUZZ2_SQL_FAULT_' + this.execCount);
    }
    if (sql.startsWith('CREATE')) { this.db.exec(sql); return; }
    this.db.prepare(sql).run(...binds);
  }
  query(sql, binds = []) { return this.db.prepare(sql).all(...binds); }
  begin() { this.db.exec('BEGIN IMMEDIATE'); }
  commit() { this.db.exec('COMMIT'); }
  rollback() { try { this.db.exec('ROLLBACK'); } catch (e) {} }
}
class MemorySink extends LegacyBinarySink {
  constructor() { super(); this.n = 0; this.files = {}; }
  storeDataUrl(name, mime, dataUrl) {
    const ref = 'fuzzatt/' + (++this.n) + '-' + name;
    const h = hash.sha256Hex(dataUrl);
    this.files[ref] = dataUrl;
    return { contentHash: h, fileRef: ref, byteLength: dataUrl.length };
  }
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

function rebindCurrentEndpoint(svc) {
  const st = svc.getState();
  const ep = ContextProjection.endpointKey(st.profile, hash);
  const items = ContextProjection.visibleItems(st, st.activeThreadId);
  let bindCount = 0;
  for (const it of items) {
    if (it.kind !== 'attachment') continue;
    const rec = ContextProjection.findAttachment(st, it.itemId);
    if (rec === null || rec.kind !== 'image') continue;
    if (ContextProjection.findBinding(st, it.itemId, ep) !== null) continue;
    const old = st.bindings.find(b => b.attachmentItemId === it.itemId);
    let mode = 'base64_fallback', fileId = '', url = '', ch = rec.sha256;
    if (old !== undefined) {
      ch = old.contentHash || ch;
      if (old.mode === 'url' && old.url !== '') { mode = 'url'; url = old.url; }
      else if (st.profile.supportsFilesApi && rec.fileRef !== '') { mode = 'file_id'; fileId = 'fuzz-file-' + (++bindCount); }
    }
    const r = svc.bindAttachmentForCurrentEndpoint('fuzz2-bind-' + svc.getState().attempts.length + '-' + bindCount + '-' + Date.now() + '-' + Math.random(), it.itemId, mode, fileId, url, ch);
    assert.ok(r.ok, r.message);
    bindCount++;
  }
  return bindCount;
}

function runFuzzSeed(seedInit, steps) {
  let seed = seedInit;
  const rnd = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed / 4294967296; };
  const pick = (n) => Math.floor(rnd() * n);
  let txnSeq = 1;
  const txn = (tag) => 'fz2-' + seedInit.toString(16) + '-' + tag + '-' + (txnSeq++);
  const driver = new FaultDriver();
  let epoch = 1;
  let profile = mkProfile('openai-completions', 'deepseek-v4');
  let actor = new ContextActor(driver, hash, epoch);
  let svc = new ContextSessionService(actor, hash, profile);
  assert.ok(svc.initSession('init-fz2', profile).ok);
  const sink = new MemorySink();
  const PIN = 'FZ2-PIN: explicit answer must survive compaction/endpoint switches';
  const root = new LegacyMessageView(); root.id = 'FZ2-ROOT'; root.role = 'user'; root.content = 'fz2 task root';
  const att1 = new LegacyAttachmentView(); att1.name = 'a.png'; att1.type = 'image'; att1.dataUrl = 'data:image/png;base64,AAAA-FZ2'; att1.fileId = 'fz2-file-ds'; att1.fileUploadTried = true;
  root.attachments = [att1];
  const imgReply = new LegacyMessageView(); imgReply.id = 'FZ2-IMG'; imgReply.role = 'user'; imgReply.content = 'remote image';
  const att2 = new LegacyAttachmentView(); att2.name = 'b.png'; att2.type = 'image'; att2.dataUrl = 'https://example.invalid/b.png'; att2.fileUploadTried = false;
  imgReply.attachments = [att2];
  const toolMsg = new LegacyMessageView(); toolMsg.id = 'FZ2-TOOL'; toolMsg.role = 'assistant'; toolMsg.content = 'old tool';
  toolMsg.toolCalls = [{ id: 'old-call-1', name: 'view_image', argsJson: '{}', result: 'old image bytes', isError: false }];
  const ing = actor.submit(txn('ing'), 'ingest_legacy', (st) => {
    const r = ContextLegacyIngest.ingestConversation(st, [root, imgReply, toolMsg], hash, sink);
    return '{"ok":true,"ingestedMessages":' + r.ingestedMessages + '}';
  });
  assert.ok(ing.ok && P(ing).ok);
  assert.ok(P(svc.pinItem(txn('pin-root'), 'user_message', 'root-item', 'FZ2-ROOT', PIN)).ok);
  assert.ok(P(svc.pinItem(txn('pin-qa'), 'ask_user_question', 'qa-item', '', 'FZ2-QA-ANSWER: use Files API only')).ok);

  let prevFrame = '';
  let prevInv = 0;
  let turns = 0, toolCalls = 0, compactionsInstalled = 0, compactionsRejected = 0;
  let faultsInjected = 0, restarts = 0, switches = 0, purges = 0, attachmentsBound = 0;
  const protocols = ['openai-completions', 'responses', 'anthropic'];
  let protocolIdx = 0;

  const verifyReopen = (label) => {
    const liveDigest = ContextDigest.stateDigest(svc.getState(), hash);
    const liveFrame = ContextProjection.composeFrame(svc.getState(), hash).bytes;
    epoch++;
    const opened = new ContextActor(driver, hash, epoch);
    assert.equal(ContextDigest.stateDigest(opened.state, hash), liveDigest, 'digest drift ' + label);
    assert.equal(ContextProjection.composeFrame(opened.state, hash).bytes, liveFrame, 'frame drift ' + label);
    // every visible image attachment has a binding for current endpoint
    const st = opened.state;
    const ep = ContextProjection.endpointKey(st.profile, hash);
    for (const it of ContextProjection.visibleItems(st, st.activeThreadId)) {
      if (it.kind !== 'attachment') continue;
      const rec = ContextProjection.findAttachment(st, it.itemId);
      if (rec !== null && rec.kind === 'image') {
        assert.ok(ContextProjection.findBinding(st, it.itemId, ep) !== null, 'visible attachment missing binding ' + label + ' item=' + it.itemId);
      }
    }
    assert.equal(liveFrame.includes('base64,'), false, 'base64 leaked into frame ' + label);
    // archive rows seq strictly unique and <= archivedSeqMax
    const rows = driver.query('SELECT archived_seq FROM archived_items ORDER BY archived_seq ASC', []);
    let lastSeq = 0;
    for (const row of rows) {
      assert.ok(row.archived_seq > lastSeq, 'archive seq not strictly increasing ' + label);
      lastSeq = row.archived_seq;
    }
    assert.ok(lastSeq <= st.archivedSeqMax, 'archive seq exceeds seqMax');
    assert.equal(rows.length, st.archivedItemCount, 'archived item count mismatch ' + label);
    const archBytes = driver.query('SELECT COALESCE(SUM(payload_bytes),0) AS b FROM archived_items', [])[0].b;
    assert.equal(archBytes, st.archivedPayloadBytes, 'archived payload bytes mismatch ' + label);
    // pins
    if (st.checkpoints.length > 0) {
      const text = ContextLoopProjection.project(st, hash).messages.map(m => m.text).join('\n');
      assert.ok(text.includes(PIN) && text.includes('FZ2-QA-ANSWER'), 'pins lost after compaction ' + label);
    }
    const appendOnly = prevFrame === '' || liveFrame === prevFrame || liveFrame.startsWith(prevFrame);
    if (!appendOnly) {
      assert.ok(st.invalidations.length > prevInv || st.pendingInvalidationReason !== '', 'prefix broke without invalidation ' + label);
    }
    prevFrame = liveFrame;
    prevInv = st.invalidations.length;
    return opened;
  };
  // initialize frame baseline after rebinding endpoints for current profile
  rebindCurrentEndpoint(svc);
  prevFrame = ContextProjection.composeFrame(svc.getState(), hash).bytes;
  prevInv = svc.getState().invalidations.length;

  const runTurn = (step, tools) => {
    const acc = svc.acceptInput(txn('acc'), 'client-fz2-' + seedInit + '-' + step, 'p');
    if (!acc.ok || P(acc).ok === false) return false;
    const prep = svc.prepareTurn(txn('prep'), { [P(acc).inputId]: 'fz2 user ' + step });
    if (!prep.ok || P(prep).ok === false) return false;
    const plan = P(prep);
    const arm = svc.armAttempt(txn('arm'), plan.attemptId, 0);
    if (!arm.ok || P(arm).ok === false) return false;
    const calls = [];
    for (let i = 0; i < tools; i++) calls.push({ name: 'view_image', argsJson: '{"path":"img' + i + '.png"}' });
    const done = svc.completeTurn(txn('done'), plan.attemptId, {
      text: tools === 0 ? 'fz2 answer ' + step : '', complete: true,
      finishReason: tools === 0 ? 'stop' : 'tool_calls', reasoning: 'r' + step,
      toolCalls: calls, promptTokens: 300, completionTokens: 15, responseHash: hash.sha256Hex('fz2r-' + seedInit + '-' + step),
      legacyRef: 'legacy:FZ2Live-' + seedInit + '-' + step,
    });
    assert.ok(done.ok, done.resultJson);
    const d = P(done);
    if (tools > 0 && d.ok !== false) {
      for (let i = 0; i < d.callUids.length; i++) {
        if (rnd() < 0.2) {
          svc.abortToolBatch(txn('tab'), d.batchId, '(fz2 abort)');
          toolCalls++;
          break;
        }
        const b = svc.beginToolExecution(txn('tb'), d.batchId, d.callUids[i]);
        assert.ok(b.ok && P(b).ok);
        const rr = svc.recordToolResult(txn('tr'), d.batchId, d.callUids[i], 'fz2 tool output step ' + step + ' ' + 'evidence '.repeat(30), false);
        assert.ok(rr.ok);
        if (rnd() < 0.35) {
          // tool returned an image: register immutable binding under current endpoint (url or base64 fallback)
          const useUrl = rnd() < 0.4;
          const mode = useUrl ? 'url' : 'base64_fallback';
          const url = useUrl ? 'https://example.invalid/tool-' + step + '-' + i + '.png' : '';
          const ch = hash.sha256Hex('tool-img-' + seedInit + '-' + step + '-' + i);
          const ti = svc.recordToolImage(txn('ti'), d.callUids[i], 'tool-' + step + '-' + i + '.png', 'image/png', mode, '', url, ch, 123, 'fuzzatt/tool-' + step);
          assert.ok(ti.ok && P(ti).ok, ti.resultJson + ' ' + ti.message);
        }
        toolCalls++;
      }
    }
    turns++;
    return true;
  };

  for (let step = 0; step < steps; step++) {
    const r = rnd();
    if (r < 0.42) {
      runTurn(step, pick(2));
    } else if (r < 0.60) {
      // compaction: sometimes invalid first then valid; droppedSummaryMessages random
      const valid = rnd() > 0.2;
      for (const ok of (valid ? [true] : [false, true])) {
        const req = svc.requestCompaction(txn('creq'));
        if (req.ok && P(req).ok !== false) {
          const ca = P(req);
          if (svc.armAttempt(txn('carm'), ca.attemptId, 0).ok) {
            const res = svc.recordCompactionResult(txn('cres'), ca.attemptId, {
              summaryText: ok ? 'fz2 fuzz handoff summary step ' + seedInit + '/' + step : '   ',
              complete: true, finishReason: 'stop', estimatedOutputTokens: 18, maxOutputTokens: 32768,
              promptTokens: 100, completionTokens: 18, hasToolCalls: false, responseHash: hash.sha256Hex('fz2sum-' + step),
            }, '', 'auto', 9, pick(4));
            assert.ok(res.ok, res.resultJson);
            if (P(res).status === 'INSTALLED') compactionsInstalled++; else compactionsRejected++;
          }
        }
      }
    } else if (r < 0.74) {
      // protocol switch + explicit per-endpoint rebinding, then commit a request frame with new protocol
      protocolIdx++;
      const proto = protocols[protocolIdx % protocols.length];
      const model = proto === 'responses' ? 'gpt-5' : (proto === 'anthropic' ? 'claude-sonnet-4' : 'deepseek-v5');
      profile = mkProfile(proto, model);
      assert.ok(svc.updateProfile(txn('prof'), profile).ok);
      attachmentsBound += rebindCurrentEndpoint(svc);
      switches++;
      const prep = svc.prepareTurn(txn('prep-sw'), {});
      assert.ok(prep.ok, prep.resultJson + ' ' + prep.message);
      const po = P(prep);
      assert.equal(po.ok, true, 'prepare after rebind failed: ' + prep.resultJson);
      const frame = svc.requestFrameJson();
      assert.match(frame, new RegExp('"protocol":"' + (proto === 'responses' ? 'responses' : (proto === 'anthropic' ? 'anthropic' : 'openai-completions')) + '"'));
      assert.ok(svc.failAttempt(txn('fail-sw'), po.attemptId, 'switch-cleanup').ok);
    } else if (r < 0.84) {
      // explicit archive purge keeps newest 1..3
      const st = svc.getState();
      if (st.archivedItemCount > 2) {
        const keep = pick(3);
        const res = ContextSqlStore.purgeArchivedItems(driver, keep);
        actor.reload();
        const st2 = svc.getState();
        assert.equal(st2.archivedItemCount, Math.min(keep, st.archivedItemCount));
        assert.ok(res.removedBytes >= 0);
        purges++;
      }
    } else if (r < 0.93) {
      // random SQL fault inside pin/unpin or recordUserMessage
      const beforeDigest = ContextDigest.stateDigest(svc.getState(), hash);
      const beforeFrame = ContextProjection.composeFrame(svc.getState(), hash).bytes;
      // Incremental persistence reduced recordUserMessage's SQL writes; keep the injected failure
      // within the command's actual statement count so every chosen fault point is exercised.
      driver.watch = true; driver.execCount = 0; driver.failAt = 1 + pick(5);
      const out = svc.recordUserMessage(txn('fault'), '[fz2 fault] ' + step, 'harness');
      driver.watch = false; driver.failAt = 0;
      if (!out.ok) {
        faultsInjected++;
        assert.match(out.message, /FUZZ2_SQL_FAULT/);
        assert.equal(ContextDigest.stateDigest(svc.getState(), hash), beforeDigest);
        assert.equal(ContextProjection.composeFrame(svc.getState(), hash).bytes, beforeFrame);
        assert.ok(svc.recordUserMessage(txn('fault-retry'), '[fz2 retried] ' + step, 'harness').ok);
      }
    } else {
      epoch++;
      actor = new ContextActor(driver, hash, epoch);
      svc = new ContextSessionService(actor, hash, profile);
      assert.ok(svc.recoverAfterRestart(txn('rec')).ok);
      restarts++;
    }
    if (step % 5 === 0 || step === steps - 1) verifyReopen('seed=' + seedInit.toString(16) + ' step=' + step);
  }
  verifyReopen('final');
  const st = svc.getState();
  assert.ok(turns >= 8, 'fz2 turns ' + turns);
  assert.ok(toolCalls >= 4, 'fz2 tools ' + toolCalls);
  assert.ok(compactionsInstalled >= 2, 'fz2 compactions installed ' + compactionsInstalled);
  assert.ok(compactionsRejected >= 1, 'fz2 rejected ' + compactionsRejected);
  assert.ok(faultsInjected >= 1, 'fz2 faults ' + faultsInjected);
  assert.ok(switches >= 2, 'fz2 switches ' + switches);
  assert.ok(restarts >= 1);
  assert.ok(purges >= 1, 'fz2 purges ' + purges);
  assert.ok(st.pins.filter(p => p.active).length >= 2);
  const storage = ContextStorageGuard.evaluate(st, 0);
  assert.ok(storage.logicalStateBytes > 0 && storage.level === 'ok');
  const reopenedFinal = new ContextActor(driver, hash, epoch + 1);
  assert.equal(ContextDigest.stateDigest(reopenedFinal.state, hash), ContextDigest.stateDigest(st, hash));
  console.log('FUZZ2-STATS seed=' + seedInit.toString(16) + ' turns=' + turns + ' tools=' + toolCalls +
    ' compactions=' + compactionsInstalled + '/' + compactionsRejected + ' faults=' + faultsInjected +
    ' restarts=' + restarts + ' switches=' + switches + ' purges=' + purges + ' bound=' + attachmentsBound +
    ' archived=' + st.archivedItemCount + '/' + st.archivedSeqMax + ' items=' + st.items.length);
}

test('randomized attachments/endpoint-switch/purge/compaction fuzz (2 seeds): every visible image has a current-endpoint immutable binding; archive rows/bytes/seq match state; pins survive; reopen digest/frame identical', () => {
  runFuzzSeed(0x0f12ab34, 55);
  runFuzzSeed(0x77c0ffee, 55);
});
