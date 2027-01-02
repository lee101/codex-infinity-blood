use codex_v8_poc::*;

fn json_str(s: &str) -> String {
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn run(op: &str) -> String {
    match op {
        "bazel_target" => json_str(bazel_target()),
        "embedded_v8_version" => json_str(embedded_v8_version()),
        "linked_v8_has_sandbox" => linked_v8_has_sandbox().to_string(),
        "all" => format!(
            "[{},{},{}]",
            json_str(bazel_target()),
            json_str(embedded_v8_version()),
            linked_v8_has_sandbox()
        ),
        _ => panic!("unknown operation {op}"),
    }
}

fn main() {
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, _data) = line.split_once(' ').unwrap();
        println!("{}", run(op));
    }
}
