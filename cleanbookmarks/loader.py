"""书签加载器 - 从 HTML 文件加载书签"""

from __future__ import annotations

import html
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple

from cleanbookmarks.text_utils import TextCleaner

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None  # type: ignore[assignment]


class _NetscapeBookmarkParser(HTMLParser):
    """Netscape 书签格式的 SAX 式解析器

    为什么不能依赖 DOM 树层级：<DT> 标签在该格式中从不闭合，lxml/html.parser
    构建出的嵌套结构会错位（文件夹 DL 与书签 DT 层级混乱）。但标签事件的线性
    顺序是可靠的，因此用 DL 开/闭事件维护文件夹栈：

    - <H3> 文本 -> 待进入文件夹名（pending）
    - <DL> 开始 -> 消费 pending 入栈（无 pending 则为根层，入栈 None 占位）
    - </DL> 结束 -> 出栈
    - <A> 书签 -> 当前栈即为 folder_path（过滤 None 占位）
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.folder_stack: List[Optional[str]] = []
        self.pending_folder: Optional[str] = None
        self._in_h3 = False
        self._in_a = False
        self._h3_parts: List[str] = []
        self._a_parts: List[str] = []
        self._a_attrs: Dict[str, str] = {}
        self.entries: List[Dict] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]):
        if tag == "h3":
            self._in_h3 = True
            self._h3_parts = []
        elif tag == "dl":
            self.folder_stack.append(self.pending_folder)
            self.pending_folder = None
        elif tag == "a" and not self._in_a:
            self._in_a = True
            self._a_parts = []
            self._a_attrs = {k: v or "" for k, v in attrs}

    def handle_endtag(self, tag: str):
        if tag == "h3" and self._in_h3:
            self._in_h3 = False
            folder_name = "".join(self._h3_parts).strip()
            if folder_name:
                self.pending_folder = folder_name
        elif tag == "a" and self._in_a:
            self._in_a = False
            self.entries.append({
                "url": self._a_attrs.get("href", ""),
                "title": "".join(self._a_parts).strip(),
                "add_date": self._a_attrs.get("add_date", ""),
                "last_modified": self._a_attrs.get("last_modified", ""),
                "folder_path": [f for f in self.folder_stack if f],
            })
        elif tag == "dl":
            if self.folder_stack:
                self.folder_stack.pop()

    def handle_data(self, data: str):
        if self._in_h3:
            self._h3_parts.append(data)
        if self._in_a:
            self._a_parts.append(data)


def decode_html_entities(text: str, max_iterations: int = 3) -> str:
    """反复解码 HTML 实体直到稳定（处理浏览器导出时的双重编码）

    浏览器导出书签时会把已编码实体的 `&` 再编码一次（如 `'` -> `&#x27;` -> `&amp;#x27;`），
    单层解析后仍残留 `&#x27;` 字面量，需要迭代解码。max_iterations 防止畸形输入死循环。
    """
    result = text
    for _ in range(max_iterations):
        decoded = html.unescape(result)
        if decoded == result:
            break
        result = decoded
    return result


_WHITESPACE_RUN = re.compile(r"\s+")


def normalize_title_whitespace(title: str) -> str:
    """将不间断空格等 Unicode 空白归一化为普通空格，并压缩连续空白"""
    return _WHITESPACE_RUN.sub(" ", title.replace("\xa0", " ")).strip()


class BookmarkLoader:
    """书签加载器，支持并行加载和 URL 验证"""

    _INVALID_URL_PREFIXES = (
        "javascript:", "data:", "chrome:", "about:", "file:", "mailto:",
    )

    def __init__(self, max_workers: int = 8, title_rules: Optional[Dict] = None):
        self.max_workers = max_workers
        self.logger = logging.getLogger(__name__)
        # 标题清理规则来自配置 title_cleaning_rules（站点前缀/后缀/字符替换）
        self._cleaner = TextCleaner(
            prefixes=(title_rules or {}).get("prefixes"),
            suffixes=(title_rules or {}).get("suffixes"),
            replacements=(title_rules or {}).get("replacements"),
        )
        self.stats = {
            "files_loaded": 0, "files_failed": 0,
            "total_bookmarks": 0, "invalid_urls_skipped": 0,
        }

    def load_from_files(self, input_files: List[str], limit: int = 0) -> Tuple[List[Dict], Dict]:
        self._reset_stats()
        all_bookmarks: List[Dict] = []
        with ThreadPoolExecutor(max_workers=min(len(input_files), self.max_workers)) as executor:
            futures = {executor.submit(self.load_from_file, fp): fp for fp in input_files}
            for future in as_completed(futures):
                file_path = futures[future]
                try:
                    bookmarks = future.result()
                    all_bookmarks.extend(bookmarks)
                    self.stats["files_loaded"] += 1
                except Exception as e:
                    self.logger.error(f"加载文件失败 {file_path}: {e}")
                    self.stats["files_failed"] += 1
        if limit > 0 and len(all_bookmarks) > limit:
            self.logger.info(f"应用 --limit={limit}，截断 {len(all_bookmarks)} -> {limit} 个书签")
            all_bookmarks = all_bookmarks[:limit]
        self.stats["total_bookmarks"] = len(all_bookmarks)
        return all_bookmarks, self.stats.copy()

    def load_from_file(self, file_path: str) -> List[Dict]:
        bookmarks: List[Dict] = []
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                content = f.read()
            entries = self._parse_entries(content)
            for entry in entries:
                url = (entry.get("url") or "").strip()
                title = self._clean_title_text(entry.get("title") or "")
                if url and title and self._is_valid_url(url):
                    bookmarks.append({
                        "url": url, "title": title, "source_file": file_path,
                        "add_date": entry.get("add_date", ""),
                        "last_modified": entry.get("last_modified", ""),
                        "folder_path": entry.get("folder_path") or [],
                    })
                elif url and title:
                    self.stats["invalid_urls_skipped"] += 1
            self.logger.info(f"从 {file_path} 加载了 {len(bookmarks)} 个书签")
        except Exception as e:
            self.logger.error(f"加载文件失败 {file_path}: {e}")
            raise
        return bookmarks

    def _parse_entries(self, content: str) -> List[Dict]:
        """优先 SAX 解析（保留文件夹路径），失败时回退 BeautifulSoup 平铺（无路径）"""
        try:
            parser = _NetscapeBookmarkParser()
            parser.feed(content)
            parser.close()
            if parser.entries:
                return parser.entries
        except Exception as e:
            self.logger.debug(f"SAX 解析失败，回退 BeautifulSoup: {e}")
        return self._parse_entries_bs4(content)

    def _parse_entries_bs4(self, content: str) -> List[Dict]:
        if BeautifulSoup is None:
            raise ImportError("缺少依赖 beautifulsoup4，请先安装：pip install beautifulsoup4")
        try:
            soup = BeautifulSoup(content, "lxml")
        except Exception:
            soup = BeautifulSoup(content, "html.parser")
        entries = []
        for link in soup.find_all("a", href=True):
            entries.append({
                "url": link.get("href", ""),
                "title": (link.string or link.get_text() or "").strip(),
                "add_date": link.get("add_date", ""),
                "last_modified": link.get("last_modified", ""),
                "folder_path": [],
            })
        return entries

    def _clean_title_text(self, raw_title: str) -> str:
        """实体二次解码 + 空白归一化 + 配置的清理规则"""
        decoded = decode_html_entities(raw_title)
        normalized = normalize_title_whitespace(decoded)
        return self._cleaner.clean_title(normalized)

    def _is_valid_url(self, url: str) -> bool:
        if not url:
            return False
        if url.lower().startswith(self._INVALID_URL_PREFIXES):
            return False
        return url.startswith(("http://", "https://"))

    def _reset_stats(self):
        self.stats = {
            "files_loaded": 0, "files_failed": 0,
            "total_bookmarks": 0, "invalid_urls_skipped": 0,
        }
