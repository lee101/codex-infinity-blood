"""Replay tool invocation schedules against Rust and generated Blood offline."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
units = json.loads(
    subprocess.check_output([compiler, "libraries", root, "codex-direct-tool-timing"])
)
assert [u["namespace"] for u in units] == [
    "codex_utils_critical_path",
    "codex_direct_tool_timing",
]
assert units[1]["dependencies"] == [units[0]["namespace"]]
for unit in units:
    if (Path("crates") / unit["namespace"] / "lib.blood").read_text() != unit["source"]:
        raise SystemExit("stale timing dependency")

rust = r"""
use std::time::{Duration,Instant};
use std::sync::{OnceLock,atomic::{AtomicU64,Ordering}};
use codex_utils_critical_path::{CriticalPath,WorkKind};
static BASE:OnceLock<Instant> = OnceLock::new();
static CLOCK:AtomicU64 = AtomicU64::new(0);
fn at(ns:u64)->Instant { *BASE.get_or_init(Instant::now)+Duration::from_nanos(ns) }
fn set(ns:u64){CLOCK.store(ns,Ordering::Relaxed)}
fn now()->Instant { at(CLOCK.load(Ordering::Relaxed)) }
fn emit(p:Option<CriticalPath>) {
    for i in 0..12 {
        let Some(ref path)=p else {println!("null"); continue};
        let d=path.durations(at(i*7),at(110-i*3));
        println!("[{},{},{},{},{},{},{},{}]",d.sampling.as_nanos(),d.compaction.as_nanos(),
            d.auto_review.as_nanos(),d.user_wait.as_nanos(),d.tools.as_nanos(),d.overhead.as_nanos(),
            d.unknown.as_nanos(),d.auto_review_overhead.map_or(-1,|n|n.as_nanos() as i128));
    }
}
fn main(){
    for i in 0..32 {
        let t=DirectToolTimings::default();
        let b=ToolBatchTiming::default();
        let gate=ToolGateTiming::default();
        let base=CriticalPath::default().work(at(0),at(10),WorkKind::Sampling);
        let p=if i & 1==0 {Some(base.clone())}else{None};
        let a=t.start_turn_direct_call("a","turn",b.clone(),at(12),p);
        let first=if i & 2==0 {ToolAdmission::Parallel}else{ToolAdmission::Exclusive};
        let second=if i & 4==0 {ToolAdmission::Parallel}else{ToolAdmission::Exclusive};
        let admitted=gate.admit(a.clone(),first,at(12));
        set(15);
        let review=t.start_review_for_turn("a","turn").unwrap();
        assert!(t.owner_for_turn("a","other").is_none());
        if i & 8==0 {
            let r=review.review_execution().unwrap();
            r.completed(at(17),at(33));
        }
        set(20); let wait=a.start_user_wait().unwrap();
        set(22); let wait2=a.start_user_wait().unwrap();
        assert!(wait.review_execution().is_none());
        emit(a.snapshot_at(at(21)));
        emit(a.snapshot_at(at(24)));
        set(25); drop(wait);
        set(29); drop(wait2);
        set(37); drop(review);
        let w=t.start_turn_direct_call("w","turn",b.clone(),at(16),Some(base));
        set(42); drop(admitted);
        assert!(a.finish().is_none() && b.completed().is_none());
        set(45);
        let active=gate.admit(w.clone(),second,at(16));
        emit(w.snapshot_at(at(52)));
        if i & 16!=0 {t.join("w",at(53),at(62),None);}
        set(70); drop(active);
        emit(b.completed().unwrap().path);
        set(71);
        let id=t.start_direct_call("same",b.clone(),at(71),Some(CriticalPath::default()));
        let late=id.start_review().unwrap();
        let duplicate=t.start_direct_call("same",b.clone(),at(72),Some(CriticalPath::default()));
        set(76);
        assert!(id.finish().unwrap().path.is_none());
        set(78); drop(duplicate);
        assert!(b.completed().unwrap().path.is_none());
        let reused=t.start_direct_call("same",b.clone(),at(80),Some(CriticalPath::default()));
        set(81); drop(late);
        assert!(id.start_review().is_none());
        set(90); drop(reused);
        emit(b.completed().unwrap().path);
    }
}
"""
probe = r"""
fn capture(t: DirectToolTimings, p: Option<probe.paths.CriticalPath>, mut rows: Vec<str>) {
    for i in 0..12 {
        let .Some(path) = p else { rows.push("null"); continue }
        let d = t.timeline.durations(path,i*7,110-i*3)
        let gap = "-1"
        if d.auto_review_overhead is .Some(n) { gap = "$n" }
        rows.push("[${d.sampling},${d.compaction},${d.auto_review},${d.user_wait},${d.tools},${d.overhead},${d.unknown},$gap]")
    }
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    let rows = Vec.new<str>()
    for i in 0..32 {
        let t = DirectToolTimings.new(probe.paths.Timeline.new())
        let b = t.batch()
        let gate = t.gate()
        let empty = probe.paths.CriticalPath.empty()
        let base = t.timeline.work(empty,0,10,.Sampling)
        let p: Option<probe.paths.CriticalPath> = if i%2==0 { .Some(base) } else { .None }
        let a = t.start_turn_direct_call("a","turn",b,12,p)
        let first: ToolAdmission = if i/2%2==0 { .Parallel } else { .Exclusive }
        let second: ToolAdmission = if i/4%2==0 { .Parallel } else { .Exclusive }
        let admitted = t.admit(gate,a.guard,first,12,12)
        let ok = t.owner_for_turn("a","other").is_none()
        if t.start_review_for_turn("a","turn",15) is .Some(review) {
            if i/8%2==0 {
                if t.review_execution(review) is .Some(r) { t.timeline.completed(r,17,33) }
            }
            if t.start_user_wait(a.guard,20) is .Some(wait) {
                ok = ok && t.review_execution(wait).is_none()
                if t.start_user_wait(a.guard,22) is .Some(wait2) {
                    let snap21 = t.snapshot_at(a.guard,21)
                    capture(t,snap21,mut rows)
                    let snap24 = t.snapshot_at(a.guard,24)
                    capture(t,snap24,mut rows)
                    t.end_blocking(move wait,25)
                    t.end_blocking(move wait2,29)
                } else { t.end_blocking(move wait,25) }
            }
            t.end_blocking(move review,37)
        }
        let w = t.start_turn_direct_call("w","turn",b,16,.Some(base))
        t.release(move admitted,42)
        let closed = t.close(move a,42)
        ok = ok && closed.is_none() && t.completed(b).is_none()
        let active = t.admit(gate,w.guard,second,16,45)
        let live = t.snapshot_at(w.guard,52)
        capture(t,live,mut rows)
        if i>=16 { t.join("w",53,62,.None) }
        t.release(move active,70)
        let _ = t.close(move w,70)
        if t.completed(b) is .Some(done) { capture(t,done.path,mut rows) }
        let id = t.start_direct_call("same",b,71,.Some(empty))
        let stale = id.guard
        let late = t.start_review(stale,71)
        let duplicate = t.start_direct_call("same",b,72,.Some(empty))
        if t.close(move id,76) is .Some(done) { ok = ok && done.path.is_none() } else { ok = false }
        let _ = t.close(move duplicate,78)
        if t.completed(b) is .Some(done) { ok = ok && done.path.is_none() } else { ok = false }
        let reused = t.start_direct_call("same",b,80,.Some(empty))
        if move late is .Some(block) { t.end_blocking(move block,81) }
        if t.start_review(stale,81) is .Some(block) { t.end_blocking(move block,81); ok = false }
        let _ = t.close(move reused,90)
        if t.completed(b) is .Some(done) { capture(t,done.path,mut rows) }
        if !ok { fail std.sys.io(.Invalid,"tool timing lifecycle") }
    }
    for row in rows { std.sys.Stdio.write_out("$row\n")? }
}
"""
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "package.blood").write_text('Package {name:"probe", entry:"probe.main"}\n')
    code = (
        "\n".join(u["source"] for u in units)
        .replace("codex_utils_critical_path", "probe.paths")
        .replace("codex_direct_tool_timing", "probe")
    )
    (stage / "main.blood").write_text(code + probe)
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    src = root / "direct-tool-timing/src"
    (stage / "recorder").mkdir()
    for name, count in [("recorder.rs", 3), ("recorder/runtime.rs", 1)]:
        s = (src / name).read_text()
        assert s.count("Instant::now()") == count
        (stage / name).write_text(s.replace("Instant::now()", "crate::now()"))
    (stage / "oracle.rs").write_text((src / "lib.rs").read_text() + rust)
    subprocess.run(
        [
            "rustc",
            "--edition=2024",
            "--crate-name=codex_utils_critical_path",
            "--crate-type=rlib",
            root / "utils/critical-path/src/lib.rs",
        ],
        cwd=stage,
        check=True,
    )
    subprocess.run(
        [
            "rustc",
            "--edition=2024",
            "oracle.rs",
            "--extern",
            "codex_utils_critical_path=libcodex_utils_critical_path.rlib",
        ],
        cwd=stage,
        check=True,
    )

    def run(name):
        return [
            json.loads(s)
            for s in subprocess.check_output([stage / name], timeout=20).splitlines()
        ]

    expected = run("oracle")
    actual = run("probe")
    assert len(expected) == len(actual) == 1920
    for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
        assert a == b, (i, a, b)
    print(f"{len(actual)} tool timing windows matched Rust across 32 schedules")
