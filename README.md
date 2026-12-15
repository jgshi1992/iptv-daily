# 每日自动更新的电视直播源

每天自动抓取公开上游直播源 → 只保留央视 / 卫视 → 并发测活 → 输出一份只剩"能播的"播放列表。

部署完成后，你会得到两个订阅地址（互相备份）：

```
# 主用（Pages，国内一般能打开，偶有慢）
https://<你的GitHub用户名小写>.github.io/iptv-daily/live.m3u

# 备用（仓库文件直链，Actions 每次提交后实时更新）
https://raw.githubusercontent.com/<你的GitHub用户名>/iptv-daily/main/docs/live.m3u
```

---

## 部署步骤

### 第 1 步：建仓库

1. 打开 https://github.com/new
2. **Repository name** 填 `iptv-daily`
3. 可见性选 **Public**（Pages 免费要求公开）
4. **不要**勾 "Add a README file"（保持空仓库）
5. 点 **Create repository**

### 第 2 步：上传文件

1. 仓库页点 **Add file → Upload files**
2. 解压本压缩包，把这三样拖进上传区：
   - `update.py`
   - `README.md`
   - `docs`（整个文件夹）
3. 下方点 **Commit changes**

> `docs/` 里已经带了一份生成好的 `live.m3u`，所以 Pages 一开就有地址可用，不用等定时任务。

### 第 3 步：创建定时任务文件

`daily.yml` 在 `.github/workflows/` 里，网页拖拽时这个点开头的目录经常丢失，所以手动建一次最稳：

1. **Add file → Create new file**
2. 文件名输入（斜杠会自动建目录）：

   ```
   .github/workflows/daily.yml
   ```

3. 把压缩包里 `.github/workflows/daily.yml` 的全部内容粘进去
4. **Commit changes**

### 第 4 步：开启 Pages

1. 仓库 **Settings → Pages**
2. **Source** 选 `Deploy from a branch`
3. **Branch** 选 `main`，右侧目录选 `/docs`
4. 点 **Save**
5. 等 1~2 分钟，页面顶部出现 `Your site is live at https://...`

### 第 5 步：给 Actions 写权限（关键，别漏）

默认 token 是只读的，不改这一步，定时任务能跑但**推不上去**，等于白跑。

1. **Settings → Actions → General**
2. 拉到最底部 **Workflow permissions**
3. 选 **Read and write permissions**
4. **Save**

### 第 6 步：手动跑一次验证

1. 顶部 **Actions** → 左侧点 `refresh-live-tv`
2. 右侧 **Run workflow** → 绿色 **Run workflow** 按钮
3. 等 3~10 分钟，出现绿色对勾即成功；`docs/live.m3u` 会被自动提交更新

### 第 7 步：订阅地址填进电视

```
https://<你的用户名小写>.github.io/iptv-daily/live.m3u
```

`<你的用户名小写>` 换成 GitHub 用户名（域名不区分大小写，但统一小写最保险）。

## 粘到电视里

- **TiviMate**：添加播放列表 → M3U 链接 → 粘贴地址 → 主列表再加一条 raw 备用地址
- **Televizo / Kodi**：同上
- **TVBox**：能用，但建议只拿来点播，直播用 TiviMate

节目单（EPG）已写在文件头部：`https://epg.51zmt.top:8000/easytv.xml`

## 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| Pages 打开 404 | 确认 Branch=main、目录=/docs；刚保存要等 1~2 分钟 |
| 地址打得开但播放器说无效 | 文件必须是 `text/plain` 内容；用浏览器打开看是不是 m3u 文本而不是网页 |
| Actions 运行成功但文件没变 | 八成是第 5 步权限没改，改完重跑 |
| 频道变少了 | 正常，测活失败的全被剔除了，第二天会回来 |
| 想只保留几个台 | 改 `update.py` 里的 `KEEP` 正则，或直接删掉 `docs/live.m3u` 里不看的行 |

## 想改规则

`update.py` 顶部：

| 变量 | 作用 |
|---|---|
| `UPSTREAMS` | 上游源列表，可增删 |
| `MAX_PER_CHANNEL` | 每个频道保留几个备用源，默认 3 |
| `TIMEOUT` | 测活超时秒数，家里网慢就调大 |
| `KEEP` / `DROP` | 频道白名单 / 黑名单正则 |

改完 Commit，下次定时任务生效。

## 定时

默认每天北京时间 06:00 跑一次（cron 用 UTC，`0 22 * * *`）。
想加一次晚上，再加一行 `0 10 * * *`（北京 18:00）。

## 说明

- 所有源均来自互联网公开聚合，仅供个人家庭观看，请勿用于转播或商用。
- 上游随时可能调整，脚本已做容错：某个上游挂了会跳过，不影响其他源。
- 某频道全部失效时它会从列表消失，第二天自动恢复。
