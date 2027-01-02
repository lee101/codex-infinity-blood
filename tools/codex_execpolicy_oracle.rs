use codex_execpolicy::*;
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::fs;
use std::path::PathBuf;

fn parse_decision_str(raw: &str) -> Decision {
    match raw {
        "allow" => Decision::Allow,
        "prompt" => Decision::Prompt,
        "prompt-user" => Decision::PromptUser,
        "forbidden" => Decision::Forbidden,
        other => panic!("unknown decision {other}"),
    }
}

fn decision_wire(d: Decision) -> &'static str {
    match d {
        Decision::Allow => "allow",
        Decision::Prompt => "prompt",
        Decision::PromptUser => "prompt-user",
        Decision::Forbidden => "forbidden",
    }
}

fn push_indent(out: &mut String, depth: usize) {
    for _ in 0..depth {
        out.push_str("  ");
    }
}

fn format_str_vec(items: &[String], pretty: bool, depth: usize, out: &mut String) {
    if items.is_empty() {
        out.push_str("[]");
        return;
    }
    out.push('[');
    if pretty {
        out.push('\n');
    }
    for (i, item) in items.iter().enumerate() {
        if i > 0 {
            out.push(',');
            if pretty {
                out.push('\n');
            }
        }
        if pretty {
            push_indent(out, depth + 1);
        }
        out.push_str(&serde_json::to_string(item).unwrap());
    }
    if pretty {
        out.push('\n');
        push_indent(out, depth);
    }
    out.push(']');
}

fn format_rule_match(m: &RuleMatch, pretty: bool, depth: usize, out: &mut String) {
    let sep = if pretty { ": " } else { ":" };
    out.push('{');
    if pretty {
        out.push('\n');
        push_indent(out, depth + 1);
    }
    match m {
        RuleMatch::PrefixRuleMatch {
            matched_prefix,
            decision,
            resolved_program,
            justification,
        } => {
            out.push_str("\"prefixRuleMatch\"");
            out.push_str(sep);
            out.push('{');
            if pretty {
                out.push('\n');
                push_indent(out, depth + 2);
            }
            out.push_str("\"matchedPrefix\"");
            out.push_str(sep);
            format_str_vec(matched_prefix, pretty, depth + 2, out);
            out.push(',');
            if pretty {
                out.push('\n');
                push_indent(out, depth + 2);
            }
            out.push_str("\"decision\"");
            out.push_str(sep);
            out.push_str(&serde_json::to_string(decision_wire(*decision)).unwrap());
            if let Some(p) = resolved_program {
                out.push(',');
                if pretty {
                    out.push('\n');
                    push_indent(out, depth + 2);
                }
                out.push_str("\"resolvedProgram\"");
                out.push_str(sep);
                out.push_str(
                    &serde_json::to_string(&p.as_path().to_string_lossy().into_owned()).unwrap(),
                );
            }
            if let Some(j) = justification {
                out.push(',');
                if pretty {
                    out.push('\n');
                    push_indent(out, depth + 2);
                }
                out.push_str("\"justification\"");
                out.push_str(sep);
                out.push_str(&serde_json::to_string(j).unwrap());
            }
            if pretty {
                out.push('\n');
                push_indent(out, depth + 1);
            }
            out.push('}');
        }
        RuleMatch::HeuristicsRuleMatch { command, decision } => {
            out.push_str("\"heuristicsRuleMatch\"");
            out.push_str(sep);
            out.push('{');
            if pretty {
                out.push('\n');
                push_indent(out, depth + 2);
            }
            out.push_str("\"command\"");
            out.push_str(sep);
            format_str_vec(command, pretty, depth + 2, out);
            out.push(',');
            if pretty {
                out.push('\n');
                push_indent(out, depth + 2);
            }
            out.push_str("\"decision\"");
            out.push_str(sep);
            out.push_str(&serde_json::to_string(decision_wire(*decision)).unwrap());
            if pretty {
                out.push('\n');
                push_indent(out, depth + 1);
            }
            out.push('}');
        }
    }
    if pretty {
        out.push('\n');
        push_indent(out, depth);
    }
    out.push('}');
}

fn format_rule_matches(matched_rules: &[RuleMatch], pretty: bool, depth: usize, out: &mut String) {
    if matched_rules.is_empty() {
        out.push_str("[]");
        return;
    }
    out.push('[');
    if pretty {
        out.push('\n');
    }
    for (i, m) in matched_rules.iter().enumerate() {
        if i > 0 {
            out.push(',');
            if pretty {
                out.push('\n');
            }
        }
        if pretty {
            push_indent(out, depth + 1);
        }
        format_rule_match(m, pretty, depth + 1, out);
    }
    if pretty {
        out.push('\n');
        push_indent(out, depth);
    }
    out.push(']');
}

fn eval_to_json(eval: &Evaluation) -> String {
    let mut out = String::new();
    out.push_str("{\"decision\":");
    out.push_str(&serde_json::to_string(decision_wire(eval.decision)).unwrap());
    out.push_str(",\"matchedRules\":");
    format_rule_matches(&eval.matched_rules, false, 0, &mut out);
    out.push('}');
    out
}

fn format_matches_json_ref(matched_rules: &[RuleMatch], pretty: bool) -> String {
    let sep = if pretty { ": " } else { ":" };
    let mut out = String::new();
    out.push('{');
    if pretty {
        out.push('\n');
        push_indent(&mut out, 1);
    }
    out.push_str("\"matchedRules\"");
    out.push_str(sep);
    format_rule_matches(matched_rules, pretty, 1, &mut out);
    if let Some(d) = matched_rules.iter().map(RuleMatch::decision).max() {
        out.push(',');
        if pretty {
            out.push('\n');
            push_indent(&mut out, 1);
        }
        out.push_str("\"decision\"");
        out.push_str(sep);
        out.push_str(&serde_json::to_string(decision_wire(d)).unwrap());
    }
    if pretty {
        out.push('\n');
    }
    out.push('}');
    out
}

fn parse_protocol_str(raw: &str) -> NetworkRuleProtocol {
    NetworkRuleProtocol::parse(raw).unwrap()
}

fn run(op: &str, data: &str, seq: usize) -> serde_json::Result<Value> {
    let home = PathBuf::from(std::env::var("HOME").unwrap_or_else(|_| "/tmp".into()));
    Ok(match op {
        "parse_check" => {
            let (files, cmd, resolve_host_executables, fallback, pretty): (
                Vec<(String, String)>,
                Vec<String>,
                bool,
                String,
                bool,
            ) = serde_json::from_str(data)?;
            let mut parser = PolicyParser::new();
            for (id, src) in &files {
                if let Err(err) = parser.parse(id, src) {
                    let kind = match &err {
                        Error::Starlark(_) => "starlark",
                        Error::Rule(_) => "rule",
                    };
                    let loc = err.location().map(|l| {
                        json!([l.path, l.range.start.line, l.range.start.column])
                    });
                    return Ok(json!(["err", kind, loc]));
                }
            }
            let policy = parser.build();
            let fb = parse_decision_str(&fallback);
            let opts = MatchOptions {
                resolve_host_executables,
            };
            let eval = policy.check_with_options(&cmd, &|_| fb, &opts);
            let hits = policy.matches_for_command_with_options(&cmd, None, &opts);
            let rendered = format_matches_json_ref(&hits, pretty);
            let allowed = policy.get_allowed_prefixes();
            let (net_allow, net_deny) = policy.compiled_network_domains();
            let mut hosts = BTreeMap::<String, Vec<String>>::new();
            for (k, v) in policy.host_executables() {
                hosts.insert(
                    k.clone(),
                    v.iter().map(|p| p.as_path().to_string_lossy().into_owned()).collect(),
                );
            }
            json!([
                "ok",
                eval_to_json(&eval),
                rendered,
                allowed,
                [net_allow, net_deny],
                hosts,
            ])
        }
        "parse_multi" => {
            let (src, commands, resolve_host_executables): (String, Vec<Vec<String>>, bool) =
                serde_json::from_str(data)?;
            let mut parser = PolicyParser::new();
            if parser.parse("multi.rules", &src).is_err() {
                return Ok(json!(["err"]));
            }
            let policy = parser.build();
            let eval = policy.check_multiple_with_options(
                &commands,
                &|_| Decision::Prompt,
                &MatchOptions {
                    resolve_host_executables,
                },
            );
            json!(["ok", eval_to_json(&eval)])
        }
        "amend_prefix" => {
            let (seed, prefixes): (Option<String>, Vec<Vec<String>>) = serde_json::from_str(data)?;
            let dir = home.join(format!("ep_rust_ap_{seq}"));
            let _ = fs::remove_dir_all(&dir);
            fs::create_dir_all(&dir).unwrap();
            let policy_path = dir.join("rules").join("default.rules");
            if let Some(text) = seed {
                fs::create_dir_all(policy_path.parent().unwrap()).unwrap();
                fs::write(&policy_path, text).unwrap();
            }
            for prefix in &prefixes {
                if let Err(err) = blocking_append_allow_prefix_rule(&policy_path, prefix) {
                    let _ = fs::remove_dir_all(&dir);
                    return Ok(json!(["err", err.to_string()]));
                }
            }
            let out = fs::read_to_string(&policy_path).unwrap();
            let _ = fs::remove_dir_all(&dir);
            json!(["ok", out])
        }
        "amend_network" => {
            let (seed, rules): (Option<String>, Vec<(String, String, String, Option<String>)>) =
                serde_json::from_str(data)?;
            let dir = home.join(format!("ep_rust_an_{seq}"));
            let _ = fs::remove_dir_all(&dir);
            fs::create_dir_all(&dir).unwrap();
            let policy_path = dir.join("rules").join("default.rules");
            if let Some(text) = seed {
                fs::create_dir_all(policy_path.parent().unwrap()).unwrap();
                fs::write(&policy_path, text).unwrap();
            }
            for (host, proto, dec, just) in &rules {
                let p = parse_protocol_str(proto);
                let d = parse_decision_str(dec);
                if let Err(err) = blocking_append_network_rule(
                    &policy_path,
                    host,
                    p,
                    d,
                    just.as_deref(),
                ) {
                    let _ = fs::remove_dir_all(&dir);
                    return Ok(json!(["err", err.to_string()]));
                }
            }
            let out = fs::read_to_string(&policy_path).unwrap();
            let _ = fs::remove_dir_all(&dir);
            json!(["ok", out])
        }
        "migrate" => {
            let (seed, banned, post_seed): (Option<String>, Vec<Vec<String>>, Option<String>) =
                serde_json::from_str(data)?;
            let dir = home.join(format!("ep_rust_mig_{seq}"));
            let _ = fs::remove_dir_all(&dir);
            fs::create_dir_all(&dir).unwrap();
            let policy_path = dir.join("rules").join("default.rules");
            if let Some(text) = seed {
                fs::create_dir_all(policy_path.parent().unwrap()).unwrap();
                fs::write(&policy_path, text).unwrap();
            }
            let banned_refs: Vec<Vec<&str>> = banned
                .iter()
                .map(|p| p.iter().map(String::as_str).collect())
                .collect();
            let banned_slices: Vec<&[&str]> = banned_refs.iter().map(Vec::as_slice).collect();
            let rt = tokio::runtime::Builder::new_current_thread()
                .enable_all()
                .build()
                .unwrap();
            rt.block_on(prefix_rule_migration(&dir, &policy_path, &banned_slices))
                .unwrap();
            let after_first = fs::read_to_string(&policy_path).ok();
            let marker = fs::read_to_string(dir.join(".sandbox_migration")).ok();
            let after_second = if let Some(post) = post_seed {
                fs::create_dir_all(policy_path.parent().unwrap()).unwrap();
                fs::write(&policy_path, post).unwrap();
                rt.block_on(prefix_rule_migration(&dir, &policy_path, &banned_slices))
                    .unwrap();
                fs::read_to_string(&policy_path).ok()
            } else {
                None
            };
            let _ = fs::remove_dir_all(&dir);
            json!([after_first, marker, after_second])
        }
        "requirements" => {
            let (managed_src, overlay_src, extra_prefix, extra_dec): (
                String,
                String,
                Option<Vec<String>>,
                Option<String>,
            ) = serde_json::from_str(data)?;
            let mut mp = PolicyParser::new();
            mp.parse("managed.rules", &managed_src).unwrap();
            let managed = mp.build();
            let req = RequirementsExecPolicy::new(managed.clone());
            let mut snapshot = if overlay_src.is_empty() {
                managed
            } else {
                let mut op = PolicyParser::new();
                op.parse("overlay.rules", &overlay_src).unwrap();
                managed.merge_overlay(&op.build())
            };
            if let (Some(pfx), Some(dec)) = (extra_prefix, extra_dec) {
                snapshot.add_prefix_rule(&pfx, parse_decision_str(&dec)).unwrap();
            }
            json!(snapshot.preserves_managed_requirements(&req))
        }
        _ => panic!("unknown operation {op}"),
    })
}

fn main() {
    for (seq, line) in std::io::stdin().lines().enumerate() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(op, data, seq) {
            Ok(value) => println!("{value}"),
            Err(_) => println!("!"),
        }
    }
}
