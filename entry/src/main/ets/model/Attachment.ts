// 上传中 / 已解析的附件 (对齐 web 版本的 pendingFiles)
export class Attachment {
  name: string = '';
  parsedText: string = '';
  type: string = 'file';
  thumbnail: string = '';
  dataUrl: string = '';
  // Files API 上传后返回的 file_id；为空时回退到 dataUrl 内联发送
  fileId: string = '';
  // 已尝试上传标记(持久化): 成功则有 fileId; 失败则固定走 dataUrl/base64 兜底。
  // 持久化是为了旧会话首次迁移后不再重试, 避免重启后再次把历史块从 base64 改写成 file_id 造成前缀缓存二次失效。
  fileUploadTried: boolean = false;

  static of(name: string, parsedText: string, type: string,
    thumbnail: string, dataUrl: string, fileId: string): Attachment {
    let att: Attachment = new Attachment();
    att.name = name;
    att.parsedText = parsedText;
    att.type = type;
    att.thumbnail = thumbnail;
    att.dataUrl = dataUrl;
    att.fileId = fileId;
    return att;
  }

  static fromJson(json: Record<string, Object>): Attachment {
    let att: Attachment = new Attachment();
    att.name = (json['name'] as string) ?? '';
    att.parsedText = (json['parsedText'] as string) ?? '';
    att.type = (json['type'] as string) ?? 'file';
    att.thumbnail = (json['thumbnail'] as string) ?? '';
    att.dataUrl = (json['dataUrl'] as string) ?? '';
    att.fileId = (json['fileId'] as string) ?? '';
    att.fileUploadTried = (json['fileUploadTried'] as boolean) ?? false;
    return att;
  }

  toJson(): Record<string, Object> {
    return {
      'name': this.name,
      'parsedText': this.parsedText,
      'type': this.type,
      'thumbnail': this.thumbnail,
      'dataUrl': this.dataUrl,
      'fileId': this.fileId,
      'fileUploadTried': this.fileUploadTried
    };
  }
}
