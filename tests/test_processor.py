"""处理器集成测试"""

import os
from cleanbookmarks.processor import BookmarkProcessor


class TestBookmarkProcessor:
    def test_process_demo(self):
        processor = BookmarkProcessor()
        results = processor.process_files(
            input_files=["examples/demo_bookmarks.html"],
            output_dir="output_test",
        )
        assert results["total_bookmarks"] > 0
        assert results["processed_bookmarks"] > 0
        assert results["processed_bookmarks"] <= results["total_bookmarks"]
        # Check output files exist
        files = os.listdir("output_test")
        assert any(f.endswith(".html") for f in files)
        assert any(f.endswith(".json") for f in files)
        assert any(f.endswith(".markdown") for f in files)

    def test_classifier_stats(self):
        processor = BookmarkProcessor()
        stats = processor.get_classifier_statistics()
        assert "total_classified" in stats
        assert "classification_methods" in stats


class TestFolderInheritedClassification:
    """未分类书签继承原始文件夹语义"""

    def _make_processor(self):
        return BookmarkProcessor()

    def test_inherit_subject_from_folder(self):
        processor = self._make_processor()
        bookmark = {
            "url": "https://intranet.example.com/", "title": "某某内部系统",
            "folder_path": ["书签栏", "工作台", "webpage"],
        }
        classified = {
            "category": "未分类", "confidence": 0.0, "reasoning": [], "facets": {},
        }
        result = processor._inherit_folder_classification(bookmark, classified)
        assert result["category"] == "工作台"
        assert result["method"] == "folder_inherited"
        assert 0.4 < result["confidence"] < 1.0
        # webpage 层应作为 resource_type hint 而非主题
        assert result["facets"]["resource_type_hint"] == "webpage"

    def test_skip_browser_container_folders(self):
        processor = self._make_processor()
        bookmark = {
            "url": "https://x.example.com/", "title": "x",
            "folder_path": ["书签栏", "编程"],
        }
        classified = {"category": "未分类", "confidence": 0.0, "reasoning": [], "facets": {}}
        result = processor._inherit_folder_classification(bookmark, classified)
        # “书签栏”是浏览器容器，主题应取下一级“编程”
        assert result["category"] == "编程"

    def test_no_inherit_when_no_meaningful_folder(self):
        processor = self._make_processor()
        for folder_path in ([], ["书签栏"], ["Bookmarks Bar"]):
            bookmark = {"url": "https://x.com/", "title": "x", "folder_path": folder_path}
            classified = {"category": "未分类", "confidence": 0.0, "reasoning": [], "facets": {}}
            result = processor._inherit_folder_classification(bookmark, classified)
            assert result["category"] == "未分类"

    def test_classified_bookmarks_not_overridden(self):
        """规则已分类的书签不走继承（继承只是兜底）"""
        processor = self._make_processor()
        result = processor._classify_single({
            "url": "https://github.com/user/repo", "title": "some repo",
            "folder_path": ["书签栏", "工作台"],
        })
        assert result is not None
        # github.com 命中代码仓库规则，不应被 folder 覆盖成工作台
        assert "工作台" not in result["category"]
        assert result["method"] != "folder_inherited"
