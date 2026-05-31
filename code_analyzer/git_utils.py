import os
from pathlib import Path
from typing import List, Dict, Tuple, Optional
import pygit2
from dataclasses import dataclass

from .config import SUPPORTED_LANGUAGES


@dataclass
class FileDiff:
    file_path: str
    language: Optional[str]
    old_content: Optional[str]
    new_content: Optional[str]
    diff: str
    is_new: bool
    is_deleted: bool
    changed_lines: List[int]


@dataclass
class CommitInfo:
    hash: str
    author: str
    message: str
    branch: str


def get_supported_language(file_path: str) -> Optional[str]:
    ext = Path(file_path).suffix.lower()
    return SUPPORTED_LANGUAGES.get(ext)


def get_repo(repo_path: str) -> pygit2.Repository:
    return pygit2.Repository(repo_path)


def get_commit_info(repo: pygit2.Repository, commit_hash: str) -> CommitInfo:
    commit = repo.get(commit_hash)
    if not commit:
        raise ValueError(f"Commit {commit_hash} not found")
    
    try:
        branch = repo.head.shorthand
    except:
        branch = "unknown"
    
    return CommitInfo(
        hash=str(commit.id),
        author=f"{commit.author.name} <{commit.author.email}>",
        message=commit.message.strip(),
        branch=branch
    )


def get_commit_diff(repo: pygit2.Repository, commit_hash: str) -> List[FileDiff]:
    commit = repo.get(commit_hash)
    if not commit:
        raise ValueError(f"Commit {commit_hash} not found")
    
    if len(commit.parents) == 0:
        diff = commit.tree.diff_to_tree()
    else:
        parent = commit.parents[0]
        diff = parent.tree.diff_to_tree(commit.tree)
    
    diff.find_similar()
    
    file_diffs = []
    
    for patch in diff:
        file_path = patch.new_file_path if patch.new_file_path != "/dev/null" else patch.old_file_path
        language = get_supported_language(file_path)
        
        old_content = None
        new_content = None
        
        if patch.old_file_path != "/dev/null":
            try:
                old_blob = repo[patch.old_oid]
                if old_blob and old_blob.type == pygit2.GIT_OBJ_BLOB:
                    old_content = old_blob.data.decode('utf-8', errors='ignore')
            except:
                pass
        
        if patch.new_file_path != "/dev/null":
            try:
                new_blob = repo[patch.new_oid]
                if new_blob and new_blob.type == pygit2.GIT_OBJ_BLOB:
                    new_content = new_blob.data.decode('utf-8', errors='ignore')
            except:
                pass
        
        changed_lines = []
        for hunk in patch.hunks:
            for line in hunk.lines:
                if line.new_lineno > 0:
                    changed_lines.append(line.new_lineno)
        
        file_diff = FileDiff(
            file_path=file_path,
            language=language,
            old_content=old_content,
            new_content=new_content,
            diff=patch.text,
            is_new=patch.status == 'A',
            is_deleted=patch.status == 'D',
            changed_lines=sorted(set(changed_lines))
        )
        file_diffs.append(file_diff)
    
    return file_diffs


def get_staged_diff(repo_path: str) -> Tuple[List[FileDiff], str]:
    repo = get_repo(repo_path)
    index = repo.index
    index.read()
    
    diff = repo.diff("HEAD", cached=True) if repo.head_is_unborn is False else index.diff_to_tree()
    
    file_diffs = []
    for patch in diff:
        file_path = patch.new_file_path if patch.new_file_path != "/dev/null" else patch.old_file_path
        language = get_supported_language(file_path)
        
        old_content = None
        new_content = None
        
        if patch.old_file_path != "/dev/null" and repo.head_is_unborn is False:
            try:
                old_blob = repo[patch.old_oid]
                if old_blob and old_blob.type == pygit2.GIT_OBJ_BLOB:
                    old_content = old_blob.data.decode('utf-8', errors='ignore')
            except:
                pass
        
        if patch.new_file_path != "/dev/null":
            try:
                new_blob = repo[patch.new_oid]
                if new_blob and new_blob.type == pygit2.GIT_OBJ_BLOB:
                    new_content = new_blob.data.decode('utf-8', errors='ignore')
            except:
                pass
        
        changed_lines = []
        for hunk in patch.hunks:
            for line in hunk.lines:
                if line.new_lineno > 0:
                    changed_lines.append(line.new_lineno)
        
        file_diff = FileDiff(
            file_path=file_path,
            language=language,
            old_content=old_content,
            new_content=new_content,
            diff=patch.text,
            is_new=patch.status == 'A',
            is_deleted=patch.status == 'D',
            changed_lines=sorted(set(changed_lines))
        )
        file_diffs.append(file_diff)
    
    commit_hash = str(repo.head.target) if not repo.head_is_unborn else "initial"
    
    return file_diffs, commit_hash
