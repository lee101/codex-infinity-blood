use std::collections::{BTreeMap, HashMap, HashSet};
use std::io::{self, BufRead, Write};
use std::path::PathBuf;

use codex_protocol::protocol::{Product, SkillScope};
use codex_protocol::user_input::UserInput;
use codex_skills::{
    ExplicitSkillLookup, ImplicitSkillAccess, ImplicitSkillLookup,
    SkillInterfaceAssetPolicy, SkillMetadata, SkillPolicy, app_id_from_path,
    build_skill_name_counts, collect_explicit_skill_mentions,
    detect_implicit_skill_invocation_for_command, extract_tool_mentions,
    extract_tool_mentions_with_sigil, implicit_skill_accesses_for_command, install_system_skills,
    mention_sections, normalize_skill_path, parse_skill_frontmatter_metadata, parse_skill_metadata,
    plugin_config_name_from_path, resolve_skill_interface, system_cache_root_dir,
    tool_kind_for_path,
};
use codex_utils_absolute_path::AbsolutePathBuf;
use codex_utils_path_uri::PathUri;
use serde_json::{Value, json};

struct TestExplicitLookup {
    skills: Vec<SkillMetadata>,
    disabled: HashSet<PathUri>,
    discovery: HashMap<PathUri, PathUri>,
}

impl ExplicitSkillLookup for TestExplicitLookup {
    fn skills(&self) -> &[SkillMetadata] {
        &self.skills
    }
    fn disabled_paths(&self) -> &HashSet<PathUri> {
        &self.disabled
    }
    fn skill_discovery_path_for_path(&self, path: &PathUri) -> Option<&PathUri> {
        self.discovery.get(path)
    }
}

struct TestImplicitLookup {
    by_scripts: HashMap<AbsolutePathBuf, SkillMetadata>,
    by_doc: HashMap<AbsolutePathBuf, SkillMetadata>,
}

impl ImplicitSkillLookup for TestImplicitLookup {
    fn implicit_skill_for_scripts_dir(&self, path: &AbsolutePathBuf) -> Option<&SkillMetadata> {
        self.by_scripts.get(path)
    }
    fn implicit_skill_for_doc_path(&self, path: &AbsolutePathBuf) -> Option<&SkillMetadata> {
        self.by_doc.get(path)
    }
}

fn make_skill(name: &str, path: &str) -> SkillMetadata {
    let abs = AbsolutePathBuf::from_absolute_path(path).unwrap();
    SkillMetadata {
        name: name.to_string(),
        description: format!("{name} skill"),
        short_description: None,
        interface: None,
        dependencies: None,
        policy: None,
        path_to_skills_md: PathUri::from_abs_path(&abs),
        scope: SkillScope::User,
        plugin_id: None,
        remote_plugin_id: None,
    }
}

fn parse_product(s: &str) -> Option<Product> {
    match s {
        "chatgpt" => Some(Product::Chatgpt),
        "codex" => Some(Product::Codex),
        "atlas" => Some(Product::Atlas),
        _ => None,
    }
}

fn walk_files(root: &std::path::Path, base: &std::path::Path, out: &mut BTreeMap<String, usize>) {
    for entry in std::fs::read_dir(root).unwrap() {
        let entry = entry.unwrap();
        let p = entry.path();
        if p.is_dir() {
            walk_files(&p, base, out);
        } else {
            let rel = p.strip_prefix(base).unwrap().to_string_lossy().into_owned();
            let data = std::fs::read(&p).unwrap();
            out.insert(rel, data.len());
        }
    }
}

fn handle(op: &str, data: &Value) -> Value {
    match op {
        "install_system" => {
            let home = AbsolutePathBuf::from_absolute_path(data["home"].as_str().unwrap()).unwrap();
            install_system_skills(&home).unwrap();
            let sys_dir = system_cache_root_dir(&home);
            let marker = std::fs::read_to_string(sys_dir.join(".codex-system-skills.marker").as_path())
                .unwrap()
                .trim()
                .to_string();
            let mut files = BTreeMap::new();
            walk_files(sys_dir.as_path(), sys_dir.as_path(), &mut files);
            json!({
                "marker": marker,
                "fileCount": files.len(),
                "files": files,
            })
        }
        "parse_frontmatter" => {
            let contents = data["contents"].as_str().unwrap();
            let default_name = data["default_name"].as_str().unwrap().to_string();
            match parse_skill_frontmatter_metadata(contents, || default_name) {
                Ok(p) => json!({
                    "ok": true,
                    "name": p.name,
                    "description": p.description,
                    "shortDescription": p.short_description,
                }),
                Err(e) => {
                    let kind = match e {
                        codex_skills::SkillParseError::MissingFrontmatter => "missing_frontmatter",
                        codex_skills::SkillParseError::InvalidYaml(_) => "invalid_yaml",
                        codex_skills::SkillParseError::MissingField(f) => f,
                        codex_skills::SkillParseError::InvalidField { field, .. } => field,
                    };
                    json!({ "ok": false, "kind": kind })
                }
            }
        }
        "parse_metadata" => {
            let contents = data["contents"].as_str().unwrap();
            let skill_dir = AbsolutePathBuf::from_absolute_path("/tmp/plugin/skills/demo").unwrap();
            let plugin_root = AbsolutePathBuf::from_absolute_path("/tmp/plugin").unwrap();
            let shared = data["shared"].as_bool().unwrap_or(false);
            let policy = if shared {
                SkillInterfaceAssetPolicy::PluginShared {
                    plugin_root: &plugin_root,
                }
            } else {
                SkillInterfaceAssetPolicy::LocalOnly
            };
            match parse_skill_metadata(contents) {
                Ok(parsed) => {
                    let iface = resolve_skill_interface(parsed.interface, &skill_dir, policy).map(|i| {
                        json!({
                            "displayName": i.display_name,
                            "shortDescription": i.short_description,
                            "iconSmall": i.icon_small.map(|p| p.to_string_lossy().into_owned()),
                            "iconLarge": i.icon_large.map(|p| p.to_string_lossy().into_owned()),
                            "brandColor": i.brand_color,
                            "defaultPrompt": i.default_prompt,
                        })
                    });
                    let deps = parsed.dependencies.map(|d| {
                        let tools: Vec<Value> = d
                            .tools
                            .into_iter()
                            .map(|t| {
                                json!({
                                    "type": t.r#type,
                                    "value": t.value,
                                    "description": t.description,
                                    "transport": t.transport,
                                    "command": t.command,
                                    "url": t.url,
                                    "oauthCallbackPort": t.oauth_callback_port,
                                })
                            })
                            .collect();
                        json!({ "tools": tools })
                    });
                    let pol = parsed.policy.map(|p| {
                        let prods: Vec<&str> = p
                            .products
                            .into_iter()
                            .map(|pr| match pr {
                                Product::Chatgpt => "chatgpt",
                                Product::Codex => "codex",
                                Product::Atlas => "atlas",
                            })
                            .collect();
                        json!({
                            "allowImplicitInvocation": p.allow_implicit_invocation,
                            "products": prods,
                        })
                    });
                    json!({
                        "ok": true,
                        "interface": iface,
                        "dependencies": deps,
                        "policy": pol,
                    })
                }
                Err(_) => json!({ "ok": false }),
            }
        }
        "mentions" => {
            let text = data["text"].as_str().unwrap();
            let sigil = data["sigil"].as_str().unwrap_or("$").chars().next().unwrap();
            let m = if sigil == '$' {
                extract_tool_mentions(text)
            } else {
                extract_tool_mentions_with_sigil(text, sigil)
            };
            let mut plain: Vec<String> = m.plain_names().map(str::to_owned).collect();
            plain.sort();
            let mut paths: Vec<String> = m.paths().map(str::to_owned).collect();
            paths.sort();
            let sections: Vec<(usize, usize)> = mention_sections(text).map(|r| (r.start, r.end)).collect();
            json!({
                "isEmpty": m.is_empty(),
                "plainNames": plain,
                "paths": paths,
                "sections": sections,
            })
        }
        "path_helpers" => {
            let path = data["path"].as_str().unwrap();
            let kind = format!("{:?}", tool_kind_for_path(path));
            json!({
                "kind": kind,
                "appId": app_id_from_path(path),
                "pluginName": plugin_config_name_from_path(path),
                "normalized": normalize_skill_path(path),
            })
        }
        "implicit_accesses" => {
            let command = data["command"].as_str().unwrap();
            let workdir = PathUri::parse(data["workdir"].as_str().unwrap()).unwrap();
            let accesses: Vec<Value> = implicit_skill_accesses_for_command(command, &workdir)
                .into_iter()
                .map(|a| match a {
                    ImplicitSkillAccess::Document(u) => json!({ "kind": "doc", "uri": u.to_string() }),
                    ImplicitSkillAccess::Script(u) => json!({ "kind": "script", "uri": u.to_string() }),
                })
                .collect();
            json!({ "accesses": accesses })
        }
        "detect_implicit" => {
            let command = data["command"].as_str().unwrap();
            let workdir = AbsolutePathBuf::from_absolute_path(data["workdir"].as_str().unwrap()).unwrap();
            let doc_abs = AbsolutePathBuf::from_absolute_path("/tmp/skill-test/SKILL.md").unwrap();
            let scripts_abs = AbsolutePathBuf::from_absolute_path("/tmp/skill-test/scripts").unwrap();
            let skill = make_skill("test-skill", "/tmp/skill-test/SKILL.md");
            let lookup = TestImplicitLookup {
                by_scripts: HashMap::from([(scripts_abs, skill.clone())]),
                by_doc: HashMap::from([(doc_abs, skill)]),
            };
            let found = detect_implicit_skill_invocation_for_command(&lookup, command, &workdir);
            json!({ "found": found.map(|s| s.name) })
        }
        "explicit_selection" => {
            let mut skills = Vec::new();
            for s in data["skills"].as_array().unwrap() {
                skills.push(make_skill(s["name"].as_str().unwrap(), s["path"].as_str().unwrap()));
            }
            let mut disabled = HashSet::new();
            for d in data["disabled"].as_array().unwrap() {
                let abs = AbsolutePathBuf::from_absolute_path(d.as_str().unwrap()).unwrap();
                disabled.insert(PathUri::from_abs_path(&abs));
            }
            let mut discovery = HashMap::new();
            if let Some(obj) = data["discovery"].as_object() {
                for (k, v) in obj {
                    let ka = AbsolutePathBuf::from_absolute_path(k).unwrap();
                    let va = AbsolutePathBuf::from_absolute_path(v.as_str().unwrap()).unwrap();
                    discovery.insert(PathUri::from_abs_path(&ka), PathUri::from_abs_path(&va));
                }
            }
            let mut inputs = Vec::new();
            for inp in data["inputs"].as_array().unwrap() {
                match inp["kind"].as_str().unwrap() {
                    "text" => inputs.push(UserInput::Text {
                        text: inp["text"].as_str().unwrap().to_string(),
                        text_elements: Vec::new(),
                    }),
                    "skill" => inputs.push(UserInput::Skill {
                        name: inp["name"].as_str().unwrap().to_string(),
                        path: PathBuf::from(inp["path"].as_str().unwrap()),
                    }),
                    other => panic!("unknown input kind {other}"),
                }
            }
            let mut conn = HashMap::new();
            if let Some(obj) = data["connectors"].as_object() {
                for (k, v) in obj {
                    conn.insert(k.clone(), v.as_u64().unwrap() as usize);
                }
            }
            let (exact_counts, lower_counts) = build_skill_name_counts(&skills, &disabled);
            let lookup = TestExplicitLookup {
                skills,
                disabled,
                discovery,
            };
            let selected: Vec<Value> = collect_explicit_skill_mentions(&inputs, &lookup, &conn)
                .into_iter()
                .map(|s| json!({ "name": s.name, "uri": s.path_to_skills_md.to_string() }))
                .collect();
            let exact_sorted: BTreeMap<String, usize> = exact_counts.into_iter().collect();
            let lower_sorted: BTreeMap<String, usize> = lower_counts.into_iter().collect();
            json!({
                "selected": selected,
                "exactCounts": exact_sorted,
                "lowerCounts": lower_sorted,
            })
        }
        "policy_check" => {
            let allow = data["allow"].as_bool();
            let products: Vec<Product> = data["products"]
                .as_array()
                .unwrap()
                .iter()
                .filter_map(|v| parse_product(v.as_str().unwrap()))
                .collect();
            let restriction = data["restriction"].as_str().and_then(parse_product);
            let mut skill = make_skill("p", "/tmp/p/SKILL.md");
            skill.policy = if data["has_policy"].as_bool().unwrap() {
                Some(SkillPolicy {
                    allow_implicit_invocation: allow,
                    products,
                })
            } else {
                None
            };
            json!({
                "allowsImplicit": skill.allows_implicit_invocation(),
                "matchesProduct": skill.matches_product_restriction_for_product(restriction),
            })
        }
        other => panic!("unknown op {other}"),
    }
}

fn main() {
    let stdin = io::stdin();
    let mut stdout = io::BufWriter::new(io::stdout().lock());
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let (op, rest) = line.split_once(' ').unwrap();
        let data: Value = serde_json::from_str(rest).unwrap();
        let out = handle(op, &data);
        writeln!(stdout, "{out}").unwrap();
    }
    stdout.flush().unwrap();
}
