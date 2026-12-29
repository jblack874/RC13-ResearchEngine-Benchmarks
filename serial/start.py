"""One command: reference checks, Rust tests, release build, differential gate, demo."""
import json,os,platform,shutil,subprocess,sys,time,hashlib
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parent
os.chdir(ROOT)

def invoke(argv):
    print("+"," ".join(map(str,argv)),flush=True)
    subprocess.run(argv,check=True,timeout=180)

def main():
    if sys.version_info<(3,10):
        raise RuntimeError("Python 3.10+ required")
    start=time.monotonic()
    invoke([sys.executable,"-m","unittest","discover","-s","tests","-v"])
    cargo=shutil.which("cargo")
    if not cargo:
        raise RuntimeError("Cargo not found. Install native Rust with rustup (see README), restart VS Code, then rerun. No Python fallback.")
    invoke([cargo,"--version"])
    rustc=shutil.which("rustc")
    if not rustc: raise RuntimeError("rustc missing from PATH")
    rust_version=subprocess.check_output([rustc,"-vV"],text=True,timeout=10)
    print(rust_version,flush=True)
    if platform.system()=="Windows" and (platform.machine().upper()=="ARM64" or os.environ.get("PROCESSOR_ARCHITEW6432","").upper()=="ARM64") and "host: aarch64-pc-windows-msvc" not in rust_version:
        raise RuntimeError("Native Windows ARM64 MSVC Rust toolchain required on this host")
    invoke([cargo,"test","--offline","--locked"])
    invoke([cargo,"build","--release","--offline","--locked"])
    from rc13.verify import run_gate
    from rc13.native import NATIVE
    result=run_gate()
    invoke([sys.executable,"-m","unittest","discover","-s","native_tests","-v"])
    result["batch_gate"]="PASS"
    result.update(platform=platform.platform(),machine=platform.machine(),python=platform.python_version(),
                  elapsed_seconds=round(time.monotonic()-start,3),rustc=rust_version.strip(),
                  native_sha256=hashlib.sha256(NATIVE.read_bytes()).hexdigest(),
                  utc=datetime.now(timezone.utc).isoformat())
    print(json.dumps(result,indent=2),flush=True)
    invoke([sys.executable,"-m","rc13","demo"])
    path=ROOT/"evidence"
    path.mkdir(exist_ok=True)
    (path/("RC13_DEV02_DELIVERY1_"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")+".json")).write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print("RC13 DEV-02 Delivery 1 PASS — DEV-01 and serial batch gates; no RC12/production promotion.")

if __name__=="__main__":
    try: main()
    except (Exception,KeyboardInterrupt) as e:
        print("RC13 GATE NOT PASSED:",e,file=sys.stderr)
        sys.exit(1)
