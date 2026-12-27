"""Compare complete exclusive timing breakdowns to the original Rust module."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
source = Path(root).resolve() / "utils/critical-path/src/lib.rs"
generated = subprocess.check_output(
    [compiler, "package", root, "codex-utils-critical-path", "probe"]
)
if (
    generated.replace(b"namespace probe", b"namespace codex_utils_critical_path")
    != Path("crates/codex_utils_critical_path/lib.blood").read_bytes()
):
    raise SystemExit("stale timing library")

rust = r"""
extern crate timing;
use timing::*;
use std::time::{Duration,Instant};
fn main() {
    let base=Instant::now();
    let at=|i|base+Duration::from_nanos(i);
    let emit=|p: &CriticalPath,a,b| {
        let d=p.durations(at(a),at(b));
        let ns=|v:Duration| v.as_nanos();
        let opt=|v:Option<Duration>|v.map_or(-1, |x| ns(x) as i128);
        println!("[{},{},{},{},{},{},{},{},{},{}]", ns(d.sampling),ns(d.compaction),
            ns(d.auto_review),ns(d.user_wait),ns(d.tools),ns(d.overhead),ns(d.unknown),
            opt(d.auto_review_overhead),opt(d.sampling_engine.map(|x|x.ttft)),
            opt(d.sampling_engine.map(|x|x.generation)));
    };
    for i in 0..16 {
        let empty=CriticalPath::default();
        let s=SamplingExecution::new(at(5));
        let p=empty.clone().sampling(at(5),at(25),s.clone());
        emit(&p,0,30);
        let timing=EngineTiming{ttft:Duration::from_nanos(6),generation:Duration::from_nanos(if i==1 {15} else {14})};
        s.complete(at(if i==2 {24} else {25}), if i==3 {None} else {Some(timing)});
        s.complete(at(25),None);
        let r=ReviewExecution::default();
        let other=ReviewExecution::default();
        let reviewed=p.clone().auto_review(at(23),at(60),vec![r.clone(),other.clone()]);
        if i!=4 {r.observe();}
        other.observe();
        r.started(at(26));
        if i==5 {r.started(at(26));}
        if i!=6 {r.completed(at(26),at(35));}
        other.completed(at(50),at(80));
        other.completed(at(30),at(40));
        other.completed(at(1),at(27));
        let a=r.start_attempt();
        let b=r.start_attempt();
        a.finish(true);
        emit(&reviewed,0,65);
        if i==7 {drop(b);} else {b.finish(i!=8);}
        if i==9 {r.mark_unknown();}
        if i==10 {r.completed(at(39),at(38));}
        if i==11 {r.started(at(10));}
        r.seal();
        r.mark_unknown();
        r.started(at(8));
        r.completed(at(10),at(20));
        other.seal();
        let left=reviewed.clone().work(at(58),at(74),WorkKind::UserWait);
        let right=p.clone().work(at(30),at(70+i%8),WorkKind::Compaction);
        let joined=left.clone().join(at(72),at(83),right.clone());
        let same=joined.clone().work(at(0),at(40),WorkKind::Unknown);
        assert_eq!(same,joined);
        assert_eq!(joined.end(),Some(at(83)));
        let lost=joined.clone().work(at(90),at(95),WorkKind::Unknown);
        let raw=p.clone().work(at(30),at(46),WorkKind::AutoReview).work(at(47),at(80),WorkKind::Sampling);
        for path in [&empty,&p,&reviewed,&left,&right,&joined,&lost,&raw] {
            for j in 0..32 { emit(path,j*3,100-j*2); }
        }
    }
    let mut p=CriticalPath::default();
    for i in 0..16386 {
        p=p.work(at(i),at(i+1),WorkKind::Tools);
        if i>=16382 {emit(&p,0,17000);}
    }
}
"""

probe = r"""
fn emit(t: Timeline, p: CriticalPath, a: u64, b: u64) needs { std.sys.Stdio } fails { std.sys.IoError } {
    let d = t.durations(p,a,b)
    std.sys.Stdio.write_out("${std.json.encode(d)}\n")?
}
pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError } {
    for i in 0..16 {
        let t = Timeline.new()
        let empty = CriticalPath.empty()
        let s = t.new_sampling(5)
        let p = t.sampling(empty,5,25,s)
        emit(t,p,0,30)?
        let timing = EngineTiming { ttft: 6, generation: if i==1 { 15 } else { 14 } }
        t.complete(s,if i==2 { 24 } else { 25 },if i==3 { .None } else { .Some(timing) })
        t.complete(s,25,.None)
        let r = t.review()
        let other = t.review()
        let reviewed = t.auto_review(p,23,60,[r,other])
        if i!=4 { t.observe(r) }
        t.observe(other)
        t.started(r,26)
        if i==5 { t.started(r,26) }
        if i!=6 { t.completed(r,26,35) }
        t.completed(other,50,80)
        t.completed(other,30,40)
        t.completed(other,1,27)
        let a = t.start_attempt(r)
        let b = t.start_attempt(r)
        t.finish(move a,true)
        let pending = t.durations(reviewed,0,65)
        if i==7 { t.cancel(move b) } else { t.finish(move b,i!=8) }
        std.sys.Stdio.write_out("${std.json.encode(pending)}\n")?
        if i==9 { t.mark_unknown(r) }
        if i==10 { t.completed(r,39,38) }
        if i==11 { t.started(r,10) }
        t.seal(r)
        t.mark_unknown(r)
        t.started(r,8)
        t.completed(r,10,20)
        t.seal(other)
        let left = t.work(reviewed,58,74,.UserWait)
        let right = t.work(p,30,70+i%8,.Compaction)
        let joined = t.join(left,72,83,right)
        let same = t.work(joined,0,40,.Unknown)
        if same != joined || t.end(joined) != .Some(83) { fail std.sys.io(.Invalid,"path identity") }
        let lost = t.work(joined,90,95,.Unknown)
        let first = t.work(p,30,46,.AutoReview)
        let raw = t.work(first,47,80,.Sampling)
        let paths = [empty,p,reviewed,left,right,joined,lost,raw]
        for path in paths {
            for j in 0..32 { emit(t,path,j*3,100-j*2)? }
        }
    }
    let t = Timeline.new()
    let p = CriticalPath.empty()
    for i in 0..16386 {
        p = t.work(p,i,i+1,.Tools)
        if i>=16382 { emit(t,p,0,17000)? }
    }
}
"""


def fields(d):
    result = [
        d[k]
        for k in (
            "sampling",
            "compaction",
            "auto_review",
            "user_wait",
            "tools",
            "overhead",
            "unknown",
        )
    ]
    result.append(d.get("auto_review_overhead"))
    split = d.get("sampling_engine") or {}
    result.extend([split.get("ttft"), split.get("generation")])
    return [-1 if n is None else n for n in result]


with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    (stage / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main" }\n'
    )
    (stage / "main.blood").write_bytes(generated + probe.encode())
    (stage / "reference.rs").write_text(rust)
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    subprocess.run(
        ["rustc", "--edition=2024", "--crate-type=rlib", "--crate-name=timing", source],
        cwd=stage,
        check=True,
    )
    subprocess.run(
        [
            "rustc",
            "--edition=2024",
            "reference.rs",
            "--extern",
            "timing=libtiming.rlib",
        ],
        cwd=stage,
        check=True,
    )

    def run(name):
        return [
            json.loads(s)
            for s in subprocess.check_output([stage / name], timeout=15).splitlines()
        ]

    expected = run("reference")
    actual = run("probe")
    assert len(expected) == len(actual) == 4132
    for i, (a, b) in enumerate(zip(actual, expected, strict=True)):
        assert fields(a) == b, (i, a, b)
    print(f"{len(actual)} critical path duration breakdowns matched Rust")
