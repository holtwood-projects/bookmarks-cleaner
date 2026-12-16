"""书签加载器测试"""

from cleanbookmarks.loader import BookmarkLoader


class TestBookmarkLoader:
    def test_load_demo(self):
        loader = BookmarkLoader()
        bookmarks, stats = loader.load_from_files(["examples/demo_bookmarks.html"])
        assert stats["files_loaded"] == 1
        assert stats["total_bookmarks"] > 0
        assert all("url" in b and "title" in b for b in bookmarks)

    def test_invalid_urls_skipped(self):
        loader = BookmarkLoader()
        bookmarks, _ = loader.load_from_files(["examples/demo_bookmarks.html"])
        # All loaded bookmarks should have valid http(s) URLs
        assert all(b["url"].startswith(("http://", "https://")) for b in bookmarks)

    def test_limit(self):
        loader = BookmarkLoader()
        bookmarks, stats = loader.load_from_files(["examples/demo_bookmarks.html"], limit=5)
        assert len(bookmarks) <= 5


class TestFolderPathExtraction:
    """SAX 解析器提取文件夹路径（<DT> 不闭合导致 DOM 层级不可靠，必须走事件流）"""

    SAMPLE = """<!DOCTYPE NETSCAPE-Bookmark-file-1>
<DL><p>
    <DT><H3 PERSONAL_TOOLBAR_FOLDER="true">书签栏</H3>
    <DL><p>
        <DT><H3>工作台</H3>
        <DL><p>
            <DT><A HREF="https://a.example.com/1">书签1</A>
            <DT><H3>webpage</H3>
            <DL><p>
                <DT><A HREF="https://a.example.com/2">书签2</A>
            </DL><p>
        </DL><p>
        <DT><A HREF="https://a.example.com/3">书签3</A>
    </DL><p>
</DL><p>"""

    def _load_sample(self, tmp_path):
        f = tmp_path / "bm.html"
        f.write_text(self.SAMPLE, encoding="utf-8")
        loader = BookmarkLoader()
        return loader.load_from_file(str(f))

    def test_folder_path_nested(self, tmp_path):
        bookmarks = self._load_sample(tmp_path)
        by_url = {b["url"]: b for b in bookmarks}
        assert by_url["https://a.example.com/1"]["folder_path"] == ["书签栏", "工作台"]
        assert by_url["https://a.example.com/2"]["folder_path"] == ["书签栏", "工作台", "webpage"]
        assert by_url["https://a.example.com/3"]["folder_path"] == ["书签栏"]

    def test_folder_path_key_present(self, tmp_path):
        bookmarks = self._load_sample(tmp_path)
        assert all("folder_path" in b for b in bookmarks)


class TestTitleDecoding:
    """HTML 实体双重解码与空白归一化"""

    def test_double_encoded_entity(self, tmp_path):
        # 浏览器导出时会把已编码实体的 & 再编码：&#x27; -> &amp;#x27;
        f = tmp_path / "bm.html"
        f.write_text(
            "<DL><p><DT><A HREF='https://a.com'>Long Luo&amp;#x27;s Life</A></DL><p>",
            encoding="utf-8",
        )
        loader = BookmarkLoader()
        bookmarks = loader.load_from_file(str(f))
        assert bookmarks[0]["title"] == "Long Luo's Life"

    def test_nbsp_normalized(self, tmp_path):
        f = tmp_path / "bm.html"
        f.write_text(
            "<DL><p><DT><A HREF='https://a.com'>9.3 &amp;nbsp; 图的遍历</A></DL><p>",
            encoding="utf-8",
        )
        loader = BookmarkLoader()
        bookmarks = loader.load_from_file(str(f))
        assert bookmarks[0]["title"] == "9.3 图的遍历"
