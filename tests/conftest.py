import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture(scope="session")
def base_url(tmp_path_factory):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0)); port=sock.getsockname()[1]
    address=f"http://127.0.0.1:{port}"
    tmp=tmp_path_factory.mktemp("server")
    env={**os.environ,"PORT":str(port),"TWIGGY_DB_PATH":str(tmp/"db.sqlite"),
         "TWIGGY_INTERNAL_MCP_URL":address+"/mcp","GROQ_API_KEY":"","TWIGGY_SIM_STEP_SECONDS":"60"}
    with (tmp/"server.log").open("w") as log:
        proc=subprocess.Popen([sys.executable,"-m","uvicorn","twiggy.main:app","--host","127.0.0.1","--port",str(port)],
                              cwd=ROOT,env=env,stdout=log,stderr=log)
        try:
            for _ in range(60):
                if proc.poll() is not None: pytest.fail((tmp/"server.log").read_text())
                try:
                    if httpx.get(address+"/health",timeout=.3,trust_env=False).is_success: break
                except httpx.HTTPError: pass
                time.sleep(.1)
            else: pytest.fail((tmp/"server.log").read_text())
            yield address
        finally:
            proc.terminate()
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired: proc.kill();proc.wait()

@pytest.fixture
def client(base_url):
    with httpx.Client(base_url=base_url,trust_env=False,timeout=15) as c:
        yield c
