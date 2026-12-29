"""Compare IDs, restored snapshots and ordered key bindings against the Rust libraries."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

root, compiler, blood = sys.argv[1:4]
root = Path(root).resolve()
units = json.loads(
    subprocess.check_output([compiler, "libraries", root, "codex-environment-id"])
)
assert [u["package"] for u in units] == [
    "codex-utils-model-facing-id",
    "codex-environment-id",
]
for unit in units:
    if unit["source"] != (Path("crates") / unit["namespace"] / "lib.blood").read_text():
        raise SystemExit("stale " + unit["package"])

rust = r"""
use codex_utils_model_facing_id::*;
use codex_environment_id::EnvironmentIdPair;
use serde_json::{from_str,to_string,Value};
fn main() {
    for seed in [0u64,42,0x123456789abcdef0,u64::MAX] {
        for salt in ["env","environment","猫","context-window"] {
            let mut g=ModelFacingIdGenerator::new(seed,salt);
            println!("{}",to_string(&g.snapshot()).unwrap());
            for _ in 0..1002 {
                let id=g.fetch_next();
                println!("{}|{}|{}|{}|{}", id,id.salt(),id.ordinal(),id.digits(),to_string(&id).unwrap());
            }
            for n in @ORDINALS@ {
                let state=ModelFacingIdGeneratorState::new(1,seed,salt,n);
                let raw=to_string(&state).unwrap();
                let mut g=ModelFacingIdGenerator::restore(from_str(&raw).unwrap()).unwrap();
                let id=g.fetch_next();
                assert_eq!(state.id_at(n).unwrap(),id);
                let alias=ModelEnvironmentId::from(id.clone());
                println!("{id}|{alias}|{}|{}|{}",to_string(&alias).unwrap(),g.next_ordinal(),to_string(&g.snapshot()).unwrap());
            }
        }
    }
    for name in @NAMES@ {
        match name.parse::<ModelEnvironmentId>() {
            Ok(v)=>println!("ok {v}"),
            Err(e)=>println!("err {e}"),
        }
    }
    for (version,salt) in [(0,"env"),(2,""),(1,"")] {
        let state=ModelFacingIdGeneratorState::new(version,0,salt,0);
        println!("{}",state.id_at(0).unwrap_err());
    }
    let mut maps=Vec::new();
    for (i,text) in ["remote","local","remote","猫","a\"b","local"].into_iter().enumerate() {
        let reg=RegisteredEnvironmentId::new(text);
        let key=ModelIdKey::new::<EnvironmentIdPair>(&reg).unwrap();
        let prior=key.lookup(&maps).unwrap().is_some();
        let id=key.get_or_assign(&mut maps,||{assert_eq!(i,0);42}).unwrap();
        let pair=EnvironmentIdPair::from_parts(reg,id.into());
        let saved=to_string(&maps).unwrap();
        println!("{}|{}|{}|{}",pair.registered(),pair.model(),prior,saved);
        let alias = pair.model().to_string();
        let names = codex_environment_id::EnvironmentNames::Assigned([pair].into());
        println!("{}|{}|{}|{}", names.can_name(text), names.display(text).unwrap(),
                 names.resolve(&alias).unwrap(), names.resolve(text).is_none());
        maps=from_str(&saved).unwrap();
    }
    for raw in @KEYS@ {
        let mut v:Value=from_str(raw).unwrap();
        v.sort_all_objects();
        println!("{v}");
    }
}
"""
probe = r"""
namespace probe
fn line(s: str) needs { std.sys.Stdio } fails { std.sys.IoError } {
    std.sys.Stdio.write_out(s)?
    std.sys.Stdio.write_out("\n")?
}
pub fn main() needs { std.sys.Stdio, std.Log } fails { std.sys.IoError, std.json.Bad, ids.RestoreError } {
    let seeds: Vec<u64> = [0,42,0x123456789abcdef0,std.u64.MAX]
    let positions: Vec<u64> = @ORDINALS@
    for seed in seeds {
        for salt in ["env","environment","猫","context-window"] {
            let g = ids.ModelFacingIdGenerator.new(seed, salt)
            line(std.json.encode(g.snapshot()))?
            for _ in 0..1002 {
                let id = g.fetch_next()
                line("$id|${id.salt()}|${id.ordinal()}|${id.digits()}|${std.json.encode(id)}")?
            }
            for n in positions {
                let state = ids.ModelFacingIdGeneratorState.new(1, seed, salt, n)
                let raw = std.json.encode(state)
                let gen = ids.ModelFacingIdGenerator.restore(std.json.decode<ids.ModelFacingIdGeneratorState>(raw)?)?
                let id = gen.fetch_next()
                if state.id_at(n)? != id { fail std.sys.io(.Invalid, "id_at") }
                let alias = ids.ModelEnvironmentId.from_id(id)
                line("$id|$alias|${std.json.encode(alias)}|${gen.next_ordinal()}|${std.json.encode(gen.snapshot())}")?
            }
        }
    }
    for name in @NAMES@ {
        match ids.ModelEnvironmentId.from_str(name) {
            .Ok(v) => line("ok $v")?,
            .Err(e) => line("err $e")?,
        }
    }
    for v in [0u32,2u32,1u32] {
        let salt = if v == 0 { "env" } else { "" }
        let state = ids.ModelFacingIdGeneratorState.new(v, 0, salt, 0)
        state.id_at(0) catch { e => { line("$e")?; continue } }
        fail std.sys.io(.Invalid, "bad snapshot accepted")
    }
    let maps = Vec.new<ids.ModelIdMap>()
    for text in ["remote","local","remote","猫","a\"b","local"] {
        let reg = ids.RegisteredEnvironmentId.new(text)
        let key = ids.ModelIdKey.new(codex_environment_id.EnvironmentIdPair.prefix(), reg)?
        let prior = key.lookup(maps)? is .Some(_)
        let id = ids.ModelIdKey.get_or_assign(move key, mut maps, { => 42 })?
        let pair = codex_environment_id.EnvironmentIdPair.from_parts(move reg, ids.ModelEnvironmentId.from_id(id))
        let saved = std.json.encode(maps)
        line("${pair.registered()}|${pair.model()}|$prior|$saved")?
        let alias = std.text.show(pair.model())
        let names = codex_environment_id.EnvironmentNames.Assigned([move pair])
        let shown = names.display(text) ?? ""
        let resolved = names.resolve(alias) ?? ""
        let hidden = names.resolve(text) is .None
        line("${names.can_name(text)}|$shown|$resolved|$hidden")?
        maps = std.json.decode<Vec<ids.ModelIdMap>>(saved)?
    }
    for raw in @KEYS@ {
        let key = ids.ModelIdKey.new("test", std.json.decode<std.json.Value>(raw)?)?
        line(key.key)?
    }
}
""".replace("ids.", "codex_utils_model_facing_id.")

ordinals = [0, 1, 1605, 2**64 - 2, 2**64 - 1]
for power in range(3, 19, 3):
    ordinals.extend([10**power + d for d in (-1, 0, 1)])
names = [
    "env000",
    "env0",
    "ENV731",
    "Env001000",
    "env000731",
    "env-01",
    "ENV+12",
    "env",
    "",
    "中文",
    "env猫",
    "env18446744073709551616",
    "env018446744073709551615",
]
keys = [
    '{"z":[{"q":true,"a":[null,1]}],"a":"v"}',
    '{"b":1,"a":2,"b":3}',
    "[18446744073709551615,1.20,-0,1e-6]",
    '{"猫":1,"A":2,"a":3}',
]
for marker, values in [("@ORDINALS@", ordinals), ("@NAMES@", names), ("@KEYS@", keys)]:
    literals = json.dumps(values, ensure_ascii=False)
    rust = rust.replace(marker, literals)
    probe = probe.replace(marker, literals)

with tempfile.TemporaryDirectory() as tmp:
    wd = Path(tmp)
    (wd / "src").mkdir()
    (wd / "src/main.rs").write_text(rust)
    (wd / "Cargo.toml").write_text(f"""
[package]
name="model-id-oracle"
version="0.0.0"
edition="2024"
[dependencies]
codex-utils-model-facing-id={{path={json.dumps(str(root / "utils/model-facing-id"))}}}
codex-environment-id={{path={json.dumps(str(root / "environment-id"))}}}
serde_json="1"
""")
    (wd / "package.blood").write_text('Package { name:"probe", entry:"probe.main" }\n')
    (wd / "main.blood").write_text(probe)
    for u in units:
        (wd / (u["namespace"] + ".blood")).write_text(u["source"])
    subprocess.run([blood, "build", "-o", "probe"], cwd=wd, check=True)
    actual = subprocess.check_output(["./probe"], cwd=wd, text=True).splitlines()
    expected = subprocess.check_output(
        [
            "cargo",
            "run",
            "--offline",
            "--quiet",
            "--target-dir",
            Path("target/model-id").resolve(),
        ],
        cwd=wd,
        text=True,
    ).splitlines()
    assert len(expected) == 16 * (1003 + len(ordinals)) + len(names) + 3 + 12 + len(keys)
    for i, (want, got) in enumerate(zip(expected, actual, strict=True)):
        if want != got:
            raise SystemExit(f"case {i}: expected {want!r}, got {got!r}")
    print(f"{len(actual)} model ID, state, environment and key checks matched Rust")
    if sys.argv[4:] == ["--tokens"]:
        import tiktoken

        encoding = tiktoken.get_encoding("o200k_base")
        aliases = [s.split("|", 1)[0] for s in actual[1:1003]]
        assert len(set(aliases)) == len(aliases)
        counts = [len(encoding.encode_ordinary(alias)) for alias in aliases]
        assert counts[:1000] == [2] * 1000
        assert counts[1000:] == [3, 3]
        print(
            f"{encoding.name}: first 1,000 env aliases use 2 tokens each, next two use 3"
        )
