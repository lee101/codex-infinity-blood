use codex_config::HookHandlerConfig;
use codex_plugin::manifest::*;
use codex_plugin::*;
use codex_protocol::protocol::HookEventName;
use codex_utils_absolute_path::AbsolutePathBuf;
use codex_utils_path_uri::PathUri;
use codex_utils_plugins::SkillDiscoveryMode;

fn load(disabled: &[String]) -> Vec<String> {
    let mut plugins = vec![];
    for id in ["zeta@test", "alpha@test", "broken@test", "inactive@test"] {
        let root = AbsolutePathBuf::from_absolute_path_checked(format!("/plugins/{id}")).unwrap();
        let shared = AbsolutePathBuf::from_absolute_path_checked("/shared").unwrap();
        plugins.push(LoadedPlugin {
            config_name: id.to_owned(),
            remote_plugin_id: Some(format!("remote-{id}")),
            manifest_name: None,
            plugin_namespace: Some(id.to_owned()),
            manifest_description: Some("  A\n B ".into()),
            root: root.clone(),
            enabled: id != "inactive@test",
            skill_roots: vec![shared, root],
            skill_discovery_mode: SkillDiscoveryMode::Recursive,
            disabled_skill_paths: Default::default(),
            has_enabled_skills: true,
            mcp_servers: [
                ("shared".to_owned(), id.to_owned()),
                (id.to_owned(), id.to_owned()),
            ]
            .into(),
            apps: ["common", id, "common"]
                .map(|name| AppDeclaration {
                    name: name.into(),
                    connector_id: AppConnectorId(name.into()),
                    category: None,
                })
                .into(),
            hook_sources: vec![],
            hook_load_warnings: vec![format!("warning-{id}")],
            error: (id == "broken@test").then(|| "bad".into()),
        });
    }
    let out = PluginLoadOutcome::from_plugins(plugins).without_plugins(disabled);
    let mut values = vec![
        out.effective_mcp_servers()
            .get("shared")
            .cloned()
            .unwrap_or_default(),
    ];
    values.extend(out.plugins().iter().map(|p| p.enabled.to_string()));
    values.extend(out.effective_plugin_hook_warnings());
    values.extend(out.effective_apps().into_iter().map(|app| app.0));
    for skill in out.effective_plugin_skill_roots() {
        values.extend([
            skill.path.display().to_string(),
            skill.plugin_identity.plugin_id,
        ]);
    }
    for summary in out.capability_summaries() {
        values.extend([
            summary.display_name.clone(),
            summary.description.clone().unwrap_or_default(),
        ]);
        values.extend(summary.mcp_server_names.iter().cloned());
        values.extend(summary.app_connector_ids.iter().map(|c| c.0.clone()));
    }
    values
}

fn resource(uri: &str) -> Vec<String> {
    let manifest = PluginManifest {
        name: "demo".into(),
        version: None,
        description: None,
        keywords: vec![],
        paths: PluginManifestPaths {
            skills: vec![],
            onboarding_skill: None,
            mcp_servers: None,
            apps: None,
            hooks: None,
        },
        interface: Some(PluginManifestInterface {
            display_name: Some(" Demo ".into()),
            logo: Some(PathUri::parse(uri).unwrap()),
            ..Default::default()
        }),
    };
    match ResolvedPlugin::from_environment(
        "selection".into(),
        "executor".into(),
        PathUri::parse("file:///plugin").unwrap(),
        PathUri::parse("file:///plugin/plugin.json").unwrap(),
        manifest,
    ) {
        Ok(p) => {
            let PluginResourceLocator::Environment {
                environment_id,
                path,
            } = p
                .manifest()
                .interface
                .as_ref()
                .unwrap()
                .logo
                .as_ref()
                .unwrap();
            vec![
                p.selected_root_id().to_string(),
                p.manifest().display_name().to_string(),
                environment_id.clone(),
                path.to_string(),
            ]
        }
        Err(ResolvedPluginError::ResourceOutsideRoot { root, path }) => {
            vec![root.to_string(), path.to_string()]
        }
    }
}

fn hook(row: &[String]) -> Vec<String> {
    let event = match row[2].as_str() {
        "Stop" => HookEventName::Stop,
        "SubagentStop" => HookEventName::SubagentStop,
        "Interrupt" => HookEventName::Interrupt,
        "SessionStart" => HookEventName::SessionStart,
        _ => panic!(),
    };
    let mut input = serde_json::Map::new();
    if row[7] == "extra" {
        input.insert("x".into(), serde_json::Value::Bool(true));
    }
    let handler = HookHandlerConfig::McpTool {
        server: row[3].clone(),
        tool: row[4].clone(),
        input,
        timeout_sec: None,
        status_message: None,
        on_failure: None,
        include_workspace_roots: false,
        additional_context_limit: None,
    };
    let matcher = (!row[5].is_empty()).then_some(row[5].as_str());
    let app = (!row[6].is_empty()).then_some(row[6].as_str());
    vec![
        bundled_hook_app_connector_id(&row[1], event, matcher, &handler)
            .unwrap_or_default()
            .into(),
        is_allowlisted_bundled_cleanup_hook(&row[1], event, matcher, &handler, app).to_string(),
    ]
}

fn main() {
    let rows: Vec<Vec<String>> = serde_json::from_reader(std::io::stdin()).unwrap();
    for row in rows {
        let values = match row[0].as_str() {
            "description" => vec![
                prompt_safe_plugin_description(Some(&row[1])).unwrap_or_else(|| "<none>".into()),
            ],
            "hook" => hook(&row),
            "resource" => resource(&row[1]),
            "load" => load(&row[1..]),
            _ => panic!(),
        };
        println!("{}", serde_json::to_string(&values).unwrap());
    }
}
