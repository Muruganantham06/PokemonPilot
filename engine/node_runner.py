import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NO_WINDOW_FLAG = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


def get_node_executable():
    return shutil.which("node") or "node"


def node_subprocess_kwargs():
    kwargs = {
        "encoding": "utf-8",
        "errors": "replace",
    }
    if NO_WINDOW_FLAG:
        kwargs["creationflags"] = NO_WINDOW_FLAG
    return kwargs


def run_node_script(script_path, input_text, timeout=30, cwd=None):
    return subprocess.run(
        [get_node_executable(), str(script_path)],
        input=input_text,
        capture_output=True,
        text=True,
        cwd=cwd or ROOT,
        timeout=timeout,
        **node_subprocess_kwargs(),
    )


def popen_node_script(script_path, cwd=None):
    return subprocess.Popen(
        [get_node_executable(), str(script_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=cwd or ROOT,
        bufsize=1,
        **node_subprocess_kwargs(),
    )
