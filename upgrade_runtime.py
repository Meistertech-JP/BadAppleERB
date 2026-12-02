"""Verify and package BadAppleERB v1.0.1 with PyEmuera 3.1.0."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

from archive_bundle import file_record, make_zip, make_linux

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
sys.path.insert(0, str(ROOT / "validation"))
from validate_menu import Session, load_reference, movie_audit, active_manifest

PREFIX = "BadAppleERB_79x24_v1.0.1"
ENGINE = "0774be7754c861ad67930548a8cbb3746b7a41dfa7b12a362f9928b770ac9d1c"
GRAY = "d9d69b416e4ed9d3b87465b0a003e038630ccf7a126054c045c9e76218052029"
N, DURATION = 6573, 219100

def check(ok, message):
    if not ok:
        raise ValueError(message)

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")

def git_blob(path):
    data = path.read_bytes()
    return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()

def command(python, runtime, entry):
    return [str(python), "-B", str(runtime/"PyEmuera.pyz"), str(runtime), "--entry", entry]

def trace(python, runtime, entry, indices, ref, folder):
    folder.mkdir(parents=True, exist_ok=False)
    output = folder/"trace.txt"
    start = time.monotonic()
    with output.open("wb") as stdout, (folder/"stderr.log").open("wb") as stderr:
        subprocess.run(command(python,runtime,entry)+["--no-wait"], stdout=stdout, stderr=stderr,
                       check=True, timeout=1800, env=dict(os.environ,PYTHONUTF8="1",PYTHONIOENCODING="utf-8"))
    count, done, rows = 0, False, []
    digest = hashlib.sha256()
    with output.open(encoding="utf-8-sig") as stream:
        for raw in stream:
            line = raw.rstrip("\r\n")
            if line.startswith("@FRAME "):
                check(not done and not rows and count<len(indices), "Unexpected frame")
                check(line==f"@FRAME {indices[count]}", "Frame sequence mismatch")
                rows=[line]
            elif rows:
                check(re.fullmatch(r"[0-9A-F]{158}",line), "Malformed grayscale row")
                rows.append(line)
                if len(rows)==25:
                    data=bytes.fromhex("".join(rows[1:]))
                    check(data==ref[indices[count]].tobytes(), f"Frame {indices[count]} differs")
                    digest.update(data)
                    count+=1
                    rows=[]
            elif line.startswith("@DONE "):
                check(not done and line==f"@DONE {len(indices)}", "Incorrect completion marker")
                done=True
    check(done and count==len(indices) and not rows, "Incomplete trace")
    report={"pass":True,"entry":entry,"frames":count,"cells":count*24*79,
            "mismatching_cells":0,"actual_gray_sha256":digest.hexdigest(),
            "trace_sha256":file_record(output)["sha256"],"seconds":time.monotonic()-start}
    write(folder/"report.json",report)
    return report

def movie(python,runtime,entry,ref,folder):
    folder.mkdir(parents=True,exist_ok=False)
    session=Session(command(python,runtime,entry),folder)
    try:
        deadline=time.monotonic()+1800
        while not session.eof and time.monotonic()<deadline:
            session.pump()
            if session.child.poll() is not None:
                for _ in range(10):
                    session.pump(.01)
                break
        check(session.child.poll()==0,f"{entry}: did not exit successfully")
        check(not session.screen.unsupported and not session.screen.overflows,
              f"{entry}: unsupported ANSI or physical overflow")
        raw=session.raw.decode("utf-8","strict")
        if entry=="BA_REALTIME_AUDIT":
            records={}
            for a,b,c in re.findall(r"@PRESENT (\d+) (\d+) (\d+)",raw):
                f,t,end=int(a),int(b),int(c)
                check(f not in records or records[f]==(t,end),"Conflicting clock record")
                records[f]=(t,end)
            indices=list(records)
            check(indices and indices[0]==0 and indices[-1]==N-1,"Timeline endpoints")
            check(all(f==min(N-1,t*30//1000) and end>=t for f,(t,end) in records.items()),"Clock selection mismatch")
            check(all(a<b and records[b][0]>=records[a][1] for a,b in zip(indices,indices[1:])),"Timeline order mismatch")
            summaries=set(tuple(map(int,m)) for m in re.findall(r"@TIMELINE (\d+) (\d+) (\d+) (\d+) (\d+)",raw))
            check(len(summaries)==1,"Timeline summary")
            total,rendered,skipped,elapsed,last=summaries.pop()
            check(total==N and rendered==len(indices) and rendered+skipped==N and last==N-1 and elapsed>=DURATION,"Timeline count")
            timing={"elapsed_ms":elapsed,"rendered":rendered,"skipped":skipped,"overrun_ms":elapsed-DURATION}
        else:
            indices=list(range(N))
            matches=set(map(int,re.findall(r"Completed 6573 / 6573 frames\. Elapsed: (\d+) ms\.",raw)))
            check(len(matches)==1,"Missing completion summary")
            elapsed=matches.pop()
            check(elapsed>=DURATION,"Playback ended early")
            timing={"elapsed_ms":elapsed,"rendered":N,"skipped":0}
        report=movie_audit(session.screen.frames,indices,ref)
        check(report["pass"],f"{entry}: {report}")
        report.update(timing,entry=entry)
        write(folder/"report.json",report)
        return report
    finally:
        session.close()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--upstream-dir",required=True,type=Path)
    ap.add_argument("--out",required=True,type=Path)
    args=ap.parse_args()
    upstream,out=args.upstream_dir.resolve(),args.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    evidence=out/"evidence"
    evidence.mkdir(exist_ok=False)
    provenance=read(RUNTIME/"third_party/PyEmuera/bundle_provenance.json")
    check(file_record(RUNTIME/"PyEmuera.pyz")["sha256"]==ENGINE,"Engine checksum")
    for path,expected in provenance["unchanged_git_blobs"].items():
        check(git_blob(ROOT/path)==expected,f"Frozen file changed: {path}")
    ref=load_reference(ROOT/"reference_frames.npz")
    check(ref.shape==(N,24,79) and hashlib.sha256(ref.tobytes()).hexdigest()==GRAY,"Reference shape/hash")
    archives={}
    for item in read(RUNTIME/"third_party/PyPy/bundle_provenance.json")["archives"]:
        path=upstream/item["name"]
        check(file_record(path)["sha256"]==item["expected_sha256"],f"Upstream checksum: {path}")
        archives[path.suffix]=path
    with tempfile.TemporaryDirectory(prefix="badapple-310-") as directory:
        work=Path(directory)
        with tarfile.open(archives[".gz"],"r:gz") as arc:
            arc.extractall(work,filter="data")
        pypy=list(work.glob("pypy*/bin/pypy3"))
        check(len(pypy)==1,"Official PyPy executable")
        pypy=pypy[0]
        runtime=work/"runtime"
        shutil.copytree(RUNTIME,runtime)
        before=active_manifest(runtime)
        header=(runtime/"ERB/PLAYER.ERH").read_text(encoding="utf-8-sig")
        jumps=list(map(int,re.search(r"(?m)^#DIM CONST BA_JUMP_FRAME, 35 = (.+)$",header).group(1).split(",")))
        check(len(jumps)==35,"Jump fixture count")
        reports={}
        for name,python in (("cpython",sys.executable),("pypy",pypy)):
            reports[name]={}
            reports[name]["trace"]=trace(python,runtime,"BA_VERIFY",list(range(N)),ref,evidence/(name+"_trace"))
            reports[name]["jumps"]=trace(python,runtime,"BA_VERIFY_JUMPS",jumps,ref,evidence/(name+"_jumps"))
            for scenario in ("production","branches"):
                target=evidence/(name+"_menu_"+scenario)
                cmd=[sys.executable,str(ROOT/"validation/validate_menu.py"),"--runtime",str(runtime),
                     "--python",str(python),"--out",str(target),"--scenario",scenario]
                if scenario=="branches":
                    cmd+=["--short-copy",str(work/(name+"_short")),"--reference",str(ROOT/"reference_frames.npz")]
                subprocess.run(cmd,check=True,timeout=300)
                reports[name]["menu_"+scenario]=read(target/"report.json")
        reports["pypy"]["all_frames"]=movie(pypy,runtime,"BA_PLAY",ref,evidence/"pypy_all_frames")
        reports["pypy"]["timeline"]=movie(pypy,runtime,"BA_REALTIME_AUDIT",ref,evidence/"pypy_timeline")
        check(before==active_manifest(runtime),"Runtime files changed during validation")
        utf=evidence/"utf8.json"
        subprocess.run([sys.executable,str(ROOT/"validation/console_utf8_tests.py"),"--report",str(utf)],check=True,timeout=60)
    files={}
    for path in sorted(RUNTIME.rglob("*")):
        relative=path.relative_to(RUNTIME)
        if path.is_file() and not any(p.startswith(".") or p in {"logs","__pycache__","pypy"} for p in relative.parts) and relative.as_posix() not in {"MANIFEST.json","VERIFICATION.json"}:
            files[relative.as_posix()]=path
    report={"pass":True,"version":"1.0.1","engine":"PyEmuera 3.1.0","engine_sha256":ENGINE,
            "reference_gray_sha256":GRAY,"verification":reports,"utf8_bootstrap":read(utf),
            "runtime_files":{n:file_record(p) for n,p in files.items()},
            "historical_evidence":"v1.0.0 evidence is preserved separately"}
    rp=out/(PREFIX+"_verification.json")
    write(rp,report)
    files["VERIFICATION.json"]=rp
    artifacts=[make_zip(out/(PREFIX+"_win64_PyPy.zip"),PREFIX,files,archives[".zip"]),
               make_linux(out/(PREFIX+"_linux64_PyPy.tar.gz"),PREFIX,files,archives[".gz"])]
    source={}
    if (ROOT/".git").exists():
        names=subprocess.check_output(["git","-C",str(ROOT),"ls-files","-z"]).decode().split("\0")
        candidates=(ROOT/n for n in names if n)
    else:
        candidates=ROOT.rglob("*")
    for path in candidates:
        if not path.is_file() or path.is_relative_to(out) or path.is_relative_to(upstream):
            continue
        relative=path.relative_to(ROOT)
        if any(p in {".git","logs","__pycache__","pypy","deliverables","upstream"} for p in relative.parts):
            continue
        source[relative.as_posix()]=path
    source["VERIFICATION.json"]=rp
    source["runtime/VERIFICATION.json"]=rp
    artifacts.append(make_zip(out/(PREFIX+"_source.zip"),PREFIX+"_source",source))
    preview=out/(PREFIX+"_preview.webp")
    shutil.copyfile(ROOT/"docs/highlights.webp",preview)
    for path in (rp,preview):
        artifacts.append({"filename":path.name,**file_record(path)})
    write(out/"release_manifest.json",{"artifacts":artifacts})
    (out/"SHA256SUMS.txt").write_text("".join(f"{x['sha256']}  {x['filename']}\n" for x in artifacts),encoding="utf-8")

if __name__=="__main__":
    main()
