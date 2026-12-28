"""Check text extraction and expected media assertion failures outside the main suite."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from rust_oracle import compile_oracle

root = Path(sys.argv[1]).resolve()
compiler = sys.argv[2]
blood = shutil.which(sys.argv[3] if len(sys.argv) > 3 else "blood")
if not blood:
    raise SystemExit("Blood compiler not found")

source = """
use codex_protocol::models::{input_text, ContentItem, ImageReference, AudioReference};
use codex_protocol_test_support::ContentItemTestExt;
fn main() {
    let item = match std::env::args().nth(1).unwrap().as_str() {
        "input" => input_text("猫"),
        "output" => ContentItem::OutputText {
            text: "".into(), annotations: Some(vec![]), logprobs: None
        },
        "image" => ContentItem::InputImage {
            image: ImageReference::File { file_id: "private".into() }, detail: None
        },
        "audio" => ContentItem::InputAudio {
            audio: AudioReference::File { file_id: "private".into() }
        },
        _ => unreachable!(),
    };
    print!("{}", item.expect_text());
}
"""
items = {
    "input": '.InputText { text:"猫" }',
    "output": '.OutputText { text:"", annotations:.Some([]), logprobs:.None }',
    "image": '.InputImage { image:.File { file_id:"private" }, detail:.None }',
    "audio": '.InputAudio { audio:.File { file_id:"private" } }',
}
with tempfile.TemporaryDirectory() as tmp:
    stage = Path(tmp)
    src, oracle = stage / "oracle.rs", stage / "oracle"
    src.write_text(source)
    compile_oracle(root, ["codex-protocol", "codex-protocol-test-support"], src, oracle)
    graph = json.loads(subprocess.check_output(
        [compiler, "libraries", root, "codex-protocol-test-support"]
    ))
    assert [unit["namespace"] for unit in graph] == [
        "codex_utils_string", "codex_context_fragments", "codex_protocol_test_support"
    ]
    assert graph[-1]["dependencies"] == ["codex_context_fragments"]
    for unit in graph:
        folder = Path("crates", unit["namespace"])
        assert (folder / "lib.blood").read_text() == unit["source"]
        (stage / folder).mkdir(parents=True)
        for file in ("package.blood", "lib.blood"):
            shutil.copyfile(folder / file, stage / folder / file)
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    (stage / "package.blood").write_text(
        'Package { name:"consumer", deps:['
        'Dep { name:"codex_context_fragments", caps:[] },'
        'Dep { name:"codex_protocol_test_support", caps:[] }] }\n'
    )
    tests = ["namespace consumer"]
    for name, item in items.items():
        ref = subprocess.run([oracle, name], text=True, capture_output=True, timeout=5)
        if name in ("image", "audio"):
            assert ref.returncode > 0 and "expected text content" in ref.stderr
        else:
            ref.check_returncode()
        expected = json.dumps(ref.stdout, ensure_ascii=False)
        tests.append(f'''test "extract_{name}" {{
    let item: codex_context_fragments.ContentItem = {item}
    let value = codex_protocol_test_support.ContentItemTestExt.expect_text(move item)
    assert value == {expected}
}}''')
    (stage / "consumer_tests.blood").write_text("\n".join(tests) + "\n")
    for name in items:
        result = subprocess.run(
            [blood, "test", "-k", f"extract_{name}", "--engine", "native"],
            cwd=stage, capture_output=True, text=True, timeout=90,
        )
        log = result.stdout + result.stderr
        if name in ("image", "audio"):
            assert result.returncode > 0 and "expected text content" in log, log
            assert "failed=1" in log and "private" not in log, log
        else:
            assert result.returncode == 0 and "passed=1" in log, log
    print("Rust/Blood content assertions matched for input, output, image and audio")
