# 炉石台词查询

输入一句印象中的《炉石传说》台词，帮你定位它出自哪张卡、哪个角色，并且能**直接播放这句台词的语音**。纯静态网页，检索在浏览器里完成，可以离线双击打开，也能直接托管到 GitHub Pages 分享链接。

**在线地址：<https://lin-z-c.github.io/hearthstone-lines/>**（支持 `?q=台词` 直接分享一次查询）

目前收录约 **4.3 万条**台词，其中约 **2.5 万条带语音**（可播放的条目右侧有 ▶ 按钮）。

## 在线体验 / 本地打开

- 本地：直接双击 `docs/index.html`（`file://` 可用，无需服务器）
- 或者：`cd docs && python -m http.server 8765`，浏览器开 `http://127.0.0.1:8765/`
- 分享：部署到 GitHub Pages 后，链接带 `?q=...` 可以直接分享一次查询

## 目录结构

```
docs/                 ← GitHub Pages 发布目录（纯静态，可直接双击打开）
  index.html
  style.css
  app.js              ← 归一化 + 字面/拼音双通道打分 + 渲染 + 音频播放
  data.js             ← 构建产物：window.HS_DATA = { meta, lines }
  data-py.js          ← 构建产物：window.HS_PY（每条台词的拼音，与 lines 下标一一对应）
  audio/              ← 语音 mp3（约 2.4 万个文件，~216MB）
tools/
  build_data.py       ← 合并所有来源，生成 docs/data.js
  parse_wiki.py       ← 解析维基 wikitext → data_src/wiki_voice.json
  test_search.js      ← Node 回归脚本（可选，验证检索效果）
  wiki/               ← 维基抓取 / 音频下载 / 转码 脚本（维护用，见下）
data_src/             ← 中间数据（大多不进 git，见下）
  wiki_voice.json     ← 维基语音台词（3.2MB，**已提交**）
  cards_zhcn.json / cards_enus.json / cards_zhtw.json   ← 卡牌名映射与简/繁卡牌趣闻（HearthstoneJSON，可按 README 命令下载）
  wiki_raw.jsonl      ← 维基抓取原始 wikitext（~26MB，不进 git）
.tmp/                 ← 临时产物，不进 git
```

## 数据来源

| 来源 | 内容 | 条目 |
|---|---|---|
| 客户端 `Strings/zhCN/{GAMEPLAY,MISSION,TUTORIAL}_AUDIO.txt` | 英雄 / 皮肤语音与表情、冒险模式首领、教程 | 35,440 |
| [炉石传说中文维基](https://wiki.ifindhs.com) 卡牌页「语音」表 | 普通随从 / 法术 / 地标的登场、攻击、死亡、触发、对战彩蛋等；另有少量英雄/皮肤补充 | 新增 7,443 |
| 维基同页面的音频文件（`images/` 下的 ogg） | 转码为单声道 22.05kHz 24kbps MP3，共 24,335 个 | 覆盖 25,312 条台词 |

维基那 7,443 条也附带角色中文名（页面名）与音频 id；同一段的英雄/皮肤语音优先用本地那条（音频按 TAG 或「文本+角色名」挂上去）。

### 覆盖范围与已知短板

- 绝大多数有语音的条目（台词 / 表情 / 登场 / 攻击 / 死亡 / 首领）都能查到并试听
- 约 556 个维基登记的音频在维基上没传文件，这些条目只有文字、没有 ▶
- 仍有约 5.6% 的条目角色名显示为英文或内部 ID（很新的皮肤、部分冒险代号，HearthstoneJSON 只更新到泰坦版本）
- 约 2,000 条维基台词未识别出中文类型，归为「其他」
- 酒馆战棋的死亡 / 攻击「吼叫音」没有台词文本，作为「仅音效」条目挂到对应角色名下（共 642 条，来源「酒馆战棋·音效」），搜角色名即可看到并播放
- 本地文本表（语音文本 + 冒险台词 + 教程）里的台词，只要本地中文音频包里有同名片段，都已提取并带 ▶（含触发类 1,606 条）；仍有约 1,500 条本地台词在本地包中找不到中文音频（多为占位 TAG 的旧英雄触发词、少数冒险 / 教程），没有 ▶
- 台词与语音版权归暴雪娱乐所有，本项目仅作爱好者学习交流使用，请勿商用

## 检索怎么做的

1. **归一化**：去标点、空格、换行、HTML 标签，英文转小写
2. **字面通道**：查询的 2-gram 覆盖率 + 是否整体出现（整体出现给较高分，按目标长度轻微衰减）
3. **拼音通道**：用构建时内嵌的「汉字→拼音」字典把查询转成音节序列，按音节 bigram 比较（同音字、错别字也能找出来），得分乘 0.97
4. 取两者较大值排序，分档展示：
   - ≥ 78%：很可能就是这句
   - 42% – 78%：疑似台词
   - < 42%：未找到（附最接近的几条，仅作参考）
5. **角色 / 卡牌名通道**：查询与某个角色名完全一致（或包含、被包含、同音）时，直接列出该角色的全部台词（卡片块，按登场→攻击→死亡→闲聊排序，卡牌趣闻放最后）；名字只部分命中时列出可点的名字标签
6. 带音频的条目按 `audio/pack-NN.bin` 里的位置（包:偏移:长度）用 HTTP Range 取片段，点击 ▶ 播放（同一时间只播一条）

## 重新生成数据

`docs/data.js` 与 `docs/audio/` 已随仓库提供，一般不用重新生成。

### A. 只重建 data.js（台词 / 音频清单变了，但音频文件不用动）

```bash
python tools/build_data.py        # 需要 pypinyin
```

依赖：`data_src/wiki_voice.json`（已提交）、`data_src/cards_*.json`（按下方命令下载）、本机客户端 `D:/hearthstone/Hearthstone/Strings/zhCN/`、`docs/audio/`（判断哪些 id 有音频）。

### B. 从零更新维基数据与音频（维护用，约 1–2 小时）

```bash
# 0) 装依赖：Node + Chrome + npm i puppeteer-core；Python 装 requests / imageio-ffmpeg / pypinyin
# 1) 抓维基（约 10 分钟；可中断续跑）
node tools/wiki/scrape_wiki.js
# 2) 解析成 wiki_voice.json
python tools/parse_wiki.py
# 3) 取 Anubis 会话 cookie（用 Chrome 过反爬），再批量下载 ogg（约 1 小时，约 640MB 到 .tmp/audio_raw）
node tools/wiki/get_cookie.js
python tools/wiki/download_audio.py
# 4) 转码成 mp3 → docs/audio/
python tools/wiki/encode_audio.py
# 5) 重建 data.js
python tools/build_data.py
```

卡牌名映射（可选更新，卡牌新版本时用）：

```bash
curl -s https://api.hearthstonejson.com/v1/latest/zhCN/cards.json -o data_src/cards_zhcn.json
curl -s https://api.hearthstonejson.com/v1/latest/enUS/cards.json -o data_src/cards_enus.json
curl -s https://api.hearthstonejson.com/v1/latest/zhTW/cards.json -o data_src/cards_zhtw.json   # 卡牌趣闻的繁体版本
```

## 部署到 GitHub Pages

1. 在 GitHub 新建一个公开仓库（比如 `hearthstone-lines`）
2. 推上去：

```bash
git remote add origin https://github.com/<你的用户名>/hearthstone-lines.git
git push -u origin main
```

3. 仓库 **Settings → Pages**：Source 选 `Deploy from a branch`，Branch 选 `main`，目录选 `/docs`，保存
4. 等一两分钟，访问 `https://<你的用户名>.github.io/hearthstone-lines/`

之后改了 `docs/` 下任何文件，`git add . && git commit && git push` 就会自动更新线上。

### 加载提速与 CDN 固定版本（重要）

- 页面用内联加载器按顺序取 `data.js` → `app.js` → `data-py.js`：`data.js` 到货即可做字面检索，拼音库随后补上同音字检索（首屏 gzip 约 1.85MB，比合并时少 0.8MB）。
- 加载器优先走 jsDelivr（国内比 github.io 快数倍），失败或 4 秒内没有新数据就并行回退同源，谁先到用谁；一旦 CDN 不可用，后续文件直接走同源。
- `docs/index.html` 里的 `CDN` 常量**固定到某个提交 SHA**（jsDelivr 对固定 SHA 缓存一年，不会出现新旧文件混用）。因此每次更新 `data.js` / `data-py.js` / `app.js` 后：
  1. 先提交并推送这些内容文件，记下提交 SHA；
  2. 把 `index.html` 里 `@<SHA>` 改成新的 SHA，再提交推送一次。
- `file://` 双击打开时走普通 `<script>` 加载，不走 CDN。

### 语音播放提速

- 每条台词的语音位置（`包号:偏移:长度`）由 `tools/build_data.py` 从 `docs/audio/packidx.js` 写进 `docs/data.js`，页面点击 ▶ 时**不再单独下载 `packidx.js`**（`packidx.js` 只在重建数据时用）。
- 结果渲染后 350ms 自动预取前 3 条语音（每条十几 KB），点 ▶ 基本秒播。
- 语音分片来源见 `docs/app.js` 里的 `AUDIO_BASES`：先试 GitHub 镜像（`gh-proxy.com` / `ghfast.top`），失败、6 秒超时或返回长度不符就回退到同源。不想用第三方镜像，删掉数组前两项即可。
- 音频包（`docs/audio/pack-*.bin`，共 ~216MB）超过 jsDelivr 的仓库体积上限，所以语音不走 jsDelivr。

### 酒馆战棋本地语音（tools/bg_local_voice.py）

炉石安装目录的 `Data/Win` 音频包（`soundmission_bgs_zhcn`、`playsound_base_zhcn`、`soundotherminion_base_zhcn` 等）带酒馆战棋中文配音，但游戏文本表里没有对应字幕；`tools/bg_local_voice.py` 负责从本地音频包补全：

1. `python tools/bg_local_voice.py scan`（首次）→ `.tmp/audio_names.json`
2. `python tools/bg_local_voice.py map` → `.tmp/bg_map.json`（中文维基音频 ID / 卡牌代码 / 英文维基兜底 → 卡名、类型）
3. `python tools/bg_local_voice.py extract`、`encode` → 解码 wav → 裁剪并转 mp3
4. `python tools/bg_local_voice.py batches` → 生成识别批次；逐批跑语音识别，结果按 `[0:start,end,说话人] 文本` 写入 `.tmp/bg_asr/batch-NNN.txt`
5. `python tools/bg_local_voice.py import` → `.tmp/bg_asr_text.json`
6. `python tools/bg_local_voice.py finalize` → `data_src/bg_local_voice.json`（`s=7` 维基原文，`s=8` 语音转写）
7. `python tools/bg_local_voice.py pack` → 追加 `docs/audio/pack-03.bin` 与 `packidx.js` 条目
8. `python tools/build_data.py` 重建 `docs/data.js` / `data-py.js`

依赖 `UnityPy` 与 `imageio-ffmpeg`（都装在 `D://python`）。语音转写文本不是官方字幕，来源标记为「酒馆战棋·语音转写」。

### 本地音频补齐（tools/fill_local_audio.py）

`Strings/zhCN/*_AUDIO.txt` 里不少台词（冒险模式为主，还有触发 / 英雄技能等）原本没有 ▶，只是因为它们的音频在本地 `Data/Win` 音频包中而没有被打包。该脚本按 TAG 去 `.tmp/audio_names.json` 找同名的 zhcn 片段，提取 → 裁剪 → 转 mp3 → 追加到 `pack-NN.bin` 并更新 `packidx.js`：

```bash
python tools/fill_local_audio.py scan     # 生成 .tmp/lf_targets.json（显式跳过 packidx 已有）
python tools/fill_local_audio.py extract  # UnityPy 解码
python tools/fill_local_audio.py encode   # 裁剪 + ffmpeg
python tools/fill_local_audio.py pack     # 打包 + 更新 packidx.js
python tools/build_data.py                # 重建 data.js，自动按 TAG 挂上音频
```
