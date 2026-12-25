// ReleaseNotes: 设置 →「更新日志」页面的固定顺序索引。
//
// 数组顺序就是界面从上到下的顺序，禁止按文件名、版本号或日期自动排序。
// docs/releases/ 与当前应用版本没有强对应关系；这里保留全部发布说明。
// 每次 docs/releases/ 增删改后，先同步 rawfile/releases/，再手工维护本清单。
export class ReleaseNoteItem {
  file: string = '';
  title: string = '';

  constructor(file: string, title: string) {
    this.file = file;
    this.title = title;
  }
}

export const RELEASE_NOTES: ReleaseNoteItem[] = [
  new ReleaseNoteItem('releases/v8.0.0.md', 'Version 8.0.0'),
  new ReleaseNoteItem('releases/v8.0.0-preview.md', 'Version 8.0.0-preview'),
  new ReleaseNoteItem('releases/v7.3.0.md', 'Version 7.3.0'),
  new ReleaseNoteItem('releases/v7.2.0.md', 'Version 7.2.0'),
  new ReleaseNoteItem('releases/v7.1.0.md', 'Version 7.1.0'),
  // 7.0.0-alpha 是 7.0.0 的后续版本，所以必须排在 7.0.0 上方。
  new ReleaseNoteItem('releases/v7.0.0-alpha.md', 'Version 7.0.0-alpha'),
  new ReleaseNoteItem('releases/v7.0.0.md', 'Version 7.0.0'),
  new ReleaseNoteItem('releases/v6.3.0.md', 'Version 6.3.0'),
  new ReleaseNoteItem('releases/v6.2.0.md', 'Version 6.2.0')
];
