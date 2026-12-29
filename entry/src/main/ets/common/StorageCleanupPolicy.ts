export class StorageCleanupPolicy {
  static eligible(id: string, current: string, running: string, createdAt: number,
    timestamps: number[], cutoff: number): boolean {
    if (id === '' || id === current || id === running) { return false; }
    if (cutoff <= 0) { return true; }
    let last: number = createdAt;
    for (let i: number = 0; i < timestamps.length; i++) {
      if (!Number.isFinite(timestamps[i]) || timestamps[i] <= 0) { return false; }
      last = Math.max(last, timestamps[i]);
    }
    return Number.isFinite(last) && last > 0 && last < cutoff;
  }
}
