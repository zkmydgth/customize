# MoviePilot 通知模板（NotificationTemplates）

> 本目录是 **MoviePilot 通知消息模板的唯一外置备份**。容器侧实际生效值是数据库
> `systemconfig` 表的 `NotificationTemplates` 键（界面位置：**设定 → 通知 → 通知模板**）。
> 本仓库这份用于**防丢失 + 版本留痕**：改动后按下面 SOP 同步过来。

- 导出环境：MoviePilot `v3.3.5`，Docker（overlayfs），通知渠道 Telegram（Rich Message）
- 文件：
  - `notification_templates.json` —— 机器可读，含 `setting_key` / `moviepilot_version_at_write` / `updated_at` / `value`（四个模板原文）
  - `notification_templates.md` —— 本文档：字段说明、可用变量、同步 SOP、回滚、变更记录

## 一、四个模板与键名

| 键名 | 对应通知 | 字段 |
|---|---|---|
| `organizeSuccess` | 📂 资源入库（整理成功） | `title` / `text` / `rich_message` |
| `downloadAdded` | 📥 资源下载（开始下载） | `title` / `text` / `rich_message` |
| `subscribeAdded` | 🎞 添加订阅 | `title` / `text` / `rich_message` |
| `subscribeComplete` | 🏆 订阅完成 | `title` / `text` / `rich_message`（标题/页脚按 `msgstr` 区分订阅与洗版） |

每个场景可配置三个字段：

- `title` / `text`：纯文本标题与正文，非 Telegram 渠道及纯文本回退使用（`text` 同时是富文本失败时的回退来源）。
- `rich_message`：Telegram Rich HTML 模板。显式自定义富文本固定按 HTML 校验并自动转义变量；禁止 `safe` / `attr` / `format` 过滤器，禁止注释/脚本/未知属性；`a` / `img` 只接受 http(s) URL；支持受限标签集（`p` `b` `strong` `i` `em` `u` `s` `code` `pre` `blockquote` `h1`–`h6` `footer` `table` `thead` `tbody` `tr` `th` `td` `a` `img` `details` `summary` 等，表格 `bordered` / `striped` 布尔属性可用）。
- 字段缺省时继承系统默认；空字符串显式清空对应字段。保存必须携带读取时的 `expected_revision`；Agent 侧通过 `config.system.update`（`setting_key=NotificationTemplates`，`operation=replace` 或 `merge_dict`）写入，写后必须用 `config.system.get` 回读核验。

## 二、当前模板内容（v3.3.5）

### organizeSuccess（入库成功）
- 标题：媒体标题（音乐附曲序 `#N`）+ 季集/季号 + `已入库`；**多集礼包不显示单集标题**（单集才显示，避免 S01E01-E03 只标出首集名）。
- 纯文本：音乐信息（艺术家/专辑/音质/曲序）；季集 + 分集名 + 播出日期 + 分类；平台中文名；文件数与总大小；规格行（`resource_term` + `videoCodec` + `audioCodec`，`videoCodec` 常已含位深如 `HEVC 10bit`，不再重复输出 `videoBit`）；清理失败提示（`__transferinfo__.cleanup_error`，截断 120）；多来源链接（详情 / TMDB / IMDb / 豆瓣 / Bangumi）；剧情简介（清 HTML、截断 160）。
- 富文本：图片优先 `backdrop`、否则 `poster`（仅 http(s)）；标题行（含季集/分集名/播出日期）；`compact` 表格「媒体」（类型 + 分类 + 平台 + 音乐信息 + 曲序 + 规格）、「文件」（文件数 + 大小）、「链接」；告警行合并 `err_msg` 与清理失败（截断 200）；`blockquote expandable` 折叠「剧情简介」。
- `file_count` 用 `is not none` 判断，0 也会显示（v3.3.5 语义）。
- 平台名做中文映射（`CCTV-8`→央视八套、`Tencent Video`→腾讯视频、`Netflix`→网飞等，取前 2 个 `networks`），未知名称原样显示。

### downloadAdded（开始下载）
- 标题：优先 `download_episodes`（如 `S01 E01-E03`），退化用 `season_episode` / `season_fmt`；音乐附曲序 `#N`。
- 纯文本：音乐信息；集号 + 画质 + 编码；媒体行（平台/站点/大小/做种 0 仍显示/下载/完成）；促销（`volume_factor` + 剩余免费时间）；H&R（仅 `hit_and_run == "是"` 显示）；标签；发布时间与距今；种子简介（截断 120）；多来源链接（详情 / TMDB / IMDb / 豆瓣 / Bangumi / 种子页面）；剧情简介（清 HTML、截断 160）。
- 富文本：图片优先 `backdrop`、否则 `poster`；标题行（标题/曲序/类型/集号）；`compact` 表格「媒体」「规格（无值时隐藏）」「来源」（含做种 0、下载、完成、促销、H&R、标签、发布时间）「链接」；`details` 折叠种子名称与种子简介（截断 300）；`blockquote expandable` 折叠剧情简介。
- 下载历史预览不保存种子页面地址、做种/下载/完成/促销/H&R/标签等字段，预览里走默认值（0/false/空）；这些字段以真实通知或试发为准。

### subscribeAdded（添加订阅）
- 标题：媒体标题（音乐附曲序）+ 季号 + `已添加订阅`。
- 纯文本：评分、季号、平台中文名、音乐艺术家/专辑、发起用户；演员；类型（音乐为字符串数组直接 join，影视取 `genres[].name`）；首播/上映日期、时长、总集数、状态；分类；简介（清 HTML、截断 160）；多来源链接（详情 / TMDB / IMDb / 豆瓣 / Bangumi）。
- 富文本：图片优先 `backdrop`、否则 `poster`；标题行；类型/分类/平台/音乐信息/评分/用户一行；`compact` 表格「演员」「类型」「信息」「链接」（任一有值才出现）；`blockquote expandable` 折叠简介。

### subscribeComplete（订阅完成）
- 标题与富文本页脚使用 `msgstr` 区分「订阅」与「洗版」（`已完成订阅` / `已完成洗版`；页脚 `订阅已完成` / `洗版已完成`），并附季号。
- 纯文本与富文本：评分、季号、平台、音乐信息、发起用户、演员、类型、总集数/状态、简介（清 HTML、截断 160）、多来源链接、图片（backdrop 优先）。

### 编写注意（v3.3.5）
- **HTML 静态条件分支有上限**：生产校验器会展开富文本中可达的条件分支（上限 128，约相当于 7 个顺序 `{% if %}`）。不要把每个可选行都写成独立 `{% if %}`；用 `{% set x = [ ... ] | select | join(' · ') %}` 先算合并文本，再用表达式内三元（`{{ (' · ' ~ x) if x else '' }}`，输出纯文本，避免拼标签），把标签级 `{% if %}` 留给海报/链接/折叠块等少量结构分支。
- **自动转义**：富文本表达式输出会被 HTML 转义，不能依赖表达式拼 `<b>` 等标签（会显示为文本）；`H&R` 写在静态文本里要写 `H&amp;R`，写在表达式字符串里写 `H&R` 即可由自动转义处理。
- **0 值语义**：v3.3.5 保留 `seeders=0`、`file_count=0`、空 `labels`；用 `is not none` 判断是否存在（如 `{% if seeders is not none %}`），否则 0 会被真假判断隐藏。
- **表格与折叠**：`<table bordered striped compact><tbody>` 内文本必须放在 `td`/`th` 中；`details` 必须以 `summary` 开头；`blockquote expandable` 用 `pre/code` 可保留换行；`a` / `img` 仅接受 http(s) 地址（模板内先判断 `_img[:7] == 'http://' or _img[:8] == 'https://'`）。
- **多来源链接**：`_links` 依次收集 `detail_link`（详情）以及由 `tmdbid/imdbid/doubanid/bangumiid`（含 `__mediainfo__` 回退）拼接的 TMDB / IMDb / 豆瓣 / Bangumi 链接，并与 `detail_link` 去重；下载场景追加「种子页面」（`torrent_page_url` 或 `__torrentinfo__.page_url`）。影视 `genres` 可能为对象列表或字符串列表，用 `is mapping` 区分。
- **图片**：优先 `backdrop`，缺失回退 `poster`，统一用 http(s) 前缀检查后再输出 `<img>`。

## 三、可用变量（v3.3.5 实测）

- 媒体：`type` `title` `en_title` `original_title` `title_year` `year` `season` `season_fmt` `season_year` `category` `library_category` `vote_average` `poster` `backdrop` `actors` `overview` `tmdbid` `imdbid` `doubanid` `bangumiid` `anilistid` `media_source` `media_id` `detail_link`
- 文件/识别：`original_name` `name` `en_name` `episode` `total_episodes` `season_episode` `episode_title` `episode_date` `download_episodes`（下载场景）`part` `fps` `customization` `variant`
- 规格：`resourceType` `effect` `edition` `videoFormat` `videoBit` `videoCodec` `audioCodec` `webSource` `resource_term` `releaseGroup`（注意 `videoCodec` 常已含位深，避免与 `videoBit` 重复展示）
- 种子：`torrent_title` `site_name` `size` `seeders` `volume_factor` `freedate` `hit_and_run`（字符串「是」/「否」）`labels`（空格连接）`description`（已去除 HTML）`pubdate` `torrent_page_url`（下载场景）；`peers` / `grabs` / `date_elapsed` / `page_url` 经 `__torrentinfo__` 读取
- 整理：`transfer_type` `file_count` `total_size` `err_msg`；`__transferinfo__.cleanup_error`（下载器清理失败原因）
- 音乐：`artist` `artists` `album` `album_artist` `track` `track_number` `total_tracks` `disc_number` `duration` `isrc` `version` `audio_format` `audio_lossless` `audio_quality` `audio_specs` `bit_depth` `sample_rate` `sample_rate_khz` `bitrate` `bitrate_kbps`
- 媒体详情（经 `__mediainfo__`）：`genres`（影视 `{id,name}` 列表；音乐为字符串列表）`networks`（`{id,name}` 列表，用于平台中文名映射）`first_air_date` `release_date` `runtime` `number_of_episodes` `number_of_seasons` `status` `poster_path` `backdrop_path` 等
- 原始对象：`__meta__` `__mediainfo__` `__torrentinfo__`（含 `page_url` / `peers` / `grabs` / `date_elapsed`）`__transferinfo__` `__episodes_info__`（当前季 `TmdbEpisode` 列表）
- 调用方附加：`msgstr`（订阅完成：订阅/洗版）、`username`、`current_time`

可用变量随 MoviePilot 版本变化；以编辑器/预览返回的实时 `variable_values` 为准。

## 四、同步 SOP（改完模板必须做）

```bash
# 1) 改模板：走 MoviePilot API（agent 侧）
#    config.system.update  setting_key=NotificationTemplates  operation=replace|merge_dict
#    （带 expected_revision，写后必须用 config.system.get 回读核验）

# 2) 从运行配置导出到暂存目录（读 DB，不打印任何凭据）
python3 /config/agent/tools/gh_notification_templates.py export

# 3) 预览差异（只读）
python3 /config/agent/tools/gh_notification_templates.py push --dry-run

# 4) 推送（Git Data API 单提交：blobs → tree(base_tree) → commit(parents=main) → PATCH refs/heads/main）
python3 /config/agent/tools/gh_notification_templates.py push \
  --message "chore(notification): 更新通知模板（<一句话变更>）"
```

- 模板行为/变量/结构有变化时，同时更新本 `.md`：写回 `/config/temp/gh_customize_push/moviepilot/notification_templates.md` 后再执行 dry-run / push，与 JSON 同一次提交同步。
- 推后核验走 **GitHub API**（不是 raw —— raw 有 CDN 缓存），脚本已内置逐文件 blob sha 比对。
- 本仓库**无 CI、不发 Release**，推上去即可用（本文件仅作备份，不参与客户端拉取）。

## 五、回滚

- 历史版本：本仓库 `moviepilot/notification_templates.json` 的 git 历史（每次改动一次提交）。
- 回滚方式：取目标提交的 `value`，用 `config.system.update`（`setting_key=NotificationTemplates`、`operation=replace`，带当前 `expected_revision`）写回，并用 `config.system.get` 回读核验。

## 六、变更记录

| 日期 | 变更 |
|---|---|
| 2026-10-10 | 首次入库：换用新版四模板（emoji + 可点击标题 + 音乐字段），并完成本地增强：季集空格版 `S01 E01-E02`、整季兜底「全集/整季」、描述/简介/失败截断、订阅完成按 `msgstr`、IMDb/豆瓣链接、标题加粗、规格补全（`videoCodec`/`edition`/`fileExt`/`fps`/`part`）、下载恢复 `volume_factor`/`freedate` |
| 2026-10-10 | 修复质量行重复：`downloadAdded` / `organizeSuccess` 的质量行删去冗余的 `{% if resourceType %}{{ resourceType }} {% endif %}`，输出由 `WEB-DL WEB-DL 2160p H265 DDP 2.0` 变为 `WEB-DL 2160p H265 DDP 2.0`；`版本` 行按要求保留。核验：`config.system.get` 回读 + 模板渲染实测 |
| 2026-10-10 | 删除「版本」行（此前同日曾按要求保留，现按要求移除）：`downloadAdded` / `organizeSuccess` 去掉 `{% if edition %}\n🧾 版本：{{ edition }}{% endif %}` 整行 —— `edition` 的内容已含在质量行（`webSource` + `resource_term` + 编解码）中。其余行、另两个模板均未改动。核验：`config.system.get` 回读逐字节比对（仅少该行，两模板各 62 字符）+ Jinja 渲染实测 |
| 2026-10-16 | 适配 MoviePilot v3.1.6 的整理成功通知汇总：`organizeSuccess` 的「🎬 本集」行加显示条件 —— **仅当该条通知只含 1 个文件（`file_count == 1`）且 `season_episode` 为单集（不含 `-` 与 `、`）或为空时才显示**；多集汇总（如 `S04 E03-E10`、`S04 E03、E05-E07`）与多文件/整季包（含「集数行只有一集但文件数 > 1」的护栏场景）都不再显示「本集」。其余行与另三个模板均未改动。判定依据：`message` 表历史通知实测（2026-10-10 ~ 10-15）中，整季/多集包均为「已入库 N 个文件 + E01-Exx」形态且都带着「本集」，而单集通知均为「已入库1个文件 + Sxx Exx」。核验：`config.system.describe` 回读与程序生成值逐字节一致（sha256 `ee875d6c…`，1554 → 1660 字符）+ Jinja(`StrictUndefined`) 六场景渲染（单集/无季集信息显示；整季包、多集包、不连续多集、多文件单集行全部隐藏） |
| 2026-12-15 | 升级 v3.3.5 后全面优化四场景模板：`subscribeComplete` 标题/页脚用 `msgstr` 区分订阅/洗版；四场景补 `detail_link`（下载另补 `torrent_page_url`）；下载标题优先 `download_episodes`，补做种（含 0）/下载/完成/发布时间/H&R/标签/种子简介折叠；入库补海报、分集名与播出日期、清理失败告警（`__transferinfo__.cleanup_error`），规格合并去重（`resource_term` + `videoCodec` + `audioCodec`）；订阅新增/完成补演员、类型、日期、时长、集数、状态、分类、用户；`file_count`/`seeders` 改为 `is not none` 语义。同步更新 JSON 与本文档（补齐 v3.3.4 起的 HTML 富文本三字段结构、v3.3.5 变量表与编写注意） |
| 2026-12-15 | 借鉴参考实例增强四场景模板：新增平台中文名映射（取前 2 个 `networks`）、图片优先 `backdrop` 否侧回退 `poster`、多来源链接行（详情 / TMDB / IMDb / 豆瓣 / Bangumi，下载另含种子页面，自动去重）、`organizeSuccess` 多集礼包不显示单集标题 + `blockquote expandable` 折叠源文件/入库路径/剧情简介、所有表格加 `compact`；简介统一去标签（`striptags`）截断 160。保留自有约束：`seeders=0`/`file_count=0` 仍用 `is not none` 显示，H&R 仅在 `hit_and_run == '是'` 显示（未采用参考模板的字符串真假判断）。核验：`validate_templates` 静态/HTML 校验 + 12 场景渲染 + `config.system.get` 回读一致 + GitHub API 回读一致 |
| 2026-12-16 | 按要求删除 `organizeSuccess`（整理入库）的「文件与路径」：纯文本去掉「📄 源文件 / 📁 入库路径」两行及 `_org`/`_tp` 变量，富文本去掉 `blockquote expandable` 折叠块及 `_fp` 变量；标题、媒体/文件/链接表、告警、剧情简介与其余三个场景未改动。核验：`validate_templates` 通过 + `config.system.get` 回读一致（revision `49283586…`）+ GitHub API 回读一致 |
