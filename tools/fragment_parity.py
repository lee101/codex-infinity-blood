"""Compare native fragment rendering against a trusted Codex workspace."""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from rust_oracle import compile_oracle

root, cli = (Path(arg).resolve() for arg in sys.argv[1:3])
blood = shutil.which(sys.argv[3] if len(sys.argv) > 3 else "blood")
if not blood:
    raise SystemExit("Blood compiler not found")
source = """
use codex_context_fragments::{AnsweredQuestion, ContextualUserFragment, RecapPrompt, SideConversationPolicy};
use std::io::BufRead;
use codex_context_fragments::{AnnotatedContent, message_from_parts, replace_unavailable_message_images, truncate_annotated_text};
use codex_protocol::models::{ContentItem, ContentItemKind, ContentItemMetadata, ContentItemProvenance, ImageDetail, ImageReference, AudioReference};

fn main() {
    for line in std::io::stdin().lock().lines() {
        let (args, input): (Vec<String>, String) = serde_json::from_str(&line.unwrap()).unwrap();
        let value = match args[0].as_str() {
            "parts" => {
                let budget = args[1].parse::<usize>().unwrap();
                let parts = truncate_annotated_text(vec![
                    AnnotatedContent::text(&args[2], ContentItemKind("first".into()),
                        ContentItemMetadata { provenance: ContentItemProvenance::User }),
                    AnnotatedContent::new(ContentItem::InputImage {
                        image: ImageReference::File { file_id: "pic".into() },
                        detail: Some(ImageDetail::Low) }, ContentItemKind("img".into())),
                    AnnotatedContent::new(ContentItem::InputAudio {
                        audio: AudioReference::Inline { audio_url: "clip".into() } }, ContentItemKind("audio".into())),
                    AnnotatedContent::new(ContentItem::OutputText {
                        text: input, annotations: Some(vec![]), logprobs: Some(vec![serde_json::Value::Null])
                    }, ContentItemKind("last".into())),
                ], budget);
                let mut item = message_from_parts("assistant", parts);
                replace_unavailable_message_images(&mut item, |_| budget % 2 == 1);
                serde_json::json!(item)
            }
            "quote" => serde_json::json!(AnsweredQuestion::quoted_question(&input)),
            "answer" => serde_json::json!(ContextualUserFragment::into(
                AnsweredQuestion::new(&args[1], &args[2], &input))),
            "recap" => serde_json::json!(ContextualUserFragment::into(RecapPrompt::new(&input))),
            "side" => {
                let policy = if args[1] == "attached" { SideConversationPolicy::Attached }
                             else { SideConversationPolicy::Temporary };
                serde_json::json!(policy.fork_items())
            }
            _ => unreachable!(),
        };
        println!("{}",value);
    }
}
"""


def fixtures():
    for text in ["", "\n", "a\n\nb\n", "a\r\n\r\nb\r", "$skill @plugin", "/foo", "猫🙂"]:
        yield ["quote"], text
    for mode in ["attached", "temporary"]:
        yield ["side", mode], ""
    for history in ["", "User: Fix it\nAssistant: Done", "a" * 40000, "進捗🦀" * 10000]:
        yield ["recap"], history
    for key in ["", "$q@id", "🙂" * 128, "x" * 513]:
        for question in ["", "Do $a or @b?", "a\r\nb", "x" * 511 + "猫", "é" * 257]:
            for answer in ["/command", '$answer @plugin\n"answer" 🦀']:
                yield ["answer", key, question], answer


with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp) / "oracle"
    src = exe.with_suffix(".rs")
    src.write_text(source)
    compile_oracle(root, ["codex-protocol", "codex-context-fragments"], src, exe)
    rows = list(fixtures())
    data = "".join(json.dumps(row) + "\n" for row in rows).encode()
    expected = subprocess.check_output([exe], input=data, timeout=30)
    for (args, text), line in zip(rows, expected.splitlines(), strict=True):
        raw = subprocess.check_output(
            [cli, "context-fragment", *args], input=text.encode(), timeout=10
        )
        actual = raw.decode().removesuffix("\n") if args[0] == "quote" else json.loads(raw)
        if actual != json.loads(line):
            raise SystemExit(f"Mismatch for {args!r}: {raw[:360]!r} vs {line[:360]!r}")
    print(f"Matched {len(rows)} Rust context fragments")

    stage = Path(tmp) / "probe"
    stage.mkdir()
    for name in ["codex_context_fragments", "codex_utils_string"]:
        folder = Path("crates", name)
        shutil.copytree(folder, stage / folder)
    shutil.copyfile("workspace.blood", stage / "workspace.blood")
    shutil.copyfile("tools/fragment_consumer.blood.in", stage / "main.blood")
    (stage / "package.blood").write_text(
        'Package { name: "consumer", entry: "consumer.main", '
        'deps: [Dep { name: "codex_context_fragments", caps: [] }] }\n'
    )
    subprocess.run([blood, "build", "-o", "consumer"], cwd=stage, check=True)
    samples = ["", "a", "é", "猫", "🙂", "abcd", "猫🙂xyz"]
    rows = [(["parts", str(n), a], b) for a in samples for b in samples for n in range(6)]
    data = "".join(json.dumps(row) + "\n" for row in rows).encode()
    expected = subprocess.check_output([exe], input=data, timeout=30)
    actual = subprocess.check_output([stage / "consumer"], timeout=30)
    for case, lhs, rhs in zip(rows, expected.splitlines(), actual.splitlines(), strict=True):
        if json.loads(lhs) != json.loads(rhs):
            raise SystemExit(f"Annotated message mismatch for {case}: {lhs!r} vs {rhs!r}")
    print(f"Matched {len(rows)} mixed-media edits against Rust")
