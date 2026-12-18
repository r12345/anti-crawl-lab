"""pytest 公共夹具：起一个独立端口的靶场（HTTP + 4 个代理），整个测试会话复用。"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
LAB_PORT = 18100
PROXY_PORTS = [18101, 18102, 18103, 18199]  # 18199 固定是故障代理


@pytest.fixture(scope="session")
def lab():
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "scripts.run_lab",
            "--port",
            str(LAB_PORT),
            "--proxy-ports",
            ",".join(str(p) for p in PROXY_PORTS),
            "--log-level",
            "warning",
        ],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{LAB_PORT}"
    try:
        deadline = time.time() + 40
        while time.time() < deadline:
            try:
                if httpx.get(base + "/health", timeout=1.0, trust_env=False).status_code == 200:
                    break
            except Exception:  # noqa: BLE001
                time.sleep(0.3)
        else:
            raise RuntimeError("lab did not start in time")
        yield {
            "base_url": base,
            "proxy_urls": [f"http://127.0.0.1:{p}" for p in PROXY_PORTS],
        }
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
