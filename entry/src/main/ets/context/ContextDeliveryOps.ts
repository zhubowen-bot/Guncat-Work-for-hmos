// ContextDeliveryOps: pending input queue + per-thread item delivery state (pure slice).
import { ContextState, ContextInput, ContextItem, ItemDeliveryRecord } from './ContextTypes';
import { ContextStateOps } from './ContextStateOps';
import { ContextProjection } from './ContextProjection';

export class ContextDeliveryOps {
  static findInput(state: ContextState, inputId: string): ContextInput | null {
    for (let i: number = 0; i < state.inputs.length; i++) {
      if (state.inputs[i].inputId === inputId) {
        return state.inputs[i];
      }
    }
    return null;
  }

  static findInputByClientId(state: ContextState, clientMessageId: string): ContextInput | null {
    for (let i: number = 0; i < state.inputs.length; i++) {
      if (state.inputs[i].clientMessageId === clientMessageId) {
        return state.inputs[i];
      }
    }
    return null;
  }

  static findDelivery(state: ContextState, threadId: string, itemId: string): ItemDeliveryRecord | null {
    for (let i: number = 0; i < state.itemDeliveries.length; i++) {
      const d: ItemDeliveryRecord = state.itemDeliveries[i];
      if (d.threadId === threadId && d.itemId === itemId) {
        return d;
      }
    }
    return null;
  }

  static setDelivery(state: ContextState, threadId: string, itemId: string, newState: string): void {
    const existing: ItemDeliveryRecord | null = ContextDeliveryOps.findDelivery(state, threadId, itemId);
    if (existing !== null) {
      existing.state = newState;
      state.deliveryRevision++;
      return;
    }
    const d: ItemDeliveryRecord = new ItemDeliveryRecord();
    d.threadId = threadId;
    d.itemId = itemId;
    d.state = newState;
    state.itemDeliveries.push(d);
    state.deliveryRevision++;
  }

  static acceptInput(state: ContextState, clientMessageId: string, payloadRef: string): ContextInput {
    const existing: ContextInput | null = ContextDeliveryOps.findInputByClientId(state, clientMessageId);
    if (existing !== null) {
      return existing;
    }
    const inp: ContextInput = new ContextInput();
    inp.inputId = 'in_' + state.nextInputNum.toString();
    state.nextInputNum++;
    inp.clientMessageId = clientMessageId;
    inp.kind = 'user';
    inp.payloadRef = payloadRef;
    inp.state = 'accepted';
    inp.acceptanceOrder = state.nextInputOrder;
    state.nextInputOrder++;
    state.inputs.push(inp);
    state.deliveryRevision++;
    return inp;
  }

  static cancelInput(state: ContextState, inputId: string): ContextInput {
    const inp: ContextInput | null = ContextDeliveryOps.findInput(state, inputId);
    if (inp === null) {
      throw new Error('INPUT_NOT_FOUND');
    }
    if (inp.state === 'accepted') {
      inp.state = 'cancelled';
      state.deliveryRevision++;
      return inp;
    }
    if (inp.state === 'cancelled') {
      return inp;
    }
    throw new Error('ALREADY_MATERIALIZED');
  }

  // Materialize an accepted input into an immutable user_message item with pending delivery.
  static materializeInput(state: ContextState, inputId: string, text: string): ContextItem {
    const inp: ContextInput | null = ContextDeliveryOps.findInput(state, inputId);
    if (inp === null) {
      throw new Error('INPUT_NOT_FOUND');
    }
    if (inp.state !== 'accepted') {
      throw new Error('INPUT_NOT_ACCEPTED');
    }
    const it: ContextItem = new ContextItem();
    it.kind = 'user_message';
    it.role = 'user';
    it.text = text;
    it.source = 'user';
    it.inputId = inp.inputId;
    const saved: ContextItem = ContextStateOps.pushItem(state, it);
    inp.state = 'materialized';
    inp.materializedThreadId = state.activeThreadId;
    inp.materializedItemId = saved.itemId;
    inp.historySequence = saved.historySequence;
    ContextDeliveryOps.setDelivery(state, state.activeThreadId, saved.itemId, 'pending');
    return saved;
  }

  static excludeInput(state: ContextState, inputId: string): ContextInput {
    const inp: ContextInput | null = ContextDeliveryOps.findInput(state, inputId);
    if (inp === null) {
      throw new Error('INPUT_NOT_FOUND');
    }
    if (inp.state !== 'materialized' || inp.materializedThreadId !== state.activeThreadId) {
      throw new Error('INPUT_NOT_EXCLUDABLE');
    }
    const d: ItemDeliveryRecord | null = ContextDeliveryOps.findDelivery(state, state.activeThreadId, inp.materializedItemId);
    if (d === null || d.state !== 'pending') {
      throw new Error('INPUT_NOT_PENDING');
    }
    d.state = 'excluded';
    state.deliveryRevision++;
    return inp;
  }

  static markSampled(state: ContextState, inputIds: string[], threadId: string = ''): void {
    const tid: string = threadId !== '' ? threadId : state.activeThreadId;
    for (let i: number = 0; i < inputIds.length; i++) {
      const inp: ContextInput | null = ContextDeliveryOps.findInput(state, inputIds[i]);
      if (inp === null || inp.state !== 'materialized') {
        continue;
      }
      // Mark the delivery on the completing thread: forked children inherit parent-materialized inputs
      // and must sample their own T2 delivery without altering the archived parent's delivery record.
      ContextDeliveryOps.setDelivery(state, tid, inp.materializedItemId, 'sampled');
    }
  }
}
