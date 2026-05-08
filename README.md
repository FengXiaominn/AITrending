# WeChat Brief MVP

公众号热点抓取与每日简报的实验项目。

## 当前推荐方案：搜索 API

WeWe RSS 添加公众号源比较繁琐，本项目当前推荐先用搜索 API 做 MVP：

1. 按公众号名单生成搜索词。
2. 搜索公开索引到的 `mp.weixin.qq.com` 文章。
3. 保存标题、摘要、真实文章链接。
4. 对文章做聚合去重，把重复度高的内容排在前面并加粗。

支持的搜索服务：

- Google Custom Search JSON API：设置环境变量 `GOOGLE_API_KEY` 和 `GOOGLE_CSE_ID`
- Brave Search API：设置环境变量 `BRAVE_SEARCH_API_KEY`
- SerpApi：设置环境变量 `SERPAPI_API_KEY`

推荐先用 Google Custom Search JSON API 免费额度做实验。

准备 Google 参数：

1. 在 Google Cloud 启用 `Custom Search API`，创建 API key，作为 `GOOGLE_API_KEY`。
2. 在 Programmable Search Engine 创建搜索引擎，搜索范围建议填 `mp.weixin.qq.com/*` 或开启搜索整个网络。
3. 复制搜索引擎 ID，作为 `GOOGLE_CSE_ID`。

示例：用 Google Custom Search JSON API 搜索 2026-05-01 到 2026-05-05 的前 20 个公众号：

```bash
GOOGLE_API_KEY="你的 API key" GOOGLE_CSE_ID="你的搜索引擎 ID" python3 src/fetch_articles_via_search_api.py \
  --provider google \
  --start-date 2026-05-01 \
  --end-date 2026-05-05 \
  --limit 20 \
  --enrich
```

示例：用 Brave Search API：

```bash
BRAVE_SEARCH_API_KEY="你的 key" python3 src/fetch_articles_via_search_api.py \
  --provider brave \
  --start-date 2026-05-01 \
  --end-date 2026-05-05 \
  --limit 20 \
  --enrich
```

示例：用 SerpApi：

```bash
SERPAPI_API_KEY="你的 key" python3 src/fetch_articles_via_search_api.py \
  --provider serpapi \
  --start-date 2026-05-01 \
  --end-date 2026-05-05 \
  --limit 20 \
  --enrich
```

输出文件会保存到 `data/` 目录：

- `search_api_<provider>_<start>_to_<end>_raw.csv`：原始文章表
- `search_api_<provider>_<start>_to_<end>_clustered.csv`：聚合去重结果
- `search_api_<provider>_<start>_to_<end>_clustered.md`：可读版简报
- `search_api_<provider>_<start>_to_<end>_status.csv`：每个公众号的抓取状态
- `search_api_<provider>_<start>_to_<end>_debug.csv`：搜索命中明细

局限：

- 搜索引擎不保证收录所有公众号文章。
- 新文章可能有索引延迟，适合先做 MVP，不适合作为最终全量采集能力。
- 不绕过验证码、不破解登录限制；如果文章没有公开索引，需要人工补链接或换授权数据源。

## WeWe RSS

WeWe RSS 可以作为备选数据源，但需要先配置读书账号，并给每个公众号添加真实文章分享链接。

### 生成高热度 Top 20 简报

已经添加公众号源后，可以用本地 WeWe RSS 数据库生成每日高热度简报：

```bash
python3 src/generate_hot_top_brief.py --date 2026-05-07
```

这个脚本会做四件事：

1. 读取当天公众号文章。
2. 按标题相似度和核心实体做事件聚合去重。
3. 用重复报道、来源权重、产业相关度、事件强度、时效性计算热度分。
4. 按分类配额输出 20 条以内的企业微信简报。

如果需要用搜狗微信搜索摘录补充摘要，可以先生成 Top 20，再运行：

```bash
python3 src/enrich_summaries_via_sogou.py \
  --input data/wewe_daily_brief_2026-05-07_hot_top20.csv \
  --sleep-min 1.2 \
  --sleep-max 2.8 \
  --stop-on-captcha
```

然后再次运行：

```bash
python3 src/generate_hot_top_brief.py --date 2026-05-07
```

说明：搜狗摘要是搜索结果摘录，不等同于完整公众号正文；如果搜狗没有命中，企业微信版会标记为“未获取正文”。

脚本已预留真实互动指标字段：

- `read_count`
- `like_count`
- `wow_count`
- `comment_count`
- `share_count`

如果输入表里包含这些字段并且有数据，热度模型会自动加入阅读、点赞、在看等互动指标；如果没有这些字段，则使用替代热度模型。

输出文件：

- `data/wewe_daily_brief_<date>_hot_scored_all.csv`：所有聚合主题与热度分
- `data/wewe_daily_brief_<date>_hot_top20.csv`：Top 20 表格
- `data/wewe_daily_brief_<date>_hot_top20.md`：可读版简报
- `data/wewe_daily_brief_<date>_hot_top20_wecom.txt`：企业微信可发送版本

### 半自动采集公众号文章分享链接

如果需要给 WeWe RSS 批量添加公众号源，可以先用剪贴板采集器收集每个公众号任意一篇文章的分享链接。

启动前 10 个公众号测试：

```bash
python3 src/capture_wechat_links_clipboard.py --limit 10
```

继续处理剩余公众号：

```bash
python3 src/capture_wechat_links_clipboard.py
```

如果你自己复制公众号名，只让脚本保存链接：

```bash
python3 src/capture_wechat_links_clipboard.py --manual-account
```

使用方式：

1. 脚本会自动把当前公众号名称复制到剪贴板。
2. 在微信里粘贴公众号名并搜索。
3. 打开该公众号任意一篇文章。
4. 复制文章分享链接。
5. 脚本检测到 `mp.weixin.qq.com` 链接后会自动保存，并复制下一个公众号名。

手动公众号名模式：

1. 你从名单或微信里复制公众号名。
2. 脚本识别到公众号名后等待链接。
3. 你打开该公众号任意一篇文章并复制分享链接。
4. 脚本保存链接，然后等待你复制下一个公众号名。

剪贴板指令：

- `/skip`：跳过当前公众号
- `/retry`：重新复制当前公众号名称
- `/quit`：保存并退出

输出文件：

- `data/wechat_mp_links_manual_capture.csv`：公众号与文章分享链接对应表
- `data/wechat_mp_links_for_wewe_rss.txt`：WeWe RSS 可直接粘贴的一行一个链接清单
- `data/wechat_mp_links_manual_capture_status.md`：采集状态表

启动：

```bash
docker compose -f docker-compose.wewe.yml up -d
```

停止：

```bash
docker compose -f docker-compose.wewe.yml down
```

后台地址：

```text
http://127.0.0.1:4000/dash
```

授权码：

```text
123567
```
