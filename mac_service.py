"""Install a fixed copy of the local queue worker as a macOS login agent."""

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

LABEL = "local.personal-agent-kit.worker"


def config(directory, python, codex):
    return {
        "Label": LABEL,
        "StartInterval": 900,
        "RunAtLoad": True,
        "ProgramArguments": [str(python), "-I", str(directory / "worker.py"), "tick"],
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
    for path in (target, plist, source):
        if any(p.is_symlink() for p in (path, *path.absolute().parents)):
            raise ValueError("安装路径不能经过软链")
    if target.exists() or plist.exists():
        raise FileExistsError("已存在，先核对原安装")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    agents.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as out:
        out.write(source.read_bytes())
    with plist.open("xb") as out:
        plistlib.dump(config(directory, python, codex), out)
    return plist


if __name__ == "__main__":  # pragma: no cover
    if sys.platform != "darwin" or sys.argv[1:] != ["install"]:
        sys.exit("在 macOS 上使用 python3 -I mac_service.py install")
    binary = shutil.which("codex")
    if not binary or not Path(binary).is_absolute():
        sys.exit("找不到可信 Codex 入口")
    os.umask(0o077)
    path = install(
        Path.home(), Path(__file__).with_name("worker.py"), sys.executable, Path(binary)
    )
    subprocess.run(
        ["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)], check=True
    )
