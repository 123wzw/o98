import json
import requests
from typing import Dict, List
from dataclasses import dataclass

from .config import OLLAMA_BASE_URL, OLLAMA_MODEL
from .ast_parser import CallGraph


@dataclass
class ImpactAssessment:
    file_path: str
    risk_level: str
    reason: str
    impacted_functions: List[str]


@dataclass
class AnalysisResult:
    overall_risk: str
    summary: str
    impacted_modules: List[ImpactAssessment]


class LLMAnalyzer:
    def __init__(self, base_url: str = OLLAMA_BASE_URL, model: str = OLLAMA_MODEL):
        self.base_url = base_url.rstrip('/')
        self.model = model
    
    def _call_ollama(self, prompt: str) -> str:
        try:
            response = requests.post(
                f"{self.base_url}/api/generate",
                json={
                    "model": self.model,
                    "prompt": prompt,
                    "stream": False,
                    "temperature": 0,
                    "num_predict": 200,
                },
                timeout=60
            )
            response.raise_for_status()
            result = response.json()
            return result.get("response", "")
        except Exception as e:
            print(f"Ollama error: {e}")
            return ""
    
    def _build_minimal_prompt(
        self,
        changed_files: List[Dict],
        call_graphs: Dict[str, CallGraph]
    ) -> str:
        changed = []
        public_changed = []
        
        for cf in changed_files:
            for f in cf['changed_functions']:
                fn = f['name']
                params = ','.join(f['parameters'])
                changed.append(f"{fn}({params})")
                if f.get('is_public', False):
                    public_changed.append(fn)
        
        callers = []
        for file_path, graph in call_graphs.items():
            file_callers = []
            for func in graph.functions.values():
                for called in func.calls:
                    if called in public_changed:
                        file_callers.append(func.name)
                        break
            if file_callers and file_path not in [cf['file_path'] for cf in changed_files]:
                callers.append(f"{file_path}:{','.join(file_callers)}")
        
        return f"""Public: {','.join(public_changed)}
Callers: {','.join(callers)}
JSON:{{"risk":"low","affected_files":[]}}"""
    
    def analyze_impact(
        self,
        changed_files: List[Dict],
        call_graphs: Dict[str, CallGraph]
    ) -> AnalysisResult:
        prompt = self._build_minimal_prompt(changed_files, call_graphs)
        response = self._call_ollama(prompt)
        
        try:
            json_start = response.find('{')
            json_end = response.rfind('}') + 1
            if json_start >= 0 and json_end > json_start:
                data = json.loads(response[json_start:json_end])
                risk = data.get('risk', 'low')
                affected = data.get('affected_files', [])
                
                impacted = []
                for af in affected:
                    if isinstance(af, dict):
                        impacted.append(ImpactAssessment(
                            file_path=af.get('file', ''),
                            risk_level=af.get('risk', 'low'),
                            reason=af.get('reason', 'uses changed function'),
                            impacted_functions=af.get('funcs', [])
                        ))
                    else:
                        impacted.append(ImpactAssessment(
                            file_path=str(af),
                            risk_level='medium',
                            reason='depends on changed public function',
                            impacted_functions=[]
                        ))
                
                return AnalysisResult(
                    overall_risk=risk,
                    summary=f"Risk: {risk}, {len(affected)} modules affected",
                    impacted_modules=impacted
                )
        except:
            pass
        
        return self.quick_analysis(changed_files, call_graphs)
    
    def quick_analysis(
        self,
        changed_files: List[Dict],
        call_graphs: Dict[str, CallGraph]
    ) -> AnalysisResult:
        changed_funcs = set()
        public_changed = []
        
        for cf in changed_files:
            for f in cf['changed_functions']:
                changed_funcs.add(f['name'])
                if f.get('is_public', False):
                    public_changed.append(f['name'])
        
        impacted = []
        for file_path, graph in call_graphs.items():
            if file_path in [cf['file_path'] for cf in changed_files]:
                continue
            
            affected_funcs = []
            for func in graph.functions.values():
                for called in func.calls:
                    if called in changed_funcs:
                        affected_funcs.append(func.name)
                        break
            
            if affected_funcs:
                risk = 'high' if any(f in public_changed for f in affected_funcs) else 'medium'
                impacted.append(ImpactAssessment(
                    file_path=file_path,
                    risk_level=risk,
                    reason=f"uses: {','.join(affected_funcs)}",
                    impacted_functions=affected_funcs
                ))
        
        risk = 'low'
        if impacted:
            max_risk = max(m.risk_level for m in impacted)
            risk_order = {'low': 0, 'medium': 1, 'high': 2, 'critical': 3}
            for r, v in risk_order.items():
                if v == risk_order.get(max_risk, 0):
                    risk = r
        
        return AnalysisResult(
            overall_risk=risk,
            summary=f"{len(changed_files)} files, {len(public_changed)} public funcs, {len(impacted)} impacted",
            impacted_modules=impacted
        )


_llm_instance = None


def get_llm_analyzer() -> LLMAnalyzer:
    global _llm_instance
    if _llm_instance is None:
        _llm_instance = LLMAnalyzer()
    return _llm_instance
