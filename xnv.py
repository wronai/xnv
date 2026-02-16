#!/usr/bin/env python3
"""xnv — Python virtual environment doctor (standalone single-file version).

Usage (no installation required):
    python3 xnv.py                  # diagnose current directory
    python3 xnv.py doctor           # same
    python3 xnv.py doctor /path     # diagnose specific project
    python3 xnv.py fix              # auto-fix everything
    python3 xnv.py fix --force      # force recreate venv
    python3 xnv.py nuke             # remove venv
    python3 xnv.py create           # create fresh venv
    python3 xnv.py lock             # regenerate poetry.lock

This file is intentionally self-contained (zero imports beyond stdlib)
so it works even when pip/venv/poetry are completely broken.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

__version__ = "0.1.0"

# ─── Terminal colors ─────────────────────────────────────────────────────────

GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
BLUE = "\033[34m"
BOLD = "\033[1m"
NC = "\033[0m"

# Disable colors if not a TTY
if not sys.stderr.isatty():
    GREEN = YELLOW = RED = BLUE = BOLD = NC = ""


# ─── Data classes ────────────────────────────────────────────────────────────


@dataclass
class Issue:
    code: str
    severity: str  # "error", "warn", "info"
    message: str
    fix_hint: str = ""


@dataclass
class Diagnosis:
    project_dir: Path
    venv_path: Path | None = None
    python_path: Path | None = None
    pip_path: Path | None = None
    poetry_available: bool = False
    poetry_lock_stale: bool = False
    conda_active: bool = False
    issues: list[Issue] = field(default_factory=list)

    @property
    def healthy(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warn"]


# ─── Helpers ─────────────────────────────────────────────────────────────────


def _run_quiet(cmd: list[str], cwd: Path | None = None, timeout: int = 10) -> tuple[int, str]:
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd)
        return result.returncode, result.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return -1, ""


def _run_live(cmd: list[str], cwd: Path | None = None) -> int:
    print(f"  {BLUE}${NC} {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=cwd)
    return result.returncode


def _print_issue(issue: Issue) -> None:
    if issue.severity == "error":
        print(f"  {RED}✗{NC} [{issue.code}] {issue.message}")
    elif issue.severity == "warn":
        print(f"  {YELLOW}⚠{NC} [{issue.code}] {issue.message}")
    else:
        print(f"  {GREEN}✓{NC} [{issue.code}] {issue.message}")
    if issue.fix_hint:
        print(f"      hint: {BLUE}{issue.fix_hint}{NC}")


def _check_symlink_target(path: Path) -> bool:
    if path.is_symlink():
        return path.resolve().exists()
    return path.exists()


def _find_system_python() -> str:
    for name in ["python3.13", "python3.12", "python3.11", "python3.10", "python3"]:
        path = shutil.which(name)
        if path:
            try:
                r = subprocess.run(
                    [path, "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
                    capture_output=True, text=True, timeout=5,
                )
                if r.returncode == 0:
                    major, minor = r.stdout.strip().split(".")
                    if int(major) >= 3 and int(minor) >= 10:
                        return path
            except (subprocess.TimeoutExpired, ValueError, OSError):
                continue
    return "python3"


# ─── Diagnose ────────────────────────────────────────────────────────────────


def find_venv(project_dir: Path) -> Path | None:
    for name in ["venv", ".venv", "env", ".env"]:
        p = project_dir / name
        if not p.is_dir():
            continue
        if (p / "pyvenv.cfg").exists():
            return p
        bin_dir = p / "bin"
        scripts_dir = p / "Scripts"
        if bin_dir.is_dir() and any(bin_dir.glob("python*")):
            return p
        if scripts_dir.is_dir() and any(scripts_dir.glob("python*")):
            return p
    return None


def diagnose(project_dir: Path) -> Diagnosis:
    project_dir = project_dir.resolve()
    diag = Diagnosis(project_dir=project_dir)

    # Conda
    conda_env = os.environ.get("CONDA_DEFAULT_ENV")
    if conda_env:
        diag.conda_active = True
        diag.issues.append(Issue("CONDA_ACTIVE", "info", f"Conda environment active: {conda_env}"))

    # Poetry
    diag.poetry_available = shutil.which("poetry") is not None

    # Venv
    venv_path = find_venv(project_dir)
    diag.venv_path = venv_path

    if venv_path is None:
        diag.issues.append(Issue(
            "NO_VENV", "warn",
            "No virtual environment found (checked: venv, .venv, env, .env)",
            "python3 -m venv venv",
        ))
    else:
        bin_dir = venv_path / ("Scripts" if sys.platform == "win32" else "bin")
        py_name = "python.exe" if sys.platform == "win32" else "python"
        pip_name = "pip.exe" if sys.platform == "win32" else "pip"

        python_bin = bin_dir / py_name
        pip_bin = bin_dir / pip_name
        diag.python_path = python_bin
        diag.pip_path = pip_bin

        # --- Python check ---
        if python_bin.is_symlink() and not python_bin.exists():
            target = os.readlink(python_bin)
            diag.issues.append(Issue(
                "VENV_BROKEN_PYTHON", "error",
                f"Python symlink broken: {python_bin} -> {target}",
                f"rm -rf {venv_path} && python3 -m venv {venv_path}",
            ))
        elif not python_bin.exists():
            diag.issues.append(Issue(
                "VENV_NO_PYTHON", "error",
                f"Python binary missing: {python_bin}",
                f"rm -rf {venv_path} && python3 -m venv {venv_path}",
            ))
        elif not _check_symlink_target(python_bin):
            target = python_bin.resolve() if python_bin.is_symlink() else python_bin
            diag.issues.append(Issue(
                "VENV_BROKEN_PYTHON", "error",
                f"Python symlink broken: {python_bin} -> {target}",
                f"rm -rf {venv_path} && python3 -m venv {venv_path}",
            ))
        else:
            rc, ver = _run_quiet([str(python_bin), "--version"])
            if rc != 0:
                diag.issues.append(Issue(
                    "VENV_PYTHON_FAIL", "error",
                    f"Python in venv not executable: {python_bin}",
                    f"rm -rf {venv_path} && python3 -m venv {venv_path}",
                ))
            else:
                diag.issues.append(Issue("VENV_PYTHON_OK", "info", f"venv Python: {ver}"))

        # --- Pip check ---
        if not pip_bin.exists() and not pip_bin.is_symlink():
            diag.issues.append(Issue(
                "VENV_NO_PIP", "error",
                f"pip binary missing: {pip_bin}",
                f"{python_bin} -m ensurepip --upgrade",
            ))
        elif pip_bin.is_symlink() and not pip_bin.exists():
            diag.issues.append(Issue(
                "VENV_BROKEN_PIP", "error",
                f"pip symlink broken: {pip_bin}",
                f"rm -rf {venv_path} && python3 -m venv {venv_path}",
            ))
        else:
            rc, ver = _run_quiet([str(pip_bin), "--version"])
            if rc != 0:
                rc2, _ = _run_quiet([str(python_bin), "-m", "pip", "--version"])
                if rc2 == 0:
                    diag.issues.append(Issue(
                        "VENV_PIP_SHIM_BROKEN", "error",
                        "pip shim broken but 'python -m pip' works",
                        f"{python_bin} -m pip install --upgrade pip",
                    ))
                else:
                    diag.issues.append(Issue(
                        "VENV_PIP_FAIL", "error",
                        "pip not functional in venv",
                        f"rm -rf {venv_path} && python3 -m venv {venv_path}",
                    ))
            else:
                short = ver.split(",")[0] if "," in ver else ver
                diag.issues.append(Issue("VENV_PIP_OK", "info", f"venv pip: {short}"))

        # --- pyvenv.cfg home check ---
        cfg = venv_path / "pyvenv.cfg"
        if cfg.exists():
            for line in cfg.read_text().splitlines():
                if line.startswith("home"):
                    home_dir = line.split("=", 1)[1].strip()
                    if not Path(home_dir).exists():
                        diag.issues.append(Issue(
                            "VENV_STALE_HOME", "error",
                            f"pyvenv.cfg home dir missing: {home_dir}",
                            f"rm -rf {venv_path} && python3 -m venv {venv_path}",
                        ))
                    break

    # pyproject.toml
    pyproject = project_dir / "pyproject.toml"
    if not pyproject.exists():
        diag.issues.append(Issue("NO_PYPROJECT", "warn", "No pyproject.toml found"))

    # poetry.lock
    lock_file = project_dir / "poetry.lock"
    if diag.poetry_available and pyproject.exists() and lock_file.exists():
        rc, _ = _run_quiet(["poetry", "check", "--lock"], cwd=project_dir)
        if rc != 0:
            diag.poetry_lock_stale = True
            diag.issues.append(Issue(
                "POETRY_LOCK_STALE", "error",
                "poetry.lock out of sync with pyproject.toml",
                "poetry lock",
            ))
        else:
            diag.issues.append(Issue("POETRY_LOCK_OK", "info", "poetry.lock is in sync"))
    elif diag.poetry_available and pyproject.exists() and not lock_file.exists():
        diag.issues.append(Issue("POETRY_NO_LOCK", "warn", "poetry.lock not found", "poetry lock"))

    # VIRTUAL_ENV mismatch
    active_venv = os.environ.get("VIRTUAL_ENV")
    if active_venv and venv_path:
        if Path(active_venv).resolve() != venv_path.resolve():
            diag.issues.append(Issue(
                "VENV_MISMATCH", "warn",
                f"Active VIRTUAL_ENV ({active_venv}) differs from project venv ({venv_path})",
                f"deactivate && source {venv_path}/bin/activate",
            ))
    elif active_venv and not venv_path:
        diag.issues.append(Issue("VENV_EXTERNAL", "info", f"Using external venv: {active_venv}"))

    return diag


# ─── Fix actions ─────────────────────────────────────────────────────────────


def nuke_venv(project_dir: Path, venv_name: str = "venv") -> bool:
    venv_path = project_dir / venv_name
    if venv_path.exists():
        print(f"  {YELLOW}Removing{NC} {venv_path} ...")
        shutil.rmtree(venv_path)
        print(f"  {GREEN}Removed{NC}")
        return True
    print(f"  {YELLOW}No venv at{NC} {venv_path}")
    return False


def create_venv(project_dir: Path, venv_name: str = "venv") -> bool:
    venv_path = project_dir / venv_name
    python = _find_system_python()
    print(f"  {BLUE}Creating venv with{NC} {python} ...")
    rc = _run_live([python, "-m", "venv", str(venv_path)], cwd=project_dir)
    if rc != 0:
        print(f"  {RED}Failed to create venv{NC}")
        return False
    python_bin = str(venv_path / ("Scripts" if sys.platform == "win32" else "bin") / "python")
    _run_live([python_bin, "-m", "pip", "install", "--upgrade", "pip"], cwd=project_dir)
    print(f"  {GREEN}Venv created:{NC} {venv_path}")
    return True


def fix_poetry_lock(project_dir: Path) -> bool:
    print(f"  {BLUE}Regenerating poetry.lock ...{NC}")
    rc = _run_live(["poetry", "lock"], cwd=project_dir)
    if rc != 0:
        print(f"  {RED}poetry lock failed{NC}")
        return False
    print(f"  {GREEN}poetry.lock regenerated{NC}")
    return True


def install_deps(project_dir: Path, venv_path: Path | None = None, dev: bool = False) -> bool:
    if shutil.which("poetry"):
        args = ["poetry", "install"]
        if not dev:
            args += ["--only", "main"]
        return _run_live(args, cwd=project_dir) == 0
    if venv_path:
        pip_bin = str(venv_path / ("Scripts" if sys.platform == "win32" else "bin") / "pip")
    else:
        pip_bin = "pip"
    extra = ".[dev]" if dev else "."
    return _run_live([pip_bin, "install", "-e", extra], cwd=project_dir) == 0


def fix(
    project_dir: Path,
    force_recreate: bool = False,
    install: bool = True,
    dev: bool = False,
) -> bool:
    project_dir = project_dir.resolve()
    print(f"\n{BOLD}xnv fix{NC} — {project_dir}\n")

    diag = diagnose(project_dir)
    print(f"{BOLD}Diagnosis:{NC}")
    for issue in diag.issues:
        _print_issue(issue)
    print()

    if diag.healthy and not force_recreate:
        print(f"{GREEN}Environment looks healthy.{NC}")
        if install:
            print(f"\n{BOLD}Installing dependencies ...{NC}")
            return install_deps(project_dir, diag.venv_path, dev=dev)
        return True

    # Fix stale poetry.lock
    if diag.poetry_lock_stale:
        print(f"{BOLD}Fixing poetry.lock ...{NC}")
        fix_poetry_lock(project_dir)

    # Fix broken venv
    venv_error_codes = {
        "VENV_NO_PYTHON", "VENV_BROKEN_PYTHON", "VENV_PYTHON_FAIL",
        "VENV_NO_PIP", "VENV_BROKEN_PIP", "VENV_PIP_FAIL",
        "VENV_PIP_SHIM_BROKEN", "VENV_STALE_HOME",
    }
    venv_broken = {i.code for i in diag.errors} & venv_error_codes

    if venv_broken or force_recreate:
        venv_name = diag.venv_path.name if diag.venv_path else "venv"
        print(f"{BOLD}Recreating venv ...{NC}")
        nuke_venv(project_dir, venv_name)
        if not create_venv(project_dir, venv_name):
            return False
        diag.venv_path = project_dir / venv_name

    # Install
    if install:
        print(f"\n{BOLD}Installing dependencies ...{NC}")
        if not install_deps(project_dir, diag.venv_path, dev=dev):
            return False

    # Verify
    print(f"\n{BOLD}Verifying ...{NC}")
    diag2 = diagnose(project_dir)
    for issue in diag2.issues:
        _print_issue(issue)

    if diag2.healthy:
        print(f"\n{GREEN}{BOLD}✓ Environment fixed!{NC}")
        if diag.venv_path:
            print(f"  Activate with: {BLUE}source {diag.venv_path}/bin/activate{NC}")
    else:
        print(f"\n{RED}{BOLD}✗ Some issues remain{NC}")

    return diag2.healthy


# ─── CLI ─────────────────────────────────────────────────────────────────────


def cmd_doctor(args: argparse.Namespace) -> int:
    project_dir = Path(args.path).resolve()
    print(f"\n{BOLD}xnv doctor{NC} — {project_dir}\n")

    diag = diagnose(project_dir)
    for issue in diag.issues:
        _print_issue(issue)

    errors = diag.errors
    warnings = diag.warnings
    info_count = len(diag.issues) - len(errors) - len(warnings)

    parts = []
    if errors:
        parts.append(f"{RED}{len(errors)} errors{NC}")
    if warnings:
        parts.append(f"{YELLOW}{len(warnings)} warnings{NC}")
    if info_count:
        parts.append(f"{GREEN}{info_count} ok{NC}")

    print(f"\n  {' / '.join(parts)}")

    if not errors:
        print(f"\n{GREEN}{BOLD}✓ Environment healthy{NC}")
        return 0
    print(f"\n{RED}{BOLD}✗ Issues found — run 'python3 xnv.py fix' to repair{NC}")
    return 1


def cmd_fix(args: argparse.Namespace) -> int:
    ok = fix(Path(args.path), force_recreate=args.force, install=not args.no_install, dev=args.dev)
    return 0 if ok else 1


def cmd_nuke(args: argparse.Namespace) -> int:
    project_dir = Path(args.path).resolve()
    print(f"\n{BOLD}xnv nuke{NC} — {project_dir / args.name}\n")
    nuke_venv(project_dir, args.name)
    return 0


def cmd_create(args: argparse.Namespace) -> int:
    project_dir = Path(args.path).resolve()
    venv_path = project_dir / args.name
    print(f"\n{BOLD}xnv create{NC} — {venv_path}\n")
    if venv_path.exists():
        if not args.force:
            print(f"  {YELLOW}Venv already exists.{NC} Use --force to recreate.")
            return 1
        nuke_venv(project_dir, args.name)
    ok = create_venv(project_dir, args.name)
    if ok:
        print(f"\n  Activate: {BLUE}source {venv_path}/bin/activate{NC}")
    return 0 if ok else 1


def cmd_lock(args: argparse.Namespace) -> int:
    project_dir = Path(args.path).resolve()
    print(f"\n{BOLD}xnv lock{NC} — {project_dir}\n")
    return 0 if fix_poetry_lock(project_dir) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="xnv",
        description="Python virtual environment doctor — diagnose and fix broken venvs",
    )
    parser.add_argument("--version", action="version", version=f"xnv {__version__}")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("doctor", help="Diagnose environment health")
    p.add_argument("path", nargs="?", default=".")

    p = sub.add_parser("fix", help="Diagnose and fix environment issues")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--force", "-f", action="store_true")
    p.add_argument("--no-install", action="store_true")
    p.add_argument("--dev", action="store_true")

    p = sub.add_parser("nuke", help="Remove virtual environment")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--name", "-n", default="venv")

    p = sub.add_parser("create", help="Create fresh virtual environment")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--name", "-n", default="venv")
    p.add_argument("--force", "-f", action="store_true")

    p = sub.add_parser("lock", help="Regenerate poetry.lock")
    p.add_argument("path", nargs="?", default=".")

    args = parser.parse_args(argv)

    handlers = {
        "doctor": cmd_doctor,
        "fix": cmd_fix,
        "nuke": cmd_nuke,
        "create": cmd_create,
        "lock": cmd_lock,
    }

    if not args.command:
        args.command = "doctor"
        args.path = "."

    handler = handlers.get(args.command)
    if handler:
        return handler(args)
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
