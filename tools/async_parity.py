"""Drive the same short-circuit decisions and child-poll sequences in Rust and Blood."""

import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
source = Path(root) / "tui/src/device_login.rs"
text = source.read_text()
start = text.index("async fn should_use_device_auth(")
end = text.index("\n}", text.index("async fn needs_device_login(", start)) + 2
decision = text[start:end]
account = (Path(root) / "app-server-protocol/src/protocol/v2/account.rs").read_text()


def declaration(marker):
    index = account.index(marker)
    return account[index : account.index("\n}", index) + 2]


types = (
    "#[derive(Clone,Copy)]\n"
    + declaration("pub enum GatewayOAuthStatus {")
    + "\n"
    + declaration("pub struct GatewayOAuthReadResponse {")
)
types = (
    "\n".join(
        line
        for line in types.splitlines()
        if not line.strip().startswith(("#[serde", "#[ts"))
    )
    + "\n"
)
chain = """
async fn chain(left: impl Future<Output=bool>, right: impl Future<Output=bool>) -> bool {
    left.await && !right.await
}
async fn saved(left: impl Future<Output=bool>, right: impl Future<Output=bool>) -> bool {
    let first: bool = left.await;
    let second = right.await;
    first && !second
}
async fn guarded(left: impl Future<Output=bool>, right: impl Future<Output=bool>) -> bool {
    let first = left.await;
    if !first { return false; }
    return right.await;
}
"""
oracle = (
    """
use std::task::{Context,Poll,Waker};
use std::cell::Cell;
use std::pin::{pin,Pin};
struct Probe<'a>{n:&'a Cell<u64>,wait:u64,value:bool}
impl Future for Probe<'_>{
    type Output=bool;
    fn poll(self:Pin<&mut Self>,cx:&mut Context<'_>)->Poll<bool>{
        self.n.set(self.n.get()+1);
        if self.n.get()<=self.wait {cx.waker().wake_by_ref(); Poll::Pending}
        else {Poll::Ready(self.value)}
    }
}
"""
    + types
    + decision
    + chain
    + """
fn trace(f:impl Future<Output=bool>,a:&Cell<u64>,b:&Cell<u64>){
    let mut f=pin!(f);
    let mut cx=Context::from_waker(Waker::noop());
    for _ in 0..10{
        let p=f.as_mut().poll(&mut cx);
        print!("{}-{}-{} ",a.get(),b.get(),match p{Poll::Pending=>"P",Poll::Ready(true)=>"T",Poll::Ready(false)=>"F"});
        if p.is_ready(){println!();return}
    }
    panic!("poll bound exceeded")
}
fn main(){
    for first in [false,true] {for second in [false,true] {for wait in 0..4{
        let a=Cell::new(0);let b=Cell::new(0);
        trace(should_use_device_auth(first,Probe{n:&b,wait,value:second}),&a,&b);
        b.set(0);
        trace(chain(Probe{n:&a,wait:1,value:first},Probe{n:&b,wait,value:second}),&a,&b);
        a.set(0);b.set(0);
        trace(saved(Probe{n:&a,wait:1,value:first},Probe{n:&b,wait,value:second}),&a,&b);
        a.set(0);b.set(0);
        trace(guarded(Probe{n:&a,wait:1,value:first},Probe{n:&b,wait,value:second}),&a,&b);
    }}}
    use GatewayOAuthStatus::*;
    for required in [false,true]{for supports_device_auth in [false,true]{for status in [None,Some(NotReady),Some(Started),Some(Succeeded),Some(Failed)]{for value in [false,true]{for wait in [0,2]{
        let state=GatewayOAuthReadResponse{provider_id:String::new(),provider_name:String::new(),required,supports_device_auth,status,error:None};
        let a=Cell::new(0);let b=Cell::new(0);
        trace(needs_device_login(&state,Probe{n:&b,wait,value}),&a,&b);
    }}}}}
}
"""
)
suite = [
    """namespace decisions
struct Probe { n: u64 = 0, wait: u64, value: bool }
impl Future<bool> for Probe {
    fn poll(mut s: Self) -> Poll<bool> {
        s.n += 1
        if s.n <= s.wait { return .Pending }
        .Ready(s.value)
    }
}
"""
]
out = Path(".migration")
out.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=out.resolve()) as tmp:
    stage = Path(tmp)
    (stage / "package.blood").write_text('Package { name: "decisions" }\n')
    path = stage / "test.rs"
    path.write_text(decision + chain)
    code = subprocess.check_output(
        [
            compiler,
            "async",
            path,
            "decisions",
            "--types",
            Path(root) / "app-server-protocol/src/protocol/v2/account.rs",
            "should_use_device_auth",
            "needs_device_login",
            "chain",
            "saved",
            "guarded",
        ]
    )
    (stage / "decisions.blood").write_bytes(code)
    binary = stage / "oracle"
    subprocess.run(
        ["rustc", "--edition=2024", "-", "-o", binary],
        input=oracle,
        text=True,
        check=True,
    )
    rows = iter(subprocess.check_output([binary], text=True).splitlines())
    count = 0
    for first in ["false", "true"]:
        for second in ["false", "true"]:
            for wait in range(4):
                for name in ["direct", "chain", "saved", "guarded"]:
                    direct = name == "direct"
                    probe = f"Probe {{ wait: {wait}, value: {second} }}"
                    expr = (
                        f"should_use_device_auth({first}, {probe})"
                        if direct
                        else f"{name}(Probe {{ wait: 1, value: {first} }}, {probe})"
                    )
                    suite += [
                        f'test "decision {first} {second} wait {wait} {name}" {{',
                        f"    let task = {expr}",
                    ]
                    for step in next(rows).split():
                        a, b, status = step.split("-")
                        pattern = {
                            "T": ".Ready(true)",
                            "F": ".Ready(false)",
                            "P": ".Pending",
                        }[status]
                        suite.append(f"    assert task.poll() is {pattern}")
                        if not direct:
                            suite.append(f"    assert task.arg_left.n == {a}")
                        child = "prefer_device" if direct else "right"
                        suite.append(f"    assert task.arg_{child}.n == {b}")
                        count += 1
                    suite += ["    assert task.poll() is .Complete", "}"]
    from itertools import product

    flags = ["false", "true"]
    states = [None, "NotReady", "Started", "Succeeded", "Failed"]
    for i, (required, supported, case, value, wait) in enumerate(
        product(flags, flags, states, flags, [0, 2])
    ):
        tag = f".Some(GatewayOAuthStatus.V{case})" if case else ".None"
        suite += [
            f'test "gateway {i}" {{',
            f'    let gateway = GatewayOAuthReadResponse {{ f_provider_id: "", f_provider_name: "", f_required: {required}, f_supports_device_auth: {supported}, f_status: {tag}, f_error: .None }}',
            f"    let task = needs_device_login(move gateway, Probe {{ wait: {wait}, value: {value} }})",
        ]
        for step in next(rows).split():
            _, b, status = step.split("-")
            pattern = {"T": ".Ready(true)", "F": ".Ready(false)", "P": ".Pending"}[
                status
            ]
            suite += [
                f"    assert task.poll() is {pattern}",
                f"    assert task.arg_prefer_device.n == {b}",
            ]
            count += 1
        suite += ["    assert task.poll() is .Complete", "}"]
    assert next(rows, None) is None
    (stage / "tests.blood").write_text("\n".join(suite) + "\n")
    subprocess.run([blood, "check"], cwd=stage, check=True)
    subprocess.run([blood, "test"], cwd=stage, check=True)
    (stage / "decisions.blood").replace(out / "decisions.blood")
    (stage / "tests.blood").replace(out / "decision_tests.blood")
    print(f"144 schedules and {count} poll results matched Rust")
