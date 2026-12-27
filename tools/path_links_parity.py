"""Compare lexical URI behavior with the real Rust library without opening files."""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:]
root = Path(root).resolve()
src = root / "utils/path-uri"
ns = "codex_utils_path_uri"
graph = json.loads(
    subprocess.check_output([compiler, "libraries", root, "codex-utils-path-uri"])
)
generated = graph[-1]["source"]
if generated != Path("crates/codex_utils_path_uri/lib.blood").read_text():
    raise SystemExit("stale codex_utils_path_uri")

rust = r"""
use codex_utils_path_uri::*;
use serde_json::{json,to_string};
fn main(){
 let cases:Vec<Vec<String>>=serde_json::from_reader(std::io::stdin()).unwrap();
 for row in cases{
    let s=&row[0];
    if row.len()==3 {
        let base=PathUri::parse(&row[1]).unwrap();
        let c=base.infer_path_convention().unwrap();
        let legacy=LegacyAppPathString::from_string(s);
        let registered=RegisteredPath::new("local".into(),base.clone());
        let mut raw=s.as_bytes().to_vec(); raw.push(255);
        println!("{}",json!([
            base.join(s).ok(),base.join_descendant(s).ok(),base.join_native_no_dotdot(s.as_bytes()).ok(),
            base.join_native_bytes(&raw).ok(),legacy.to_inferred_path_uri(),legacy.render_for_ui(),
            legacy.resolve_against(&base,Some(&base)).ok(),PathUri::resolve_config_path(s,c,Some(&base),Some(&base)).ok(),
            registered.resolve_uri(s),PathUri::from_host_native_path(s).ok(),PathUri::for_file_link(s.as_ref())
        ]));
        continue;
    }
    let save=serde_json::from_value::<EnvironmentPathUri>(json!(s)).ok();
    let open=parse_environment_path(s).ok().map(|(owner,p)|{
        let tag=match owner {EnvironmentFileOwner::Alias(a)=>format!("alias:{a}"),EnvironmentFileOwner::Registered(r)=>format!("registered:{r}")};
        vec![tag,p.to_string()]
    });
    let parsed=PathUri::parse(s).ok().map(|p|{
        let base=PathUri::parse(&row[1]).unwrap();
        let mut fields=vec![p.to_string(),to_string(&p.basename()).unwrap(),to_string(&p.lexical_depth()).unwrap(),to_string(&p.parent()).unwrap(),to_string(&p.infer_path_convention()).unwrap(),p.check_file_link_target().is_ok().to_string(),to_string(&EnvironmentPathUri::new("local".into(),p.clone()).ok()).unwrap()];
        fields.extend([(p==base).to_string(),p.starts_with(&base).to_string(),to_string(&p.relative_path_from(&base)).unwrap(),to_string(&p.overlaps(&base)).unwrap()]);
        fields.extend([p.inferred_native_path_string(),to_string(&LegacyAppPathString::from_inferred_path_uri_exact(&p)).unwrap(),to_string(&base.relative_path_to(&p)).unwrap()]);
        fields
    });
    println!("{}",json!([save,open,parsed,is_windows_device_name(s),EnvironmentPathUri::supports_owner(s),EnvironmentPathUri::supports_remote_owner(s)]));
 }
}
"""
probe = r"""
namespace codex_utils_path_uri
priv fn read_link(s: str) -> Option<Vec<str>> {
    let r = parse_environment_path(s) catch { _ => { return .None } }
    let tag = match r.owner { .Registered(id) => "registered:$id", .Alias(id) => "alias:$id" }
    .Some([move tag, "${r.path}"])
}
priv fn saved(s: str) -> Option<EnvironmentPathUri> {
    let link = std.json.decode<EnvironmentPathUri>(std.json.encode(s)) catch { _ => { return .None } }
    .Some(move link)
}
priv fn local(p: PathUri) -> Option<EnvironmentPathUri> {
    let link = EnvironmentPathUri.new("local", p) catch { _ => { return .None } }
    .Some(move link)
}
priv fn allowed(p: PathUri) -> bool {
    p.check_file_link_target() catch { _ => { return false } }
    true
}
priv fn convention(p: PathUri) -> Option<str> {
    match p.infer_path_convention() { .Some(.Windows) => .Some("windows"), .Some(.Posix) => .Some("posix"), .None => .None }
}
priv fn parsed(s: str, base: PathUri) -> Option<Vec<str>> {
    let p = PathUri.parse(s) catch { _ => { return .None } }
    .Some(["$p",std.json.encode(p.basename()),std.json.encode(p.lexical_depth()),std.json.encode(p.parent()),std.json.encode(convention(p)),"${allowed(p)}",std.json.encode(local(p)),"${p == base}","${p.starts_with(base)}",std.json.encode(p.relative_path_from(base)),std.json.encode(p.overlaps(base)),p.inferred_native_path_string(),std.json.encode(LegacyAppPathString.from_inferred_path_uri_exact(p)),std.json.encode(base.relative_path_to(p))])
}
priv fn check0(s: str, base: PathUri) -> Option<PathUri> needs { std.sys.Env } {
    let result = base.join(s) catch { _ => { return .None } }
    .Some(move result)
}
priv fn check1(s: str, base: PathUri) -> Option<PathUri> needs { std.sys.Env } {
    let result = base.join_descendant(s) catch { _ => { return .None } }
    .Some(move result)
}
priv fn check2(s: str, base: PathUri) -> Option<PathUri> needs { std.sys.Env } {
    let result = base.join_native_no_dotdot(s) catch { _ => { return .None } }
    .Some(move result)
}
priv fn check3(s: str, base: PathUri) -> Option<PathUri> needs { std.sys.Env } {
    let raw = Vec.new<u8>()
    for i in 0..s.len() { raw.push(s.byte(i)) }
    raw.push(255)
    let result = base.join_native_bytes(raw) catch { _ => { return .None } }
    .Some(move result)
}
priv fn check4(s: str, base: PathUri) -> Option<PathUri> needs { std.sys.Env } {
    let legacy = LegacyAppPathString.from_string(s)
    let result = legacy.resolve_against(base,.Some(base.clone())) catch { _ => { return .None } }
    .Some(move result)
}
priv fn check5(s: str, base: PathUri) -> Option<str> needs { std.sys.Env } {
    let .Some(c) = base.infer_path_convention() else { return .None }
    let result = PathUri.resolve_config_path(s,c,.Some(base.clone()),.Some(base.clone())) catch { _ => { return .None } }
    .Some(move result)
}
priv fn check6(s: str, base: PathUri) -> Option<PathUri> needs { std.sys.Env } {
    let result = PathUri.from_host_native_path(s) catch { _ => { return .None } }
    .Some(move result)
}
pub fn main() needs { std.sys.Stdio, std.sys.Env } fails { std.sys.IoError, std.Malformed, std.json.Bad, PathUriParseError } {
    let cases = std.json.decode<Vec<Vec<str>>>(std.sys.Stdio.read_all_bytes(16777216)?.to_str()?)?
    for row in cases {
        let s = row[0]
        if row.len() == 3 {
            let base = PathUri.parse(row[1])?
            let legacy = LegacyAppPathString.from_string(s)
            let registered = RegisteredPath.new("local",base.clone())
            let fields = [std.json.encode(check0(s,base)),std.json.encode(check1(s,base)),std.json.encode(check2(s,base)),std.json.encode(check3(s,base)),std.json.encode(legacy.to_inferred_path_uri()),std.json.encode(legacy.render_for_ui()),std.json.encode(check4(s,base)),std.json.encode(check5(s,base)),std.json.encode(registered.resolve_uri(s)),std.json.encode(check6(s,base)),std.json.encode(PathUri.for_file_link(s))]
            let out = ""
            for field in fields { if !out.is_empty() { out.push(",") }; out.push(field) }
            std.sys.Stdio.write_out("[$out]\n")?
            continue
        }
        let save = std.json.encode(saved(s))
        let opened = std.json.encode(read_link(s))
        let p = std.json.encode(parsed(s,PathUri.parse(row[1])?))
        std.sys.Stdio.write_out("[$save,$opened,$p,${is_windows_device_name(s)},${EnvironmentPathUri.supports_owner(s)},${EnvironmentPathUri.supports_remote_owner(s)}]\n")?
    }
}
"""
values = [
    "",
    "r",
    "local",
    "env",
    "env1",
    "env123",
    "env0001",
    "env18446744073709551616",
    "build-1",
    "a--b",
    "a/b",
    "a.b",
    "-x",
    "x-",
    "Upper",
    "not a URI",
    "env://remote",
    "file:///%00/bad/path/L2E",
    "file:///%00/bad/path/LwA",
    "file:///x?query",
    "file:///x#part",
    "file://user@host/x",
    "file://host:80/x",
    "file://localhost/a",
]
for fixture in (src / "src").glob("*tests.rs"):
    values += re.findall(
        r'"((?:file|env)://[^"\\\n]*)"', fixture.read_text(), re.IGNORECASE
    )
for stem in [
    "con",
    "conin$",
    "CONOUT$",
    "Com0",
    "LPT9",
    "NUL",
    "PRN",
    "aux",
    "com¹",
    "LPT²",
    "lpt³",
    "foo",
    "CONSOLE",
    "CoM10",
    "com9 ",
    "CON .txt",
]:
    for suffix in ["", ".txt", " ", ".a.b"]:
        values += [stem + suffix, "env://build/C:/work/" + stem + suffix]
for root_path in [
    "",
    "work/",
    "c:/",
    "D%3a/",
    "/server/share/",
    "/1/share/",
    "/SERVER/IPC$/",
    "/server/pipe/",
    "/server/MailSlot/",
]:
    for name in [
        "",
        "x",
        "a%20b",
        "%00",
        "%FF",
        "%4EUL.txt",
        "a%3Ab",
        "%61",
        "%2e%2e/a",
        "a%5Cb",
        "a%2Fb",
        "%zz",
        "%",
        "%2",
        "猫",
        "a//b",
        "a/",
        "aux",
        "name.",
        "file%20",
        "a%23%25",
        "a?b",
        "a#b",
        "../b",
        "a\\b",
        "x%7Cy",
        "%252F",
        "a\tb",
        "//file",
        "C|/file",
    ]:
        for scheme in [
            "env://local/",
            "ENV://ENV731/",
            "env://build/",
            "env://env0731/",
            "file:///",
        ]:
            values.append(scheme + root_path + name)
for slash in range(1, 7):
    for suffix in ["C|/a", "C|", "C:/a", "C%3A/a", "x", "a//b", "D|/../x", "a/..", ""]:
        values.append("file:" + "/" * slash + suffix)
for host in ["server", "host.example", "localhost", "[::1]", "猫", "1", "a.", "a-b"]:
    for tail in [
        "//a/b",
        "/C|/a",
        "/C:/work",
        "/share/path",
        "/share",
        "/share//a",
        "/share/..",
        "/share///",
        "/",
        "/%2E/a",
    ]:
        values.extend(["file://" + host + tail, "env://work//" + host + tail])
for byte in range(256):
    for prefix in [
        "env://local/work/",
        "env://env731/work/",
        "env://build/C:/work/",
        "env://build//server/share/",
    ]:
        values.append(f"{prefix}%{byte:02x}")
for suffix in [
    "c:/a",
    "%63%3A/work",
    "c%3a/name",
    "%43%7C/foo",
    "a/../a",
    "a///b",
    "/a//b",
    "%2e/x",
    "%5c",
    "a%7cb",
    "a%60",
    "a%7B",
    "a%5E",
    "%5D",
    "a%3Fb",
    "a%2fb",
    "%00/bad/path/L3g",
]:
    values.extend(
        ["file:///" + suffix, "env://registered/" + suffix, "env://env731/" + suffix]
    )
cases = []
for s in dict.fromkeys(values):
    for base in (
        [
            "file:///",
            "file:///work",
            "file:///C:/",
            "file://server/share",
            "file:///work/a",
            "file:///C:/WORK",
        ]
        if s.lower().startswith("file:")
        else ["file:///"]
    ):
        cases.append([s, base])
for base in [
    "file:///",
    "file:///a/b",
    "file:///dir%20x",
    "file:///C:/",
    "file:///C:/work/dir",
    "file://server/share/docs",
    "file://server/share",
]:
    for prefix in [
        "",
        "./",
        "../",
        "a/b/",
        "/",
        "~/",
        "C:/",
        "D:\\",
        "//server/share/",
    ]:
        for part in [
            "",
            ".",
            "..",
            "../..",
            "name",
            "%2e",
            "#?",
            "x y",
            "a/b/",
            "a//b",
            "a\\b",
            "🌲",
            "CON",
            "a:b",
            "C:",
            "a\0b",
            "[abc]",
            "a/../file",
        ]:
            cases.append([prefix + part, base, "native"])
    for s in [
        r"\\?\C:\work\file",
        r"\\?\UNC\server\share\name",
        r"\\.\pipe\name",
        r"\\?\GLOBALROOT\Device\HarddiskVolume1",
        r"\\server",
        "//",
        "///",
        r"\root",
        r"~\/a",
        r"~/\x",
        "c:foo",
        "C:..",
        "//localhost/share/x",
        "//host:123/share/x",
        "//../a/x",
        "//server/../file",
        "//server/./x",
        "/c|/tmp",
        "/C:/x",
        "/a%20b",
        "/a/../b",
        "/a//b",
        "/..",
        "/a/.",
    ] + [
        prefix + chr(b) + "x"
        for b in range(1, 128)
        for prefix in ["/foo/", "b/", "c:/"]
    ]:
        cases.append([s, base, "native"])
with tempfile.TemporaryDirectory() as temp:
    wd = Path(temp)
    (wd / "src").mkdir()
    (wd / "src/main.rs").write_text(rust)
    (wd / "Cargo.toml").write_text(f"""
[package]
name="path-links-oracle"
version="0.0.0"
edition="2024"
[dependencies]
codex-utils-path-uri={{path={json.dumps(str(src))}}}
serde_json="1"
""")
    (wd / "package.blood").write_text(
        f'Package {{ name:"codex_infinity_blood", entry:"{ns}.main" }}\n'
    )
    (wd / "main.blood").write_text(probe)
    (wd / "links.blood").write_text(generated)
    for unit in graph[:-1]:
        (wd / (unit["namespace"] + ".blood")).write_text(unit["source"])
    subprocess.run([blood, "build", "-o", "probe"], cwd=wd, check=True)

    def run(cmd):
        return [
            json.loads(line)
            for line in subprocess.check_output(
                cmd, cwd=wd, input=json.dumps(cases), text=True, timeout=120
            ).splitlines()
        ]

    actual = run(["./probe"])
    expected = run(
        [
            "cargo",
            "run",
            "--quiet",
            "--offline",
            "--target-dir",
            Path("target/path-links").resolve(),
        ]
    )
    mismatches = [
        (case, want, got)
        for case, want, got in zip(cases, expected, actual, strict=True)
        if want != got
    ]
    if mismatches:
        import collections

        counts = collections.Counter()
        for case, want, got in mismatches:
            for i, (a, b) in enumerate(zip(want, got)):
                if a != b:
                    key = (len(case), i)
                    if counts[key] < 3:
                        print(key, case, a, b)
                    counts[key] += 1
        print(counts)
        raise SystemExit(f"{len(mismatches)} differences across {len(cases)} cases")
    print(f"{len(cases)} path, containment and environment link cases matched Rust")
