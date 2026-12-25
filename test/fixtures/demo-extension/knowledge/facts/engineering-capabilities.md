---
name: engineering-capabilities
kind: facts
form: facets
applies_when: 设计与编码要用到对外入口、页面导航、共享状态、开关、日志、脱敏、资源、共享组件、流程编排或模块依赖时：本项目已有的实现与用法
---

# 工程已有能力

设计与编码用到下列能力时，用这里的项目实现。公共工具能力在 `05-SystemBase/CommFunc`（`src/main/ets/index.ets`），共享 UI 组件在 `05-SystemBase/CommUI`（`src/main/ets/index.ets`，见 §6）。
业务模块不依赖 `Phone`（依据：`doc/architecture.md` 分层依赖规则），不从它那里找业务色值或组件。

## 1. 对外入口与页面导航

- 外部入口是 Ability，登记在 Phone 模块 `module.json5` 的 `abilities[]`，`exported` 控制能否被外部拉起；宿主页 Phone 的 `pages/index.ets` 是唯一 `@Entry`，持有唯一的 `Navigation`。
- 首页和“我的”是直接放进 Tab 的普通组件；从它们打开的业务页是 `NavDestination`，按名字 `pushPath`；名字在宿主 `navDestinationMap` 里映射到模块 `index.ets` 导出的 `@Builder`，新增页面改这三处：页面文件导出 builder、模块 `index.ets` 导出它、宿主映射加一个名字分支。`route_map.json` 未被 `module.json5` 引用，不算登记。
- 取栈分两种：Tab 内首屏用 `@Link navPathStack` 从宿主页接过来，二级页用 `CommFunc` 的 `NavPathContext.stack()`。不要用 `@Prop` 传栈，真机上 `pushPath` 会崩溃。“我的”页 `MineTabPage` 还没有接栈，要从它打开新页，先在 `pages/index.ets` 创建它的地方把栈传进去。`pushPath` 没有防连点封装，重复点击要由页面自己挡。

## 2. 数据存储

- `WalletMain` 的业务数据由 `data/repository/*Repository.ets` 提供，现在返回的都是写死的数据；账号数据走 `AccountManager` 的 `AccountService`，没有仓储。
- 跨页共享的内存状态用 `AppStorage`，键写在所属模块的 `*Constants`（如 `AccountConstants.STORAGE_IS_LOGGED_IN`），由该模块的服务初始化（如 `AccountService`）。

## 3. 配置项

- 功能开关写成所属模块 `shared/constant/*Constants.ets` 里的 `static readonly` 布尔常量，如 `HomeConstants.SHOW_LOCAL_CARD_SECTION`。

## 4. 本地日志

- 用 `CommFunc` 的 `Logger.debug` / `info` / `error(tag, format, ...args)`，它封装 `hilog` 并统一 domain。业务模块还没有用过，`Phone` 直接调 `hilog`；新代码用 `Logger`。

## 5. 敏感数据处理

- 手机号、账号脱敏用 `CommFunc` 的 `MaskUtil.maskPhone` / `maskAccount`，目前还没有业务代码调用。两者不够用时，新的脱敏算法加在 `MaskUtil`，不写进业务模块，依据是 `doc/module-catalog.yaml` 的 `CommFunc` 一条；同一条把何时写入存储归业务侧。哪些内容输出前必须排除或脱敏、哪些能存，按企业规约 SEC-01。
- `MaskUtil` 只生成展示值：`maskPhone` 留前 3 后 4，`maskAccount` 留首尾各 2，中间打码，不可逆，不能当业务身份用；长度不超过 7（手机号）或 4（账号）时原样返回，短标识要另行排除或确定规则，不能当成已脱敏。
- 工程没有现成的受保护持久化封装。`Phone` 的 `backup_config.json` 允许系统备份恢复，新增落盘数据时要判断它该不该进系统备份。

## 6. 资源

- **图片与图标**：系统图标写 `SymbolGlyph($r('sys.symbol.<名字>'))`，现有页面都这样用；已归档图片在所属模块的 `resources/base/media/`，如 `02-Feature/WalletMain/src/main/resources/base/media/`。
- **文案**：标题和提示在所属模块的 `resources/base/element/string.json`。“我的”页六行列表和添卡页的卡种名不在那里，是 `MineRepository.ets`、`CardRepository.ets` 里的中文字面量；`string.json` 里对应的 `mine_finance_*`、`mine_setting_*`、`card_cat_*` 没有代码引用，只改它界面不变。改这几处文案时，把模型里的 `name` 改成 `Resource`（参照 `ServiceEntry`），仓储改为引用对应的键，再改键的值，不要换成另一个字面量。
- **颜色**：改现有业务页沿用所在模块自己的颜色，如 `WalletMain` 的 `brand_primary`。`CommUI` 的 `comm_*` 键目前只有 `CommUI` 自己在用，其中 `comm_primary_blue` 与 `brand_primary` 色值不同，不要混用。`CommColors` 只有定义和导出，还没有代码引用它。
- **共享组件**：从 `@aspect/CommUI` 引入。`SectionCard`、`showToast` 已有业务页使用，`ActionListItem` 与 `Maison*` 系列还没有。
- **多语言与深色**：业务模块只有 `base` 目录，没有英文和深色资源；`Phone` 的 `zh_CN` 只有壳层字符串，`dark` 只有启动页背景色。要求中英文齐备时须新建目录，算进工作量。
- **方向**：现有页面（含宿主页 `pages/index.ets`）和 `CommUI` 组件的 `margin`、`padding` 仍用 `left:` / `right:`，全仓还没有用过 Localized 系列入参；水平对齐已用 `HorizontalAlign.Start`。哪些文件要核、要换，按企业规约 UX-01，要换的算进工作量。

## 7. 流程与页面编排

- 编排 SDK 是 `libs/framework-1.0.0.har`，依赖名 `framework`，与仓库根目录的 `framework/` 目录是两回事。工程根、`Phone`、`WalletMain` 三处 `oh-package.json5` 都已声明它，全仓 `.ets` 源码还没有用过。现在的页面都是简单独立操作，直接调服务或仓储。
- 要不要采用，按企业 `design-patterns/` 两份模式的“什么时候不该用”判断。
- 采用时，上下文由发起这段流程的业务服务或交互封装创建并持有，页面组件不持有；需要跨页保留的状态仍按第 2 节放 `AppStorage`。这是本工程拟定的归属，首个采用者要在设计里写明并复核。
