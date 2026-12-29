// FileService: 文件选择 + 读取
import { picker } from '@kit.CoreFileKit';
import { fileIo } from '@kit.CoreFileKit';
import { FileItem } from '../common/Types';
import { generateFileId } from '../common/Utils';
import { Constants } from '../common/Constants';
import { hilog } from '@kit.PerformanceAnalysisKit';

const DOMAIN: number = 0x0000;
const TAG: string = 'FileService';

export interface PickedFile {
  name: string;
  uri: string;
  fileType: string;
  size: number;
  buffer: ArrayBuffer;
}

export interface SharedFileMeta {
  name: string;
  uri: string;
  fileType: string;
  size: number;
}

export class FileService {
  // 文件选择器返回的 URI 对中文等字符做了百分号编码, 截出的文件名需解码还原;
  // 文件名本身可能含字面 '%', 解码失败时回退原始名
  static decodeUriName(name: string): string {
    try {
      return decodeURIComponent(name);
    } catch (e) {
      return name;
    }
  }

  static async readSharedFiles(uris: string[]): Promise<PickedFile[]> {
    let files: PickedFile[] = [];
    let count: number = Math.min(5, uris.length);
    for (let i: number = 0; i < count; i++) {
      let picked: PickedFile | null = await FileService.readUri(uris[i], 'shared-file-' + (i + 1).toString());
      if (picked !== null) {
        files.push(picked);
      }
    }
    return files;
  }

  // 分享入口先只取元数据, 不把整个文件读进内存。工作/交互模式可直接按 URI 写入工作区,
  // 不再让附件区的 20MB 限制或二进制预解析挡住任意文件。
  static inspectSharedFiles(uris: string[]): SharedFileMeta[] {
    let files: SharedFileMeta[] = [];
    let count: number = Math.min(5, uris.length);
    for (let i: number = 0; i < count; i++) {
      let name: string = FileService.nameFromUri(uris[i], 'shared-file-' + (i + 1).toString());
      let size: number = 0;
      try {
        let stat: fileIo.Stat = fileIo.statSync(uris[i]);
        if (!stat.isFile()) {
          continue;
        }
        size = stat.size;
      } catch (error) {
        // 某些分享/打开方式 URI 只有 open/copy 能力而没有 stat。这里只降级为未知大小,
        // 不提前丢弃; 真正的可读性由后续 open/copy 或附件读取判定。
        hilog.warn(DOMAIN, TAG, 'stat shared uri failed, keep uri for open fallback: %{public}s',
          JSON.stringify(error));
      }
      files.push({
        name: name,
        uri: uris[i],
        fileType: FileService.guessTypeByName(name),
        size: size
      });
    }
    return files;
  }

  // 单个附件的硬上限。必须在 new ArrayBuffer / base64 之前判断: 读入后再检查
  // 已经晚了, 5 个 100MB 文件会在 attach 阶段直接把共享堆打爆。
  private static maxFileBytes(): number {
    return Constants.MAX_FILE_SIZE_MB * 1024 * 1024;
  }

  private static rejectTooLarge(size: number): boolean {
    const max: number = FileService.maxFileBytes();
    if (size > max) {
      hilog.warn(DOMAIN, TAG, 'file too large: %{public}d > %{public}d', size, max);
      return true;
    }
    return false;
  }

  // 按 URI 读取单个文件(拍照/分享等场景), 失败返回 null
  static async readUri(uri: string, fallbackName: string): Promise<PickedFile | null> {
    try {
      let stat: fileIo.Stat = fileIo.statSync(uri);
      if (FileService.rejectTooLarge(stat.size)) {
        return null;
      }
      let file: fileIo.File = fileIo.openSync(uri, fileIo.OpenMode.READ_ONLY);
      let buffer: ArrayBuffer = new ArrayBuffer(stat.size);
      try {
        fileIo.readSync(file.fd, buffer, { offset: 0 });
      } finally {
        fileIo.closeSync(file.fd);
      }
      let name: string = FileService.nameFromUri(uri, fallbackName);
      return {
        name: name,
        uri: uri,
        fileType: FileService.guessTypeByName(name),
        size: stat.size,
        buffer: buffer
      };
    } catch (error) {
      hilog.error(DOMAIN, TAG, 'read uri failed: %{public}s', JSON.stringify(error));
      return null;
    }
  }

  private static nameFromUri(uri: string, fallbackName: string): string {
    let cleanUri: string = uri.split('?')[0];
    let name: string = cleanUri.substring(cleanUri.lastIndexOf('/') + 1);
    if (name === '') {
      name = fallbackName;
    }
    return FileService.decodeUriName(name);
  }

  static async pickFiles(): Promise<PickedFile[]> {
    let options: picker.DocumentSelectOptions = new picker.DocumentSelectOptions();
    options.maxSelectNumber = 5;
    let pickerInstance: picker.DocumentViewPicker = new picker.DocumentViewPicker();
    let result: string[] = await pickerInstance.select(options);
    let files: PickedFile[] = [];
    for (let i: number = 0; i < result.length; i++) {
      try {
        let uri: string = result[i];
        let stat: fileIo.Stat = fileIo.statSync(uri);
        let size: number = stat.size;
        if (FileService.rejectTooLarge(size)) {
          continue;
        }
        let file: fileIo.File = fileIo.openSync(uri, fileIo.OpenMode.READ_ONLY);
        let buf: ArrayBuffer = new ArrayBuffer(size);
        try {
          fileIo.readSync(file.fd, buf, { offset: 0 });
        } finally {
          fileIo.closeSync(file.fd);
        }
        let name: string = uri.substring(uri.lastIndexOf('/') + 1);
        if (name === '' || name.indexOf('?') !== -1) {
          name = uri.split('?')[0].substring(uri.split('?')[0].lastIndexOf('/') + 1);
        }
        name = FileService.decodeUriName(name);
        let fileType: string = FileService.guessTypeByName(name);
        files.push({ name: name, uri: uri, fileType: fileType, size: size, buffer: buf });
      } catch (e) {
        hilog.error(DOMAIN, TAG, 'pickFiles read failed: %{public}s', JSON.stringify(e));
      }
    }
    return files;
  }

  static async pickImages(): Promise<PickedFile[]> {
    let options: picker.PhotoSelectOptions = new picker.PhotoSelectOptions();
    options.MIMEType = picker.PhotoViewMIMETypes.IMAGE_TYPE;
    options.maxSelectNumber = 5;
    let pickerInstance: picker.PhotoViewPicker = new picker.PhotoViewPicker();
    let result: picker.PhotoSelectResult = await pickerInstance.select(options);
    let uris: string[] = result.photoUris;
    let files: PickedFile[] = [];
    for (let i: number = 0; i < uris.length; i++) {
      try {
        let uri: string = uris[i];
        let stat: fileIo.Stat = fileIo.statSync(uri);
        let size: number = stat.size;
        if (FileService.rejectTooLarge(size)) {
          continue;
        }
        let file: fileIo.File = fileIo.openSync(uri, fileIo.OpenMode.READ_ONLY);
        let buf: ArrayBuffer = new ArrayBuffer(size);
        try {
          fileIo.readSync(file.fd, buf, { offset: 0 });
        } finally {
          fileIo.closeSync(file.fd);
        }
        let name: string = uri.substring(uri.lastIndexOf('/') + 1);
        if (name === '' || name.indexOf('?') !== -1) {
          name = uri.split('?')[0].substring(uri.split('?')[0].lastIndexOf('/') + 1);
        }
        name = FileService.decodeUriName(name);
        let fileType: string = 'image/jpeg';
        if (name.toLowerCase().endsWith('.png')) {
          fileType = 'image/png';
        } else if (name.toLowerCase().endsWith('.webp')) {
          fileType = 'image/webp';
        } else if (name.toLowerCase().endsWith('.gif')) {
          fileType = 'image/gif';
        }
        files.push({ name: name, uri: uri, fileType: fileType, size: size, buffer: buf });
      } catch (e) {
        hilog.error(DOMAIN, TAG, 'pickImages read failed: %{public}s', JSON.stringify(e));
      }
    }
    return files;
  }

  static createFileItem(picked: PickedFile): FileItem {
    let item: FileItem = new FileItem();
    item.id = generateFileId();
    item.name = picked.name;
    item.uri = picked.uri;
    item.type = picked.fileType;
    item.parsedText = '';
    item.dataUrl = '';
    item.thumbnail = '';
    item.isParsing = true;
    item.error = false;
    return item;
  }

  static guessTypeByName(name: string): string {
    let lower: string = name.toLowerCase();
    if (lower.endsWith('.png')) {
      return 'image/png';
    }
    if (lower.endsWith('.jpg') || lower.endsWith('.jpeg')) {
      return 'image/jpeg';
    }
    if (lower.endsWith('.webp')) {
      return 'image/webp';
    }
    if (lower.endsWith('.gif')) {
      return 'image/gif';
    }
    if (lower.endsWith('.pdf')) {
      return 'application/pdf';
    }
    if (lower.endsWith('.txt') || lower.endsWith('.md')) {
      return 'text/plain';
    }
    if (lower.endsWith('.json')) {
      return 'application/json';
    }
    if (lower.endsWith('.doc')) {
      return 'application/msword';
    }
    if (lower.endsWith('.docx')) {
      return 'application/vnd.openxmlformats-officedocument.wordprocessingml.document';
    }
    if (lower.endsWith('.xls')) {
      return 'application/vnd.ms-excel';
    }
    if (lower.endsWith('.xlsx')) {
      return 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
    }
    if (lower.endsWith('.ppt')) {
      return 'application/vnd.ms-powerpoint';
    }
    if (lower.endsWith('.pptx')) {
      return 'application/vnd.openxmlformats-officedocument.presentationml.presentation';
    }
    if (lower.endsWith('.csv')) {
      return 'text/csv';
    }
    return 'application/octet-stream';
  }
}
