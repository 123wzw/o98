from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from dataclasses import dataclass, field
from tree_sitter import Language, Parser
from tree_sitter_languages import get_language

from .config import SUPPORTED_LANGUAGES


@dataclass
class FunctionInfo:
    name: str
    start_line: int
    end_line: int
    is_public: bool
    parameters: List[str] = field(default_factory=list)
    calls: List[str] = field(default_factory=list)
    return_type: Optional[str] = None


@dataclass
class CallGraph:
    file_path: str
    language: str
    functions: Dict[str, FunctionInfo] = field(default_factory=dict)
    function_calls: Dict[str, List[str]] = field(default_factory=dict)


class ASTParser:
    def __init__(self):
        self._parsers: Dict[str, Parser] = {}
    
    def _get_parser(self, language: str) -> Optional[Parser]:
        if language not in self._parsers:
            try:
                lang_obj = get_language(language)
                parser = Parser()
                parser.set_language(lang_obj)
                self._parsers[language] = parser
            except Exception as e:
                print(f"Failed to load language {language}: {e}")
                return None
        return self._parsers.get(language)
    
    def parse_file(self, file_path: str, content: str, language: str) -> Optional[CallGraph]:
        parser = self._get_parser(language)
        if not parser:
            return None
        
        tree = parser.parse(bytes(content, 'utf-8'))
        root_node = tree.root_node
        
        call_graph = CallGraph(file_path=file_path, language=language)
        
        if language == 'python':
            self._parse_python(root_node, content, call_graph)
        elif language == 'javascript' or language == 'typescript':
            self._parse_javascript(root_node, content, call_graph)
        elif language == 'java':
            self._parse_java(root_node, content, call_graph)
        elif language == 'go':
            self._parse_go(root_node, content, call_graph)
        
        return call_graph
    
    def _get_node_text(self, node, content: str) -> str:
        return content[node.start_byte:node.end_byte]
    
    def _parse_python(self, node, content: str, call_graph: CallGraph):
        if node.type == 'function_definition':
            func_name = self._get_node_text(node.child_by_field_name('name'), content)
            start_line = node.start_point[0] + 1
            end_line = node.end_point[0] + 1
            is_public = not func_name.startswith('_')
            
            params = []
            params_node = node.child_by_field_name('parameters')
            if params_node:
                for param in params_node.children:
                    if param.type == 'identifier':
                        params.append(self._get_node_text(param, content))
                    elif param.type == 'typed_parameter':
                        for child in param.children:
                            if child.type == 'identifier':
                                params.append(self._get_node_text(child, content))
                                break
            
            return_type = None
            type_node = node.child_by_field_name('return_type')
            if type_node:
                return_type = self._get_node_text(type_node, content)
            
            func_info = FunctionInfo(
                name=func_name,
                start_line=start_line,
                end_line=end_line,
                is_public=is_public,
                parameters=params,
                return_type=return_type
            )
            
            self._find_python_calls(node, content, func_info.calls)
            call_graph.functions[func_name] = func_info
        
        for child in node.children:
            self._parse_python(child, content, call_graph)
    
    def _find_python_calls(self, node, content: str, calls: List[str]):
        if node.type == 'call':
            func_node = node.child_by_field_name('function')
            if func_node:
                if func_node.type == 'identifier':
                    calls.append(self._get_node_text(func_node, content))
                elif func_node.type == 'attribute':
                    attr_chain = []
                    current = func_node
                    while current and current.type == 'attribute':
                        attr_chain.append(self._get_node_text(current.child_by_field_name('attribute'), content))
                        current = current.child_by_field_name('object')
                    if current and current.type == 'identifier':
                        attr_chain.append(self._get_node_text(current, content))
                        calls.append('.'.join(reversed(attr_chain)))
        
        for child in node.children:
            self._find_python_calls(child, content, calls)
    
    def _parse_javascript(self, node, content: str, call_graph: CallGraph):
        if node.type in ['function_declaration', 'method_definition']:
            func_name_node = node.child_by_field_name('name')
            if func_name_node:
                func_name = self._get_node_text(func_name_node, content)
                start_line = node.start_point[0] + 1
                end_line = node.end_point[0] + 1
                is_public = not func_name.startswith('_')
                
                params = []
                params_node = node.child_by_field_name('parameters')
                if params_node:
                    for param in params_node.children:
                        if param.type == 'identifier':
                            params.append(self._get_node_text(param, content))
                
                func_info = FunctionInfo(
                    name=func_name,
                    start_line=start_line,
                    end_line=end_line,
                    is_public=is_public,
                    parameters=params
                )
                
                self._find_js_calls(node, content, func_info.calls)
                call_graph.functions[func_name] = func_info
        
        for child in node.children:
            self._parse_javascript(child, content, call_graph)
    
    def _find_js_calls(self, node, content: str, calls: List[str]):
        if node.type == 'call_expression':
            func_node = node.child_by_field_name('function')
            if func_node:
                if func_node.type == 'identifier':
                    calls.append(self._get_node_text(func_node, content))
                elif func_node.type == 'member_expression':
                    prop = func_node.child_by_field_name('property')
                    if prop:
                        calls.append(self._get_node_text(prop, content))
        
        for child in node.children:
            self._find_js_calls(child, content, calls)
    
    def _parse_java(self, node, content: str, call_graph: CallGraph):
        if node.type == 'method_declaration':
            name_node = node.child_by_field_name('name')
            if name_node:
                func_name = self._get_node_text(name_node, content)
                start_line = node.start_point[0] + 1
                end_line = node.end_point[0] + 1
                
                modifiers = []
                for child in node.children:
                    if child.type == 'modifiers':
                        for mod in child.children:
                            modifiers.append(self._get_node_text(mod, content))
                
                is_public = 'public' in modifiers
                
                params = []
                params_node = node.child_by_field_name('parameters')
                if params_node:
                    for param in params_node.children:
                        if param.type == 'formal_parameter':
                            for child in param.children:
                                if child.type == 'identifier':
                                    params.append(self._get_node_text(child, content))
                
                return_type = None
                type_node = node.child_by_field_name('type')
                if type_node:
                    return_type = self._get_node_text(type_node, content)
                
                func_info = FunctionInfo(
                    name=func_name,
                    start_line=start_line,
                    end_line=end_line,
                    is_public=is_public,
                    parameters=params,
                    return_type=return_type
                )
                
                self._find_java_calls(node, content, func_info.calls)
                call_graph.functions[func_name] = func_info
        
        for child in node.children:
            self._parse_java(child, content, call_graph)
    
    def _find_java_calls(self, node, content: str, calls: List[str]):
        if node.type == 'method_invocation':
            name_node = node.child_by_field_name('name')
            if name_node:
                calls.append(self._get_node_text(name_node, content))
        
        for child in node.children:
            self._find_java_calls(child, content, calls)
    
    def _parse_go(self, node, content: str, call_graph: CallGraph):
        if node.type == 'function_declaration':
            name_node = node.child_by_field_name('name')
            if name_node:
                func_name = self._get_node_text(name_node, content)
                start_line = node.start_point[0] + 1
                end_line = node.end_point[0] + 1
                is_public = func_name[0].isupper() if func_name else False
                
                params = []
                params_node = node.child_by_field_name('parameters')
                if params_node:
                    for child in params_node.children:
                        if child.type == 'parameter_declaration':
                            for sub in child.children:
                                if sub.type == 'identifier':
                                    params.append(self._get_node_text(sub, content))
                
                func_info = FunctionInfo(
                    name=func_name,
                    start_line=start_line,
                    end_line=end_line,
                    is_public=is_public,
                    parameters=params
                )
                
                self._find_go_calls(node, content, func_info.calls)
                call_graph.functions[func_name] = func_info
        
        for child in node.children:
            self._parse_go(child, content, call_graph)
    
    def _find_go_calls(self, node, content: str, calls: List[str]):
        if node.type == 'call_expression':
            func_node = node.child_by_field_name('function')
            if func_node:
                if func_node.type == 'identifier':
                    calls.append(self._get_node_text(func_node, content))
                elif func_node.type == 'selector_expression':
                    field_node = func_node.child_by_field_name('field')
                    if field_node:
                        calls.append(self._get_node_text(field_node, content))
        
        for child in node.children:
            self._find_go_calls(child, content, calls)
    
    def get_changed_functions(self, call_graph: CallGraph, changed_lines: List[int]) -> List[FunctionInfo]:
        changed_funcs = []
        line_set = set(changed_lines)
        
        for func in call_graph.functions.values():
            func_lines = set(range(func.start_line, func.end_line + 1))
            if func_lines & line_set:
                changed_funcs.append(func)
        
        return changed_funcs
    
    def build_global_call_graph(self, repo_path: str, file_contents: Dict[str, Tuple[str, str]]) -> Dict[str, CallGraph]:
        global_graph = {}
        
        for file_path, (content, language) in file_contents.items():
            graph = self.parse_file(file_path, content, language)
            if graph:
                global_graph[file_path] = graph
        
        return global_graph


_parser_instance = ASTParser()


def get_parser() -> ASTParser:
    return _parser_instance
