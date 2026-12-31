// ContextJson: deterministic canonical JSON for prefix/cache/digest comparisons.
export class CanonicalJson {
  static encode(value: Object | null): string {
    if (value === null || value === undefined) {
      return 'null';
    }
    if (typeof value === 'string') {
      return JSON.stringify(value as string);
    }
    if (typeof value === 'number') {
      const n: number = value as number;
      return isFinite(n) ? JSON.stringify(n) : 'null';
    }
    if (typeof value === 'boolean') {
      return (value as boolean) ? 'true' : 'false';
    }
    if (Array.isArray(value)) {
      const arr: Object[] = value as Object[];
      const out: string[] = [];
      for (let i: number = 0; i < arr.length; i++) {
        out.push(CanonicalJson.encode(arr[i] === undefined ? null : arr[i]));
      }
      return '[' + out.join(',') + ']';
    }
    const obj: Record<string, Object> = value as Record<string, Object>;
    const keys: string[] = Object.keys(obj);
    keys.sort();
    const parts: string[] = [];
    for (let i: number = 0; i < keys.length; i++) {
      const key: string = keys[i];
      const v: Object | undefined = obj[key];
      if (v === undefined) {
        continue;
      }
      parts.push(JSON.stringify(key) + ':' + CanonicalJson.encode(v === undefined ? null : v));
    }
    return '{' + parts.join(',') + '}';
  }
}
