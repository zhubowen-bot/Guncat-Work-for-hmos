// ReleaseNotesPage: 设置 →「系统」→「更新日志」。
//
// 发布说明来自随包 rawfile/releases/；列表顺序由 common/ReleaseNotes.ts
// 手工维护，不按版本号、文件名或日期排序，也不跟随当前应用版本过滤。
import { router } from '@kit.ArkUI';
import { common } from '@kit.AbilityKit';
import { util } from '@kit.ArkTS';
import { RichTextView } from '../views/RichTextView';
import { RELEASE_NOTES, ReleaseNoteItem } from '../common/ReleaseNotes';
import { normalizeReleaseNoteMarkdown } from '../common/ReleaseNoteMarkdown';

@Entry
@Component
struct ReleaseNotesPage {
  @State private selectedFile: string = '';
  @State private selectedTitle: string = '';
  @State private content: string = '';
  @State private loading: boolean = false;
  @State private loadError: string = '';

  private titleText(): string {
    return this.selectedFile === '' ? '更新日志' : this.selectedTitle;
  }

  private goBack(): void {
    if (this.selectedFile !== '') {
      this.selectedFile = '';
      this.selectedTitle = '';
      this.content = '';
      this.loading = false;
      this.loadError = '';
      return;
    }
    router.back();
  }

  onBackPress(): boolean {
    if (this.selectedFile === '') {
      return false;
    }
    this.goBack();
    return true;
  }

  build() {
    Column() {
      this.buildHeader()
      if (this.selectedFile === '') {
        this.buildList()
      } else {
        this.buildDetail()
      }
    }
    .width('100%')
    .height('100%')
    .backgroundColor($r('app.color.sidebar_fill'))
    .expandSafeArea([SafeAreaType.SYSTEM], [SafeAreaEdge.BOTTOM])
  }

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
        .onClick(() => {
          this.goBack();
        })

        Text(this.titleText())
          .fontSize(20)
          .fontWeight(FontWeight.Bold)
          .fontColor($r('app.color.text_primary'))
          .layoutWeight(1)
          .maxLines(1)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .margin({ left: 8 })
      }
      .width('100%')
      .constraintSize({ maxWidth: 720 })
      .height(56)
      .padding({ left: 10, right: 16 })
      .alignItems(VerticalAlign.Center)
    }
    .width('100%')
    .height(56)
    .alignItems(HorizontalAlign.Center)
  }

  @Builder
  private buildList() {
    Scroll() {
      Column() {
        Column() {
          Column() {
            Row({ space: 14 }) {
              SymbolGlyph($r('sys.symbol.doc_text'))
                .fontSize(34)
                .fontColor([$r('app.color.brand')])
                .flexShrink(0)

              Column({ space: 4 }) {
                Text('更新日志')
                  .fontSize(22)
                  .fontWeight(FontWeight.Bold)
                  .fontColor($r('app.color.text_primary'))
                Text('各版本发布说明按从新到旧排列')
                  .fontSize(12)
                  .fontColor($r('app.color.text_secondary'))
                  .lineHeight(18)
              }
              .layoutWeight(1)
              .alignItems(HorizontalAlign.Start)
            }
            .width('100%')
          }
          .width('100%')
          .padding(18)
          .backgroundColor($r('app.color.surface'))
          .borderRadius(24)
          .border({ width: 1, color: $r('app.color.divider') })
          .alignItems(HorizontalAlign.Start)

          Text('全部版本 · ' + RELEASE_NOTES.length.toString() + ' 篇')
            .fontSize(13)
            .fontWeight(FontWeight.Medium)
            .fontColor($r('app.color.text_secondary'))
            .width('100%')
            .padding({ left: 4 })
            .margin({ top: 16, bottom: 8 })

          Column() {
            ForEach(RELEASE_NOTES, (item: ReleaseNoteItem, index: number) => {
              if (index > 0) {
                Divider()
                  .strokeWidth(0.5)
                  .color($r('app.color.divider'))
                  .margin({ left: 56 })
              }
              Row({ space: 12 }) {
                Row() {
                  SymbolGlyph($r('sys.symbol.doc_text'))
                    .fontSize(21)
                    .fontColor([$r('app.color.brand')])
                }
                .width(28)
                .height(40)
                .justifyContent(FlexAlign.Center)

                Column({ space: 3 }) {
                  Text(item.title)
                    .fontSize(15)
                    .fontWeight(FontWeight.Medium)
                    .fontColor($r('app.color.text_primary'))
                    .width('100%')
                  Text('查看发布说明')
                    .fontSize(12)
                    .fontColor($r('app.color.text_secondary'))
                    .width('100%')
                }
                .layoutWeight(1)
                .alignItems(HorizontalAlign.Start)

                SymbolGlyph($r('sys.symbol.chevron_right'))
                  .fontSize(15)
                  .fontColor([$r('app.color.text_quaternary')])
              }
              .width('100%')
              .padding({ left: 14, right: 14, top: 11, bottom: 11 })
              .alignItems(VerticalAlign.Center)
              .onClick(() => {
                this.loadRelease(item);
              })
            }, (item: ReleaseNoteItem) => item.file)
          }
          .width('100%')
          .backgroundColor($r('app.color.surface'))
          .borderRadius(22)
          .border({ width: 1, color: $r('app.color.divider') })
          .clip(true)
        }
        .width('100%')
        .constraintSize({ maxWidth: 720 })
        .padding({ left: 16, right: 16, top: 8, bottom: 24 })
      }
      .width('100%')
      .alignItems(HorizontalAlign.Center)
    }
    .layoutWeight(1)
    .width('100%')
    .align(Alignment.Top)
    .scrollBar(BarState.Off)
    .edgeEffect(EdgeEffect.Spring)
  }

  private loadRelease(item: ReleaseNoteItem): void {
    this.selectedFile = item.file;
    this.selectedTitle = item.title;
    this.content = '';
    this.loadError = '';
    this.loading = true;
    const context: common.Context | undefined = this.getUIContext().getHostContext();
    if (context === undefined) {
      this.loadError = '无法读取发布说明：当前页面上下文不可用';
      this.loading = false;
      return;
    }
    context.resourceManager.getRawFileContent(item.file)
      .then((data: Uint8Array) => {
        if (this.selectedFile !== item.file) {
          return;
        }
        let decoder: util.TextDecoder = util.TextDecoder.create('utf-8', { ignoreBOM: true });
        this.content = normalizeReleaseNoteMarkdown(decoder.decodeToString(data, { stream: false }));
        this.loading = false;
      })
      .catch((error: Error) => {
        if (this.selectedFile !== item.file) {
          return;
        }
        this.loadError = '无法读取发布说明：' + error.message;
        this.loading = false;
      });
  }

  @Builder
  private buildDetail() {
    Scroll() {
      Column() {
        Column() {
          if (this.loading) {
            this.buildLoading()
          } else if (this.loadError !== '') {
            Text(this.loadError)
              .fontSize(14)
              .lineHeight(21)
              .fontColor($r('app.color.text_secondary'))
              .copyOption(CopyOptions.LocalDevice)
              .width('100%')
              .padding(18)
              .backgroundColor($r('app.color.surface'))
              .borderRadius(22)
              .border({ width: 1, color: $r('app.color.divider') })
          } else {
            Column() {
              RichTextView({ content: this.content })
            }
            .width('100%')
            .padding({ left: 8, right: 8, top: 6, bottom: 6 })
            .backgroundColor($r('app.color.surface'))
            .borderRadius(22)
            .border({ width: 1, color: $r('app.color.divider') })
            .clip(true)
          }
        }
        .width('100%')
        .constraintSize({ maxWidth: 720 })
        .padding({ left: 16, right: 16, top: 8, bottom: 24 })
      }
      .width('100%')
      .alignItems(HorizontalAlign.Center)
    }
    .layoutWeight(1)
    .width('100%')
    .align(Alignment.Top)
    .scrollBar(BarState.Off)
    .edgeEffect(EdgeEffect.Spring)
  }

  @Builder
  private buildLoading() {
    Column({ space: 10 }) {
      LoadingProgress()
        .width(26)
        .height(26)
        .color($r('app.color.brand'))
      Text('正在读取发布说明…')
        .fontSize(12)
        .fontColor($r('app.color.text_secondary'))
    }
    .width('100%')
    .padding({ top: 60, bottom: 60 })
    .alignItems(HorizontalAlign.Center)
  }
}
