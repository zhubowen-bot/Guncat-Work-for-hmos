export class StorageCleanupTarget {
  id: string = '';
  title: string = '';
  time: number = 0;
  locked: boolean = false;
}

export class StorageCleanupPolicy {
  static activityAt(createdAt: number, timestamps: number[]): number {
    let last: number = createdAt;
    for (let i: number = 0; i < timestamps.length; i++) {
      if (!Number.isFinite(timestamps[i]) || timestamps[i] <= 0) { return 0; }
      last = Math.max(last, timestamps[i]);
    }
    return Number.isFinite(last) && last > 0 ? last : 0;
  }

  static eligible(id: string, current: string, running: string, createdAt: number,
    timestamps: number[], cutoff: number): boolean {
    if (id === '' || id === current || id === running) { return false; }
    if (cutoff <= 0) { return true; }
    let last: number = StorageCleanupPolicy.activityAt(createdAt, timestamps);
    return last > 0 && last < cutoff;
  }
}
