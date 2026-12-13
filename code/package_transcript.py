"""Package reviewed exports after closing the development sessions."""
import io
import json
from pathlib import Path
import re
import zipfile


def archive(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name,data in entries.items():
            z.writestr(name,data)
    buf.seek(0)
    with zipfile.ZipFile(buf) as z:
        if set(z.namelist()) != set(entries) or z.testzip():
            raise ValueError("ZIP failed verification")
    return buf.getvalue()


def main():
    root = Path("agent-trace/codex")
    files = sorted(root.rglob("rollout-*.jsonl"))
    if not files:
        raise SystemExit("Stage reviewed closed session exports under agent-trace/codex first.")
    entries = {}
    for path in files:
        raw = path.read_bytes()
        if re.search(rb"sk-[a-zA-Z0-9_-]{24,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|Bearer [a-zA-Z0-9._-]{20,}",raw):
            raise SystemExit(f"Review suspected secret in {path}")
        records = [json.loads(line) for line in raw.splitlines()]
        if not records or not any(r.get("type") == "session_meta" for r in records):
            raise ValueError(f"Missing session metadata in {path}")
        entries[path.as_posix()] = raw
    log = Path("log.txt").read_bytes()
    if b"\r" in log or "SESSION START" not in log.decode():
        raise ValueError("Check transcript format")
    inner = archive(entries)
    outer = archive({"log.txt":log, "agent-trace.zip":inner})
    for name in ("agent-trace.zip", "chat_transcript.zip"):
        if Path(name).exists():
            raise FileExistsError(f"Move prior {name} aside first")
    for name,body in [("agent-trace.zip",inner), ("chat_transcript.zip",outer)]:
        Path(name).write_bytes(body)
        with zipfile.ZipFile(name) as z:
            print(name,z.namelist(),z.testzip() or "OK")


if __name__ == "__main__":
    main()

