"""Serve the built app on an ephemeral local socket with disposable state."""
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uvicorn

folder = Path(__file__).resolve().parent
sys.path.insert(0,str(folder.parents[1]))
from portfolio.app.api import create_app

with tempfile.TemporaryDirectory(dir=folder) as temp, socket.socket() as sock:
    sock.bind(("127.0.0.1",0))
    server = uvicorn.Server(uvicorn.Config(create_app(Path(temp)/"runs.sqlite"),log_level="warning"))
    thread = threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
    thread.start()
    try:
        for _ in range(150):
            if server.started:break
            time.sleep(.1)
        if not server.started:raise RuntimeError("No local server")
        subprocess.run(["node",str(folder/"flow.mjs"),f"http://127.0.0.1:{sock.getsockname()[1]}"],check=True,timeout=100)
    finally:
        server.should_exit=True
        thread.join(5)
