"""Check one-file patches against Codex's streaming parser and replacement engine."""

import itertools
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(sys.argv[1]) / "apply-patch/src"
binary = Path(sys.argv[2]).resolve()
parser = (root / "parser.rs").read_text()
# Omit URI resolution and derive-only error formatting for this std-only probe.
decls = parser[
    parser.index("pub(crate) const BEGIN_PATCH_MARKER") : parser.index("impl Hunk {")
]
decls = decls.replace("PartialEq, Error, Clone", "PartialEq, Clone")
decls = "\n".join(line for line in decls.splitlines() if "#[error(" not in line)
decls += parser[
    parser.index(
        "#[derive(Debug, Default, PartialEq, Clone)]\npub struct UpdateFileChunk"
    ) : parser.index("pub fn parse_patch(")
]
engine = (root / "file_update.rs").read_text()
engine = engine[
    engine.index("fn compute_replacements(") : engine.index(
        "/// Intended result of a file update"
    )
]
code = "mod parser { use std::path::PathBuf;\n" + decls + "\n}\n"
for module in ["streaming_parser", "text_file", "seek_sequence"]:
    code += "mod " + module + " {\n" + (root / (module + ".rs")).read_text() + "\n}\n"
code += (
    """
use parser::{UpdateFileChunk,Hunk};
use text_file::{SourceFile,Replacement};
enum ApplyPatchError { ComputeReplacements(String) }
"""
    + engine
    + """
fn main() {
    let mut parser = streaming_parser::StreamingPatchParser::default();
    let mut args = std::env::args().skip(1);
    let mut file = SourceFile::parse(&args.next().unwrap());
    let patch = args.next().unwrap();
    if parser.push_delta(&patch).is_err() { std::process::exit(1); }
    let Ok(hunks) = parser.finish() else { std::process::exit(1); };
    let [Hunk::UpdateFile {chunks, ..}] = &hunks[..] else { std::process::exit(1); };
    let Ok(changes) = compute_replacements(&file.line_texts(), "example", chunks)
        else { std::process::exit(1); };
    file.apply_replacements(&changes);
    print!("{}", file.into_contents());
}
"""
)
with tempfile.TemporaryDirectory() as temp:
    reference = Path(temp) / "ref"
    subprocess.run(
        ["rustc", "--edition=2024", "-Awarnings", "-", "-o", reference],
        input=code,
        text=True,
        check=True,
    )
    bodies = [
        "+first\n@@\n-a\n+A",
        "+first\n@@\n a\n+second",
        "+first\n@@\n+second",
        "@@ a\n+last\n@@\n-b\n+B",
        "-a\n-\n+A\n+",
        " a\n \n+x",
        " a\n-b\n+猫",
        "-a\n+A\n*** End of File",
        "-missing",
        "@@",
        "+猫\n@@\n-missing",
        " a\n+猫\n@@\n+tail",
    ]
    sources = ["", "a", "a\n", "a\r\nb", "a\rb\na", "a\n\nb\n", " a \nb\r\n"]
    for source, body in itertools.product(sources, bodies):
        patch = f"*** Begin Patch\n*** Update File: example\n{body}\n*** End Patch"
        rust = subprocess.run(
            [reference, source, patch], check=False, capture_output=True, timeout=10
        )
        cib = subprocess.run(
            [binary, "patch-preview", patch],
            input=source.encode(),
            check=False,
            capture_output=True,
            timeout=10,
        )
        if rust.returncode not in (0, 1) or (rust.returncode, rust.stdout) != (
            cib.returncode,
            cib.stdout,
        ):
            raise SystemExit(f"Mismatch {source!r} {body!r}: {rust!r} vs {cib!r}")
    print(f"{len(sources) * len(bodies)} Rust/Blood patch previews matched")
