"""Manage separate macOS login agents for the draft queue and local briefs."""

import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

LABEL = "local.personal-agent-kit.worker"


def weekdays(step):
    return [{"Weekday": day, "Hour": hour, "Minute": 0}
            for day in range(1, 6) for hour in range(10, 19, step)]


def config(directory, python, codex):
    return {
        "Label": LABEL,
        "StartCalendarInterval": weekdays(2),
        "ProgramArguments": [str(python), "-I", str(directory / "worker.py"), "--scheduled", "tick"],
        "WorkingDirectory": str(directory),
        "ProcessType": "Background",
        "Umask": 0o077,
        "EnvironmentVariables": {
            "PATH": str(codex.parent) + ":/usr/bin:/bin:/usr/sbin:/sbin"
        },
    }


def install(home, source, python, codex):
    directory = home / "Library" / "Application Support" / "PersonalAgentKit"
    agents = home / "Library" / "LaunchAgents"
    plist = agents / (LABEL + ".plist")
    target = directory / "worker.py"
    check_paths(target, plist, source)
    if target.exists() or plist.exists():
        raise FileExistsError("已存在，先核对原安装")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    agents.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        out.write(source.read_bytes())
    with plist.open("xb") as out:
        plistlib.dump(config(directory, python, codex), out)
    return plist


def replace_copy(target, content):
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        staged = Path(folder) / "copy"
        staged.touch(mode=0o600)
        staged.write_bytes(content)
        staged.replace(target)


def check_paths(*paths):
    for path in paths:
        if any(p.is_symlink() for p in (path, *path.absolute().parents)):
            raise ValueError("安装路径不能经过软链")
        if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError("安装文件必须是独立普通文件")


def update_worker(home, source, python, codex):
    directory = home / "Library" / "Application Support" / "PersonalAgentKit"
    target = directory / "worker.py"
    plist = home / "Library" / "LaunchAgents" / (LABEL + ".plist")
    backup = directory / "worker.previous"
    check_paths(target, plist, source, backup)
    if plistlib.loads(plist.read_bytes()) != config(directory, python, codex):
        raise ValueError("现有服务配置不匹配")
    old, new = target.read_bytes(), source.read_bytes()
    compile(new, str(source), "exec")
    if old != new:
        replace_copy(backup, old)
        replace_copy(target, new)


def brief_config(home, index, python, scan=False, sessions=False):
    directory = home / "Library" / "Application Support" / "PersonalAgentKit"
    args = [str(python), "-I", str(directory / "brief.pyz"), "refresh", "--index", str(index)]
    settings = {
        "Label": "local.personal-agent-kit.brief", "StartCalendarInterval": weekdays(1),
        "ProgramArguments": args, "WorkingDirectory": str(directory),
        "ProcessType": "Background", "Umask": 0o077,
    }
    if sessions:
        args.append("--sessions")
    if scan:
        args.append("--scan")
    if scan or sessions:
        settings["EnvironmentVariables"] = {
            "PATH": str(home / ".local" / "bin") + ":/usr/bin:/bin:/usr/sbin:/sbin"
        }
    if sessions:
        node = shutil.which("node")
        if not node or not Path(node).is_absolute():
            raise ValueError("会话复盘需要可用的 Node")
        env = settings["EnvironmentVariables"]
        env["PATH"] = str(Path(node).parent) + ":" + env["PATH"]
    return settings


def install_brief(home, index, python, update=False, *, scan=False, sessions=False):
    label = "local.personal-agent-kit.brief"
    directory = home / "Library" / "Application Support" / "PersonalAgentKit"
    target = directory / "brief.pyz"
    plist = home / "Library" / "LaunchAgents" / (label + ".plist")
    files = [Path(__file__).with_name(name) for name in ("brief.py", "feedback.py", "flow.py", "plan.py", "worker.py")]
    check_paths(target, plist, index, *files)
    if not index.is_absolute() or index.name != "brief.json" or not index.is_file():
        raise ValueError("请先登记本机任务簿")
    settings = brief_config(home, index, python, scan, sessions)
    if update:
        if not target.exists() or plistlib.loads(plist.read_bytes()) != settings:
            raise ValueError("现有简报服务配置不匹配")
    elif target.exists() or plist.exists():
        raise FileExistsError("已存在，先核对原安装")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    plist.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as folder:
        bundle = Path(folder) / "brief.pyz"
        with zipfile.ZipFile(bundle, "x") as archive:
            for path in files:
                archive.write(path, "__main__.py" if path.name == "brief.py" else path.name)
        preview = subprocess.check_output([str(python), "-I", str(bundle), "retro", "--json", "--index", str(index)])
        if not json.loads(preview)["books"]:
            raise ValueError("请至少登记一本任务簿")
        replace_copy(target, bundle.read_bytes())
    if not update:
        with plist.open("xb") as out:
            plistlib.dump(settings, out)
    return plist


def main():
    actions = ("install", "update", "install-brief", "update-brief")
    flags = set(sys.argv[2:])
    scan = "--scan" in flags
    sessions = "--sessions" in flags
    invalid = flags and (not sys.argv[1].endswith("-brief") or flags - {"--scan", "--sessions"})
    if sys.platform != "darwin" or (len(sys.argv) < 2 or invalid) or sys.argv[1] not in actions:
        sys.exit("在 macOS 上选择 " + ", ".join(actions))
    action = sys.argv[1]
    if action.endswith("-brief"):
        index = Path(__file__).parent / "local" / "brief.json"
        path = install_brief(Path.home(), index, sys.executable, action == "update-brief", scan=scan, sessions=sessions)
    else:
        binary = shutil.which("codex")
        if not binary or not Path(binary).is_absolute():
            sys.exit("找不到可信 Codex 入口")
        args = (Path.home(), Path(__file__).with_name("worker.py"), sys.executable, Path(binary))
        if action == "update":
            update_worker(*args)
            sys.exit(0)
        path = install(*args)
    if action.startswith("install"):
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)], check=True)


if __name__ == "__main__":
    os.umask(0o077)
    main()
