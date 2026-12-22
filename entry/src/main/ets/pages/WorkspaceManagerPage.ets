// 文件管理页: 独立路由页, 像文件管理器一样浏览 / 预览 / 重命名 / 导出 / 删除
// 所有历史对话(工作模式 / 交互模式)的沙箱工作区文件。
// 所有写操作都直接落在 <filesDir>/workspaces/<convId>, 与对应历史对话共享同一份文件;
// 改动后调用 WorkFileService 的缓存失效 + 刷新 ChatViewModel.workspaceFiles, 回到对话立即可见。
import { router, promptAction } from '@kit.ArkUI';
import { common, Want, wantConstant } from '@kit.AbilityKit';
import { fileIo, fileUri } from '@kit.CoreFileKit';
import { util } from '@kit.ArkTS';
import { uniformTypeDescriptor } from '@kit.ArkData';
import { filePreview } from '@kit.PreviewKit';
import { systemShare } from '@kit.ShareKit';
import { WorkFileService, WorkspaceFileInfo } from '../service/WorkFileService';
import { WorkspaceFileIcons } from '../views/WorkspaceBar';
import { FileService, PickedFile } from '../service/FileService';
import { StorageManager } from '../data/StorageManager';
import { SettingsSession } from '../viewmodel/SettingsSession';
import { ChatViewModel } from '../viewmodel/ChatViewModel';
import { Conversation } from '../model/Conversation';
import { Constants } from '../common/Constants';

const PREVIEW_TEXT_MAX_BYTES: number = 128 * 1024;

// 可直接在页内阅读的纯文本类扩展名(其余走系统 Preview Kit / 打开方式)
const TEXT_PREVIEW_EXTS: string[] = [
  'txt', 'md', 'markdown', 'json', 'jsonl', 'csv', 'tsv', 'log', 'xml', 'yaml', 'yml',
  'toml', 'ini', 'conf', 'cfg', 'properties', 'env', 'plist', 'html', 'htm', 'css',
  'js', 'mjs', 'jsx', 'ts', 'tsx', 'py', 'java', 'kt', 'kts', 'c', 'h', 'cpp', 'hpp',
  'cs', 'go', 'rs', 'rb', 'php', 'sql', 'sh', 'bash', 'bat', 'gradle', 'swift', 'dart', 'r'
];

// 页内图片预览支持的照片格式; svg / heic 等交给系统预览
const INLINE_IMAGE_EXTS: string[] = ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp'];

// 工作区列表条目: 对话标题 + 对应工作区目录的修改时间
class WorkspaceSpaceItem {
  convId: string = '';
  title: string = '';
  mode: string = '';
  createdAt: number = 0;
  mtime: number = 0;
}

// 目录面包屑
class WorkspaceCrumb {
  label: string = '';
  path: string = '';
}

@Entry
@Component
struct WorkspaceManagerPage {
  @State private spaces: WorkspaceSpaceItem[] = [];
  // 视图层级: 'spaces' 对话工作区列表 | 'files' 某个工作区内的目录浏览
  @State private viewMode: string = 'spaces';
  @State private currentConvId: string = '';
  @State private currentTitle: string = '';
  @State private currentDir: string = '';
  @State private visibleEntries: WorkspaceFileInfo[] = [];
  @State private breadcrumbs: WorkspaceCrumb[] = [];
  @State private entriesTruncated: boolean = false;
  // 操作进行中(导出 / 上传等异步系统面板打开期间)时忽略重复点击
  @State private busy: boolean = false;

  // 新建文件夹 / 重命名弹窗
  @State private dialogMode: string = '';
  @State private dialogTitle: string = '';
  @State private dialogConfirmLabel: string = '';
  @State private nameInput: string = '';
  @State private nameTargetRel: string = '';
  @State private dialogError: string = '';

  // 页内预览浮层(文本 / 图片); 其他格式直接走系统预览
  @State private previewVisible: boolean = false;
  @State private previewTitle: string = '';
  @State private previewKind: string = '';
  @State private previewText: string = '';
  @State private previewUri: string = '';
  @State private previewNote: string = '';

  private context: common.UIAbilityContext | null = null;
  private vm: ChatViewModel | null = null;
  // 全量条目(工作区最多 400 项), 进入子目录/改名后本地过滤, 不重复扫描磁盘
  private allEntries: WorkspaceFileInfo[] = [];
  // 列表滚动位置: 进入子目录再退回时恢复父目录原来的滚动位置
  private spaceScroller: Scroller = new Scroller();
  private fileScroller: Scroller = new Scroller();
  private spaceScrollOffset: number = 0;
  private dirScrollOffsets: Map<string, number> = new Map<string, number>();
  private spaceScrollTimer: number = -1;
  private fileScrollTimer: number = -1;

  aboutToAppear(): void {
    this.context = getContext(this) as common.UIAbilityContext;
    this.vm = SettingsSession.current();
    this.loadSpaces();
  }

  aboutToDisappear(): void {
    if (this.spaceScrollTimer !== -1) {
      clearTimeout(this.spaceScrollTimer);
      this.spaceScrollTimer = -1;
    }
    if (this.fileScrollTimer !== -1) {
      clearTimeout(this.fileScrollTimer);
      this.fileScrollTimer = -1;
    }
  }

  onBackPress(): boolean {
    if (this.previewVisible) {
      this.previewVisible = false;
      return true;
    }
    if (this.dialogMode !== '') {
      this.closeNameDialog();
      return true;
    }
    if (this.viewMode === 'files') {
      this.goUpLevel();
      return true;
    }
    return false;
  }

  build() {
    Stack() {
      Column() {
        this.buildHeader()
        if (this.viewMode === 'spaces') {
          this.buildSpacesView()
        } else {
          this.buildFilesView()
        }
      }
      .width('100%')
      .height('100%')
      .backgroundColor($r('app.color.background'))
      .expandSafeArea([SafeAreaType.SYSTEM], [SafeAreaEdge.BOTTOM])

      if (this.dialogMode !== '') {
        this.buildNameDialog()
      }
      if (this.previewVisible) {
        this.buildPreviewOverlay()
      }
    }
    .width('100%')
    .height('100%')
  }

  // ===== 顶栏 =====
  @Builder
  private buildHeader() {
    Column() {
      Row() {
        Button() {
          SymbolGlyph($r('sys.symbol.chevron_left'))
            .fontSize(20)
            .fontColor([$r('app.color.text_primary')])
        }
        .width(36)
        .height(36)
        .borderRadius(18)
        .backgroundColor(Color.Transparent)
        .onClick((): void => {
          if (this.viewMode === 'files') {
            this.goUpLevel();
          } else {
            router.back();
          }
        })

        Text(this.headerTitle())
          .fontSize(20)
          .fontWeight(FontWeight.Bold)
          .fontColor($r('app.color.text_primary'))
          .maxLines(1)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .layoutWeight(1)
          .margin({ left: 8 })

        Button() {
          SymbolGlyph($r('sys.symbol.arrow_clockwise'))
            .fontSize(19)
            .fontColor([$r('app.color.text_secondary')])
        }
        .width(36)
        .height(36)
        .borderRadius(18)
        .backgroundColor(Color.Transparent)
        .opacity(this.busy ? 0.4 : 1)
        .onClick((): void => {
          this.refreshCurrentView();
        })
      }
      .width('100%')
      .constraintSize({ maxWidth: 720 })
      .height(56)
      .padding({ left: 10, right: 12 })
      .alignItems(VerticalAlign.Center)
    }
    .width('100%')
    .alignItems(HorizontalAlign.Center)
    .backgroundColor($r('app.color.surface'))
    .border({ width: { bottom: 0.5 }, color: { bottom: $r('app.color.divider') } })
  }

  // ===== 对话工作区列表 =====
  @Builder
  private buildSpacesView() {
    Column() {
      if (this.spaces.length === 0) {
        this.buildEmptyState($r('sys.symbol.folder'), '暂无文件')
      } else {
        List({ scroller: this.spaceScroller }) {
          ForEach(this.spaces, (space: WorkspaceSpaceItem) => {
            ListItem() {
              this.buildSpaceCard(space)
            }
          }, (space: WorkspaceSpaceItem) => space.convId)
        }
        .width('100%')
        .layoutWeight(1)
        .padding({ left: 16, right: 16, top: 12, bottom: 24 })
        .scrollBar(BarState.Off)
        .edgeEffect(EdgeEffect.Spring)
      }
    }
    .width('100%')
    .layoutWeight(1)
  }

  @Builder
  private buildSpaceCard(space: WorkspaceSpaceItem) {
    Row({ space: 12 }) {
      SymbolGlyph($r('sys.symbol.folder'))
        .fontSize(22)
        .fontColor([$r('app.color.brand')])
        .flexShrink(0)
      Column({ space: 5 }) {
        Text(space.title)
          .fontSize(15)
          .fontWeight(FontWeight.Medium)
          .fontColor($r('app.color.text_primary'))
          .maxLines(1)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .width('100%')
        Row({ space: 8 }) {
          Text(this.modeLabel(space.mode))
            .fontSize(10)
            .fontColor($r('app.color.brand'))
            .padding({ left: 7, right: 7, top: 2, bottom: 2 })
            .borderRadius(8)
            .backgroundColor($r('app.color.brand_light'))
          if (space.mtime > 0) {
            Text('最近修改 ' + this.formatTime(space.mtime))
              .fontSize(10)
              .fontColor($r('app.color.text_tertiary'))
              .maxLines(1)
              .textOverflow({ overflow: TextOverflow.Ellipsis })
              .layoutWeight(1)
          }
        }
        .width('100%')
        .alignItems(VerticalAlign.Center)
      }
      .layoutWeight(1)
      .alignItems(HorizontalAlign.Start)
      SymbolGlyph($r('sys.symbol.chevron_right'))
        .fontSize(16)
        .fontColor([$r('app.color.text_tertiary')])
        .flexShrink(0)
    }
    .width('100%')
    .padding({ left: 14, right: 12, top: 14, bottom: 14 })
    .borderRadius(18)
    .backgroundColor($r('app.color.surface'))
    .border({ width: 1, color: $r('app.color.divider') })
    .shadow({ radius: 12, color: '#0A000000', offsetX: 0, offsetY: 2 })
    .margin({ bottom: 10 })
    .alignItems(VerticalAlign.Center)
    .onClick((): void => {
      if (this.busy) {
        return;
      }
      this.openSpace(space);
    })
  }

  // ===== 单个工作区的文件浏览 =====
  @Builder
  private buildFilesView() {
    Column() {
      // 面包屑路径
      Scroll() {
        Row({ space: 2 }) {
          ForEach(this.breadcrumbs, (crumb: WorkspaceCrumb, index: number) => {
            this.buildCrumb(crumb, index)
          }, (crumb: WorkspaceCrumb) => crumb.path)
        }
        .padding({ left: 16, right: 16, top: 8, bottom: 4 })
        .alignItems(VerticalAlign.Center)
      }
      .scrollable(ScrollDirection.Horizontal)
      .scrollBar(BarState.Off)
      .width('100%')
      .align(Alignment.Start)

      // 工具条: 上传 / 新建文件夹 / 导出全部
      Row({ space: 8 }) {
        this.buildActionChip($r('sys.symbol.plus'), '上传', (): void => {
          this.uploadFiles();
        })
        this.buildActionChip($r('sys.symbol.folder_badge_plus'), '新建文件夹', (): void => {
          this.requestCreateFolder();
        })
        this.buildActionChip($r('sys.symbol.arrow_down_to_line'), '导出全部', (): void => {
          this.exportAll();
        })
        Blank()
      }
      .width('100%')
      .padding({ left: 16, right: 16, top: 4, bottom: 10 })
      .alignItems(VerticalAlign.Center)

      if (this.visibleEntries.length === 0) {
        if (this.currentDir === '') {
          this.buildEmptyState($r('sys.symbol.folder'), '暂无文件')
        } else {
          this.buildEmptyState($r('sys.symbol.folder'), '空文件夹')
        }
      } else {
        List({ scroller: this.fileScroller }) {
          ForEach(this.visibleEntries, (item: WorkspaceFileInfo) => {
            ListItem() {
              this.buildEntryRow(item)
            }
          }, (item: WorkspaceFileInfo) => item.path + '|' + item.size.toString() + '|' + item.mtime.toString())
        }
        .width('100%')
        .layoutWeight(1)
        .padding({ left: 16, right: 16, bottom: 20 })
        .scrollBar(BarState.Off)
        .edgeEffect(EdgeEffect.Spring)
      }

      if (this.entriesTruncated) {
        Text('工作区条目较多，仅显示前 ' + Constants.WORK_LIST_MAX_ENTRIES.toString() + ' 项')
          .fontSize(11)
          .fontColor($r('app.color.text_tertiary'))
          .width('100%')
          .textAlign(TextAlign.Center)
          .padding({ left: 16, right: 16, bottom: 10 })
      }
    }
    .width('100%')
    .layoutWeight(1)
  }

  @Builder
  private buildCrumb(crumb: WorkspaceCrumb, index: number) {
    Row({ space: 2 }) {
      if (index > 0) {
        SymbolGlyph($r('sys.symbol.chevron_right'))
          .fontSize(12)
          .fontColor([$r('app.color.text_tertiary')])
          .flexShrink(0)
      }
      Text(crumb.label)
        .fontSize(12)
        .fontColor(index === this.breadcrumbs.length - 1 ?
          $r('app.color.text_primary') : $r('app.color.brand'))
        .fontWeight(index === this.breadcrumbs.length - 1 ? FontWeight.Medium : FontWeight.Normal)
        .maxLines(1)
        .textOverflow({ overflow: TextOverflow.Ellipsis })
        .constraintSize({ maxWidth: 160 })
        .padding({ left: 4, right: 4, top: 4, bottom: 4 })
        .onClick((): void => {
          if (this.busy || crumb.path === this.currentDir) {
            return;
          }
          this.navigateToDir(crumb.path);
        })
    }
    .alignItems(VerticalAlign.Center)
  }

  @Builder
  private buildActionChip(icon: Resource, label: string, onTap: () => void) {
    Row({ space: 5 }) {
      SymbolGlyph(icon)
        .fontSize(14)
        .fontColor([$r('app.color.brand')])
      Text(label)
        .fontSize(12)
        .fontColor($r('app.color.text_primary'))
        .fontWeight(FontWeight.Medium)
    }
    .height(32)
    .padding({ left: 10, right: 10 })
    .borderRadius(16)
    .backgroundColor($r('app.color.surface'))
    .border({ width: 1, color: $r('app.color.divider') })
    .shadow({ radius: 8, color: '#0A000000', offsetX: 0, offsetY: 2 })
    .alignItems(VerticalAlign.Center)
    .opacity(this.busy ? 0.45 : 1)
    .onClick((): void => {
      if (this.busy) {
        return;
      }
      onTap();
    })
  }

  @Builder
  private buildEntryRow(item: WorkspaceFileInfo) {
    Row({ space: 6 }) {
      Row({ space: 10 }) {
        SymbolGlyph(item.isDir ? $r('sys.symbol.folder') : WorkspaceFileIcons.iconFor(item.path))
          .fontSize(20)
          .fontColor([item.isDir ? $r('app.color.brand') : $r('app.color.text_secondary')])
          .flexShrink(0)
        Column({ space: 2 }) {
          Text(this.baseName(item.path))
            .fontSize(14)
            .fontColor($r('app.color.text_primary'))
            .maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis })
            .width('100%')
          if (this.entrySubtitle(item) !== '') {
            Text(this.entrySubtitle(item))
              .fontSize(10)
              .fontColor($r('app.color.text_tertiary'))
              .maxLines(1)
              .textOverflow({ overflow: TextOverflow.Ellipsis })
              .width('100%')
          }
        }
        .layoutWeight(1)
        .alignItems(HorizontalAlign.Start)
      }
      .layoutWeight(1)
      .alignItems(VerticalAlign.Center)
      .onClick((): void => {
        if (this.busy) {
          return;
        }
        this.onEntryTap(item);
      })

      Row() {
        if (!item.isDir) {
          this.buildRowAction($r('sys.symbol.share'), (): void => {
            this.shareEntry(item);
          })
        }
        this.buildRowAction($r('sys.symbol.arrow_down_to_line'), (): void => {
          this.exportEntry(item);
        })
        this.buildRowAction($r('sys.symbol.pencil_tip'), (): void => {
          this.requestRename(item);
        })
        this.buildRowAction($r('sys.symbol.trash'), (): void => {
          this.requestDelete(item);
        })
      }
      .alignItems(VerticalAlign.Center)
      .flexShrink(0)
    }
    .width('100%')
    .padding({ left: 12, right: 4, top: 8, bottom: 8 })
    .borderRadius(14)
    .backgroundColor($r('app.color.surface'))
    .border({ width: 1, color: $r('app.color.divider') })
    .margin({ bottom: 8 })
    .alignItems(VerticalAlign.Center)
  }

  @Builder
  private buildRowAction(icon: Resource, onTap: () => void) {
    Button() {
      SymbolGlyph(icon)
        .fontSize(15)
        .fontColor([$r('app.color.text_secondary')])
    }
    .width(28)
    .height(28)
    .borderRadius(14)
    .backgroundColor(Color.Transparent)
    .opacity(this.busy ? 0.4 : 1)
    .onClick((): void => {
      if (this.busy) {
        return;
      }
      onTap();
    })
  }

  @Builder
  private buildEmptyState(icon: Resource, title: string) {
    Column({ space: 10 }) {
      SymbolGlyph(icon)
        .fontSize(42)
        .fontColor([$r('app.color.text_tertiary')])
      Text(title)
        .fontSize(15)
        .fontWeight(FontWeight.Medium)
        .fontColor($r('app.color.text_secondary'))
    }
    .width('100%')
    .layoutWeight(1)
    .padding({ top: 48, bottom: 48 })
    .justifyContent(FlexAlign.Center)
  }

  // ===== 新建文件夹 / 重命名弹窗 =====
  @Builder
  private buildNameDialog() {
    Stack() {
      Column()
        .width('100%')
        .height('100%')
        .backgroundColor($r('app.color.modal_backdrop'))
      Column({ space: 12 }) {
        Text(this.dialogTitle)
          .fontSize(17)
          .fontWeight(FontWeight.Bold)
          .fontColor($r('app.color.text_primary'))
          .width('100%')
        TextInput({ placeholder: '输入名称', text: this.nameInput })
          .width('100%')
          .height(44)
          .borderRadius(12)
          .backgroundColor($r('app.color.surface_secondary'))
          .padding({ left: 12, right: 12 })
          .fontSize(15)
          .fontColor($r('app.color.text_primary'))
          .placeholderColor($r('app.color.text_tertiary'))
          .maxLength(120)
          .onChange((value: string): void => {
            this.nameInput = value;
            if (this.dialogError !== '') {
              this.dialogError = '';
            }
          })
        if (this.dialogError !== '') {
          Text(this.dialogError)
            .fontSize(12)
            .fontColor('#E05252')
            .width('100%')
            .maxLines(2)
            .textOverflow({ overflow: TextOverflow.Ellipsis })
        }
        Row({ space: 10 }) {
          Button('取消')
            .fontSize(14)
            .height(40)
            .layoutWeight(1)
            .borderRadius(12)
            .backgroundColor($r('app.color.raised_surface'))
            .fontColor($r('app.color.text_secondary'))
            .onClick((): void => {
              this.closeNameDialog();
            })
          Button(this.dialogConfirmLabel)
            .fontSize(14)
            .height(40)
            .layoutWeight(1)
            .borderRadius(12)
            .backgroundColor($r('app.color.brand'))
            .fontColor(Color.White)
            .onClick((): void => {
              this.confirmNameDialog();
            })
        }
        .width('100%')
        .margin({ top: 4 })
      }
      .width('86%')
      .constraintSize({ maxWidth: 420 })
      .padding(20)
      .borderRadius(22)
      .backgroundColor($r('app.color.surface'))
      .shadow({ radius: 24, color: '#33000000', offsetX: 0, offsetY: 4 })
      .alignItems(HorizontalAlign.Start)
    }
    .width('100%')
    .height('100%')
    .alignContent(Alignment.Center)
    .hitTestBehavior(HitTestMode.Block)
  }

  // ===== 页内预览浮层 =====
  @Builder
  private buildPreviewOverlay() {
    Column() {
      Row({ space: 8 }) {
        SymbolGlyph(WorkspaceFileIcons.iconFor(this.previewTitle))
          .fontSize(18)
          .fontColor([$r('app.color.brand')])
          .flexShrink(0)
        Column({ space: 2 }) {
          Text(this.previewTitle)
            .fontSize(15)
            .fontWeight(FontWeight.Medium)
            .fontColor($r('app.color.text_primary'))
            .maxLines(1)
            .textOverflow({ overflow: TextOverflow.Ellipsis })
            .width('100%')
          if (this.previewNote !== '') {
            Text(this.previewNote)
              .fontSize(10)
              .fontColor($r('app.color.text_tertiary'))
              .maxLines(1)
              .textOverflow({ overflow: TextOverflow.Ellipsis })
              .width('100%')
          }
        }
        .layoutWeight(1)
        .alignItems(HorizontalAlign.Start)
        Button() {
          SymbolGlyph($r('sys.symbol.xmark'))
            .fontSize(18)
            .fontColor([$r('app.color.text_secondary')])
        }
        .width(36)
        .height(36)
        .borderRadius(18)
        .backgroundColor(Color.Transparent)
        .onClick((): void => {
          this.previewVisible = false;
        })
      }
      .width('100%')
      .height(58)
      .padding({ left: 16, right: 10 })
      .alignItems(VerticalAlign.Center)
      .backgroundColor($r('app.color.surface'))
      .border({ width: { bottom: 0.5 }, color: { bottom: $r('app.color.divider') } })

      if (this.previewKind === 'text') {
        Scroll() {
          Text(this.previewText === '' ? '（空文件）' : this.previewText)
            .fontSize(13)
            .fontColor($r('app.color.text_primary'))
            .lineHeight(21)
            .width('100%')
            .copyOption(CopyOptions.LocalDevice)
        }
        .width('100%')
        .layoutWeight(1)
        .padding({ left: 16, right: 16, top: 14, bottom: 24 })
        .backgroundColor($r('app.color.code_bg'))
        .align(Alignment.TopStart)
        .scrollBar(BarState.Auto)
        .edgeEffect(EdgeEffect.Spring)
      } else {
        Column() {
          Image(this.previewUri)
            .width('100%')
            .height('100%')
            .objectFit(ImageFit.Contain)
        }
        .width('100%')
        .layoutWeight(1)
        .padding(12)
        .backgroundColor($r('app.color.background'))
        .justifyContent(FlexAlign.Center)
      }
    }
    .width('100%')
    .height('100%')
    .backgroundColor($r('app.color.background'))
  }

  // ===== 数据加载与导航 =====
  private async loadSpaces(): Promise<void> {
    if (this.context === null) {
      return;
    }
    let ctx: common.UIAbilityContext = this.context;
    let convs: Conversation[] = [];
    if (this.vm !== null && this.vm.conversations.length > 0) {
      convs = this.vm.conversations;
    } else {
      try {
        convs = await StorageManager.loadConversations(ctx);
      } catch (e) {
        convs = [];
      }
    }
    let dirNames: string[] = WorkFileService.listWorkspaceDirNames(ctx);
    let dirSet: Set<string> = new Set<string>();
    for (let i: number = 0; i < dirNames.length; i++) {
      dirSet.add(dirNames[i]);
    }
    let items: WorkspaceSpaceItem[] = [];
    for (let i: number = 0; i < convs.length; i++) {
      let conv: Conversation = convs[i];
      if (conv.id === '') {
        continue;
      }
      let dirName: string = WorkFileService.workspaceDirName(conv.id);
      if (!dirSet.has(dirName)) {
        continue;
      }
      let item: WorkspaceSpaceItem = new WorkspaceSpaceItem();
      item.convId = conv.id;
      item.title = this.conversationTitle(conv);
      item.mode = conv.mode;
      item.createdAt = conv.createdAt;
      item.mtime = WorkFileService.workspaceRootMtime(ctx, conv.id);
      items.push(item);
    }
    items.sort((a: WorkspaceSpaceItem, b: WorkspaceSpaceItem): number => {
      if (b.mtime !== a.mtime) {
        return b.mtime - a.mtime;
      }
      return b.createdAt - a.createdAt;
    });
    this.spaces = items;
    this.scrollSpacesTo(this.spaceScrollOffset);
  }

  private conversationTitle(conv: Conversation): string {
    let t: string = conv.title.trim();
    if (t !== '') {
      return t;
    }
    if (conv.mode === Constants.MODE_WORK) {
      return '工作模式会话';
    }
    if (conv.mode === Constants.MODE_INTERACTIVE) {
      return '交互模式会话';
    }
    return '未命名对话';
  }

  private modeLabel(mode: string): string {
    if (mode === Constants.MODE_WORK) {
      return '工作模式';
    }
    if (mode === Constants.MODE_INTERACTIVE) {
      return '交互模式';
    }
    return '聊天';
  }

  private headerTitle(): string {
    if (this.viewMode === 'files') {
      return this.currentTitle !== '' ? this.currentTitle : '工作区文件';
    }
    return '文件管理';
  }

  private openSpace(space: WorkspaceSpaceItem): void {
    this.spaceScrollOffset = this.readScrollerOffset(this.spaceScroller);
    this.currentConvId = space.convId;
    this.currentTitle = space.title;
    this.currentDir = '';
    this.dirScrollOffsets = new Map<string, number>();
    this.allEntries = [];
    this.visibleEntries = [];
    this.breadcrumbs = [];
    this.entriesTruncated = false;
    this.viewMode = 'files';
    this.refreshEntries(false);
  }

  private refreshCurrentView(): void {
    if (this.busy) {
      return;
    }
    if (this.viewMode === 'spaces') {
      this.spaceScrollOffset = this.readScrollerOffset(this.spaceScroller);
      this.loadSpaces();
    } else {
      this.refreshEntries(true);
    }
  }

  // 重新扫描当前工作区, 同步列表与截断提示; preserveScroll=true 时停留在当前滚动位置
  private refreshEntries(preserveScroll: boolean): void {
    if (this.context === null || this.currentConvId === '') {
      return;
    }
    let keepScroll: number = preserveScroll ? this.readScrollerOffset(this.fileScroller) : 0;
    let all: WorkspaceFileInfo[] = WorkFileService.listWorkspace(this.context, this.currentConvId);
    this.allEntries = all;
    this.entriesTruncated = all.length >= Constants.WORK_LIST_MAX_ENTRIES;
    this.applyVisible();
    this.scrollFilesTo(keepScroll);
  }

  private readScrollerOffset(scroller: Scroller): number {
    try {
      return scroller.currentOffset().yOffset;
    } catch (e) {
      return 0;
    }
  }

  private saveCurrentDirScroll(): void {
    this.dirScrollOffsets.set(this.currentDir, this.readScrollerOffset(this.fileScroller));
  }

  private restoreDirScroll(): void {
    let saved: number | undefined = this.dirScrollOffsets.get(this.currentDir);
    this.scrollFilesTo(saved !== undefined ? saved : 0);
  }

  private scrollFilesTo(yOffset: number): void {
    if (this.fileScrollTimer !== -1) {
      clearTimeout(this.fileScrollTimer);
      this.fileScrollTimer = -1;
    }
    let target: number = yOffset > 0 ? yOffset : 0;
    this.fileScrollTimer = setTimeout((): void => {
      this.fileScrollTimer = -1;
      try {
        this.fileScroller.scrollTo({ xOffset: 0, yOffset: target, animation: { duration: 0 } });
      } catch (e) {
        // Scroller 尚未挂载或页面已销毁时忽略
      }
    }, 30);
  }

  private scrollSpacesTo(yOffset: number): void {
    if (this.spaceScrollTimer !== -1) {
      clearTimeout(this.spaceScrollTimer);
      this.spaceScrollTimer = -1;
    }
    let target: number = yOffset > 0 ? yOffset : 0;
    this.spaceScrollTimer = setTimeout((): void => {
      this.spaceScrollTimer = -1;
      try {
        this.spaceScroller.scrollTo({ xOffset: 0, yOffset: target, animation: { duration: 0 } });
      } catch (e) {
        // Scroller 尚未挂载或页面已销毁时忽略
      }
    }, 30);
  }

  // 进入子目录: 先记住当前目录的滚动位置, 再按目标目录的已存位置恢复
  private navigateToDir(path: string): void {
    this.saveCurrentDirScroll();
    this.currentDir = path;
    this.applyVisible();
    this.restoreDirScroll();
  }

  // 用全量条目过滤出当前目录的直接子项(目录在前、名称有序, 沿用 listWorkspace 的顺序)
  private applyVisible(): void {
    let dir: string = this.currentDir;
    let prefix: string = dir === '' ? '' : dir + '/';
    let out: WorkspaceFileInfo[] = [];
    for (let i: number = 0; i < this.allEntries.length; i++) {
      let item: WorkspaceFileInfo = this.allEntries[i];
      if (!item.path.startsWith(prefix)) {
        continue;
      }
      if (item.isDir && item.path === prefix) {
        continue;
      }
      let rel: string = item.isDir ? item.path.substring(0, item.path.length - 1) : item.path;
      let tail: string = rel.substring(prefix.length);
      if (tail === '' || tail.indexOf('/') !== -1) {
        continue;
      }
      out.push(item);
    }
    this.visibleEntries = out;
    this.breadcrumbs = this.buildBreadcrumbs();
  }

  private buildBreadcrumbs(): WorkspaceCrumb[] {
    let crumbs: WorkspaceCrumb[] = [];
    let root: WorkspaceCrumb = new WorkspaceCrumb();
    root.label = '根目录';
    root.path = '';
    crumbs.push(root);
    if (this.currentDir !== '') {
      let parts: string[] = this.currentDir.split('/');
      let path: string = '';
      for (let i: number = 0; i < parts.length; i++) {
        if (parts[i] === '') {
          continue;
        }
        path = path === '' ? parts[i] : path + '/' + parts[i];
        let crumb: WorkspaceCrumb = new WorkspaceCrumb();
        crumb.label = parts[i];
        crumb.path = path;
        crumbs.push(crumb);
      }
    }
    return crumbs;
  }

  private goUpLevel(): void {
    if (this.currentDir !== '') {
      this.saveCurrentDirScroll();
      let cut: number = this.currentDir.lastIndexOf('/');
      this.currentDir = cut >= 0 ? this.currentDir.substring(0, cut) : '';
      this.applyVisible();
      this.restoreDirScroll();
      return;
    }
    this.viewMode = 'spaces';
    this.currentConvId = '';
    this.currentTitle = '';
    this.currentDir = '';
    this.allEntries = [];
    this.visibleEntries = [];
    this.breadcrumbs = [];
    this.entriesTruncated = false;
    this.loadSpaces();
  }

  // 通知聊天页: 当前会话的工作区列表重新读盘; 历史对话与文件管理页始终共享同一份文件
  private notifyWorkspaceChanged(): void {
    if (this.vm !== null) {
      this.vm.refreshWorkspace(true);
    }
  }

  private onEntryTap(item: WorkspaceFileInfo): void {
    if (item.isDir) {
      this.navigateToDir(this.entryRel(item));
      return;
    }
    this.previewEntry(item);
  }

  private entryRel(item: WorkspaceFileInfo): string {
    return item.isDir ? item.path.substring(0, item.path.length - 1) : item.path;
  }

  private baseName(path: string): string {
    let cut: number = path.lastIndexOf('/');
    return cut >= 0 ? path.substring(cut + 1) : path;
  }

  private extOf(name: string): string {
    let dot: number = name.lastIndexOf('.');
    if (dot < 0 || dot === name.length - 1) {
      return '';
    }
    return name.substring(dot + 1).toLowerCase();
  }

  private entrySubtitle(item: WorkspaceFileInfo): string {
    if (item.isDir) {
      return '';
    }
    let text: string = WorkFileService.formatSize(item.size);
    if (item.mtime > 0) {
      text += ' · ' + this.formatTime(item.mtime);
    }
    return text;
  }

  private pad2(n: number): string {
    return n < 10 ? '0' + n.toString() : n.toString();
  }

  private formatTime(sec: number): string {
    if (sec <= 0) {
      return '';
    }
    let d: Date = new Date(sec * 1000);
    let now: Date = new Date();
    let out: string = d.getFullYear() === now.getFullYear() ? '' : d.getFullYear().toString() + '-';
    out += this.pad2(d.getMonth() + 1) + '-' + this.pad2(d.getDate()) + ' ' +
      this.pad2(d.getHours()) + ':' + this.pad2(d.getMinutes());
    return out;
  }

  // ===== 预览 =====
  private previewEntry(item: WorkspaceFileInfo): void {
    if (this.context === null || this.currentConvId === '') {
      return;
    }
    let name: string = this.baseName(item.path);
    let ext: string = this.extOf(name);
    if (TEXT_PREVIEW_EXTS.indexOf(ext) !== -1) {
      this.openTextPreview(item);
      return;
    }
    if (INLINE_IMAGE_EXTS.indexOf(ext) !== -1) {
      this.openImagePreview(item);
      return;
    }
    this.openSystemPreview(item);
  }

  private resolveEntryAbs(item: WorkspaceFileInfo): string {
    if (this.context === null) {
      return '';
    }
    let root: string = WorkFileService.workspaceRoot(this.context, this.currentConvId);
    let abs: string | null = WorkFileService.resolveSafe(root, item.path);
    if (abs === null || !fileIo.accessSync(abs) || fileIo.statSync(abs).isDirectory()) {
      return '';
    }
    return abs;
  }

  private openTextPreview(item: WorkspaceFileInfo): void {
    let abs: string = this.resolveEntryAbs(item);
    if (abs === '') {
      promptAction.showToast({ message: '文件不存在或已被删除', duration: 1500 });
      this.refreshEntries(true);
      return;
    }
    try {
      let buf: ArrayBuffer = WorkFileService.readBytesPrefixPublic(abs, PREVIEW_TEXT_MAX_BYTES);
      let decoder: util.TextDecoder = util.TextDecoder.create('utf-8', { ignoreBOM: true });
      let text: string = decoder.decodeToString(new Uint8Array(buf), { stream: false });
      this.previewTitle = this.baseName(item.path);
      this.previewNote = item.size > PREVIEW_TEXT_MAX_BYTES ?
        '仅预览前 128 KB（文件共 ' + WorkFileService.formatSize(item.size) + '）' :
        WorkFileService.formatSize(item.size);
      this.previewText = text;
      this.previewUri = '';
      this.previewKind = 'text';
      this.previewVisible = true;
    } catch (e) {
      let err: Error = e as Error;
      promptAction.showToast({
        message: '预览失败: ' + (err.message !== undefined ? err.message : String(e)),
        duration: 2000
      });
    }
  }

  private openImagePreview(item: WorkspaceFileInfo): void {
    let abs: string = this.resolveEntryAbs(item);
    if (abs === '') {
      promptAction.showToast({ message: '文件不存在或已被删除', duration: 1500 });
      this.refreshEntries(true);
      return;
    }
    this.previewTitle = this.baseName(item.path);
    this.previewNote = WorkFileService.formatSize(item.size);
    this.previewText = '';
    this.previewUri = fileUri.getUriFromPath(abs);
    this.previewKind = 'image';
    this.previewVisible = true;
  }

  // 非文本/内置图片格式走系统 Preview Kit; 不支持时回退系统"打开方式"
  private async openSystemPreview(item: WorkspaceFileInfo): Promise<void> {
    if (this.context === null) {
      return;
    }
    let ctx: common.UIAbilityContext = this.context;
    let abs: string = this.resolveEntryAbs(item);
    if (abs === '') {
      promptAction.showToast({ message: '文件不存在或已被删除', duration: 1500 });
      this.refreshEntries(true);
      return;
    }
    let uri: string = fileUri.getUriFromPath(abs);
    try {
      let supported: boolean = await filePreview.canPreview(ctx, uri);
      if (!supported) {
        await this.openWithOtherApp(ctx, item.path, uri);
        return;
      }
      await filePreview.openPreview(ctx, {
        title: this.baseName(item.path),
        uri: uri,
        mimeType: FileService.guessTypeByName(item.path)
      });
    } catch (e) {
      let err: Error = e as Error;
      promptAction.showToast({
        message: '预览失败: ' + (err.message !== undefined ? err.message : String(e)),
        duration: 2000
      });
    }
  }

  private async openWithOtherApp(ctx: common.UIAbilityContext, rel: string,
    uri: string): Promise<void> {
    let dot: number = rel.lastIndexOf('.');
    let ext: string = dot >= 0 ? rel.substring(dot) : '';
    let utd: string = ext !== '' ?
      uniformTypeDescriptor.getUniformDataTypeByFilenameExtension(ext) : 'general.file';
    if (utd === '') {
      utd = 'general.file';
    }
    let want: Want = {
      action: 'ohos.want.action.viewData',
      uri: uri,
      type: utd,
      flags: wantConstant.Flags.FLAG_AUTH_WRITE_URI_PERMISSION |
        wantConstant.Flags.FLAG_AUTH_READ_URI_PERMISSION,
      parameters: {
        'ability.params.stream': [uri],
        'ohos.ability.params.showDefaultPicker': true
      }
    };
    try {
      await ctx.startAbility(want);
    } catch (e) {
      promptAction.showToast({ message: '未找到可打开该文件的应用', duration: 2000 });
    }
  }

  // ===== 分享 / 导出 / 删除 / 重命名 / 上传 =====
  private async shareEntry(item: WorkspaceFileInfo): Promise<void> {
    if (this.context === null || this.currentConvId === '') {
      return;
    }
    let ctx: common.UIAbilityContext = this.context;
    let shareAbs: string = WorkFileService.makeAigcShareCopy(ctx, this.currentConvId, item.path);
    if (shareAbs === '') {
      promptAction.showToast({ message: '文件不存在或已被删除', duration: 1500 });
      this.refreshEntries(true);
      return;
    }
    let rel: string = item.path;
    let baseName: string = this.baseName(rel);
    let uri: string = fileUri.getUriFromPath(shareAbs);
    let dot: number = rel.lastIndexOf('.');
    let ext: string = dot >= 0 ? rel.substring(dot) : '';
    let utd: string = ext !== '' ?
      uniformTypeDescriptor.getUniformDataTypeByFilenameExtension(ext) : 'general.file';
    if (utd === '') {
      utd = 'general.file';
    }
    try {
      let data: systemShare.SharedData = new systemShare.SharedData({
        utd: utd,
        uri: uri,
        title: baseName
      });
      let controller: systemShare.ShareController = new systemShare.ShareController(data);
      await controller.show(ctx, { selectionMode: systemShare.SelectionMode.SINGLE });
    } catch (e) {
      let err: Error = e as Error;
      promptAction.showToast({
        message: '分享失败: ' + (err.message !== undefined ? err.message : String(e)),
        duration: 2000
      });
    }
  }

  private async exportEntry(item: WorkspaceFileInfo): Promise<void> {
    if (this.context === null || this.currentConvId === '' || this.busy) {
      return;
    }
    this.busy = true;
    let ctx: common.UIAbilityContext = this.context;
    let convId: string = this.currentConvId;
    try {
      if (item.isDir) {
        let rel: string = this.entryRel(item);
        let bytes: Uint8Array = WorkFileService.zipWorkspacePath(ctx, convId, rel);
        let fileName: string = await WorkFileService.saveZipViaPicker(ctx, bytes, this.baseName(rel));
        promptAction.showToast({ message: '已导出 ' + fileName, duration: 2000 });
      } else {
        let fileName: string = await WorkFileService.exportFileViaPicker(ctx, convId, item.path);
        promptAction.showToast({ message: '已导出 ' + fileName, duration: 2000 });
      }
    } catch (e) {
      this.showExportError(e);
    } finally {
      this.busy = false;
    }
  }

  private async exportAll(): Promise<void> {
    if (this.context === null || this.currentConvId === '' || this.busy) {
      return;
    }
    if (this.allEntries.length === 0) {
      promptAction.showToast({ message: '工作区为空，没有可导出的文件', duration: 1800 });
      return;
    }
    this.busy = true;
    let ctx: common.UIAbilityContext = this.context;
    try {
      let bytes: Uint8Array = WorkFileService.zipWorkspace(ctx, this.currentConvId);
      let fileName: string = await WorkFileService.saveZipViaPicker(ctx, bytes);
      promptAction.showToast({ message: '已导出 ' + fileName, duration: 2000 });
    } catch (e) {
      this.showExportError(e);
    } finally {
      this.busy = false;
    }
  }

  private showExportError(e: Object): void {
    let err: Error = e as Error;
    let msg: string = err.message !== undefined ? err.message : String(e);
    if (msg === '已取消导出') {
      return;
    }
    promptAction.showToast({ message: '导出失败: ' + msg, duration: 2200 });
  }

  private async uploadFiles(): Promise<void> {
    if (this.context === null || this.currentConvId === '' || this.busy) {
      return;
    }
    let ctx: common.UIAbilityContext = this.context;
    let convId: string = this.currentConvId;
    let parentDir: string = this.currentDir;
    this.busy = true;
    try {
      let files: PickedFile[] = await FileService.pickFiles();
      if (files.length === 0) {
        return;
      }
      let saved: string[] = WorkFileService.savePickedFiles(ctx, convId, files, parentDir);
      if (saved.length === 0) {
        promptAction.showToast({ message: '文件保存失败', duration: 2000 });
        return;
      }
      this.refreshEntries(true);
      this.notifyWorkspaceChanged();
      promptAction.showToast({
        message: '已导入 ' + saved.length.toString() + ' 个文件',
        duration: 1800
      });
    } catch (e) {
      let err: Error = e as Error;
      promptAction.showToast({
        message: '文件选择失败: ' + (err.message !== undefined ? err.message : String(e)),
        duration: 2000
      });
    } finally {
      this.busy = false;
    }
  }

  private requestRename(item: WorkspaceFileInfo): void {
    this.dialogMode = 'rename';
    this.dialogTitle = '重命名';
    this.dialogConfirmLabel = '保存';
    this.nameTargetRel = this.entryRel(item);
    this.nameInput = this.baseName(item.path);
    this.dialogError = '';
  }

  private requestCreateFolder(): void {
    this.dialogMode = 'mkdir';
    this.dialogTitle = '新建文件夹';
    this.dialogConfirmLabel = '创建';
    this.nameTargetRel = this.currentDir;
    this.nameInput = '';
    this.dialogError = '';
  }

  private closeNameDialog(): void {
    this.dialogMode = '';
    this.dialogTitle = '';
    this.dialogConfirmLabel = '';
    this.nameInput = '';
    this.nameTargetRel = '';
    this.dialogError = '';
  }

  private confirmNameDialog(): void {
    if (this.context === null || this.currentConvId === '' || this.busy) {
      return;
    }
    let ctx: common.UIAbilityContext = this.context;
    let error: string = '';
    if (this.dialogMode === 'rename') {
      error = WorkFileService.renameEntry(ctx, this.currentConvId, this.nameTargetRel, this.nameInput);
    } else if (this.dialogMode === 'mkdir') {
      error = WorkFileService.createFolderEntry(ctx, this.currentConvId, this.nameTargetRel, this.nameInput);
    }
    if (error !== '') {
      this.dialogError = error;
      return;
    }
    this.closeNameDialog();
    this.refreshEntries(true);
    this.notifyWorkspaceChanged();
    promptAction.showToast({ message: '已保存', duration: 1200 });
  }

  private async requestDelete(item: WorkspaceFileInfo): Promise<void> {
    if (this.context === null || this.currentConvId === '' || this.busy) {
      return;
    }
    let rel: string = this.entryRel(item);
    let name: string = this.baseName(item.path);
    let kind: string = item.isDir ? '文件夹' : '文件';
    let message: string = item.isDir ?
      '将删除文件夹「' + name + '」及其中的全部内容，且不可恢复。确定继续吗？' :
      '将删除文件「' + name + '」，且不可恢复。确定继续吗？';
    try {
      let res: promptAction.ShowDialogSuccessResponse = await promptAction.showDialog({
        title: '删除' + kind,
        message: message,
        buttons: [
          { text: '取消', color: '#6B7280' },
          { text: '删除', color: '#E05252' }
        ]
      });
      if (res.index !== 1) {
        return;
      }
    } catch (e) {
      return;
    }
    let ctx: common.UIAbilityContext = this.context;
    let error: string = WorkFileService.removeEntry(ctx, this.currentConvId, rel);
    if (error !== '') {
      promptAction.showToast({ message: error, duration: 2000 });
      this.refreshEntries(true);
      return;
    }
    this.refreshEntries(true);
    this.notifyWorkspaceChanged();
    promptAction.showToast({ message: '已删除', duration: 1200 });
  }
}
