"""书签处理器 - 核心处理流程编排"""

from __future__ import annotations

import logging
import os
import time
from typing import Dict, List, Optional

from cleanbookmarks.classifier import BookmarkClassifier
from cleanbookmarks.config import load_json_config, resolve_config_path
from cleanbookmarks.deduplicator import BookmarkDeduplicator
from cleanbookmarks.exporter import DataExporter
from cleanbookmarks.llm_workflow import LLMEnhancedWorkflow, apply_audit_fixes
from cleanbookmarks.loader import BookmarkLoader
from cleanbookmarks.organizer import OrganizationPipeline
from cleanbookmarks.taxonomy import TaxonomyService
from cleanbookmarks.text_utils import normalize_category_config, normalize_category_string

logger = logging.getLogger(__name__)


class BookmarkProcessor:
    """书签处理器 - 门面入口

    编排 load -> dedup -> classify -> organize -> export 流程。
    """

    MAX_WORKERS_LIMIT = 32

    def __init__(
        self,
        config_path: Optional[str] = None,
        max_workers: int = 4,
        confidence_threshold: Optional[float] = None,
    ):
        resolved_path, _ = resolve_config_path(config_path)
        self.config_path = str(resolved_path)
        self.max_workers = min(max_workers, self.MAX_WORKERS_LIMIT)
        self.confidence_threshold = confidence_threshold
        self.logger = logging.getLogger(__name__)

        # 加载配置
        raw_config, _, _ = load_json_config(self.config_path)
        self.config = normalize_category_config(raw_config)
        if self.confidence_threshold is not None:
            self.config.setdefault("ai_settings", {})["confidence_threshold"] = self.confidence_threshold

        # 初始化组件
        self.classifier = BookmarkClassifier(
            config_path=self.config_path,
            config=self.config,
        )
        self.standardizer = TaxonomyService(self.config)
        title_rules = self.config.get("title_cleaning_rules")
        self.loader = BookmarkLoader(
            max_workers=min(self.max_workers, 8),
            title_rules=title_rules if isinstance(title_rules, dict) else None,
        )
        self.deduplicator = BookmarkDeduplicator()
        self.organization = OrganizationPipeline(self.standardizer)
        self.exporter = DataExporter(config=self.config, taxonomy=self.standardizer)

        # LLM 增强工作流（可选）：llm.enable + llm.enhanced.enable 时才激活
        llm_classifier = self.classifier.llm_classifier
        self.workflow: Optional[LLMEnhancedWorkflow] = None
        if llm_classifier is not None:
            workflow = LLMEnhancedWorkflow(llm_classifier, self.config_path)
            if workflow.enabled():
                self.workflow = workflow
        self.enhanced_enabled = self.workflow is not None

        self.stats = self._init_stats()

    def _init_stats(self) -> Dict:
        return {
            "total_bookmarks": 0,
            "processed_bookmarks": 0,
            "duplicates_removed": 0,
            "errors": 0,
            "processing_time": 0.0,
            "categories_found": {},
            "files_processed": 0,
        }

    def process_files(
        self,
        input_files: List[str],
        output_dir: str = "output",
        limit: int = 0,
    ) -> Dict:
        """处理书签文件：加载 -> 去重 -> 分类 -> 组织 -> 导出"""
        start_time = time.time()
        self.stats = self._init_stats()
        self.logger.info(f"开始处理 {len(input_files)} 个文件")
        os.makedirs(output_dir, exist_ok=True)

        # 1. 加载
        all_bookmarks, load_stats = self.loader.load_from_files(input_files, limit=limit)
        self.stats["files_processed"] = load_stats["files_loaded"]
        self.stats["total_bookmarks"] = len(all_bookmarks)
        if not all_bookmarks:
            self.logger.warning("没有找到有效的书签")
            return self.stats

        # 2. 去重
        unique_bookmarks, duplicates, dedup_stats = self._deduplicate(all_bookmarks)
        self.stats["duplicates_removed"] = dedup_stats["duplicates_removed"]

        # 2.5 LLM 增强 A+B：语料分析 + 配置优化（可选，失败自动跳过）
        if self.enhanced_enabled and self.workflow is not None:
            self._llm_analyze_and_optimize(unique_bookmarks)

        # 3. 分类
        self.logger.info(f"开始分类 {len(unique_bookmarks)} 个书签...")
        classified_bookmarks, class_stats = self._classify_batch(unique_bookmarks)
        self.stats["processed_bookmarks"] = class_stats["classified_count"]
        self.stats["errors"] += class_stats["errors"]
        self.stats["categories_found"] = class_stats["categories_found"]

        # 3.5 LLM 增强 C：逐条审核修正（可选，失败自动跳过）
        if self.enhanced_enabled and self.workflow is not None:
            classified_bookmarks = self._llm_audit(classified_bookmarks)

        # 4. 组织
        organized_bookmarks, org_stats = self.organization.organize(classified_bookmarks, self.config)
        self.stats["subjects_found"] = org_stats.get("total_subjects", 0)

        # 5. 导出（附带分类器统计，供 markdown 报告使用）
        # 处理时间必须在导出前写入 stats，否则报告中永远是 0.00 秒
        self.stats["processing_time"] = time.time() - start_time
        self.stats["classifier_stats"] = self.classifier.get_statistics()
        self.exporter.export_all_formats(organized_bookmarks, output_dir, stats=self.stats)

        self.logger.info(f"处理完成: {self.stats['processed_bookmarks']} 个书签已分类")
        return self.stats

    def _deduplicate(self, bookmarks: List[Dict]):
        """去重：由 BookmarkDeduplicator 统一处理（精确 URL 匹配 + 相似度检测）"""
        unique, duplicates = self.deduplicator.remove_duplicates(bookmarks)
        stats = {
            "input_count": len(bookmarks),
            "output_count": len(unique),
            "duplicates_removed": len(duplicates),
        }
        return unique, duplicates, stats

    def _llm_analyze_and_optimize(self, bookmarks: List[Dict]) -> None:
        """LLM 增强 A+B：语料分析 + 配置优化覆写（任一失败跳过，不阻断流程）"""
        workflow = self.workflow
        if workflow is None:
            return
        try:
            if workflow.stage_enabled("analyze_corpus", True):
                corpus = workflow.analyze_corpus(bookmarks)
                if corpus and corpus.get("summary"):
                    self.logger.info(f"LLM 语料分析: {corpus['summary'][:80]}...")
            else:
                corpus = None
        except Exception as e:
            self.logger.warning(f"LLM 语料分析失败，跳过: {e}")
            corpus = None

        if not workflow.stage_enabled("optimize_config", True):
            return
        try:
            updates = workflow.suggest_config_updates(corpus)
            if updates and (updates.get("category_updates") or updates.get("add_categories")):
                if workflow.apply_and_persist(updates):
                    # 覆写成功后重载内存中的配置与依赖组件
                    from cleanbookmarks.config import read_json_config_file
                    from pathlib import Path
                    new_raw = read_json_config_file(Path(self.config_path))
                    self.config = normalize_category_config(new_raw)
                    if self.confidence_threshold is not None:
                        self.config.setdefault("ai_settings", {})["confidence_threshold"] = self.confidence_threshold
                    self.classifier.reload_config(self.config)
                    self.standardizer = TaxonomyService(self.config)
                    self.organization = OrganizationPipeline(self.standardizer)
                    self.exporter.config = self.config
                    self.exporter._taxonomy = self.standardizer
                    self.logger.info("LLM 配置优化：分类器/组织器已按新配置重建")
            else:
                self.logger.info("LLM 配置优化：无规则增量建议，跳过覆写")
        except Exception as e:
            self.logger.warning(f"LLM 配置优化失败，跳过: {e}")

    def _llm_audit(self, classified_bookmarks: List[Dict]) -> List[Dict]:
        """LLM 增强 C：逐条审核分类结果并按 index 应用修正"""
        workflow = self.workflow
        if workflow is None:
            return classified_bookmarks
        try:
            stats = workflow.audit_results(classified_bookmarks)
            if stats["fixes"]:
                applied = apply_audit_fixes(classified_bookmarks, stats["fixes"])
                self.logger.info(f"LLM 审核: 审 {stats['audited']} 条，修正 {applied} 条")
            else:
                self.logger.info(f"LLM 审核: 审 {stats['audited']} 条，无修正")
        except Exception as e:
            self.logger.warning(f"LLM 结果审核失败，跳过: {e}")
        return classified_bookmarks

    def _classify_batch(self, bookmarks: List[Dict]) -> tuple:
        """并行批量分类"""
        from concurrent.futures import ThreadPoolExecutor, as_completed

        classified: List[Dict] = []
        errors = 0
        categories_found: Dict[str, int] = {}

        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            future_to_bookmark = {
                executor.submit(self._classify_single, b): b for b in bookmarks
            }
            for future in as_completed(future_to_bookmark):
                bookmark = future_to_bookmark[future]
                try:
                    result = future.result(timeout=30)
                    if result:
                        classified.append(result)
                        category = result.get("category", "未分类")
                        categories_found[category] = categories_found.get(category, 0) + 1
                    else:
                        # _classify_single 内部异常返回 None，同样计入错误
                        self.logger.debug(f"分类返回空结果 {bookmark.get('url', 'unknown')}")
                        errors += 1
                except Exception as e:
                    self.logger.error(f"分类失败 {bookmark.get('url', 'unknown')}: {e}")
                    errors += 1

        stats = {
            "classified_count": len(classified),
            "errors": errors,
            "processing_time": 0.0,
            "categories_found": categories_found,
        }
        return classified, stats

    def _classify_single(self, bookmark: Dict) -> Optional[Dict]:
        """分类单个书签"""
        try:
            result = self.classifier.classify(bookmark["url"], bookmark["title"])
            classified = {
                **bookmark,
                "category": normalize_category_string(result.category),
                "subcategory": result.subcategory,
                "confidence": result.confidence,
                "alternatives": result.alternatives,
                "reasoning": result.reasoning,
                "method": result.method,
                "processing_time": result.processing_time,
                "facets": result.facets,
            }
            if classified["category"] == "未分类":
                classified = self._inherit_folder_classification(bookmark, classified)
            return classified
        except Exception as e:
            self.logger.debug(f"分类失败 [{bookmark.get('url', 'unknown')}]: {e}")
            return None

    # 浏览器导出文件的顶层容器文件夹名（不构成分类语义，继承时跳过）
    CONTAINER_FOLDER_NAMES = {
        "书签栏", "收藏夹栏", "书签菜单", "其他书签", "手机书签",
        "bookmarks bar", "bookmarks menu", "other bookmarks",
        "mobile bookmarks", "bookmarks", "mozilla firefox",
        "site", "sites", "网站", "links",
    }

    def _inherit_folder_classification(self, bookmark: Dict, classified: Dict) -> Dict:
        """未分类书签的兜底：继承原始文件夹语义

        用户导出前手工整理过的文件夹结构是最强的先验信号——尤其是内网工具等
        规则不可能覆盖的书签，用户往往已经放进了有意义的文件夹。策略：

        - 跳过浏览器容器层（书签栏等），取第一个非资源类型的文件夹名作为主题
        - 途经的资源类型文件夹名（webpage/documentation/tool 等）作为 resource_type hint
        - 置信度低于规则命中（0.65），method 标记为 folder_inherited 以便审计
        """
        folder_path = bookmark.get("folder_path") or []
        if not folder_path:
            return classified

        meaningful = [
            f for f in folder_path
            if str(f).strip().lower() not in self.CONTAINER_FOLDER_NAMES
        ]
        if not meaningful:
            return classified

        subject_candidate = None
        rt_hint = None
        for name in meaningful:
            normalized_rt = self.standardizer.normalize_resource_type(str(name))
            if normalized_rt:
                if rt_hint is None:
                    rt_hint = normalized_rt
                continue
            if subject_candidate is None:
                subject_candidate = str(name).strip()

        if not subject_candidate and not rt_hint:
            return classified

        result = dict(classified)
        reasoning = list(result.get("reasoning") or [])
        if subject_candidate:
            subject = self.standardizer.normalize_subject(subject_candidate) or subject_candidate
            result["category"] = normalize_category_string(subject)
            result["confidence"] = 0.65
            result["method"] = "folder_inherited"
            reasoning.append(f"继承原始文件夹分类: {'/'.join(meaningful)} -> {subject}")
        if rt_hint:
            facets = dict(result.get("facets") or {})
            facets.setdefault("resource_type_hint", rt_hint)
            result["facets"] = facets
        result["reasoning"] = reasoning
        return result

    def get_classifier_statistics(self) -> Dict:
        return self.classifier.get_statistics()
