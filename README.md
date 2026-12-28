# 炉石台词查询

输入一句印象中的《炉石传说》台词，帮你定位它出自哪张卡、哪个角色。纯静态网页，检索在浏览器里完成，可以离线双击打开，也能直接托管到 GitHub Pages 分享链接。

**在线地址：<https://lin-z-c.github.io/hearthstone-lines/>**（支持 `?q=台词` 直接分享一次查询）

## 在线体验 / 本地打开

- 本地：直接双击 `docs/index.html`（`file://` 可用，无需服务器）
- 或者：`cd docs && python -m http.server 8765`，浏览器开 `http://127.0.0.1:8765/`
- 分享：部署到 GitHub Pages 后，链接带 `?q=...` 可以直接分享一次查询

## 目录结构

```
docs/                 ← GitHub Pages 发布目录（纯静态，可直接双击打开）
  index.html
  style.css
  app.js              ← 归一化 + 字面/拼音双通道打分 + 渲染
  data.js             ← 构建产物：window.HS_DATA = { meta, lines }
tools/
  build_data.py       ← 从本地炉石客户端 Strings 文本生成 docs/data.js
  test_search.js      ← Node 回归脚本（可选，验证检索效果）
data_src/             ← 卡牌名映射缓存（不进 git，见下方下载命令）
.tmp/                 ← 临时产物，不进 git
```

## 检索怎么做的

1. **归一化**：去标点、空格、换行、HTML 标签，英文转小写
2. **字面通道**：查询的 2-gram 覆盖率 + 是否整体出现（整体出现给较高分，按目标长度轻微衰减）
3. **拼音通道**：用构建时内嵌的「汉字→拼音」字典把查询转成音节序列，按音节 bigram 比较（同音字、错别字也能找出来），得分乘 0.97
4. 取两者较大值排序，分档展示：
   - ≥ 78%：很可能就是这句
   - 42% – 78%：疑似台词
   - < 42%：未找到（附最接近的几条，仅作参考）

## 重新生成数据

`docs/data.js` 已随仓库提供，一般不用重新生成；客户端更新了台词想刷新时：

```bash
# 1. 可选：更新卡牌名映射（HearthstoneJSON）
curl -s https://api.hearthstonejson.com/v1/latest/zhCN/cards.json -o data_src/cards_zhcn.json
curl -s https://api.hearthstonejson.com/v1/latest/enUS/cards.json -o data_src/cards_enus.json

# 2. 需要 pypinyin（装进你自己的 Python）
python -m pip install pypinyin

# 3. 生成 docs/data.js（默认读 D:/hearthstone/Hearthstone/Strings/zhCN）
python tools/build_data.py
```

数据来源：本地客户端 `Strings/zhCN/{GAMEPLAY,MISSION,TUTORIAL}_AUDIO.txt`，共约 3.5 万条官方中文台词文本。

### 覆盖范围与已知短板

- 有：英雄 / 皮肤语音、英雄表情、冒险模式首领、教程台词
- 没有：普通随从、法术的入场 / 攻击 / 死亡语音文本（客户端里只有音频、没有官方字幕，所以查不到“我是火车王”这类随从台词；其中「火车王」皮肤版能查到）
- 约 12% 的条目没有中文角色名（新皮肤 / 冒险代号尚未被 HearthstoneJSON 收录），会显示内部 ID 或英文名
- 台词文本版权归暴雪娱乐所有，本项目仅作爱好者检索使用，请勿商用

## 部署到 GitHub Pages

1. 在 GitHub 新建一个公开仓库（比如 `hearthstone-lines`）
2. 推上去：

```bash
git init
git add .
git commit -m "炉石台词查询"
git branch -M main
git remote add origin https://github.com/<你的用户名>/hearthstone-lines.git
git push -u origin main
```

3. 仓库 **Settings → Pages**：Source 选 `Deploy from a branch`，Branch 选 `main`，目录选 `/docs`，保存
4. 等一两分钟，访问 `https://<你的用户名>.github.io/hearthstone-lines/`

之后改了 `docs/` 下任何文件，`git add . && git commit && git push` 就会自动更新线上。
