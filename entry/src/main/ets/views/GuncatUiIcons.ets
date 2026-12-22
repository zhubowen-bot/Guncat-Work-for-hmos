// 折叠/展开箭头。
//
// 这里刻意用系统的矢量图标(SymbolGlyph)而不是 Unicode 字形: `⌃` / `⌄` 这类字符在不同字体下
// 大小、基线差异极大, 真机上表现为"右下角一个小小的尖、又没和标题对齐"。项目里
// ChatBubbleView 的工具行已经在用 sys.symbol.chevron_up/down, 可用性有保证。
@Component
export struct GuncatUiChevron {
  @Prop up: boolean = false;
  @Prop iconSize: number = 14;
  @Prop color: string = '#8F8F8F';

  build() {
    SymbolGlyph(this.up ? $r('sys.symbol.chevron_up') : $r('sys.symbol.chevron_down'))
      .fontSize(this.iconSize)
      .fontColor([this.color])
      // 真机事故: Row 里"固定尺寸图标 + layoutWeight 文本"时, 图标的布局宽度偶尔会被压到 0,
      // 于是文本左移、和图标叠在一起(截图上就是"图标压在标题第一个字上")。
      // flexShrink(0) + 最小尺寸约束保证图标永远占住自己的位置。
      .flexShrink(0)
      .constraintSize({ minWidth: this.iconSize, minHeight: this.iconSize })
  }
}

// 图标位(无底色)。
//
// 图标直接落在卡片/页面底色上, 不加任何圆形或纯色底托; 这里只负责固定尺寸与防挤压
// (flexShrink(0) + minWidth/minHeight), 避免 Row 布局时被压到 0 宽而与相邻文本重叠。
@Component
export struct GuncatUiIconBadge {
  @Prop name: string = 'dot';
  // 不能叫 size: CustomComponent 已内置 size(value: SizeOptions)
  @Prop badgeSize: number = 20;
  @Prop color: ResourceColor = '#4176E6';

  build() {
    Row() {
      GuncatUiIcon({ name: this.name, iconSize: this.badgeSize, color: this.color })
    }
    .width(this.badgeSize)
    .height(this.badgeSize)
    .constraintSize({ minWidth: this.badgeSize, minHeight: this.badgeSize })
    .flexShrink(0)
    .justifyContent(FlexAlign.Center)
  }
}

// 交互模式 (Intelligent UI) 图标。
//
// 使用 HarmonyOS 系统自带 SymbolGlyph 矢量图标: 单色、无底托、不依赖 emoji 或 Unicode 字形。
// 名字取自组件清单里 `Icon(name)` 的取值域; 未知名字(包括模型误传的 emoji/字符)统一退回中性圆点,
// 绝不会把原字符当图标渲染出来。
@Component
export struct GuncatUiIcon {
  @Prop name: string = 'dot';
  // 不能叫 size: CustomComponent 已经内置了 size(value: SizeOptions) 属性, 同名会冲突
  @Prop iconSize: number = 14;
  // ResourceColor 而不是 string: 这样调用方既能传十六进制(模型给的图标色/调色板色),
  // 也能传 $r('app.color.brand') 这类主题色 —— 深色模式下才跟着变
  @Prop color: ResourceColor = '#8F8F8F';

  build() {
    SymbolGlyph(GuncatUiIcon.symbol(this.name))
      .fontSize(this.iconSize)
      .fontColor([this.color])
      // 同 GuncatUiChevron: 图标在 Row 里绝不能被挤压(挤压会让它和相邻文本重叠)
      .flexShrink(0)
      .constraintSize({ minWidth: this.iconSize, minHeight: this.iconSize })
  }

  // 名称 → 系统符号资源。只使用 SDK sysResource 中确实存在的符号, 避免缺失时静默空白。
  static symbol(name: string): Resource {
    switch (name) {
      case 'check':
        return $r('sys.symbol.checkmark');
      case 'success':
      case 'done':
        return $r('sys.symbol.checkmark_circle_fill');
      case 'close':
        return $r('sys.symbol.xmark');
      case 'error':
        return $r('sys.symbol.xmark_circle_fill');
      case 'delete':
        return $r('sys.symbol.trash');
      case 'add':
      case 'plus':
        return $r('sys.symbol.plus');
      case 'remove':
      case 'minus':
        return $r('sys.symbol.minus');
      case 'arrow-right':
      case 'next':
        return $r('sys.symbol.arrow_right');
      case 'arrow-left':
      case 'back':
        return $r('sys.symbol.arrow_left');
      case 'arrow-up':
      case 'up':
      case 'trend-up':
        return $r('sys.symbol.arrow_up');
      case 'arrow-down':
      case 'down':
      case 'trend-down':
        return $r('sys.symbol.arrow_down');
      case 'chevron-up':
      case 'collapse':
        return $r('sys.symbol.chevron_up');
      case 'chevron-down':
      case 'expand':
        return $r('sys.symbol.chevron_down');
      case 'chart':
      case 'bar':
      case 'bar-chart':
        return $r('sys.symbol.histogram');
      case 'line-chart':
      case 'trend':
        return $r('sys.symbol.data_line');
      case 'pie':
      case 'pie-chart':
        return $r('sys.symbol.data_proportion');
      case 'table':
      case 'grid':
        return $r('sys.symbol.grid');
      case 'list':
        return $r('sys.symbol.list_bullet');
      case 'search':
      case 'find':
        return $r('sys.symbol.magnifyingglass');
      case 'star':
      case 'favorite':
        return $r('sys.symbol.star');
      case 'heart':
      case 'like':
        return $r('sys.symbol.heart');
      case 'share':
        return $r('sys.symbol.share');
      case 'download':
      case 'save':
        return $r('sys.symbol.download');
      case 'edit':
      case 'write':
        return $r('sys.symbol.square_and_pencil');
      case 'info':
      case 'note':
        return $r('sys.symbol.info_circle');
      case 'warning':
      case 'alert':
        return $r('sys.symbol.exclamationmark_triangle_fill');
      case 'clock':
      case 'time':
        return $r('sys.symbol.clock');
      case 'calendar':
      case 'date':
        return $r('sys.symbol.calendar');
      case 'user':
      case 'person':
      case 'people':
        return $r('sys.symbol.person');
      case 'home':
        return $r('sys.symbol.house');
      case 'settings':
      case 'config':
        return $r('sys.symbol.gearshape');
      case 'sparkle':
      case 'ai':
      case 'magic':
        return $r('sys.symbol.wand_and_stars');
      case 'refresh':
      case 'reload':
      case 'sync':
        return $r('sys.symbol.arrow_clockwise');
      case 'filter':
        return $r('sys.symbol.funnel');
      case 'sort':
      case 'order':
        return $r('sys.symbol.sort');
      case 'money':
      case 'price':
      case 'cost':
        return $r('sys.symbol.yuansign_circle');
      case 'tag':
        return $r('sys.symbol.label');
      case 'flag':
        return $r('sys.symbol.flag');
      case 'target':
      case 'goal':
        return $r('sys.symbol.dart_target');
      case 'file':
      case 'document':
        return $r('sys.symbol.doc_text');
      case 'folder':
      case 'dir':
        return $r('sys.symbol.folder');
      case 'book':
      case 'read':
        return $r('sys.symbol.book');
      case 'mail':
      case 'email':
        return $r('sys.symbol.envelope');
      case 'phone':
      case 'call':
        return $r('sys.symbol.phone');
      case 'globe':
      case 'web':
        return $r('sys.symbol.compass');
      case 'link':
        return $r('sys.symbol.link');
      case 'location':
      case 'place':
      case 'map':
        return $r('sys.symbol.map');
      case 'image':
      case 'photo':
      case 'picture':
        return $r('sys.symbol.picture');
      case 'play':
        return $r('sys.symbol.play');
      case 'pause':
        return $r('sys.symbol.pause');
      case 'lock':
      case 'secure':
        return $r('sys.symbol.lock');
      case 'code':
        return $r('sys.symbol.code');
      case 'cart':
      case 'buy':
        return $r('sys.symbol.cart');
      case 'box':
      case 'package':
      case 'product':
        return $r('sys.symbol.archivebox');
      case 'idea':
      case 'bulb':
      case 'insight':
        return $r('sys.symbol.lightbulb');
      case 'question':
      case 'help':
        return $r('sys.symbol.questionmark_circle');
      case 'dot':
      case 'point':
      default:
        return $r('sys.symbol.dot');
    }
  }
}
