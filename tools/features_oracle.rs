use codex_features::*;
use serde_json::{Value, json};

fn snapshot(s: &Features) -> Value {
    let enabled = s
        .enabled_features()
        .into_iter()
        .map(Feature::key)
        .collect::<Vec<_>>();
    let notices = s
        .legacy_feature_usages()
        .map(|n| json!([n.alias, n.feature.key(), n.summary, n.details]))
        .collect::<Vec<_>>();
    json!([
        enabled,
        notices,
        s.subagent_async_messages_enabled,
        s.async_messages_in_code_mode,
        s.defer_image_generation_enabled(),
        s.image_generation_animation_enabled(),
        s.service_tier_enabled("flex"),
        s.service_tier_enabled("ultrafast"),
        s.service_tier_enabled("fast"),
        s.apps_enabled_for_auth(true),
        s.apps_enabled_for_auth(false),
        s.plugin_recommendations_enabled(),
        s.use_legacy_landlock(),
        FeaturePolicy::Production
            .first_disallowed(s)
            .map(Feature::key)
    ])
}

fn run(op: &str, data: &str) -> serde_json::Result<Value> {
    Ok(match op {
        "catalog" => {
            let rows = FEATURES
                .iter()
                .map(|spec| {
                    let stage = spec.id.stage();
                    let label = match stage {
                        Stage::Experimental { .. } => "experimental",
                        Stage::UnderDevelopment => "dev",
                        Stage::Removed => "removed",
                        Stage::Deprecated => "deprecated",
                        Stage::Stable => "stable",
                    };
                    json!([
                        spec.id.key(),
                        spec.id.default_enabled(),
                        label,
                        stage.experimental_menu_name(),
                        stage.experimental_menu_description(),
                        stage.experimental_announcement(),
                        FeaturePolicy::Production.allows(spec.id)
                    ])
                })
                .collect::<Vec<_>>();
            json!([
                rows,
                legacy_feature_keys().collect::<Vec<_>>(),
                snapshot(&Features::with_defaults())
            ])
        }
        "lookup" => {
            let key = &serde_json::from_str::<String>(data)?;
            json!([
                canonical_feature_for_key(key).map(Feature::key),
                feature_for_key(key).map(Feature::key),
                is_known_feature_key(key),
                feature_toggle_field(key)
            ])
        }
        "map" => {
            let mut s = Features::default();
            let entries = serde_json::from_str(data)?;
            s.apply_map(&entries);
            s.apply_map(&entries);
            s.normalize_dependencies();
            snapshot(&s)
        }
        "config" => {
            let c: FeaturesToml = serde_json::from_str(data)?;
            json!([c, c.entries()])
        }
        "sources" => {
            let (base, profile, a, b, web): (
                Option<FeaturesToml>,
                Option<FeaturesToml>,
                Option<bool>,
                Option<bool>,
                Option<bool>,
            ) = serde_json::from_str(data)?;
            snapshot(&Features::from_sources(
                FeatureConfigSource {
                    features: base.as_ref(),
                    experimental_use_unified_exec_tool: a,
                },
                FeatureConfigSource {
                    features: profile.as_ref(),
                    experimental_use_unified_exec_tool: b,
                },
                FeatureOverrides {
                    web_search_request: web,
                },
            ))
        }
        "warning" => {
            let (table, suppress, flags): (toml::Table, bool, _) = serde_json::from_str(data)?;
            let mut s = Features::with_defaults();
            s.apply_map(&flags);
            json!(unstable_features_warning_event(
                Some(&table),
                suppress,
                &s,
                "fixture.toml"
            ))
        }
        _ => panic!("unknown operation"),
    })
}

fn main() {
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(op, data) {
            Ok(value) => println!("{value}"),
            Err(_) => println!("!"),
        }
    }
}
