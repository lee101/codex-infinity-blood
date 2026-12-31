"""Compare prompt-image policies with the unmodified offline Rust crate."""

import base64
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from libraries import stage_image_lock

RUST = r"""
use base64::{engine::general_purpose::STANDARD, Engine};
use codex_utils_image::*;
use image::{DynamicImage, ImageEncoder, ImageFormat, Rgb, RgbImage};
use std::io::{BufRead, Cursor};

fn dims(value: Option<[u32; 2]>) -> String {
    value.map_or_else(|| "-".into(), |[w,h]| format!("{w}x{h}"))
}

fn fixture(url: &str, mode: PromptImageMode, label: &str, valid: bool) {
    let payload = url.split_once(',').map_or("", |(_,s)| s);
    let raw = STANDARD.decode(payload).unwrap_or_default();
    let header = dims(image_dimensions(&raw));
    let encoded = dims(encoded_dimensions(payload));
    for decoder in [PromptImageDecoder::Legacy, PromptImageDecoder::Sanitizer] {
        let result = load_data_url_for_prompt_uncached(url, mode, decoder);
        assert_eq!(result.is_ok(), valid, "{label} {decoder:?}");
        for _ in 0..2 {
            let hit = load_data_url_for_prompt(url, mode, decoder);
            assert_eq!(result.is_ok(), hit.is_ok());
            if let (Ok(a), Ok(b)) = (&result, hit) {
                assert_eq!(a.bytes, b.bytes);
                assert_eq!(a.mime, b.mime);
                assert_eq!((a.width,a.height), (b.width,b.height));
            }
        }
        print!("{url}\t{label}\t{decoder:?}\t{header}\t{encoded}\t");
        match result {
            Err(ImageProcessingError::InvalidDataUrl { .. }) => println!("invalid URL"),
            Err(ImageProcessingError::UnsupportedImageFormat { .. }) => println!("unsupported"),
            Err(ImageProcessingError::Decode { .. }) => println!("decode"),
            Err(other) => panic!("unexpected rejection: {other}"),
            Ok(img) => println!("{} {}x{} {}x{}\t{}", img.mime, img.source_width,
                img.source_height, img.width, img.height, STANDARD.encode(&*img.bytes)),
        }
    }
}

fn fixtures() {
    use PromptImageMode::*;
    // Smooth nonuniform pixels expose lost channels, blank outputs and orientation errors.
    for format in [ImageFormat::Png, ImageFormat::Jpeg, ImageFormat::Gif, ImageFormat::WebP] {
        for (w,h) in [(97,65), (2053,9)] {
            let pixels = RgbImage::from_fn(w,h, |x,y| Rgb([
                (20 + x * 190 / w) as u8, (30 + y * 180 / h) as u8, 89
            ]));
            let mut out = Cursor::new(Vec::new());
            let image = DynamicImage::ImageRgb8(pixels);
            image.write_to(&mut out, format).unwrap();
            let url = data_url_from_bytes(format.to_mime_type(), out.get_ref());
            fixture(&url, Original, "original", true);
            fixture(&url, ResizeToFit, "fit", true);
            if w == 97 {
                for (limit,patches) in [(48,100), (1024,4), (128,12)] {
                    let mode = ResizeWithLimits(PromptImageResizeLimits {
                        max_dimension: limit, max_patches: patches
                    });
                    fixture(&url, mode, &format!("{limit}:{patches}"), true);
                }
                let payload = url.split_once(',').unwrap().1;
                fixture(&format!("DATA:application/octet-stream;BASE64,{payload}"), Original, "original", true);
                if format == ImageFormat::Jpeg {
                    // Little-endian TIFF IFD0 with orientation 6 (rotate 90 degrees).
                    let exif = vec![73,73,42,0,8,0,0,0,1,0,18,1,3,0,1,0,0,0,6,0,0,0,0,0,0,0];
                    let mut bytes = Vec::new();
                    let mut encoder = image::codecs::jpeg::JpegEncoder::new(&mut bytes);
                    encoder.set_exif_metadata(exif).unwrap();
                    encoder.encode_image(&image).unwrap();
                    assert_eq!(image_dimensions(&bytes), Some([65,97]));
                    let tagged = data_url_from_bytes("image/jpeg", &bytes);
                    fixture(&tagged, Original, "original", true);
                    fixture(&tagged, ResizeWithLimits(PromptImageResizeLimits {
                        max_dimension: 48, max_patches: 100
                    }), "48:100", true);
                }
            }
        }
    }
    for url in ["", "missing-prefix", "data:image/png;base64", "data:image/png,AA==",
        "data:image/png;base64,", "data:image/png;base64,***", "data:image/png;base64,YQ",
        "data:image/png;base64,aGVsbG8=", "data:image/svg+xml;base64,PHN2Zy8+",
        "data:image/png;base64,iVBORw0KGgo=", "data:image/gif;base64,R0lGODlh"] {
        fixture(url, Original, "original", false);
    }
}

// Decode both outputs with the same independent reader. Lossy JPEG and different
// resampling kernels need not agree byte-for-byte on this gentle gradient.
fn verify() {
    for (index,line) in std::io::stdin().lock().lines().enumerate() {
        let line = line.unwrap();
        let mut fields = line.split('\t');
        let mime = fields.next().unwrap();
        let decode = |s: &str| {
            let data = STANDARD.decode(s).unwrap();
            assert_eq!(image::guess_format(&data).unwrap().to_mime_type(), mime);
            let pixels = image::load_from_memory(&data).unwrap().into_rgba8();
            (pixels, image_dimensions(&data))
        };
        let (a,display_a) = decode(fields.next().unwrap());
        let (b,display_b) = decode(fields.next().unwrap());
        assert_eq!(display_a, display_b, "display dimensions at output {index}");
        assert_eq!(a.dimensions(), b.dimensions());
        let error: u64 = a.as_raw().iter().zip(b.as_raw()).map(|(x,y)| x.abs_diff(*y) as u64).sum();
        let mean = error as f64 / a.as_raw().len() as f64;
        assert!(mean <= 4.0, "output {index} ({mime}): mean channel error {mean}");
    }
}

fn main() {
    if std::env::args().nth(1).as_deref() == Some("verify") { verify() } else { fixtures() }
}
"""

BLOOD = r"""
namespace probe

priv fn dims(value: Option<[u32;2]>) -> str {
    if value is .Some(pair) { return "${pair[0]}x${pair[1]}" }
    "-"
}

priv fn describe(img: codex_utils_image.EncodedImage) -> str {
    let bytes = std.enc.base64_str(img.bytes,.Standard)
    "${img.mime} ${img.source_width}x${img.source_height} ${img.width}x${img.height}\t$bytes"
}

priv fn rejection(err: codex_utils_image.ImageProcessingError) -> str {
    match err {
        .InvalidDataUrl { .. } => "invalid URL",
        .UnsupportedImageFormat { .. } => "unsupported",
        .Decode { .. } => "decode",
        _ => "unexpected error",
    }
}

pub fn main() fails { std.sys.IoError, std.Malformed, std.json.Bad } {
    provide { std.sys.Host } {
        let cache = codex_utils_image.ImageCache.new()
        defer codex_utils_image.ImageCache.close(move cache)
        let text = std.sys.Stdio.read_all_bytes(16777216)?.to_str()?
        let rows = std.json.decode<Vec<Vec<str>>>(text)?
        for row in rows {
            let mode: codex_utils_image.PromptImageMode = .Original
            if row[1] == "fit" { mode = .ResizeToFit }
            if row[1].contains(":") {
                let limits = row[1].split(":")
                let dim = std.num.parse_u64(limits[0]) catch { _ => { return } }
                let patches = std.num.parse_u64(limits[1]) catch { _ => { return } }
                mode = .ResizeWithLimits(codex_utils_image.PromptImageResizeLimits {
                    max_dimension:dim.to_u32(), max_patches:patches
                })
            }
            let decoder: codex_utils_image.PromptImageDecoder = .Legacy
            if row[2] == "Sanitizer" { decoder = .Sanitizer }
            let raw = std.enc.base64_decode_vec_with(row[3],.Standard,.Strict) catch { _ => { [] } }
            let header = dims(codex_utils_image.image_dimensions(raw))
            let encoded = dims(codex_utils_image.encoded_dimensions(row[3]))
            let result = try codex_utils_image.load_data_url_for_prompt_uncached(row[0],mode,decoder)
            let expected = match result { .Ok(img) => describe(img), .Err(err) => rejection(err) }
            for _ in 0..2u64 {
                let hit = try codex_utils_image.load_data_url_for_prompt(mut cache,row[0],mode,decoder)
                let actual = match hit { .Ok(img) => describe(img), .Err(err) => rejection(err) }
                if expected != actual { std.sys.Stdio.write_out("cache mismatch\n")? }
            }
            std.sys.Stdio.write_out("$header\t$encoded\t$expected\n")?
        }
    }
}
"""


def oracle(stage, root):
    (stage / "src").mkdir()
    (stage / "src/main.rs").write_text(RUST)
    shutil.copyfile(root / "Cargo.lock", stage / "Cargo.lock")
    (stage / "Cargo.toml").write_text(f"""[package]
name="image-oracle"
edition="2024"
version="0.1.0"
[dependencies]
codex-utils-image={{path={json.dumps(str(root / "utils/image"))}}}
image={{version="=0.25.9",default-features=false,features=["jpeg","png","gif","webp"]}}
base64="0.22"
""")
    subprocess.run(
        ["cargo", "build", "--offline", "--quiet", "--target-dir", "target"],
        cwd=stage,
        check=True,
    )
    return stage / "target/debug/image-oracle"


def consumer(stage, blood):
    for name in ("codex_utils_image", "codex_utils_cache"):
        folder = Path("crates", name)
        shutil.copytree(
            folder, stage / folder, ignore=shutil.ignore_patterns("*tests.blood")
        )
    (stage / "workspace.blood").write_text('Workspace { members: [".", "crates/*"] }\n')
    stage_image_lock(stage)
    (stage / "package.blood").write_text(
        'Package { name: "probe", entry: "probe.main", '
        'deps: [Dep { name: "codex_utils_image", caps: [] }] }\n'
    )
    (stage / "main.blood").write_text(BLOOD)
    subprocess.run([blood, "build", "-o", "probe"], cwd=stage, check=True)
    return stage / "probe"


def compare(reference, candidate):
    rows = subprocess.check_output([reference], text=True, timeout=60).splitlines()
    requests, expected = [], []
    for row in rows:
        url, mode, decoder, outcome = row.split("\t", 3)
        requests.append([url, mode, decoder, url.partition(",")[2]])
        expected.append(outcome.split("\t"))
    results = subprocess.check_output(
        [candidate], input=json.dumps(requests), text=True, timeout=60
    ).splitlines()
    checks = []
    preserved = 0
    for i, (case, rust, line) in enumerate(
        zip(requests, expected, results, strict=True)
    ):
        blood = line.split("\t")
        label = f"case {i} ({case[0][:20]}, {case[1]}, {case[2]})"
        if rust[:3] != blood[:3] or len(rust) != len(blood):
            raise SystemExit(f"{label}: Rust {rust[:3]}, Blood {blood[:3]}")
        if len(rust) == 3:
            continue
        if case[2] == "Legacy" and rust[3] == case[3]:
            if base64.b64decode(blood[3], validate=True) != base64.b64decode(case[3]):
                raise SystemExit(f"{label}: did not preserve source")
            preserved += 1
        checks.append("\t".join([rust[2].split()[0], rust[3], blood[3]]))
    subprocess.run(
        [reference, "verify"],
        input="\n".join(checks) + "\n",
        text=True,
        check=True,
        timeout=60,
    )
    print(
        f"Matched {len(rows)} Rust image cases: {len(checks)} decoded, "
        f"{preserved} passthrough, {len(rows) - len(checks)} rejected; cache replay checked"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve()
        reference = oracle(stage, Path(sys.argv[1]).resolve())
        compare(reference, consumer(stage, sys.argv[2]))
