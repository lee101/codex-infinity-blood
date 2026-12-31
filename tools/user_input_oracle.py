"""Compare captured and snapshotted user messages with the pinned Rust crate."""

import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import stage_image_lock

BLOOD = r"""
namespace probe

priv fn field(row: std.json.Value, key: str) -> str {
    let v = row.get(key) catch { _ => { return "" } }
    if v.as_str() is .Some(s) { return s }
    ""
}

priv fn input(row: std.json.Value) -> codex_user_input.UserInput {
    let path = field(row,"path")
    let name = field(row,"name")
    let detail: Option<str> = .None
    if field(row,"detail") != "" { detail = .Some(field(row,"detail")) }
    let kind = field(row,"type")
    if kind == "local_image" { return .LocalImage { path:path,detail:detail } }
    if kind == "local_audio" { return .LocalAudio(path) }
    if kind == "skill" { return .Skill { name:name,path:path } }
    if kind == "mention" { return .Mention { name:name,path:path } }
    if kind == "text" { return .Text { text:field(row,"text"),text_elements:[] } }
    let media: codex_user_input.Reference = .File(field(row,"file_id"))
    if field(row,"image_url") != "" { media = .Inline(field(row,"image_url")) }
    if field(row,"audio_url") != "" { media = .Inline(field(row,"audio_url")) }
    if kind == "image" { return .Image { image:media,detail:detail } }
    .Audio(media)
}

pub fn main() fails { std.sys.IoError, std.Malformed, std.json.Bad } {
    provide { std.sys.Host } {
        let text = std.sys.Stdio.read_all_bytes(65536)?.to_str()?
        let rows = std.json.decode<Vec<std.json.Value>>(text)?
        let captured: Vec<codex_user_input.ResolvedUserInput> = []
        let snapshots: Vec<codex_user_input.UserInput> = []
        let errors: Vec<Option<str>> = []
        for row in rows {
            let item = input(row)
            captured.push(codex_user_input.from_client(item))
            let error: Option<str> = .None
            codex_user_input.snapshot_local_user_input(mut item) catch { e => { error = .Some(e.message) } }
            errors.push(error)
            snapshots.push(item)
        }
        let status = std.json.encode(errors)
        std.sys.Stdio.write_out("$status\n")?
        std.sys.Fs.remove("one #.png")?
        std.sys.Fs.remove("voice.WaV")?
        let processed = codex_user_input.render_json(captured,.Process)
        let deferred = codex_user_input.render_json(captured,.Defer)
        std.sys.Stdio.write_out("$processed\n$deferred\n")?
        let resolved: Vec<codex_user_input.ResolvedUserInput> = []
        for item in snapshots { resolved.push(codex_user_input.from_client(item)) }
        let result = codex_user_input.render_json(resolved,.Process)
        std.sys.Stdio.write_out("$result\n")?
    }
}
"""


def compile_oracle(stage, root):
    project = stage / "rust"
    target = Path(os.environ.get("CARGO_TARGET_DIR", project / "target")).resolve()
    (project / "src").mkdir(parents=True)
    shutil.copyfile(root / "Cargo.lock", project / "Cargo.lock")
    shutil.copyfile(Path(__file__).with_suffix(".rs"), project / "src/main.rs")
    (project / "Cargo.toml").write_text(f"""[package]
name="user-input-oracle"
version="0.1.0"
edition="2024"
[dependencies]
codex-user-input={{path={json.dumps(str(root / "user-input"))}}}
codex-protocol={{path={json.dumps(str(root / "protocol"))}}}
serde_json="1"
[profile.dev]
debug=0
""")
    subprocess.run(
        ["cargo", "build", "--offline", "--quiet", "--target-dir", target],
        cwd=project,
        check=True,
        timeout=600,
    )
    return target / "debug/user-input-oracle"


def consumer(stage, blood):
    for name in (
        "codex_user_input",
        "codex_utils_image",
        "codex_utils_cache",
        "codex_utils_path_uri",
        "codex_utils_absolute_path",
        "codex_utils_model_facing_id",
    ):
        folder = Path("crates", name)
        shutil.copytree(
            folder, stage / folder, ignore=shutil.ignore_patterns("*tests.blood")
        )
    (stage / "workspace.blood").write_text('Workspace { members: [".", "crates/*"] }\n')
    stage_image_lock(stage)
    (stage / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main", '
        'deps: [Dep { name: "codex_user_input", caps: [] }] }\n'
    )
    (stage / "main.blood").write_text(BLOOD)
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True, timeout=180)
    return stage / "probe"


def fixtures(stage):
    # Same 1x1 transparent PNG as user-input/src/message_tests.rs.
    (stage / "one #.png").write_bytes(
        base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAXpeqz8AAAAASUVORK5CYII="
        )
    )
    (stage / "bad.json").write_bytes(b"{}")
    (stage / "example.svg").write_bytes(
        b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'
    )
    for path, limit in (("huge.wav", 50 << 20), ("huge.png", 1 << 30)):
        with (stage / path).open("wb") as file:
            file.truncate(limit + 1)
    audio = ["voice.WaV", "a.MP3", "b.m4a", "c.webm", "d.Ogg"]
    for path in audio:
        (stage / path).write_bytes(b"\x00audio\xff")
    return [
        {"type": "text", "text": '<image>猫\n"literal"</image>'},
        {"type": "skill", "name": "review", "path": "SKILL.md"},
        {"type": "image", "image_url": "https://example.invalid/pic"},
        {"type": "audio", "file_id": "file-1"},
        {"type": "mention", "name": "docs", "path": "app://docs"},
        {"type": "local_image", "path": "missing.png"},
        {"type": "local_audio", "path": "unsupported.aac"},
        {"type": "local_image", "path": "one #.png", "detail": "original"},
        *({"type": "local_audio", "path": path} for path in audio),
        {"type": "image", "file_id": "file-2", "detail": "low"},
        {"type": "audio", "audio_url": "data:audio/wav;base64,AA=="},
        {"type": "local_image", "path": "one #.png"},
        {"type": "local_audio", "path": "absent.wav"},
        {"type": "local_image", "path": "bad.json"},
        {"type": "local_image", "path": "example.svg"},
        {"type": "local_audio", "path": "huge.wav"},
        {"type": "local_image", "path": "huge.png"},
    ]


def run(stage, binary):
    rows = fixtures(stage)
    output = subprocess.check_output(
        [binary], input=json.dumps(rows), text=True, cwd=stage, timeout=60
    )
    return [json.loads(line) for line in output.splitlines()]


def compare(stage, root, blood):
    expected = run(stage, compile_oracle(stage, root))
    actual = run(stage, consumer(stage, blood))
    labels = ["snapshot status", "process", "defer", "snapshot message"]
    for label, want, got in zip(labels, expected, actual, strict=True):
        if want != got:
            raise AssertionError((label, want, got))
    print(
        f"Matched {len(expected[0])} Rust snapshot outcomes and 3 messages with attribution"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        compare(Path(tmp).resolve(), Path(sys.argv[1]).resolve(), sys.argv[2])
