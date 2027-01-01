# script.arcticfuse.focus

Arctic Fuse 3 皮肤的可选焦点助手，同时面向其它皮肤提供通用接口：

- OSD 播放列表 / 海报墙 / 集数列表：把焦点定位到正在播放或上次播放的影片/剧集
- 跨 CoreELEC 强制重启恢复焦点：后台服务与重启助手把上次播放项原子落盘，重启后仍可定位（1.7.0）
- OSD 音频/字幕流面板：打开时定位到已勾选的音轨/字幕，无可见滚动
- CoreELEC 强制重启：电源菜单使用的 `reboot -f` 助手

皮肤端不是硬依赖——未安装本插件时皮肤照常运行，只是不会自动定位/不再需要重启助手。

## 安装

1. 下载 [Releases](https://github.com/caiwx86/script.arcticfuse.focus/releases) 中对应版本的 `script.arcticfuse.focus-<version>.zip`
2. Kodi → 插件 → 从 zip 安装
3. 首次安装或升级到 1.7.0 后需重启一次 Kodi，让后台服务 `service.py` 启动；之后无需重启

> **preview 预览版**：`preview` 分支构建，标记为 Pre-release，用于手动测试；确认后再并入 `main`。

## 皮肤端调用

### 1. OSD 音频/字幕流面板（无可见滚动）

默认窗口/控件 id 为 Arctic Fuse 3：audio = 1146/6206，subtitle = 1147/6207。

```xml
<!-- 音频面板：插件自己打开窗口并在 2 秒后把焦点移到已勾选音轨 -->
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

`stream_prepare` 只写入目标位置并安排 2 秒后的定位，不打开窗口。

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

<!-- 集数列表 / 影片列表（容器 id = 视图 id，如 501 / 581）；默认按播放完成状态聚焦 -->
<onfocus condition="System.HasAddon(script.arcticfuse.focus)">RunScript(script.arcticfuse.focus,list,$PARAM[id])</onfocus>
<!-- 仅按上次播放聚焦：RunScript(script.arcticfuse.focus,list,$PARAM[id],lastplayed) -->

<!-- 可选：在播放开始时主动刷新持久化的上次播放记录 -->
<onplay>RunScript(script.arcticfuse.focus,remember)</onplay>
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

### wall / list 模式（海报墙与集数列表）

| 步骤 | 说明 |
|---|---|
| 1 | 等容器有条目（最多 3 秒，100ms 轮询），且当前停在第 1 项时才定位；用户已手动移动过焦点则不抢焦点 |
| 2 | 按优先级构造目标：正在播放的影片 → 持久化的上次播放记录 → 视频库 `lastplayed` 最近项 |
| 3 | 通过 `Container(id).ListItemAbsolute(i).DBID` 扫描容器定位索引；无 DBID 的插件列表（如 TMDbHelper）按文件/标题+季集号匹配 |
| 4 | 校验影片/剧集类型，避免 movieid 与 episodeid 撞号；已在该项上则不重复聚焦 |

### list 模式的播放完成状态定位（1.7.1）

`RunScript(script.arcticfuse.focus,list,<container id>[,progress|lastplayed])` 默认 `progress`：

1. 从 `Container(id).FolderPath` 解析剧集与季，再用 `VideoLibrary.GetEpisodes` 读取每集的 `playcount` / `lastplayed` / `resume`（容器本身不提供 `PlayCount` 信息标签）。
   - 普通季目录：`videodb://tvshows/titles/233/2/` → 取该季剧集；
   - 「全部剧集」/特殊视图：季段为负数（如 `videodb://tvshows/titles/158/-2/?tvshowid=158&xsp=...`）或带 `xsp` 过滤 → 取该剧全部剧集，容器条目与剧集记录按 DBID 对应；
   - 路径只带 seasonid 时，用容器首个有效 DBID 调 `GetEpisodeDetails` 反查季号再取该季剧集。
2. 选集规则（1.7.4）——以 `playcount` 判断是否看完：
   - 以列表中**最后一个已看完**（`playcount > 0`）的集数为**下界**，只在它之后的集数里选目标；
   - 下界之后存在多个未看完（`playcount == 0`，含看过未看完）→ 聚焦其中**最靠前**的那一集（已看完的跳看集不会再被选回）；
   - 下界之后没有未看完的集数（含全部看完）→ 回退到「上次播放」锚点（正在播放 → 持久化记录 → 数据库最近播放 → 容器内 `lastplayed` 最新）。
   - 若列表里一集都没看完，下界为列表开头，等价于聚焦第一个未看完的集数。
3. 非季目录（电影墙/插件列表）自动回退到普通的「上次播放」逻辑；传 `lastplayed` 参数可强制关闭完成状态判断。
   - 容器下标：`Container.NumItems` 不含开头的 `..` 上级目录项，但 `ListItemAbsolute(i)` 下标包含它（真实条目在 `1..NumItems`），脚本固定按 `NumItems + 1` 读取并剔除尾部空占位，避免漏掉最后一集。
4. 首次打开季目录时若容器条目仍异步绑定，脚本会等待 0.5 秒（50ms 轮询）并安排一次 1 秒后的重试，避免在列表尚未就绪时误判。
5. 聚焦前会等待容器加载到完整数量（电影墙对比 `VideoLibrary.GetMovies` 总数、季目录对比该季集数；过滤视图按 0.5 秒静默判断），完整数量满足后仅需 0.2 秒稳定与两次一致的目标索引即执行 `SetFocus`，兼顾速度与防跳动。

### 跨 CoreELEC 强制重启持久化（1.7.0）

`reboot -f` 跳过 Kodi 正常关停流程，视频库的 `lastplayed` 可能来不及更新。为此插件新增：

- `service.py`（Kodi 启动时自动运行）：播放开始后通过 `Player.GetItem` 读取影片/剧集信息，原子写入 `special://profile/addon_data/script.arcticfuse.focus/last_played.json`（临时文件 + `fsync` + `os.replace` + 目录 `fsync`）
- `reboot` 模式：执行 `sync; reboot -f` 前再次刷新记录并 `os.sync()`；`android` 模式同样适用
- `remember` 模式：供皮肤在播放开始时主动刷新（可选）

重启后打开海报墙或集数列表，焦点会按这份记录恢复，不依赖 Kodi 数据库是否完成落盘。

## 兼容性

- Kodi 19+（`xbmc.python` 3.0.0），在 Kodi 21 Omega / CoreELEC 21 上开发与验证
- 纯 Python 标准库 + Kodi 内置 JSON-RPC，无第三方模块
- 所有失败都会静默跳过（只写日志），不会影响播放

## 已知边界

- wall / list 的触发时机是容器获得焦点且停在第 1 项时；已在目标条目上或用户已手动导航时不会跳转
- 容器扫描上限为 400 项；超过 400 项时只覆盖前 400 项
- 首次安装或升级到 1.7.0 后需重启一次 Kodi 才会启动后台服务；在此之前若发生未经重启助手的硬断电，仍可能来不及落盘
- 超大流列表（如 30+ 字幕）远距离定位依赖 Kodi 列表重新绘制；个别构建的截图/首帧可能只画出相邻行，重新聚焦一次即恢复

## 迁移来源

本插件合并了 `skin.arctic.fuse.3` 仓库（omega 主线）中以下辅助功能，皮肤主线暂未切换，待手动测试确认后再并入：

- `script.aio.osd`（OSD 音频/字幕面板按当前流定位）
- `script.aio.reboot`（CoreELEC 强制重启）

## 许可证

MIT，见 [LICENSE](LICENSE)。
