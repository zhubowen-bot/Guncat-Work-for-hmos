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
import { RetainedWorkspaces } from '../service/RetainedWorkspaces';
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
  // 文件管理主页面筛选 / 排序状态
  @State private modeFilter: string = 'all';
  @State private spaceSort: string = 'mtime_desc';
  private allSpaces: WorkspaceSpaceItem[] = [];
  // 视图层级: 'spaces' 对话工作区列表 | 'files' 某个工作区内的目录浏览
  @State private viewMode: string = 'spaces';
  @State private currentConvId: string = '';
  @State private currentTitle: string = '';
  @State private currentDir: string = '';
  // 当前打开过的目录栈(从根 '' 到 currentDir); 每层各保留一个 List 实例,
  // 切目录只切换可见性, 原生滚动位置不丢也不需事后 scrollTo, 避免闪一下。
  @State private openDirs: string[] = [];
  private dirEntries: Map<string, WorkspaceFileInfo[]> = new Map<string, WorkspaceFileInfo[]>();
  @State private dirEntriesVersion: number = 0;
  private dirScrollers: Map<string, Scroller> = new Map<string, Scroller>();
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
  // 工作区列表常驻不卸载, 从目录退回文件管理主页面时滚动位置原样保留
  private spaceScroller: Scroller = new Scroller();

  aboutToAppear(): void {
    this.context = getContext(this) as common.UIAbilityContext;
    this.vm = SettingsSession.current();
    this.loadSpaces();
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
        Stack() {
          this.buildSpacesView()
          if (this.viewMode === 'files') {
            this.buildFilesView()
          }
        }
        .width('100%')
        .layoutWeight(1)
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
      if (this.allSpaces.length > 0) {
        this.buildSpaceControls()
      }
      if (this.spaces.length === 0) {
        if (this.allSpaces.length === 0) {
          this.buildEmptyState($r('sys.symbol.folder'), '暂无文件')
        } else {
          this.buildEmptyState($r('sys.symbol.folder'), '当前筛选下暂无文件夹')
        }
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
    .height('100%')
    .visibility(this.viewMode === 'spaces' ? Visibility.Visible : Visibility.Hidden)
    .hitTestBehavior(this.viewMode === 'spaces' ? HitTestMode.Default : HitTestMode.None)
  }

  @Builder
  private buildSpaceControls() {
    Row({ space: 8 }) {
      Scroll() {
        Row({ space: 6 }) {
          ForEach(this.spaceFilterKeys(), (key: string) => {
            this.buildFilterChip(key)
          }, (key: string) => key)
        }
        .padding({ right: 2 })
      }
      .scrollable(ScrollDirection.Horizontal)
      .scrollBar(BarState.Off)
      .layoutWeight(1)
      .align(Alignment.Start)

      Row({ space: 4 }) {
        Text('排序 · ' + this.sortLabel(this.spaceSort))
          .fontSize(12)
          .fontColor($r('app.color.text_primary'))
          .maxLines(1)
        SymbolGlyph($r('sys.symbol.chevron_down'))
          .fontSize(12)
          .fontColor([$r('app.color.text_secondary')])
          .flexShrink(0)
      }
      .height(30)
      .padding({ left: 10, right: 8 })
      .borderRadius(15)
      .backgroundColor($r('app.color.surface'))
      .border({ width: 1, color: $r('app.color.divider') })
      .alignItems(VerticalAlign.Center)
      .flexShrink(0)
      .bindMenu(this.buildSortMenu(), { placement: Placement.Bottom })
    }
    .width('100%')
    .padding({ left: 16, right: 16, top: 10, bottom: 2 })
    .alignItems(VerticalAlign.Center)
  }

  @Builder
  private buildFilterChip(key: string) {
    Text(this.filterLabel(key))
      .fontSize(12)
      .fontWeight(this.modeFilter === key ? FontWeight.Medium : FontWeight.Normal)
      .fontColor(this.modeFilter === key ? $r('app.color.brand') : $r('app.color.text_secondary'))
      .height(30)
      .padding({ left: 12, right: 12 })
      .borderRadius(15)
      .backgroundColor(this.modeFilter === key ? $r('app.color.brand_light') : $r('app.color.surface'))
      .border({ width: 1, color: this.modeFilter === key ? $r('app.color.brand_light') : $r('app.color.divider') })
      .onClick((): void => {
        this.setModeFilter(key);
      })
  }

  @Builder
  private buildSortMenu() {
    Column() {
      ForEach(this.spaceSortKeys(), (key: string) => {
        MenuItem({ content: this.sortLabel(key) })
          .selected(this.spaceSort === key)
          .onChange((): void => {
            this.setSpaceSort(key);
          })
      }, (key: string) => key)
    }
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

      Stack() {
        ForEach(this.openDirs, (dir: string) => {
          this.buildDirLayer(dir)
        }, (dir: string) => dir)
      }
      .width('100%')
      .layoutWeight(1)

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
    .height('100%')
  }

  // 单个目录层: 每个打开过的目录保留自己的 List 与滚动位置, 返回上层时只切换可见性
  @Builder
  private buildDirLayer(dir: string) {
    Column() {
      if (this.entriesForDir(dir, this.dirEntriesVersion).length === 0) {
        if (dir === '') {
          this.buildEmptyState($r('sys.symbol.folder'), '暂无文件')
        } else {
          this.buildEmptyState($r('sys.symbol.folder'), '空文件夹')
        }
      } else {
        List({ scroller: this.scrollerForDir(dir) }) {
          ForEach(this.entriesForDir(dir, this.dirEntriesVersion), (item: WorkspaceFileInfo) => {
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
    }
    .width('100%')
    .height('100%')
    .visibility(dir === this.currentDir ? Visibility.Visible : Visibility.Hidden)
    .hitTestBehavior(dir === this.currentDir ? HitTestMode.Default : HitTestMode.None)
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
        .onClick((): void => {
          this.closeNameDialog();
        })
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
    let retained: Conversation[] = [];
    try { retained = RetainedWorkspaces.list(ctx); } catch (e) {
      promptAction.showToast({ message: '无法读取保留的工作区，请稍后刷新' });
    }
    for (let i: number = 0; i < retained.length; i++) {
      if (!convs.some((conv: Conversation): boolean => conv.id === retained[i].id)) {
        convs = convs.concat([retained[i]]);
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
      // 空工作区不在主列表显示; 只过滤根目录这一层, 进入工作区后的空子目录照常保留
      if (!WorkFileService.workspaceRootHasEntries(ctx, conv.id)) {
        continue;
      }
      let item: WorkspaceSpaceItem = new WorkspaceSpaceItem();
      item.convId = conv.id;
      item.title = this.conversationTitle(conv) +
        (retained.some((saved: Conversation): boolean => saved.id === conv.id) &&
          !(this.vm !== null && this.vm.conversations.some((live: Conversation): boolean => live.id === conv.id)) ?
          '（对话已清理）' : '');
      item.mode = conv.mode;
      item.createdAt = conv.createdAt;
      item.mtime = WorkFileService.workspaceRootMtime(ctx, conv.id);
      items.push(item);
    }
    this.allSpaces = items;
    this.applySpaceFilter();
  }

  private spaceFilterKeys(): string[] {
    return ['all', Constants.MODE_WORK, Constants.MODE_INTERACTIVE, Constants.MODE_CHAT];
  }

  private spaceSortKeys(): string[] {
    return ['mtime_desc', 'mtime_asc', 'created_desc', 'created_asc', 'title_asc'];
  }

  private filterLabel(key: string): string {
    if (key === 'all') {
      return '全部';
    }
    if (key === Constants.MODE_WORK) {
      return '工作模式';
    }
    if (key === Constants.MODE_INTERACTIVE) {
      return '交互模式';
    }
    if (key === Constants.MODE_CHAT) {
      return '聊天';
    }
    return key;
  }

  private sortLabel(key: string): string {
    if (key === 'mtime_desc') {
      return '最近修改';
    }
    if (key === 'mtime_asc') {
      return '最早修改';
    }
    if (key === 'created_desc') {
      return '最近创建';
    }
    if (key === 'created_asc') {
      return '最早创建';
    }
    if (key === 'title_asc') {
      return '按名称';
    }
    return '最近修改';
  }

  private setModeFilter(key: string): void {
    if (this.modeFilter === key) {
      return;
    }
    this.modeFilter = key;
    this.applySpaceFilter();
    this.scrollSpacesToTop();
  }

  private setSpaceSort(key: string): void {
    if (this.spaceSort === key) {
      return;
    }
    this.spaceSort = key;
    this.applySpaceFilter();
    this.scrollSpacesToTop();
  }

  private scrollSpacesToTop(): void {
    try {
      this.spaceScroller.scrollTo({ xOffset: 0, yOffset: 0, animation: { duration: 0 } });
    } catch (e) {
      // List 尚未挂载或页面已销毁时忽略
    }
  }

  // 按当前模式和排序方式生成主页面文件夹列表
  private applySpaceFilter(): void {
    let out: WorkspaceSpaceItem[] = [];
    for (let i: number = 0; i < this.allSpaces.length; i++) {
      let space: WorkspaceSpaceItem = this.allSpaces[i];
      if (this.modeFilter !== 'all' && space.mode !== this.modeFilter) {
        continue;
      }
      out.push(space);
    }
    out.sort((a: WorkspaceSpaceItem, b: WorkspaceSpaceItem): number => {
      if (this.spaceSort === 'mtime_asc') {
        if (a.mtime !== b.mtime) {
          return a.mtime - b.mtime;
        }
        return a.createdAt - b.createdAt;
      }
      if (this.spaceSort === 'created_desc') {
        if (b.createdAt !== a.createdAt) {
          return b.createdAt - a.createdAt;
        }
        return b.mtime - a.mtime;
      }
      if (this.spaceSort === 'created_asc') {
        if (a.createdAt !== b.createdAt) {
          return a.createdAt - b.createdAt;
        }
        return a.mtime - b.mtime;
      }
      if (this.spaceSort === 'title_asc') {
        let byTitle: number = a.title.localeCompare(b.title);
        if (byTitle !== 0) {
          return byTitle;
        }
        return b.createdAt - a.createdAt;
      }
      if (b.mtime !== a.mtime) {
        return b.mtime - a.mtime;
      }
      return b.createdAt - a.createdAt;
    });
    this.spaces = out;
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
    this.currentConvId = space.convId;
    this.currentTitle = space.title;
    this.currentDir = '';
    this.openDirs = [''];
    this.dirEntries = new Map<string, WorkspaceFileInfo[]>();
    this.dirScrollers = new Map<string, Scroller>();
    this.allEntries = [];
    this.breadcrumbs = this.buildBreadcrumbs();
    this.entriesTruncated = false;
    this.viewMode = 'files';
    this.refreshEntries();
  }

  private refreshCurrentView(): void {
    if (this.busy) {
      return;
    }
    if (this.viewMode === 'spaces') {
      this.loadSpaces();
    } else {
      this.refreshEntries();
    }
  }

  // 重新扫描当前工作区, 同步各目录层与截断提示; 已有 List 实例不重建, 滚动位置自然保留
  private refreshEntries(): void {
    if (this.context === null || this.currentConvId === '') {
      return;
    }
    let all: WorkspaceFileInfo[] = WorkFileService.listWorkspace(this.context, this.currentConvId);
    this.allEntries = all;
    this.entriesTruncated = all.length >= Constants.WORK_LIST_MAX_ENTRIES;
    this.rebuildDirEntries();
  }

  private rebuildDirEntries(): void {
    let next: Map<string, WorkspaceFileInfo[]> = new Map<string, WorkspaceFileInfo[]>();
    for (let i: number = 0; i < this.openDirs.length; i++) {
      let dir: string = this.openDirs[i];
      next.set(dir, this.filterDirEntries(dir));
    }
    this.dirEntries = next;
    this.dirEntriesVersion++;
  }

  private entriesForDir(dir: string, version: number): WorkspaceFileInfo[] {
    if (version < 0) {
      return [];
    }
    let entries: WorkspaceFileInfo[] | undefined = this.dirEntries.get(dir);
    return entries !== undefined ? entries : [];
  }

  private scrollerForDir(dir: string): Scroller {
    let scroller: Scroller | undefined = this.dirScrollers.get(dir);
    if (scroller === undefined) {
      scroller = new Scroller();
      this.dirScrollers.set(dir, scroller);
    }
    return scroller;
  }

  // 进入子目录或点面包屑回上层: 调整打开的目录栈, 目标目录的 List 早已保留在原位置
  private navigateToDir(path: string): void {
    if (path === this.currentDir) {
      return;
    }
    let existing: number = this.openDirs.indexOf(path);
    if (existing >= 0) {
      for (let i: number = existing + 1; i < this.openDirs.length; i++) {
        this.dirScrollers.delete(this.openDirs[i]);
        this.dirEntries.delete(this.openDirs[i]);
      }
      this.openDirs = this.openDirs.slice(0, existing + 1);
    } else {
      this.openDirs = this.openDirs.concat([path]);
      this.dirEntries.set(path, this.filterDirEntries(path));
      this.dirEntriesVersion++;
    }
    this.currentDir = path;
    this.breadcrumbs = this.buildBreadcrumbs();
  }

  // 用全量条目过滤出指定目录的直接子项(目录在前、名称有序, 沿用 listWorkspace 的顺序)
  private filterDirEntries(dir: string): WorkspaceFileInfo[] {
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
    return out;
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
      let leaving: string = this.currentDir;
      this.dirScrollers.delete(leaving);
      this.dirEntries.delete(leaving);
      let next: string[] = this.openDirs.slice(0, Math.max(1, this.openDirs.length - 1));
      this.openDirs = next;
      this.currentDir = next[next.length - 1];
      this.breadcrumbs = this.buildBreadcrumbs();
      return;
    }
    this.viewMode = 'spaces';
    this.currentConvId = '';
    this.currentTitle = '';
    this.currentDir = '';
    this.openDirs = [];
    this.dirEntries = new Map<string, WorkspaceFileInfo[]>();
    this.dirScrollers = new Map<string, Scroller>();
    this.allEntries = [];
    this.breadcrumbs = this.buildBreadcrumbs();
    this.dirEntriesVersion++;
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
    let clean: string = path.endsWith('/') ? path.substring(0, path.length - 1) : path;
    let cut: number = clean.lastIndexOf('/');
    return cut >= 0 ? clean.substring(cut + 1) : clean;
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
      this.refreshEntries();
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
      this.refreshEntries();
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
      this.refreshEntries();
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
      this.refreshEntries();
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
      this.refreshEntries();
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
    this.refreshEntries();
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
      this.refreshEntries();
      return;
    }
    this.refreshEntries();
    this.notifyWorkspaceChanged();
    promptAction.showToast({ message: '已删除', duration: 1200 });
  }
}
