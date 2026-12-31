// ContextFork: ForkThread-only branch semantics: T1 archived read-only; T2 derived checkpoint shares immutable prefix;
// latest host snapshots re-rendered as H_T2; attachments/bindings reused (no base64 copy).
import {
  ContextState, ContextItem, ContextThreadState, ContextCheckpoint, HostContextSnapshot, ContextEvent,
  HashProvider, RUNTIME_SNAPSHOT_PREFIX, PROJECT_INSTRUCTIONS_PREFIX,
} from './ContextTypes.ts';
import { ContextProjection } from './ContextProjection.ts';
import { ContextStateOps } from './ContextStateOps.ts';
import { ContextDeliveryOps } from './ContextDeliveryOps.ts';

export class ForkResult {
  threadId: string = '';
  checkpointId: string = '';
  prefixCount: number = 0;
}

export class ContextFork {
  static groupEnd(items: ContextItem[], index: number): number {
    const target: ContextItem = items[index];
    if (target.kind === 'user_message' || target.kind === 'function_call_output') {
      let end: number = index;
      for (let i: number = index + 1; i < items.length; i++) {
        const it: ContextItem = items[i];
        if (it.kind === 'attachment' && it.parentItemId === target.itemId) {
          end = i;
          continue;
        }
        break;
      }
      return end;
    }
    return index;
  }

  static forkThread(state: ContextState, fromThreadId: string, boundaryItemId: string, mode: string, hash: HashProvider): ForkResult {
    const source: ContextThreadState | null = ContextProjection.findThread(state, fromThreadId);
    if (source === null || source.status !== 'active' || state.activeThreadId !== fromThreadId) {
      throw new Error('FORK_SOURCE_NOT_ACTIVE');
    }
    const visible: ContextItem[] = ContextProjection.visibleItems(state, fromThreadId);
    let targetIndex: number = -1;
    for (let i: number = 0; i < visible.length; i++) {
      if (visible[i].itemId === boundaryItemId) {
        targetIndex = i;
        break;
      }
    }
    if (targetIndex < 0) {
      throw new Error('INVALID_FORK_BOUNDARY');
    }
    const target: ContextItem = visible[targetIndex];
    if (target.kind === 'attachment' || target.installArtifact) {
      throw new Error('INVALID_FORK_BOUNDARY');
    }
    let prefix: ContextItem[] = [];
    if (mode === 'before_item') {
      if (target.kind !== 'user_message') {
        throw new Error('INVALID_FORK_BOUNDARY');
      }
      prefix = visible.slice(0, targetIndex);
    } else if (mode === 'after_item') {
      if (target.kind !== 'user_message' && target.kind !== 'assistant_message' && target.kind !== 'function_call_output') {
        throw new Error('INVALID_FORK_BOUNDARY');
      }
      if (target.kind === 'function_call_output') {
        // must be the final output in its batch before the boundary (do not split tool batch outputs)
        for (let i: number = targetIndex + 1; i < visible.length; i++) {
          if (visible[i].kind === 'function_call_output' || (visible[i].kind === 'attachment' && visible[i].parentItemId === target.itemId)) {
            throw new Error('INVALID_FORK_BOUNDARY');
          }
          break;
        }
      }
      const end: number = ContextFork.groupEnd(visible, targetIndex);
      prefix = visible.slice(0, end + 1);
    } else {
      throw new Error('INVALID_FORK_BOUNDARY');
    }

    let cut: number = 0;
    for (let i: number = 0; i < prefix.length; i++) {
      if (prefix[i].historySequence > cut && !prefix[i].installArtifact) {
        cut = prefix[i].historySequence;
      }
    }
    // Archive T1 (read-only). New thread T2 shares prefix via lineage/baseSequence; no item copy.
    source.status = 'archived';
    const t2: ContextThreadState = new ContextThreadState();
    t2.threadId = 'T' + (state.threads.length + 1).toString();
    t2.parentThreadId = fromThreadId;
    t2.baseSequence = cut;
    t2.status = 'active';
    t2.parentCheckpointForFork = source.currentCheckpointId;
    t2.nextHistorySequence = state.nextSeq;
    state.threads.push(t2);
    state.activeThreadId = t2.threadId;

    // Copy delivery state for prefix user inputs into T2.
    for (let i: number = 0; i < prefix.length; i++) {
      const it: ContextItem = prefix[i];
      if (it.kind === 'user_message') {
        const d = ContextDeliveryOps.findDelivery(state, fromThreadId, it.itemId);
        if (d !== null) {
          ContextDeliveryOps.setDelivery(state, t2.threadId, it.itemId, d.state);
        }
      }
    }

    // M_T2: memory context placeholder (facts rendered by host; pure slice keeps optional text).
    const m: ContextItem = new ContextItem();
    m.kind = 'memory_context';
    m.role = 'context';
    m.source = 'install';
    m.installArtifact = true;
    m.text = '';
    const savedM: ContextItem = ContextStateOps.pushItem(state, m);

    const vectorIds: string[] = [savedM.itemId];
    // H_T2 aggregate latest host snapshots (installed artifact in vector; raw fallback still has raw host items).
    const channels: string[] = [];
    for (let i: number = 0; i < state.hostSnapshots.length; i++) {
      channels.push(state.hostSnapshots[i].channel);
    }
    channels.sort();
    if (channels.length > 0) {
      const parts: string[] = [];
      for (let i: number = 0; i < channels.length; i++) {
        const snap: HostContextSnapshot | null = ContextStateOps.findHostSnapshot(state, channels[i]);
        if (snap !== null) {
          const label: string = channels[i] === 'project_instructions' ? PROJECT_INSTRUCTIONS_PREFIX : RUNTIME_SNAPSHOT_PREFIX;
          parts.push(label + snap.text);
        }
      }
      const h: ContextItem = new ContextItem();
      h.kind = 'host_context';
      h.role = 'context';
      h.source = 'install';
      h.installArtifact = true;
      h.channel = 'aggregate';
      h.text = parts.join('\n') + '\n本消息为最新状态快照，取代此前所有运行时上下文快照。';
      const savedH: ContextItem = ContextStateOps.pushItem(state, h);
      vectorIds.push(savedH.itemId);
    }
    for (let i: number = 0; i < prefix.length; i++) {
      const it: ContextItem = prefix[i];
      if (it.installArtifact && it.kind === 'memory_context') {
        continue;
      }
      if (it.kind === 'host_context') {
        continue; // H_T2 re-renders latest host context
      }
      vectorIds.push(it.itemId);
    }

    const cp: ContextCheckpoint = new ContextCheckpoint();
    cp.checkpointId = 'cp_' + state.nextCheckpointNum.toString();
    state.nextCheckpointNum++;
    cp.threadId = t2.threadId;
    cp.seq = 1;
    cp.parentCheckpointId = source.currentCheckpointId;
    cp.baseHeadSequence = cut;
    cp.installedThroughSequence = state.nextSeq - 1;
    cp.replacementItemIds = vectorIds;
    cp.summaryItemId = '';
    state.checkpoints.push(cp);
    t2.currentCheckpointId = cp.checkpointId;
    t2.headSequence = cp.installedThroughSequence;
    t2.nextHistorySequence = state.nextSeq;

    const ev: ContextEvent = new ContextEvent();
    ev.eventType = 'thread_forked';
    ev.payloadJson = '{"from":"' + fromThreadId + '","to":"' + t2.threadId + '","checkpointId":"' + cp.checkpointId + '"}';
    state.events.push(ev);

    const res: ForkResult = new ForkResult();
    res.threadId = t2.threadId;
    res.checkpointId = cp.checkpointId;
    res.prefixCount = prefix.length;
    return res;
  }
}
