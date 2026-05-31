import os
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from datetime import datetime

from .git_utils import get_repo, get_commit_info, get_commit_diff, FileDiff
from .ast_parser import get_parser, ASTParser, CallGraph as ASTCallGraph
from .llm_analyzer import get_llm_analyzer, LLMAnalyzer, AnalysisResult as LLMAnalysisResult
from .database import (
    SessionLocal, AnalysisResult, ChangedFile, ImpactedModule, CallGraph,
    risk_to_score, RISK_SCORES
)


class AnalysisService:
    def __init__(self):
        self.ast_parser = get_parser()
        self.llm_analyzer = get_llm_analyzer()
        self._cache: Dict[str, Tuple[ASTCallGraph, float]] = {}

    def _get_file_content(self, repo, tree, file_path: str) -> Optional[Tuple[str, str]]:
        parts = file_path.split('/')
        current = tree
        for i, part in enumerate(parts):
            found = False
            for entry in current:
                if entry.name == part:
                    if i == len(parts) - 1:
                        if entry.type == 'blob':
                            ext = Path(part).suffix.lower()
                            language = None
                            if ext == '.py': language = 'python'
                            elif ext == '.js': language = 'javascript'
                            elif ext == '.ts': language = 'typescript'
                            elif ext == '.java': language = 'java'
                            elif ext == '.go': language = 'go'
                            elif ext in {'.cpp', '.c'}: language = 'cpp'
                            elif ext == '.rs': language = 'rust'
                            if language:
                                try:
                                    blob = repo.get(entry.id)
                                    return (blob.data.decode('utf-8', errors='ignore'), language)
                                except:
                                    pass
                    else:
                        if entry.type == 'tree':
                            current = repo.get(entry.id)
                            found = True
                            break
            if not found and i < len(parts) - 1:
                return None
        return None

    def _get_cached_call_graph(self, repo_path: str, file_path: str) -> Optional[ASTCallGraph]:
        key = f"{repo_path}:{file_path}"
        if key in self._cache:
            return self._cache[key][0]
        return None

    def _cache_call_graph(self, repo_path: str, file_path: str, graph: ASTCallGraph):
        key = f"{repo_path}:{file_path}"
        self._cache[key] = (graph, datetime.now().timestamp())

    def _find_caller_files_from_db(self, repo_path: str, changed_func_names: Set[str]) -> Set[str]:
        db = SessionLocal()
        try:
            caller_files = set()
            for func_name in changed_func_names:
                callers = db.query(CallGraph).filter(
                    CallGraph.repo_path == repo_path,
                    CallGraph.calls.contains(func_name)
                ).all()
                for c in callers:
                    caller_files.add(c.file_path)
            return caller_files
        finally:
            db.close()

    def _parse_files_incremental(
        self, repo, commit, repo_path: str,
        file_paths: Set[str], parsed_graphs: Dict[str, ASTCallGraph]
    ) -> Dict[str, ASTCallGraph]:
        for file_path in file_paths:
            if file_path in parsed_graphs:
                continue
            cached = self._get_cached_call_graph(repo_path, file_path)
            if cached:
                parsed_graphs[file_path] = cached
                continue
            content_lang = self._get_file_content(repo, commit.tree, file_path)
            if content_lang:
                content, language = content_lang
                graph = self.ast_parser.parse_file(file_path, content, language)
                if graph:
                    parsed_graphs[file_path] = graph
                    self._cache_call_graph(repo_path, file_path, graph)
        return parsed_graphs

    def _update_call_graph_db(self, repo_path: str, graphs: Dict[str, ASTCallGraph]):
        db = SessionLocal()
        try:
            for file_path, graph in graphs.items():
                for func_name, func in graph.functions.items():
                    existing = db.query(CallGraph).filter(
                        CallGraph.repo_path == repo_path,
                        CallGraph.file_path == file_path,
                        CallGraph.function_name == func_name
                    ).first()
                    if existing:
                        existing.calls = list(set(func.calls))
                        existing.last_updated = datetime.utcnow()
                    else:
                        db.add(CallGraph(
                            repo_path=repo_path,
                            file_path=file_path,
                            function_name=func_name,
                            calls=list(set(func.calls)),
                            called_by=[]
                        ))
            db.commit()
        except Exception as e:
            db.rollback()
            print(f"Warning: Failed to update call graph cache: {e}")
        finally:
            db.close()

    def _find_previous_analysis(self, repo_path: str, commit_hash: str) -> Optional[dict]:
        db = SessionLocal()
        try:
            repo = get_repo(repo_path)
            commit = repo.get(commit_hash)
            if not commit or len(commit.parents) == 0:
                return None
            parent_hash = str(commit.parents[0].id)
            prev = db.query(AnalysisResult).filter(
                AnalysisResult.repo_path == repo_path,
                AnalysisResult.commit_hash == parent_hash
            ).first()
            if not prev:
                prev = db.query(AnalysisResult).filter(
                    AnalysisResult.repo_path == repo_path
                ).order_by(AnalysisResult.created_at.desc()).first()
            if not prev:
                return None
            changed = db.query(ChangedFile).filter(ChangedFile.analysis_id == prev.id).all()
            impacted = db.query(ImpactedModule).filter(ImpactedModule.analysis_id == prev.id).all()
            return {
                'id': prev.id,
                'commit_hash': prev.commit_hash,
                'risk_level': prev.risk_level,
                'risk_score': prev.risk_score,
                'summary': prev.summary,
                'changed_files': [
                    {'file_path': cf.file_path, 'changed_functions': cf.changed_functions or []}
                    for cf in changed
                ],
                'impacted_modules': [
                    {
                        'file_path': im.file_path,
                        'risk_level': im.risk_level,
                        'impacted_functions': im.impacted_functions or []
                    }
                    for im in impacted
                ]
            }
        finally:
            db.close()

    def _merge_chain_analysis(
        self,
        current_funcs: Set[str],
        current_impacted: List[dict],
        previous: Optional[dict]
    ) -> dict:
        if not previous:
            return {'merged': False, 'chain_impacted': [], 'chain_risk_boost': 0, 'chain_details': []}

        prev_funcs = set()
        prev_files = set()
        for cf in previous['changed_files']:
            prev_files.add(cf['file_path'])
            for fn in cf.get('changed_functions', []):
                if isinstance(fn, dict):
                    prev_funcs.add(fn.get('name', ''))
                elif isinstance(fn, str):
                    prev_funcs.add(fn)

        prev_impacted_funcs = set()
        for im in previous['impacted_modules']:
            for fn in im.get('impacted_functions', []):
                prev_impacted_funcs.add(fn)

        overlap_on_prev_changed = current_funcs & prev_funcs
        overlap_on_prev_impacted = current_funcs & prev_impacted_funcs

        if not overlap_on_prev_changed and not overlap_on_prev_impacted:
            return {'merged': False, 'chain_impacted': [], 'chain_risk_boost': 0, 'chain_details': []}

        chain_impacted = []
        chain_details = []

        if overlap_on_prev_changed:
            chain_details.append(
                f"本次变更修改了前次commit已变更的函数: {','.join(list(overlap_on_prev_changed)[:10])}"
            )
            prev_impacted_files = {im['file_path'] for im in previous['impacted_modules']}
            current_impacted_files = {im['file_path'] for im in current_impacted}
            cascade_files = prev_impacted_files - current_impacted_files
            for fp in cascade_files:
                matching = [im for im in previous['impacted_modules'] if im['file_path'] == fp]
                for m in matching:
                    chain_impacted.append({
                        'file_path': fp,
                        'risk_level': m['risk_level'],
                        'reason': f"[链式传递] 前次commit的影响仍有效: {m.get('impacted_functions', [])}",
                        'impacted_functions': m.get('impacted_functions', [])
                    })

        if overlap_on_prev_impacted:
            chain_details.append(
                f"本次变更修改了前次commit已受影响的函数: {','.join(list(overlap_on_prev_impacted)[:10])}"
            )

        risk_boost = 0
        if overlap_on_prev_changed:
            risk_boost += 1
        if overlap_on_prev_impacted:
            risk_boost += 1

        return {
            'merged': True,
            'chain_impacted': chain_impacted,
            'chain_risk_boost': risk_boost,
            'chain_details': chain_details
        }

    def analyze_commit(self, repo_path: str, commit_hash: str, use_llm: bool = True) -> dict:
        repo = get_repo(repo_path)
        commit_info = get_commit_info(repo, commit_hash)
        commit = repo.get(commit_hash)
        file_diffs = get_commit_diff(repo, commit_hash)

        changed_files_data = []
        changed_func_names: Set[str] = set()
        parsed_graphs: Dict[str, ASTCallGraph] = {}

        for fd in file_diffs:
            if fd.language and fd.new_content:
                call_graph = self.ast_parser.parse_file(fd.file_path, fd.new_content, fd.language)
                changed_funcs = []
                if call_graph:
                    parsed_graphs[fd.file_path] = call_graph
                    funcs = self.ast_parser.get_changed_functions(call_graph, fd.changed_lines)
                    for f in funcs:
                        changed_func_names.add(f.name)
                        changed_funcs.append({
                            'name': f.name,
                            'is_public': f.is_public,
                            'parameters': f.parameters
                        })
                changed_files_data.append({
                    'file_path': fd.file_path,
                    'language': fd.language,
                    'diff': fd.diff,
                    'changed_functions': changed_funcs
                })

        if changed_func_names:
            db_caller_files = self._find_caller_files_from_db(repo_path, changed_func_names)
            self._parse_files_incremental(repo, commit, repo_path, db_caller_files, parsed_graphs)
        self._update_call_graph_db(repo_path, parsed_graphs)

        if use_llm:
            try:
                llm_result = self.llm_analyzer.analyze_impact(changed_files_data, parsed_graphs)
            except Exception as e:
                print(f"LLM analysis failed, falling back to quick analysis: {e}")
                llm_result = self.llm_analyzer.quick_analysis(changed_files_data, parsed_graphs)
        else:
            llm_result = self.llm_analyzer.quick_analysis(changed_files_data, parsed_graphs)

        previous = self._find_previous_analysis(repo_path, commit_hash)

        current_impacted_dicts = [
            {
                'file_path': im.file_path,
                'risk_level': im.risk_level,
                'impacted_functions': im.impacted_functions
            }
            for im in llm_result.impacted_modules
        ]

        chain = self._merge_chain_analysis(changed_func_names, current_impacted_dicts, previous)

        if chain['merged']:
            existing_files = {im.file_path for im in llm_result.impacted_modules}
            for ci in chain['chain_impacted']:
                if ci['file_path'] not in existing_files:
                    from .llm_analyzer import ImpactAssessment
                    llm_result.impacted_modules.append(ImpactAssessment(
                        file_path=ci['file_path'],
                        risk_level=ci['risk_level'],
                        reason=ci['reason'],
                        impacted_functions=ci['impacted_functions']
                    ))
                    existing_files.add(ci['file_path'])

            boost = chain['chain_risk_boost']
            current_score = risk_to_score(llm_result.overall_risk)
            boosted_score = min(current_score + boost, 4)
            score_to_risk = {v: k for k, v in RISK_SCORES.items()}
            llm_result.overall_risk = score_to_risk.get(boosted_score, llm_result.overall_risk)

            chain_summary = "; ".join(chain['chain_details'])
            llm_result.summary = f"{llm_result.summary} | 链式影响: {chain_summary}"

        prev_id = previous['id'] if previous else None

        result_id = self._save_to_database(
            repo_path, commit_hash, commit_info, llm_result,
            changed_files_data, prev_id, chain
        )

        return self._format_result(result_id, commit_info, llm_result, changed_files_data, chain, prev_id)

    def _save_to_database(
        self, repo_path: str, commit_hash: str, commit_info,
        llm_result: LLMAnalysisResult, changed_files: List[Dict],
        previous_analysis_id: Optional[int], chain: dict
    ) -> int:
        db = SessionLocal()
        try:
            score = risk_to_score(llm_result.overall_risk)
            analysis = AnalysisResult(
                repo_path=repo_path,
                commit_hash=commit_hash,
                branch=commit_info.branch,
                author=commit_info.author,
                message=commit_info.message,
                risk_level=llm_result.overall_risk,
                risk_score=score,
                summary=llm_result.summary,
                previous_analysis_id=previous_analysis_id,
                chain_merged=1 if chain.get('merged') else 0
            )
            db.add(analysis)
            db.flush()

            for cf in changed_files:
                db.add(ChangedFile(
                    analysis_id=analysis.id,
                    file_path=cf['file_path'],
                    language=cf['language'],
                    diff=cf['diff'],
                    changed_functions=cf['changed_functions']
                ))
            for im in llm_result.impacted_modules:
                db.add(ImpactedModule(
                    analysis_id=analysis.id,
                    file_path=im.file_path,
                    risk_level=im.risk_level,
                    reason=im.reason,
                    impacted_functions=im.impacted_functions
                ))
            db.commit()
            return analysis.id
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()

    def _format_result(
        self, result_id: int, commit_info, llm_result: LLMAnalysisResult,
        changed_files: List[Dict], chain: dict, previous_analysis_id: Optional[int]
    ) -> dict:
        result = {
            'id': result_id,
            'commit': {
                'hash': commit_info.hash,
                'author': commit_info.author,
                'message': commit_info.message,
                'branch': commit_info.branch
            },
            'risk_level': llm_result.overall_risk,
            'risk_score': risk_to_score(llm_result.overall_risk),
            'summary': llm_result.summary,
            'changed_files': [
                {
                    'file_path': cf['file_path'],
                    'language': cf['language'],
                    'changed_functions': [f['name'] for f in cf['changed_functions']]
                }
                for cf in changed_files
            ],
            'impacted_modules': [
                {
                    'file_path': im.file_path,
                    'risk_level': im.risk_level,
                    'reason': im.reason,
                    'impacted_functions': im.impacted_functions
                }
                for im in llm_result.impacted_modules
            ],
            'chain_analysis': {
                'merged_with_previous': chain.get('merged', False),
                'previous_analysis_id': previous_analysis_id,
                'chain_details': chain.get('chain_details', []),
                'chain_impacted_modules': chain.get('chain_impacted', []),
                'risk_boost': chain.get('chain_risk_boost', 0)
            }
        }
        return result

    def get_history(self, repo_path: Optional[str] = None, limit: int = 20) -> List[dict]:
        db = SessionLocal()
        try:
            query = db.query(AnalysisResult).order_by(AnalysisResult.created_at.desc())
            if repo_path:
                query = query.filter(AnalysisResult.repo_path == repo_path)
            results = query.limit(limit).all()
            return [
                {
                    'id': r.id,
                    'repo_path': r.repo_path,
                    'commit_hash': r.commit_hash,
                    'branch': r.branch,
                    'author': r.author,
                    'message': r.message,
                    'risk_level': r.risk_level,
                    'risk_score': r.risk_score,
                    'summary': r.summary,
                    'chain_merged': r.chain_merged,
                    'previous_analysis_id': r.previous_analysis_id,
                    'created_at': r.created_at.isoformat()
                }
                for r in results
            ]
        finally:
            db.close()

    def get_result(self, result_id: int) -> Optional[dict]:
        db = SessionLocal()
        try:
            analysis = db.query(AnalysisResult).filter(AnalysisResult.id == result_id).first()
            if not analysis:
                return None
            changed_files = db.query(ChangedFile).filter(ChangedFile.analysis_id == result_id).all()
            impacted_modules = db.query(ImpactedModule).filter(ImpactedModule.analysis_id == result_id).all()
            chain_details = []
            if analysis.chain_merged:
                chain_details.append("本次分析与前次commit存在链式影响")
            return {
                'id': analysis.id,
                'repo_path': analysis.repo_path,
                'commit': {
                    'hash': analysis.commit_hash,
                    'author': analysis.author,
                    'message': analysis.message,
                    'branch': analysis.branch
                },
                'risk_level': analysis.risk_level,
                'risk_score': analysis.risk_score,
                'summary': analysis.summary,
                'created_at': analysis.created_at.isoformat(),
                'chain_merged': analysis.chain_merged,
                'previous_analysis_id': analysis.previous_analysis_id,
                'chain_details': chain_details,
                'changed_files': [
                    {
                        'file_path': cf.file_path,
                        'language': cf.language,
                        'changed_functions': cf.changed_functions
                    }
                    for cf in changed_files
                ],
                'impacted_modules': [
                    {
                        'file_path': im.file_path,
                        'risk_level': im.risk_level,
                        'reason': im.reason,
                        'impacted_functions': im.impacted_functions
                    }
                    for im in impacted_modules
                ]
            }
        finally:
            db.close()

    def get_trend_data(self, repo_path: str, limit: int = 30) -> List[dict]:
        db = SessionLocal()
        try:
            results = db.query(AnalysisResult).filter(
                AnalysisResult.repo_path == repo_path
            ).order_by(AnalysisResult.created_at.asc()).limit(limit).all()
            return [
                {
                    'id': r.id,
                    'commit_hash': r.commit_hash[:8],
                    'risk_level': r.risk_level,
                    'risk_score': r.risk_score,
                    'chain_merged': r.chain_merged,
                    'created_at': r.created_at.isoformat(),
                    'summary': r.summary
                }
                for r in results
            ]
        finally:
            db.close()

    def get_chain(self, analysis_id: int, depth: int = 5) -> List[dict]:
        db = SessionLocal()
        try:
            chain = []
            current = db.query(AnalysisResult).filter(AnalysisResult.id == analysis_id).first()
            visited = set()
            while current and depth > 0 and current.id not in visited:
                visited.add(current.id)
                chain.append({
                    'id': current.id,
                    'commit_hash': current.commit_hash[:8],
                    'risk_level': current.risk_level,
                    'risk_score': current.risk_score,
                    'summary': current.summary,
                    'chain_merged': current.chain_merged,
                    'created_at': current.created_at.isoformat()
                })
                if current.previous_analysis_id:
                    current = db.query(AnalysisResult).filter(
                        AnalysisResult.id == current.previous_analysis_id
                    ).first()
                else:
                    break
                depth -= 1
            return chain
        finally:
            db.close()


_analysis_service = None


def get_analysis_service() -> AnalysisService:
    global _analysis_service
    if _analysis_service is None:
        _analysis_service = AnalysisService()
    return _analysis_service
