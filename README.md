# script.arcticfuse.focus

Arctic Fuse 3 皮肤的可选焦点助手，同时面向其它皮肤提供通用接口：

- OSD 播放列表 / 海报墙：把焦点定位到正在播放或上次播放的剧集（原有功能）
- OSD 音频/字幕流面板：打开时定位到已勾选的音轨/字幕，无可见滚动（本次迁移）
- CoreELEC 强制重启：电源菜单使用的 `reboot -f` 助手（本次从 `script.aio.reboot` 迁移）

皮肤端不是硬依赖——未安装本插件时皮肤照常运行，只是不会自动定位/不再需要重启助手。

## 安装

1. 下载 [Releases](https://github.com/caiwx86/script.arcticfuse.focus/releases) 中对应版本的 `script.arcticfuse.focus-<version>.zip`
2. Kodi → 插件 → 从 zip 安装
3. 无需重启

> **preview 预览版**：`preview` 分支构建，标记为 Pre-release，用于手动测试；确认后再并入 `main`。

## 皮肤端调用

### 1. OSD 音频/字幕流面板（无可见滚动）

默认窗口/控件 id 为 Arctic Fuse 3：audio = 1146/6206，subtitle = 1147/6207。

```xml
<!-- 音频面板：插件自己打开窗口并在 1 秒后把焦点移到已勾选音轨 -->
<onfocus condition="System.HasAddon(script.arcticfuse.focus)">RunScript(script.arcticfuse.focus,stream,audio)</onfocus>

<!-- 字幕面板 -->
<onfocus condition="System.HasAddon(script.arcticfuse.focus)">RunScript(script.arcticfuse.focus,stream,subtitle)</onfocus>
```

其它皮肤传入自己的窗口/控件 id 与可见行数阈值：

```xml
<!-- stream, <audio|subtitle>, [window id], [list control id], [threshold] -->
<onfocus condition="System.HasAddon(script.arcticfuse.focus)">RunScript(script.arcticfuse.focus,stream,audio,1200,7000,5)</onfocus>
```

若皮肤自己负责 `ActivateWindow`（推荐，最稳）：

```xml
<onfocus>RunScript(script.arcticfuse.focus,stream_prepare,audio,1200,7000,5)</onfocus>
<onfocus>ActivateWindow(1200)</onfocus>
```

`stream_prepare` 只写入目标位置并安排 1 秒后的定位，不打开窗口。

行为：

| 选项数 | 定位 |
|---|---|
| ≤ threshold（默认 5） | 目标为第 1 项，从顶部完整显示 |
| > threshold | 目标为当前已勾选的流，面板打开即包含该行 |

定位由 `AlarmClock` 在 Kodi 主线程执行 `SetFocus(list, target, absolute)`，不会出现滚动动画。

### 2. OSD 播放列表 / 海报墙（原有功能）

```xml
<!-- 打开 OSD 播放列表时直接带焦点（无跳变） -->
<ondown condition="System.HasAddon(script.arcticfuse.focus)">RunScript(script.arcticfuse.focus,open,1140,7000)</ondown>
<ondown condition="!System.HasAddon(script.arcticfuse.focus)">ActivateWindow(1140)</ondown>

<!-- 兜底：窗口以其它方式打开时再补一次定位 -->
<onload condition="System.HasAddon(script.arcticfuse.focus)">RunScript(script.arcticfuse.focus,playlist,7000)</onload>

<!-- 海报墙（容器 id = 视图 id，如 512） -->
<onfocus condition="System.HasAddon(script.arcticfuse.focus)">RunScript(script.arcticfuse.focus,wall,$PARAM[id])</onfocus>
```

### 3. CoreELEC 强制重启（原 script.aio.reboot）

```xml
<onclick>RunScript(script.arcticfuse.focus,reboot,reboot)</onclick>
<onclick>RunScript(script.arcticfuse.focus,reboot,android)</onclick>
```

- `reboot`：跳过 Kodi 关停流程，`sync; reboot -f` 立即重启
- `android`：先运行 `/usr/sbin/rebootfromnand`，2 秒后强制重启

## 行为说明

### open 模式

以 `ActivateWindowAndFocus(window, control, index)` 打开窗口：窗口出现时焦点已经在正在播放的条目上，没有可见跳变。

### playlist 模式

| 步骤 | 说明 |
|---|---|
| 1 | 等目标容器出现条目（最多 3 秒，100ms 轮询），避免列表异步绑定把光标重置 |
| 2 | 读 `VideoPlayer.PlaylistPosition`（1 起算），换算成 0 起算索引 |
| 3 | 执行 `SetFocus(<control>, <index>, absolute)` 按绝对位置定位 |
| 4 | `PlaylistLength <= 1`（季视图回退）时不做任何操作 |

### wall 模式

| 步骤 | 说明 |
|---|---|
| 1 | 从墙上首个条目的 DBID 反查 `tvshowid` / `season` |
| 2 | `VideoLibrary.GetEpisodes` 取该季剧集（按集数升序） |
| 3 | 优先聚焦**正在播放**的剧集；否则聚焦 `lastplayed` 最近的剧集 |
| 4 | 已在该项上则不重复聚焦；非剧集列表（电影墙/演员墙）自动无操作 |

## 兼容性

- Kodi 19+（`xbmc.python` 3.0.0），在 Kodi 21 Omega / CoreELEC 21 上开发与验证
- 纯 Python 标准库 + Kodi 内置 JSON-RPC，无第三方模块
- 所有失败都会静默跳过（只写日志），不会影响播放

## 已知边界

- 墙视图按「集数升序」计算索引；如果季视图改成其它排序，索引可能偏移
- 墙视图触发时机是容器获得焦点时；已在目标海报上时不会重复跳转
- 超大流列表（如 30+ 字幕）远距离定位依赖 Kodi 列表重新绘制；个别构建的截图/首帧可能只画出相邻行，重新聚焦一次即恢复

## 迁移来源

本插件合并了 `skin.arctic.fuse.3` 仓库（omega 主线）中以下辅助功能，皮肤主线暂未切换，待手动测试确认后再并入：

- `script.aio.osd`（OSD 音频/字幕面板按当前流定位）
- `script.aio.reboot`（CoreELEC 强制重启）

## 许可证

MIT，见 [LICENSE](LICENSE)。
