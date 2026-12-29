import { router, promptAction } from '@kit.ArkUI';
import { common } from '@kit.AbilityKit';
import { StorageManager } from '../data/StorageManager';
import { StorageCleanupTarget } from '../common/StorageCleanupPolicy';
import { StorageCleanupSettings } from '../service/StorageCleanupSettings';
import { StorageSnapshot, StorageSpaceService } from '../service/StorageSpaceService';
import { SettingsSession } from '../viewmodel/SettingsSession';
import { ChatViewModel } from '../viewmodel/ChatViewModel';

const CLEANUP_SCOPES: string[] = ['all', '30', '90', '180', '365', 'custom'];
const CLEANUP_DAYS: number[] = [30, 90, 180, 365];

@Entry
@Component
struct StorageSpacePage {
  @State private view: string = 'overview';
  @State private snapshot: StorageSnapshot = new StorageSnapshot();
  @State private loading: boolean = false;
  @State private detailsLoading: boolean = false;
  private scanInProgress: boolean = false;
  private refreshPending: boolean = false;
  @State private error: string = '';
  @State private busy: boolean = false;
  @State private autoEnabled: boolean = false;
  @State private autoFiles: boolean = false;
  @State private days: number = 90;
  @State private selectHistory: boolean = false;
  @State private selectFiles: boolean = false;
  @State private selectCache: boolean = false;
  @State private historyScope: string = 'all';
  @State private filesScope: string = 'all';
  @State private historyTargets: StorageCleanupTarget[] = [];
  @State private workspaceTargets: StorageCleanupTarget[] = [];
  @State private selectedHistoryIds: string[] = [];
  @State private selectedWorkspaceIds: string[] = [];
  @State private pickerIds: string[] = [];
  private ctx: common.UIAbilityContext | null = null;
  private vm: ChatViewModel | null = null;

  aboutToAppear(): void {
    this.ctx = getContext(this) as common.UIAbilityContext;
    this.vm = SettingsSession.current();
    this.loadSettings();
    this.refresh();
  }
  onBackPress(): boolean {
    if (this.view === 'history-picker' || this.view === 'files-picker') { this.view = 'clean'; return true; }
    if (this.view !== 'overview') { this.view = 'overview'; return true; }
    return false;
  }
  private async loadSettings(): Promise<void> {
    if (this.ctx === null) { return; }
    this.autoEnabled = await StorageManager.loadBoolean(this.ctx, StorageCleanupSettings.ENABLED, false);
    this.autoFiles = await StorageManager.loadBoolean(this.ctx, StorageCleanupSettings.WORKSPACES, false);
    this.days = await StorageCleanupSettings.days(this.ctx);
  }
  private openView(target: string): void {
    this.view = target;
    if (target === 'clean') { this.loadCleanupTargets(); }
  }
  private loadCleanupTargets(): void {
    if (this.vm === null) { return; }
    try {
      this.historyTargets = this.vm.storageHistoryTargets();
      this.workspaceTargets = this.vm.storageWorkspaceTargets();
      this.selectedHistoryIds = this.retainExistingIds(this.selectedHistoryIds, this.historyTargets);
      this.selectedWorkspaceIds = this.retainExistingIds(this.selectedWorkspaceIds, this.workspaceTargets);
    } catch (e) {
      this.error = '无法读取可清理项目，请稍后重试';
    }
  }
  private retainExistingIds(ids: string[], targets: StorageCleanupTarget[]): string[] {
    let kept: string[] = [];
    for (let i: number = 0; i < ids.length; i++) {
      let exists: boolean = false;
      for (let j: number = 0; j < targets.length; j++) {
        if (ids[i] === targets[j].id && !targets[j].locked) { exists = true; break; }
      }
      if (exists) { kept.push(ids[i]); }
    }
    return kept;
  }
  private scopeDays(scope: string): number {
    for (let i: number = 0; i < CLEANUP_DAYS.length; i++) {
      if (scope === CLEANUP_DAYS[i].toString()) { return CLEANUP_DAYS[i]; }
    }
    return 0;
  }
  private scopeLabel(scope: string): string {
    if (scope === 'all') { return '全部'; }
    if (scope === 'custom') { return '自定义'; }
    return scope + ' 天前';
  }
  private matchesScope(target: StorageCleanupTarget, scope: string, selectedIds: string[]): boolean {
    if (target.locked) { return false; }
    if (scope === 'all') { return true; }
    if (scope === 'custom') { return selectedIds.indexOf(target.id) >= 0; }
    let days: number = this.scopeDays(scope);
    return days > 0 && target.time > 0 && target.time < Date.now() - days * 86400000;
  }
  private historyIdsForCleanup(): string[] {
    let ids: string[] = [];
    for (let i: number = 0; i < this.historyTargets.length; i++) {
      if (this.matchesScope(this.historyTargets[i], this.historyScope, this.selectedHistoryIds)) {
        ids.push(this.historyTargets[i].id);
      }
    }
    return ids;
  }
  private workspaceIdsForCleanup(): string[] {
    let ids: string[] = [];
    for (let i: number = 0; i < this.workspaceTargets.length; i++) {
      if (this.matchesScope(this.workspaceTargets[i], this.filesScope, this.selectedWorkspaceIds)) {
        ids.push(this.workspaceTargets[i].id);
      }
    }
    return ids;
  }
  private scopeSummary(history: boolean): string {
    let count: number = history ? this.historyIdsForCleanup().length : this.workspaceIdsForCleanup().length;
    let unit: string = history ? '条对话' : '个工作区';
    let scope: string = history ? this.historyScope : this.filesScope;
    if (count === 0) { return '当前筛选下没有可清理项'; }
    if (scope === 'all') { return '将清理全部 ' + count.toString() + ' ' + unit; }
    if (scope === 'custom') { return '已勾选 ' + count.toString() + ' ' + unit; }
    return '仅清理早于 ' + scope + ' 天的 ' + count.toString() + ' ' + unit;
  }
  private openPicker(history: boolean): void {
    this.pickerIds = history ? this.selectedHistoryIds.slice() : this.selectedWorkspaceIds.slice();
    this.view = history ? 'history-picker' : 'files-picker';
  }
  private pickerTargets(): StorageCleanupTarget[] {
    return this.view === 'history-picker' ? this.historyTargets : this.workspaceTargets;
  }
  private pickerSelectable(): StorageCleanupTarget[] {
    return this.pickerTargets().filter((target: StorageCleanupTarget): boolean => !target.locked);
  }
  private togglePicker(id: string, selected: boolean): void {
    if (selected) {
      if (this.pickerIds.indexOf(id) < 0) { this.pickerIds = this.pickerIds.concat([id]); }
    } else {
      this.pickerIds = this.pickerIds.filter((value: string): boolean => value !== id);
    }
  }
  private selectAllPicker(): void {
    let all: StorageCleanupTarget[] = this.pickerSelectable();
    let ids: string[] = [];
    for (let i: number = 0; i < all.length; i++) { ids.push(all[i].id); }
    this.pickerIds = ids;
  }
  private confirmPicker(): void {
    if (this.pickerIds.length === 0) { return; }
    let ids: string[] = this.pickerIds.slice();
    if (this.view === 'history-picker') {
      this.selectedHistoryIds = ids;
      this.historyScope = 'custom';
      this.selectHistory = true;
    } else {
      this.selectedWorkspaceIds = ids;
      this.filesScope = 'custom';
      this.selectFiles = true;
    }
    this.view = 'clean';
  }
  private formatDate(ms: number): string {
    if (ms <= 0) { return '时间未知'; }
    let date: Date = new Date(ms);
    let month: string = (date.getMonth() + 1).toString();
    let day: string = date.getDate().toString();
    if (month.length < 2) { month = '0' + month; }
    if (day.length < 2) { day = '0' + day; }
    return date.getFullYear().toString() + '-' + month + '-' + day;
  }
  private async refresh(afterCleanup: boolean = false): Promise<void> {
    if (this.ctx === null) { return; }
    if (this.busy && !afterCleanup) { return; }
    if (this.scanInProgress) {
      if (afterCleanup) { this.refreshPending = true; }
      return;
    }
    this.scanInProgress = true;
    this.loading = true;
    this.detailsLoading = true;
    this.error = '';
    try {
      let result: StorageSnapshot = await StorageSpaceService.scanSummary();
      this.snapshot = result;
      this.loading = false;
      let details: StorageSnapshot = await StorageSpaceService.scanDetails(this.ctx);
      details.total = result.total;
      details.free = result.free;
      details.app = result.app;
      details.installation = result.installation;
      details.cache = result.cache;
      details.data = result.data;
      this.snapshot = details;
    } catch (e) { this.error = '无法读取存储信息，请稍后重试'; }
    finally {
      this.loading = false;
      this.detailsLoading = false;
      this.scanInProgress = false;
      if (afterCleanup) { this.loadCleanupTargets(); }
      if (this.refreshPending) {
        this.refreshPending = false;
        this.refresh(true);
      }
    }
  }
  // 清理可能跨多个 await；从操作开始到结束发生的扫描都必须以清理后的数据补扫。
  private async refreshAfterCleanup(): Promise<void> {
    if (this.scanInProgress) { this.refreshPending = true; return; }
    await this.refresh(true);
  }
  private async saveSwitch(key: string, value: boolean): Promise<void> {
    if (this.ctx === null) { return; }
    try { await StorageManager.saveBoolean(this.ctx, key, value); }
    catch (e) { this.error = '设置保存失败'; await this.loadSettings(); }
  }
  private async setAutoFiles(value: boolean): Promise<void> {
    if (value) {
      try {
        let choice: promptAction.ShowDialogSuccessResponse = await promptAction.showDialog({
          title: '同时清理工作区文件',
          message: '启用后，符合期限的旧对话及其工作区文件会在应用启动时自动删除，无法恢复。确定开启吗？',
          buttons: [{ text: '取消', color: '#6B7280' }, { text: '开启', color: '#E05252' }]
        });
        if (choice.index !== 1) { this.autoFiles = false; return; }
      } catch (e) { this.autoFiles = false; return; }
    }
    this.autoFiles = value;
    await this.saveSwitch(StorageCleanupSettings.WORKSPACES, value);
  }
  private async setDays(value: number): Promise<void> {
    if (this.ctx === null) { return; }
    try { await StorageManager.saveString(this.ctx, StorageCleanupSettings.DAYS, value.toString()); this.days = value; }
    catch (e) { this.error = '设置保存失败'; }
  }
  private async clean(): Promise<void> {
    if (this.ctx === null || this.vm === null || this.busy) { return; }
    if (!this.selectHistory && !this.selectFiles && !this.selectCache) {
      promptAction.showToast({ message: '请先选择要清理的内容' }); return;
    }
    if (this.vm.isStreaming || this.vm.isParsing) { promptAction.showToast({ message: '任务或文件解析进行中，请结束后再清理' }); return; }
    if ((this.selectHistory || this.selectFiles) && !StorageManager.conversationsLoadOk()) {
      promptAction.showToast({ message: '对话存档不可用，无法清理对话或工作区' }); return;
    }
    let historyIds: string[] = this.selectHistory ? this.historyIdsForCleanup() : [];
    let workspaceIds: string[] = this.selectFiles ? this.workspaceIdsForCleanup() : [];
    if (historyIds.length === 0 && workspaceIds.length === 0 && !this.selectCache) {
      promptAction.showToast({ message: '当前筛选下没有可清理项' }); return;
    }
    let selected: string[] = [];
    if (historyIds.length > 0) { selected.push(historyIds.length.toString() + ' 条对话'); }
    if (workspaceIds.length > 0) { selected.push(workspaceIds.length.toString() + ' 个工作区'); }
    if (this.selectCache) { selected.push('缓存'); }
    try {
      let choice: promptAction.ShowDialogSuccessResponse = await promptAction.showDialog({
        title: '确认清理',
        message: '将清理：' + selected.join('、') + '。对话和工作区文件删除后无法恢复；当前对话会保留。',
        buttons: [{ text: '取消', color: '#6B7280' }, { text: '清理', color: '#E05252' }]
      });
      if (choice.index !== 1) { return; }
    } catch (e) { return; }
    if (this.vm.isStreaming || this.vm.isParsing) { promptAction.showToast({ message: '任务或文件解析进行中，请结束后再清理' }); return; }
    this.busy = true;
    let message: string = '清理完成';
    try {
      // 先处理对话会为未一并删除的工作区落保护标记；随后定向清理文件会移除对应标记。
      if (historyIds.length > 0) { await this.vm.cleanStorageConversations(0, false, historyIds); }
      if (workspaceIds.length > 0) { await this.vm.cleanStorageWorkspaces(workspaceIds); }
      if (this.selectCache && !await StorageSpaceService.clearCache(this.ctx)) { message = '部分缓存未能清理'; }
    } catch (e) { message = '部分内容未能清理，请重试'; }
    this.busy = false;
    promptAction.showToast({ message: message });
    await this.refreshAfterCleanup();
  }
  private title(): string {
    if (this.view === 'detail') { return '占用详情'; }
    if (this.view === 'clean') { return '手动清理'; }
    if (this.view === 'auto') { return '自动清理'; }
    if (this.view === 'history-picker') { return '勾选对话'; }
    if (this.view === 'files-picker') { return '勾选工作区'; }
    return '存储空间';
  }
  build() {
    Column() {
      Row() {
        Button() { SymbolGlyph($r('sys.symbol.chevron_left')).fontSize(20).fontColor([$r('app.color.text_primary')]) }
          .width(40).height(40).backgroundColor(Color.Transparent)
          .onClick((): void => {
            if (this.view === 'overview') { router.back(); }
            else if (this.view === 'history-picker' || this.view === 'files-picker') { this.view = 'clean'; }
            else { this.view = 'overview'; }
          })
        Text(this.title()).fontSize(20).fontWeight(FontWeight.Bold).fontColor($r('app.color.text_primary'))
          .layoutWeight(1).margin({ left: 6 })
        if (this.view === 'overview') {
          Button() { SymbolGlyph($r('sys.symbol.arrow_clockwise')).fontSize(19).fontColor([$r('app.color.text_secondary')]) }
            .width(40).height(40).backgroundColor(Color.Transparent).onClick((): void => { this.refresh(); })
        }
      }.width('100%').height(56).padding({ left: 10, right: 12 }).constraintSize({ maxWidth: 720 })
      Scroll() {
        Column({ space: 16 }) {
          if (this.error !== '') { Text(this.error).fontSize(13).fontColor($r('app.color.text_secondary')).width('100%') }
          if (this.view === 'overview') { this.overview() }
          else if (this.view === 'detail') { this.detail() }
          else if (this.view === 'clean') { this.manual() }
          else if (this.view === 'auto') { this.automatic() }
          else { this.picker() }
        }.width('100%').constraintSize({ maxWidth: 720 }).padding({ left: 20, right: 20, top: 16, bottom: 36 })
      }.layoutWeight(1).width('100%').align(Alignment.Top).scrollBar(BarState.Off)
    }.width('100%').height('100%').backgroundColor($r('app.color.background'))
      .expandSafeArea([SafeAreaType.SYSTEM], [SafeAreaEdge.BOTTOM])
  }
  @Builder private overview() {
    Column({ space: 8 }) {
      Text('应用占用').fontSize(14).fontColor($r('app.color.text_secondary')).width('100%')
      Text(this.loading ? '正在计算…' : this.error !== '' && this.snapshot.total === 0 ? '暂不可用' : StorageSpaceService.size(this.snapshot.app))
        .fontSize(32).fontWeight(FontWeight.Bold).fontColor($r('app.color.text_primary')).width('100%')
      Text('占手机存储总量 ' + StorageSpaceService.percent(this.snapshot.app, this.snapshot.total))
        .fontSize(13).fontColor($r('app.color.text_secondary')).width('100%')
      Progress({ value: this.snapshot.app, total: Math.max(this.snapshot.total, 1), type: ProgressType.Linear })
        .color($r('app.color.text_primary')).width('100%').margin({ top: 8, bottom: 4 })
      Row() {
        Text('手机总容量 ' + StorageSpaceService.size(this.snapshot.total)).fontSize(12).fontColor($r('app.color.text_secondary'))
        Blank()
        Text('可用 ' + StorageSpaceService.size(this.snapshot.free)).fontSize(12).fontColor($r('app.color.text_secondary'))
      }.width('100%')
    }.width('100%').alignItems(HorizontalAlign.Start).padding({ top: 8, bottom: 14 })
    this.linkRow($r('sys.symbol.text_alignleft'), '占用详情', '查看应用、数据与缓存的构成', 'detail')
    this.linkRow($r('sys.symbol.folder'), '手动清理', '选择对话、工作区文件或缓存', 'clean')
    this.linkRow($r('sys.symbol.clock'), '自动清理', this.autoEnabled ? this.days.toString() + ' 天前的对话' : '已关闭', 'auto')
  }
  @Builder private linkRow(icon: Resource, title: string, subtitle: string, target: string) {
    Row({ space: 14 }) {
      SymbolGlyph(icon).fontSize(22).fontColor([$r('app.color.text_primary')])
      Column({ space: 4 }) {
        Text(title).fontSize(15).fontWeight(FontWeight.Medium).fontColor($r('app.color.text_primary')).width('100%')
        Text(subtitle).fontSize(12).fontColor($r('app.color.text_secondary')).width('100%')
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
      SymbolGlyph($r('sys.symbol.chevron_right')).fontSize(15).fontColor([$r('app.color.text_tertiary')])
    }.width('100%').padding({ top: 17, bottom: 17 }).onClick((): void => { this.openView(target); })
    Divider().color($r('app.color.divider')).strokeWidth(0.5)
  }
  @Builder private detailRow(label: string, size: number, total: number) {
    Row() {
      Text(label).fontSize(15).fontColor($r('app.color.text_primary')).layoutWeight(1)
      Column({ space: 3 }) {
        Text(StorageSpaceService.size(size)).fontSize(14).fontColor($r('app.color.text_primary'))
        Text(StorageSpaceService.percent(size, total)).fontSize(12).fontColor($r('app.color.text_secondary'))
      }.alignItems(HorizontalAlign.End)
    }.width('100%').padding({ top: 12, bottom: 12 })
    Divider().color($r('app.color.divider')).strokeWidth(0.5)
  }
  @Builder private detail() {
    Text('按应用总占用计算').fontSize(13).fontColor($r('app.color.text_secondary')).width('100%')
    this.detailRow('应用安装文件', this.snapshot.installation, this.snapshot.app)
    this.detailRow('应用数据', this.snapshot.data, this.snapshot.app)
    this.detailRow('缓存', this.snapshot.cache, this.snapshot.app)
    Text('应用数据明细').fontSize(17).fontWeight(FontWeight.Medium).fontColor($r('app.color.text_primary'))
      .width('100%').margin({ top: 12 })
    Text('以下为数据目录内的文件大小，占应用数据的比例；其余包含配置及其他运行数据。')
      .fontSize(12).fontColor($r('app.color.text_secondary')).width('100%')
    if (this.detailsLoading) {
      Text('正在计算数据明细…').fontSize(13).fontColor($r('app.color.text_secondary')).width('100%')
    } else {
      this.detailRow('工作区文件', this.snapshot.workspace, this.snapshot.data)
      this.detailRow('对话存档与事件日志', this.snapshot.history, this.snapshot.data)
      this.detailRow('Python 运行环境', this.snapshot.runtime, this.snapshot.data)
    }
    Text('系统统计与文件大小的计算口径可能不同，明细比例不一定相加为 100%。')
      .fontSize(12).fontColor($r('app.color.text_secondary')).width('100%')
  }
  @Builder private choiceRow(title: string, subtitle: string, checked: boolean, key: string) {
    Row({ space: 12 }) {
      Column({ space: 5 }) {
        Text(title).fontSize(15).fontWeight(FontWeight.Medium).fontColor($r('app.color.text_primary')).width('100%')
        Text(subtitle).fontSize(12).fontColor($r('app.color.text_secondary')).width('100%')
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
      Checkbox().select(checked).onChange((value: boolean): void => {
        if (key === 'history') { this.selectHistory = value; }
        else if (key === 'files') { this.selectFiles = value; }
        else { this.selectCache = value; }
      })
    }.width('100%').padding({ top: 13, bottom: 13 })
    Divider().color($r('app.color.divider')).strokeWidth(0.5)
  }
  @Builder private scopeChip(history: boolean, scope: string) {
    Text(this.scopeLabel(scope))
      .fontSize(12)
      .fontWeight((history ? this.historyScope : this.filesScope) === scope ? FontWeight.Medium : FontWeight.Normal)
      .fontColor((history ? this.historyScope : this.filesScope) === scope ?
        $r('app.color.brand') : $r('app.color.text_secondary'))
      .height(32)
      .padding({ left: 12, right: 12 })
      .borderRadius(16)
      .backgroundColor((history ? this.historyScope : this.filesScope) === scope ?
        $r('app.color.brand_light') : $r('app.color.surface'))
      .border({ width: 1, color: (history ? this.historyScope : this.filesScope) === scope ?
        $r('app.color.brand_light') : $r('app.color.divider') })
      .onClick((): void => {
        if (scope === 'custom') { this.openPicker(history); return; }
        if (history) {
          this.historyScope = scope;
          this.selectHistory = true;
        } else {
          this.filesScope = scope;
          this.selectFiles = true;
        }
      })
  }
  @Builder private scopePicker(history: boolean) {
    Scroll() {
      Row({ space: 6 }) {
        ForEach(CLEANUP_SCOPES, (scope: string) => {
          this.scopeChip(history, scope)
        }, (scope: string) => scope)
      }.padding({ right: 2 })
    }
    .scrollable(ScrollDirection.Horizontal)
    .scrollBar(BarState.Off)
    .width('100%')
    .align(Alignment.Start)
    .margin({ top: 2, bottom: 6 })
    Text(this.scopeSummary(history))
      .fontSize(12)
      .fontColor($r('app.color.text_secondary'))
      .width('100%')
      .lineHeight(18)
    if (!history) {
      Text('“30 天前”等选项只清理最近修改时间早于对应天数的整个工作区；自定义可逐组勾选。')
        .fontSize(12).fontColor($r('app.color.text_secondary')).width('100%').lineHeight(18)
    } else {
      Text('“30 天前”等选项只清理最后活动时间早于对应天数的对话；当前及运行中的对话始终保留。')
        .fontSize(12).fontColor($r('app.color.text_secondary')).width('100%').lineHeight(18)
    }
  }
  @Builder private manual() {
    Text('选择要清理的内容').fontSize(17).fontWeight(FontWeight.Medium).fontColor($r('app.color.text_primary')).width('100%')
    this.choiceRow('对话历史', '按时间筛选或逐条勾选，清理对话和事件日志，保留当前对话', this.selectHistory, 'history')
    if (this.selectHistory) { this.scopePicker(true) }
    this.choiceRow('工作区文件', '按时间筛选或逐组勾选，清理工作区中的全部文件', this.selectFiles, 'files')
    if (this.selectFiles) { this.scopePicker(false) }
    this.choiceRow('缓存', '清理临时缓存文件', this.selectCache, 'cache')
    Text('清理对话时，未选中的工作区文件会保留在文件管理中。正在执行任务时不能清理。')
      .fontSize(12).fontColor($r('app.color.text_secondary')).width('100%').lineHeight(19)
    Button(this.busy ? '正在清理…' : '清理所选内容').width('100%').height(48)
      .backgroundColor($r('app.color.text_primary')).fontColor($r('app.color.background'))
      .enabled(!this.busy).onClick((): void => { this.clean(); })
  }
  @Builder private picker() {
    Column({ space: 4 }) {
      Text(this.view === 'history-picker' ? '勾选要清理的对话' : '勾选要清理的工作区')
        .fontSize(17).fontWeight(FontWeight.Medium).fontColor($r('app.color.text_primary')).width('100%')
      Text(this.view === 'history-picker' ?
        '当前及运行中的对话会列出但不可勾选；清理对话后，对应工作区文件会保留。' :
        '每个工作区作为一组清理，组内文件不会拆分；清理工作区不会删除对话历史。')
        .fontSize(12).fontColor($r('app.color.text_secondary')).width('100%').lineHeight(18)
    }.width('100%').alignItems(HorizontalAlign.Start).margin({ bottom: 8 })
    Row({ space: 8 }) {
      Button('全选').fontSize(13).height(34).backgroundColor($r('app.color.surface'))
        .fontColor($r('app.color.text_primary')).onClick((): void => { this.selectAllPicker(); })
      Button('清空').fontSize(13).height(34).backgroundColor($r('app.color.surface'))
        .fontColor($r('app.color.text_primary')).onClick((): void => { this.pickerIds = []; })
      Blank()
      Text('已勾选 ' + this.pickerIds.length.toString() + ' 项')
        .fontSize(12).fontColor($r('app.color.text_secondary'))
    }.width('100%').alignItems(VerticalAlign.Center)
    if (this.pickerSelectable().length === 0) {
      Text('暂无可清理项').fontSize(14).fontColor($r('app.color.text_secondary'))
        .width('100%').padding({ top: 36, bottom: 36 }).textAlign(TextAlign.Center)
    } else {
      Column() {
        ForEach(this.pickerTargets(), (target: StorageCleanupTarget) => {
          Row({ space: 12 }) {
            Checkbox()
              .select(this.pickerIds.indexOf(target.id) >= 0)
              .enabled(!target.locked)
              .onChange((value: boolean): void => { this.togglePicker(target.id, value); })
            Column({ space: 4 }) {
              Text(target.title).fontSize(15).fontColor($r('app.color.text_primary'))
                .maxLines(1).textOverflow({ overflow: TextOverflow.Ellipsis }).width('100%')
              Text(target.locked ? '当前对话或运行中的任务，必须保留' : this.formatDate(target.time))
                .fontSize(12).fontColor($r('app.color.text_secondary')).width('100%')
            }.layoutWeight(1).alignItems(HorizontalAlign.Start)
          }.width('100%').padding({ top: 12, bottom: 12 }).alignItems(VerticalAlign.Center)
          Divider().color($r('app.color.divider')).strokeWidth(0.5)
        }, (target: StorageCleanupTarget) => target.id)
      }.width('100%')
    }
    Button(this.pickerIds.length === 0 ? '至少勾选 1 项' : '确定（已选 ' + this.pickerIds.length.toString() + ' 项）')
      .width('100%').height(48).margin({ top: 8 })
      .backgroundColor($r('app.color.text_primary')).fontColor($r('app.color.background'))
      .enabled(this.pickerIds.length > 0).onClick((): void => { this.confirmPicker(); })
  }
  @Builder private automatic() {
    Row({ space: 12 }) {
      Column({ space: 5 }) {
        Text('自动清理旧对话').fontSize(15).fontWeight(FontWeight.Medium).fontColor($r('app.color.text_primary')).width('100%')
        Text('应用启动后检查，当前及运行中的对话保留').fontSize(12).fontColor($r('app.color.text_secondary')).width('100%')
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
      Toggle({ type: ToggleType.Switch, isOn: this.autoEnabled }).onChange((value: boolean): void => {
        this.autoEnabled = value; this.saveSwitch(StorageCleanupSettings.ENABLED, value);
      })
    }.width('100%').padding({ top: 12, bottom: 12 })
    Divider().color($r('app.color.divider')).strokeWidth(0.5)
    Text('保留时间').fontSize(15).fontWeight(FontWeight.Medium).fontColor($r('app.color.text_primary')).width('100%')
    ForEach([30, 90, 180, 365], (value: number) => {
      Row() {
        Text(value.toString() + ' 天').fontSize(15).fontColor($r('app.color.text_primary')).layoutWeight(1)
        Radio({ value: value.toString(), group: 'retention' }).checked(this.days === value)
          .onChange((checked: boolean): void => { if (checked) { this.setDays(value); } })
      }.width('100%').height(48).onClick((): void => { this.setDays(value); })
    }, (value: number) => value.toString())
    Divider().color($r('app.color.divider')).strokeWidth(0.5)
    Row({ space: 12 }) {
      Column({ space: 5 }) {
        Text('同时清理工作区文件').fontSize(15).fontWeight(FontWeight.Medium).fontColor($r('app.color.text_primary')).width('100%')
        Text('关闭时文件保留在文件管理中；开启后旧对话文件会被删除且无法恢复。')
          .fontSize(12).fontColor($r('app.color.text_secondary')).width('100%').lineHeight(18)
      }.layoutWeight(1).alignItems(HorizontalAlign.Start)
      Toggle({ type: ToggleType.Switch, isOn: this.autoFiles }).onChange((value: boolean): void => {
        this.setAutoFiles(value);
      })
    }.width('100%').padding({ top: 12, bottom: 12 })
    Text('按对话中最近一条消息的时间计算；时间不明的对话不会自动清理。')
      .fontSize(12).fontColor($r('app.color.text_secondary')).width('100%').lineHeight(19)
  }
}
