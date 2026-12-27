# Briefloom

两份周刊都推荐了同一篇手工动画教程。一条链接带着 `utm_source=rss`，另一条没有。把示例里的三个订阅源放在一起，五条消息就会合成四条，教程下面保留两家来源。

```sh
python3 briefloom.py examples/atelier.xml examples/radar.atom examples/studio.json --boost motion
```

![四篇文章的本地阅读清单，第一篇同时出现在两份周刊中](docs/preview.png)

试试把 `motion` 换成 `离线`。命中关键词多的文章排在前面，命中数相同时按发布时间倒序。标题和摘要都会参与匹配。`--boost` 和 `--exclude` 都能重复传入。

## 留一份可以带走的简报

```sh
python3 briefloom.py examples/* --boost motion --format html -o weekend.html
python3 briefloom.py examples/* --since 2026-03-21 --per-source 1 --format json
```

第一条命令创建 [示例简报](docs/sample.html) 那样的单文件网页。`-o` 遇到同名文件会退出。第二条按 UTC 日期筛选，每个主来源最多留一篇。默认输出 Markdown，最多 25 篇，用 `--limit` 调整。

订阅地址需要显式加 `--online`。只会请求命令中指定的 HTTPS 地址，遇到跳转请改用最终地址。下面的结果随项目发布变化。

```sh
python3 briefloom.py --online https://github.com/git/git/releases.atom --limit 5
```

只处理 UTF-8 的 RSS、Atom 和 JSON Feed，单个源上限 8 MiB。合并时比较去跟踪参数后的链接，或至少 12 个字符的相同标题。短标题且无链接时也按标题合并。遇到同名连载，先核对合并后的来源。摘要来自订阅源，网页和 Markdown 最多显示 240 个字符，JSON 保留完整摘要。没有日期的条目排在同分项末尾，指定 `--since` 时会略过。

## 下一期不再重复

先把本期清单存成 JSON。下次用 `--previous` 指向它，可以传多份。下面的两条命令用同一组示例，第一期取最新的两篇，第二期就只剩另外两篇。

```sh
python3 briefloom.py examples/* --limit 2 --format json -o first.json
python3 briefloom.py examples/* --previous first.json --format html -o next.html
```

网页里可以搜标题和摘要，也能只看某个来源。合并稿会在每个来源下出现。遇到每周同名的专栏，加 `--url-only`，不同链接就不会因标题一样被合并。没有链接的条目仍用标题匹配。每份历史 JSON 不超过 32 MiB。程序不会修改旧简报。

## English

Briefloom makes one reading list from local feed files or explicit HTTPS subscriptions. Run the first command with Python 3.9+ to see the same story credited to two newsletters. No packages to install. The examples use fictional URLs.

The default output is Markdown on stdout. Add `--format html -o weekend.html` for a standalone page or `--format json` for full feed summaries. Newer items win duplicate ties. A matching normalized headline can merge unrelated articles. `--since` uses UTC and drops undated entries. If any source fails, the command stops before writing the digest.

Use `--previous first.json` to skip items in a saved Briefloom JSON digest. Repeat for multiple editions. Matching a current item also drops any duplicates connected to that item in the current feeds. The JSON digest keeps one representative URL per group. Use `--url-only` for recurring headlines with different links. Search and source filters in the HTML edition operate on the exported articles only.

Run `python3 -m unittest` for offline tests. [MIT](LICENSE) · #deClaude
