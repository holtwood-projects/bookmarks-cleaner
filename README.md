> **⚠️ Archival notice / 归档声明**
>
> This project is no longer maintained and has been superseded by a private successor project that unifies bookmark cleaning, classification, lifecycle management, and browser-extension integration. This repository remains public as a read-only reference. The `cleanbookmarks` PyPI package stays installable but will receive no further updates.
>
> 本项目已不再维护，其能力已由一个私有后继项目统一承接（书签清理、分类、生命周期管理与浏览器扩展集成）。本仓库作为只读参考保留；`cleanbookmarks` PyPI 包仍可安装，但不会再有更新。

---

**English** | [中文](#chinese)

<a id="top"></a>

# CleanBookmarks

A local command-line tool for cleaning browser bookmarks. It deduplicates entries, classifies them with deterministic rules and optional LLM assistance, and exports files you can import back into the browser. Python 3.10 or newer is required.

![Example output](https://raw.githubusercontent.com/holtwood-projects/bookmarks-cleaner/main/docs/screenshot.png?v=2)

## Install and run

```bash
pipx install cleanbookmarks
```

Export bookmarks from your browser as HTML, then run:

```bash
cleanbookmarks -i bookmarks.html -o output/
```

The output directory contains three kinds of files:

- `*.html` — cleaned bookmarks, ready to import back into the browser
- `*.json` — structured bookmark data
- `*.markdown` — a readable classification report

To try it without your own bookmarks:

```bash
curl -O https://raw.githubusercontent.com/holtwood-projects/bookmarks-cleaner/main/examples/sample_bookmarks.html
cleanbookmarks -i sample_bookmarks.html -o output/
```

Useful options:

```bash
cleanbookmarks -i a.html b.html -o output/ --workers 8   # several files, parallel workers
cleanbookmarks -i "bookmarks/*.html" -o output/          # glob input
cleanbookmarks -i bookmarks.html --limit 20              # test on a small batch
cleanbookmarks -i bookmarks.html -c config.local.json    # custom rules and thresholds
```

Custom configuration is deep-merged over the packaged defaults, so `config.local.json` only needs the values you want to change. For example, this adds an intranet-domain rule while inheriting everything else:

```json
{ "category_rules": { "💼 工作台": { "rules": [ { "match": "domain", "keywords": ["corp.example.com"], "weight": 20 } ] } } }
```

Run `cleanbookmarks --help` for the full option list.

## How it classifies

Rules run first. They match the domain, URL path, and title keywords, then combine the weighted matches into a confidence score. The default rules cover 18 categories, with Chinese and English keywords. Results below the confidence threshold (0.4 by default) are left as unclassified instead of being forced into a category.

When an LLM is enabled, it enriches rule matches and is also asked to classify rule misses. If the final result is still unclassified, folder inheritance is the last fallback: meaningful folder names from your browser export are reused as category hints. Browser container folders such as “Bookmarks Bar” are ignored, and resource-type folders such as `webpage` or `documentation` become subcategory hints rather than subjects. Folder-derived results are marked with the `folder_inherited` method and a lower confidence than direct rule matches.

Deduplication is deliberately conservative: bookmarks are compared only inside the same domain, using exact URLs, normalized URLs, and title similarity. The high title threshold is meant to avoid throwing away different pages that merely look alike.

## Optional LLM support

The tool makes no network requests by default. If you want an LLM to help with bookmarks the rules miss, install the extra dependency and enable it in `config.local.json`:

```bash
pipx inject cleanbookmarks requests
# or, in a virtual environment: pip install "cleanbookmarks[llm]"
```

```json
{ "llm": { "enable": true, "base_url": "https://api.openai.com", "model": "gpt-4o-mini", "api_key_env": "OPENAI_API_KEY" } }
```

There is also an enhanced mode in which the LLM analyzes the bookmark corpus, proposes additional rules, and audits the results:

```json
{ "llm": { "enable": true, "enhanced": { "enable": true, "audit_batch_size": 40 } } }
```

Enhanced mode is off by default and uses more tokens as the bookmark count grows. Config backups are kept before automatic rule updates. Network or parsing failures skip that stage rather than stopping the run. When the LLM is enabled, bookmark titles and URLs are sent only to the API endpoint you configured.

## License

[MIT](LICENSE)

---

<a id="chinese"></a>
[English](#top) | **中文**

# CleanBookmarks

一个在本地运行的书签清理命令行工具。它会去重，用确定性规则和可选 LLM 分类，并导出可以重新导入浏览器的文件。需要 Python 3.10 或更高版本。

![运行示例](https://raw.githubusercontent.com/holtwood-projects/bookmarks-cleaner/main/docs/screenshot.png?v=2)

## 安装和运行

```bash
pipx install cleanbookmarks
```

先从浏览器导出书签 HTML，然后运行：

```bash
cleanbookmarks -i bookmarks.html -o output/
```

输出目录里有三类文件：

- `*.html`：整理后的书签，可直接导回浏览器
- `*.json`：结构化书签数据
- `*.markdown`：便于阅读的分类报告

没有自己的书签文件时，可以先用示例试试：

```bash
curl -O https://raw.githubusercontent.com/holtwood-projects/bookmarks-cleaner/main/examples/sample_bookmarks.html
cleanbookmarks -i sample_bookmarks.html -o output/
```

常用选项：

```bash
cleanbookmarks -i a.html b.html -o output/ --workers 8   # 多文件并行处理
cleanbookmarks -i "bookmarks/*.html" -o output/          # 支持 glob
cleanbookmarks -i bookmarks.html --limit 20              # 先小批量试跑
cleanbookmarks -i bookmarks.html -c config.local.json    # 自定义规则和阈值
```

自定义配置会深合并到内置默认配置之上，所以 `config.local.json` 只需要写你想改的部分。比如下面只追加一条内网域名规则，其他配置全部继承默认值：

```json
{ "category_rules": { "💼 工作台": { "rules": [ { "match": "domain", "keywords": ["corp.example.com"], "weight": 20 } ] } } }
```

完整参数见 `cleanbookmarks --help`。

## 分类方式

规则引擎先运行。它匹配域名、URL 路径和标题关键词，把命中的权重合并成置信度。默认规则覆盖 18 个分类，关键词包含中文和英文。低于置信度阈值（默认 0.4）的结果会保留为“未分类”，不会硬塞进某个分类。

启用 LLM 后，它会为规则命中补充细节，也会处理规则未覆盖的书签；最终结果仍然没有分类时，最后回退到文件夹继承：重用浏览器导出文件里有意义的原始文件夹名。浏览器容器层（如“书签栏”）会被忽略，`webpage`、`documentation` 这类资源类型文件夹会作为子分类提示而不是主题。继承得来的结果会标记为 `folder_inherited`，置信度低于直接规则命中。

去重策略偏保守：只在同域名内比较，使用原始 URL、规范化 URL 和标题相似度等信号。标题阈值设得较高，是为了避免误删只是看起来相近的不同页面。

## 可选的 LLM 分类

默认不访问网络。如果希望 LLM 辅助处理规则未覆盖的书签，可以安装额外依赖，并在 `config.local.json` 中启用：

```bash
pipx inject cleanbookmarks requests
# 或者在虚拟环境中：pip install "cleanbookmarks[llm]"
```

```json
{ "llm": { "enable": true, "base_url": "https://api.openai.com", "model": "gpt-4o-mini", "api_key_env": "OPENAI_API_KEY" } }
```

也可以打开增强模式，让 LLM 先分析整体书签语料，再提出补充规则并审查分类结果：

```json
{ "llm": { "enable": true, "enhanced": { "enable": true, "audit_batch_size": 40 } } }
```

增强模式默认关闭，书签越多 token 消耗越高。自动更新规则前会保留配置备份。网络或解析失败时会跳过对应阶段，不会中断本次运行。启用 LLM 后，书签标题和 URL 只会发送到你配置的 API 地址。

## 许可证

[MIT](LICENSE)
