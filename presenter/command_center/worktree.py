"""L3 Git Worktree Workspace Manager (policy helper + real git worktree execution)."""
from __future__ import annotations

from pathlib import Path
import re
import subprocess


class WorktreeError(RuntimeError):
    pass


class WorktreeManager:
    def __init__(self, worktree_root: str | Path):
        self.worktree_root = Path(worktree_root)
        self.worktree_root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def is_git_repo(repo_path: str | Path) -> bool:
        if not repo_path:
            return False
        p = Path(repo_path)
        if not p.is_dir():
            return False
        res = subprocess.run(
            ['git', 'rev-parse', '--is-inside-work-tree'],
            cwd=str(p),
            capture_output=True,
            text=True,
        )
        return res.returncode == 0 and res.stdout.strip() == 'true'

    def should_isolate(self, repo_path: str | Path, *, permission_mode: str = 'standard') -> bool:
        if permission_mode == 'readonly':
            return False
        return self.is_git_repo(repo_path)

    def _run_git(self, cwd: Path, *args: str) -> str:
        res = subprocess.run(
            ['git', *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            raise WorktreeError(f'git {" ".join(args)} failed: {res.stderr.strip() or res.stdout.strip()}')
        return res.stdout.rstrip('\r\n')

    def create_worktree(self, repo_path: str | Path, branch_name: str) -> Path:
        repo = Path(repo_path).resolve()
        if not self.is_git_repo(repo):
            raise WorktreeError(f'Not a git repository: {repo}')
        safe_dir = re.sub(r'[^a-zA-Z0-9._-]+', '-', branch_name).strip('-') or 'session'
        target = self.worktree_root / safe_dir
        if target.resolve().parent != self.worktree_root.resolve():
            raise WorktreeError(f'Invalid worktree destination: {target}')
        if target.exists() or target.is_symlink():
            raise WorktreeError(f'Worktree destination already exists: {target}')
        self.worktree_root.mkdir(parents=True, exist_ok=True)
        # Create new branch or attach existing branch cleanly
        check_branch = subprocess.run(
            ['git', 'show-ref', '--verify', '--quiet', f'refs/heads/{branch_name}'],
            cwd=str(repo),
        )
        if check_branch.returncode == 0:
            self._run_git(repo, 'worktree', 'add', str(target), branch_name)
        else:
            self._run_git(repo, 'worktree', 'add', '-b', branch_name, str(target))
        return target

    def diff_summary(self, worktree_path: str | Path) -> dict:
        wt = Path(worktree_path)
        status_out = self._run_git(wt, 'status', '--porcelain')
        changed_files: list[str] = []
        for line in status_out.splitlines():
            if len(line) >= 4:
                changed_files.append(line[3:].strip())
        stat_out = self._run_git(wt, 'diff', '--stat')
        return {
            'worktree_path': str(wt),
            'changed_files': changed_files,
            'diff_stat': stat_out,
        }

    def remove_worktree(self, repo_path: str | Path, worktree_path: str | Path) -> None:
        repo = Path(repo_path).resolve()
        wt = Path(worktree_path).resolve()
        if wt.parent != self.worktree_root.resolve() or wt == repo:
            raise WorktreeError(f'Not a managed worktree: {wt}')
        self._run_git(repo, 'worktree', 'remove', str(wt))
