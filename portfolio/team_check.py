"""Reproduce packaged and revised solutions without writing the release tree."""
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parents[1]
files=["output.csv","code/evaluation/traces.jsonl","code/evaluation/evaluation.md","code/evaluation/usage_report.md"]


def run(directory):
    subprocess.run([sys.executable,"-B","code/main.py","--data",str(ROOT/"dataset")],cwd=directory,check=True)
    return {name: (directory/name).read_bytes() for name in files}


def rows(data):
    import io
    records=list(csv.DictReader(io.StringIO(data.decode())))
    assert len(records)==len(set(r["case_id"] for r in records))==500
    return {r["case_id"]:r for r in records}


def main():
    with tempfile.TemporaryDirectory(dir=ROOT/"portfolio") as temp:
        work=Path(temp)
        with zipfile.ZipFile(ROOT/"code.zip") as old:
            assert old.testzip() is None
            assert all((work/name).resolve().is_relative_to(work) for name in old.namelist())
            old.extractall(work/"code")
        before=run(work)
        assert all(before[k]==(ROOT/k).read_bytes() for k in files)
        for src in (ROOT/"code").rglob("*.py"):
            (work/src.relative_to(ROOT)).write_bytes(src.read_bytes())
        after=run(work)
        assert run(work)==after
        a,b=rows(before["output.csv"]),rows(after["output.csv"])
        changed=[k for k in a if a[k]!=b[k]]
        print("changed rows",changed)
        print("byte changes",[k for k in files if before[k]!=after[k]])
        assert before==after
        print("candidate CSV",hashlib.sha256(after["output.csv"]).hexdigest())
        if "--candidate" in sys.argv:
            target=ROOT/"portfolio/state/reviewed-candidate.zip"
            with zipfile.ZipFile(target,"x",zipfile.ZIP_DEFLATED) as bundle:
                for path in sorted((work/"code").rglob("*")):
                    if path.is_file():bundle.write(path,path.relative_to(work/"code").as_posix())
            with zipfile.ZipFile(target) as archive:
                assert archive.testzip() is None
                for name in archive.namelist():
                    assert archive.read(name)==(work/"code"/name).read_bytes()
                print("candidate members",len(archive.namelist()))
            print("candidate ZIP",hashlib.sha256(target.read_bytes()).hexdigest())


if __name__=="__main__":
    main()
