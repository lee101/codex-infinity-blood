use chrono::{DateTime, Utc};
use codex_history::RolloutItem;
use codex_protocol::items::FunctionCallOutputItem;
use codex_protocol::protocol::{SessionSource, ThreadHistoryMode};
use codex_protocol::{SessionId, ThreadId};
use codex_state::*;
use codex_utils_absolute_path::AbsolutePathBuf;
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::path::PathBuf;

fn ts_ms(ms: i64) -> DateTime<Utc> {
    DateTime::<Utc>::from_timestamp_millis(ms).unwrap()
}

fn meta_summary(m: &ThreadMetadata) -> Value {
    json!({
        "id": m.id.to_string(),
        "rollout_path": m.rollout_path.display().to_string(),
        "created_at_ms": m.created_at.timestamp_millis(),
        "updated_at_ms": m.updated_at.timestamp_millis(),
        "source": m.source,
        "history_mode": m.history_mode.as_str(),
        "model_provider": m.model_provider,
        "model": m.model,
        "reasoning_effort": m.reasoning_effort.as_ref().map(|e| e.to_string()),
        "cwd": m.cwd.display().to_string(),
        "cli_version": m.cli_version,
        "title": m.title,
        "name": m.name,
        "preview": m.preview,
        "approval_mode": m.approval_mode,
        "tokens_used": m.tokens_used,
        "first_user_message": m.first_user_message,
        "archived": m.archived_at.is_some(),
        "git_sha": m.git_sha,
        "git_branch": m.git_branch,
    })
}

fn make_temp_dir(tag: &str) -> PathBuf {
    let base = std::env::temp_dir().join(format!(
        "codex-state-oracle-{tag}-{}-{}",
        std::process::id(),
        Utc::now().timestamp_nanos_opt().unwrap_or(0)
    ));
    std::fs::create_dir_all(&base).unwrap();
    base
}

fn make_meta(id: ThreadId, ms: i64, title: &str, preview: Option<&str>, source: SessionSource) -> ThreadMetadata {
    let mut m = ThreadMetadataBuilder::new(id, PathBuf::from(format!("/tmp/r-{id}.jsonl")), ts_ms(ms), source)
        .with_cwd(PathBuf::from("/tmp/work"))
        .with_cli_version("0.180.0".to_string())
        .with_model_provider(Some("openai".to_string()))
        .build("openai");
    m.title = title.to_string();
    m.preview = preview.map(str::to_string);
    m.first_user_message = preview.map(str::to_string);
    m
}

fn run(rt_tokio: &tokio::runtime::Runtime, op: &str, data: &str) -> anyhow::Result<Value> {
    Ok(match op {
        "delivered_prompt" => {
            let item: FunctionCallOutputItem = serde_json::from_str(data)?;
            let preview = delivered_prompt_preview(&item);
            let auto = automation_instructions(
                item.kind,
                item.namespace.as_deref(),
                &item.name,
                &item.output,
            )
            .map(str::to_string);
            json!([preview, auto])
        }
        "delegation_input" => {
            let text: String = serde_json::from_str(data)?;
            json!(delegation_input(&text))
        }
        "guardian_source" => {
            let source: SessionSource = serde_json::from_str(data)?;
            let is_g = is_guardian_review_source(&source);
            let id = ThreadId::from_string("00000000-0000-0000-0000-000000000042").unwrap();
            let legacy = ThreadMetadataBuilder::new(id, PathBuf::from("/tmp/a.jsonl"), ts_ms(1_700_000_000_000), source.clone())
                .with_history_mode(ThreadHistoryMode::Legacy)
                .build("openai");
            let paginated = ThreadMetadataBuilder::new(id, PathBuf::from("/tmp/a.jsonl"), ts_ms(1_700_000_000_000), source)
                .with_history_mode(ThreadHistoryMode::Paginated)
                .build("openai");
            json!([
                is_g,
                legacy.title, legacy.name, legacy.preview,
                paginated.title, paginated.name, paginated.preview,
            ])
        }
        "extract_items" => {
            let (source, items): (SessionSource, Vec<RolloutItem>) = serde_json::from_str(data)?;
            let id = ThreadId::from_string("00000000-0000-0000-0000-000000000042").unwrap();
            let mut m = ThreadMetadataBuilder::new(id, PathBuf::from("/tmp/a.jsonl"), ts_ms(1_700_000_000_000), source)
                .build("default-prov");
            let affects: Vec<bool> = items.iter().map(rollout_item_affects_thread_metadata).collect();
            for item in &items {
                apply_rollout_item(&mut m, item, "default-prov");
            }
            json!([affects, meta_summary(&m)])
        }
        "reconcile_meta" => {
            let (mode_a, mode_b, git_a, git_b, title_a, title_b, fum_a, fum_b): (
                String,
                String,
                Option<String>,
                Option<String>,
                String,
                String,
                Option<String>,
                Option<String>,
            ) = serde_json::from_str(data)?;
            let id = ThreadId::from_string("00000000-0000-0000-0000-000000000042").unwrap();
            let mut a = make_meta(id, 1_700_000_000_000, &title_a, fum_a.as_deref(), SessionSource::Cli);
            a.history_mode = mode_a.parse().map_err(anyhow::Error::msg)?;
            a.git_sha = git_a;
            let mut b = make_meta(id, 1_700_000_000_000, &title_b, fum_b.as_deref(), SessionSource::Cli);
            b.history_mode = mode_b.parse().map_err(anyhow::Error::msg)?;
            b.git_sha = git_b;
            let before_diffs = a.diff_fields(&b);
            a.prefer_existing_git_info(&b);
            a.prefer_existing_explicit_title(&b);
            json!([before_diffs, a.git_sha, a.title])
        }
        "error_detail" => {
            let msg: String = serde_json::from_str(data)?;
            json!([
                sqlite_error_detail_is_lock(&msg),
                sqlite_error_detail_is_full(&msg),
            ])
        }
        "backfill_status" => {
            let s: String = serde_json::from_str(data)?;
            let parsed = BackfillStatus::parse(&s)?;
            json!(parsed.as_str())
        }
        "goal_status" => {
            let s: String = serde_json::from_str(data)?;
            let parsed = ThreadGoalStatus::try_from(s.as_str())?;
            json!([parsed.as_str(), parsed.is_active(), parsed.is_terminal()])
        }
        "rt_backfill" => {
            let watermark: String = serde_json::from_str(data)?;
            rt_tokio.block_on(async {
                let dir = make_temp_dir("bf");
                let cfg = SqliteConfig::new_for_testing(AbsolutePathBuf::from_absolute_path(&dir)?);
                let rt = StateRuntime::init(cfg, "openai".to_string()).await?;
                let s0 = rt.get_backfill_state().await?;
                let c1 = rt.try_claim_backfill(3600).await?;
                let c2 = rt.try_claim_backfill(3600).await?;
                rt.checkpoint_backfill(&watermark).await?;
                let s1 = rt.get_backfill_state().await?;
                rt.mark_backfill_complete(Some(&format!("{watermark}.done"))).await?;
                let s2 = rt.get_backfill_state().await?;
                let c3 = rt.try_claim_backfill(3600).await?;
                rt.close().await;
                let _ = std::fs::remove_dir_all(&dir);
                Ok::<Value, anyhow::Error>(json!([
                    s0.status.as_str(), s0.last_watermark, c1, c2,
                    s1.status.as_str(), s1.last_watermark,
                    s2.status.as_str(), s2.last_watermark, s2.last_success_at.is_some(), c3
                ]))
            })?
        }
        "rt_threads" => {
            let search: String = serde_json::from_str(data)?;
            rt_tokio.block_on(async {
                let dir = make_temp_dir("thr");
                let cfg = SqliteConfig::new_for_testing(AbsolutePathBuf::from_absolute_path(&dir)?);
                let rt = StateRuntime::init(cfg.clone(), "openai".to_string()).await?;
                let t1 = ThreadId::from_string("00000000-0000-0000-0000-000000000101")?;
                let t2 = ThreadId::from_string("00000000-0000-0000-0000-000000000102")?;
                let t3 = ThreadId::from_string("00000000-0000-0000-0000-000000000103")?;
                rt.upsert_thread(&make_meta(t1, 1_700_000_001_000, "Alpha", Some("alpha body"), SessionSource::Cli)).await?;
                rt.upsert_thread(&make_meta(t2, 1_700_000_002_000, "Beta", Some("beta body"), SessionSource::VSCode)).await?;
                rt.upsert_thread(&make_meta(t3, 1_700_000_003_000, "Gamma", Some("gamma body"), SessionSource::Cli)).await?;
                let sources = vec!["cli".to_string(), "vscode".to_string()];
                let p1 = rt.list_threads(2, ThreadFilterOptions {
                    included_thread_ids: None, archived_only: false, allowed_sources: &sources,
                    model_providers: None, cwd_filters: None, section: None, project_id: None,
                    anchor: None, sort_key: SortKey::CreatedAt, sort_direction: SortDirection::Desc, search_term: None,
                }).await?;
                let p2 = rt.list_threads(2, ThreadFilterOptions {
                    included_thread_ids: None, archived_only: false, allowed_sources: &sources,
                    model_providers: None, cwd_filters: None, section: None, project_id: None,
                    anchor: p1.next_anchor.as_ref(), sort_key: SortKey::CreatedAt, sort_direction: SortDirection::Desc, search_term: None,
                }).await?;
                let sp = rt.list_threads(10, ThreadFilterOptions {
                    included_thread_ids: None, archived_only: false, allowed_sources: &sources,
                    model_providers: None, cwd_filters: None, section: None, project_id: None,
                    anchor: None, sort_key: SortKey::CreatedAt, sort_direction: SortDirection::Desc, search_term: Some(&search),
                }).await?;
                rt.mark_archived(t1, PathBuf::from("/tmp/arch-101.jsonl").as_path(), ts_ms(1_700_000_010_000)).await?;
                let mut audit = read_thread_state_audit_rows(&cfg).await?;
                audit.sort_by(|a, b| a.id.cmp(&b.id));
                let audit_json: Vec<Value> = audit.iter().map(|r| json!([r.id, r.archived, r.source, r.model_provider])).collect();
                rt.close().await;
                let _ = std::fs::remove_dir_all(&dir);
                Ok::<Value, anyhow::Error>(json!([
                    p1.items.iter().map(|m| m.id.to_string()).collect::<Vec<_>>(),
                    p1.next_anchor.is_some(),
                    p2.items.iter().map(|m| m.id.to_string()).collect::<Vec<_>>(),
                    p2.next_anchor.is_some(),
                    sp.items.iter().map(|m| m.id.to_string()).collect::<Vec<_>>(),
                    audit_json
                ]))
            })?
        }
        "rt_spawn_and_sections" => {
            let sec_name: String = serde_json::from_str(data)?;
            rt_tokio.block_on(async {
                let dir = make_temp_dir("spsec");
                let cfg = SqliteConfig::new_for_testing(AbsolutePathBuf::from_absolute_path(&dir)?);
                let rt = StateRuntime::init(cfg, "openai".to_string()).await?;
                let r = ThreadId::from_string("00000000-0000-0000-0000-000000000201")?;
                let c = ThreadId::from_string("00000000-0000-0000-0000-000000000202")?;
                let g = ThreadId::from_string("00000000-0000-0000-0000-000000000203")?;
                rt.upsert_thread(&make_meta(r, 1_700_000_001_000, "r", Some("r"), SessionSource::Cli)).await?;
                rt.upsert_thread(&make_meta(c, 1_700_000_002_000, "c", Some("c"), SessionSource::Cli)).await?;
                rt.upsert_thread(&make_meta(g, 1_700_000_003_000, "g", Some("g"), SessionSource::Cli)).await?;
                rt.upsert_thread_spawn_edge(r, c, DirectionalThreadSpawnEdgeStatus::Open).await?;
                rt.upsert_thread_spawn_edge(c, g, DirectionalThreadSpawnEdgeStatus::Open).await?;
                let all_d = rt.list_thread_spawn_descendants(r).await?;
                rt.set_thread_spawn_edge_status(g, DirectionalThreadSpawnEdgeStatus::Closed).await?;
                let open_d = rt.list_thread_spawn_descendants_with_status(r, DirectionalThreadSpawnEdgeStatus::Open).await?;
                let sec = rt.create_thread_section(&sec_name, Some(ThreadSectionAppearance { icon: Some("star".to_string()), color: None })).await?;
                let moved1 = rt.move_thread_to_section(r, Some(&sec.id), None).await?;
                let moved2 = rt.move_thread_to_section(c, Some(&sec.id), Some(r)).await?;
                let pin_rename_err = rt.rename_thread_section(PINNED_THREAD_SECTION_ID, "X", None).await.is_err();
                let pin_del_err = rt.delete_thread_section(PINNED_THREAD_SECTION_ID).await.is_err();
                let del_sec = rt.delete_thread_section(&sec.id).await?;
                rt.close().await;
                let _ = std::fs::remove_dir_all(&dir);
                Ok::<Value, anyhow::Error>(json!([
                    all_d.iter().map(|id| id.to_string()).collect::<Vec<_>>(),
                    open_d.iter().map(|id| id.to_string()).collect::<Vec<_>>(),
                    sec.name, moved1, moved2, pin_rename_err, pin_del_err, del_sec
                ]))
            })?
        }
        "rt_projects_and_goals" => {
            let (budget, delta1, delta2): (i64, i64, i64) = serde_json::from_str(data)?;
            rt_tokio.block_on(async {
                let dir = make_temp_dir("pg");
                let cfg = SqliteConfig::new_for_testing(AbsolutePathBuf::from_absolute_path(&dir)?);
                let rt = StateRuntime::init(cfg, "openai".to_string()).await?;
                let mut meta = BTreeMap::new();
                meta.insert("k".to_string(), "v".to_string());
                let p1 = rt.create_project("A".to_string(), vec![ProjectRoot { path: "/a".to_string() }], meta, &[], "id-1").await?;
                let p1b = rt.create_project("A2".to_string(), vec![], BTreeMap::new(), &[], "id-1").await?;
                let p2 = rt.create_project("B".to_string(), vec![ProjectRoot { path: "/b".to_string() }], BTreeMap::new(), &[], "id-2").await?;
                let moved = rt.move_project(&p2.project.id, Some(&p1.project.id)).await?;
                let page1 = rt.list_projects(None, 1, ProjectSortKey::Position, SortDirection::Asc).await?;
                let page2 = rt.list_projects(page1.next_cursor.as_deref(), 1, ProjectSortKey::Position, SortDirection::Asc).await?;
                let tid = ThreadId::from_string("00000000-0000-0000-0000-000000000301")?;
                let g0 = rt.thread_goals().replace_thread_goal(tid, "obj", ThreadGoalStatus::Active, Some(budget)).await?;
                let a1 = rt.thread_goals().account_thread_goal_usage(tid, 10, delta1, GoalAccountingMode::ActiveOnly, Some(&g0.goal_id)).await?;
                let a2 = rt.thread_goals().account_thread_goal_usage(tid, 5, delta2, GoalAccountingMode::ActiveOnly, Some(&g0.goal_id)).await?;
                let st_of = |o: GoalAccountingOutcome| match o {
                    GoalAccountingOutcome::Updated(g) => json!(["updated", g.status.as_str(), g.tokens_used, g.time_used_seconds]),
                    GoalAccountingOutcome::Unchanged(g) => json!(["unchanged", g.map(|x| x.status.as_str())]),
                };
                rt.close().await;
                let _ = std::fs::remove_dir_all(&dir);
                Ok::<Value, anyhow::Error>(json!([
                    p1.created, p1b.created, p1.project.id == p1b.project.id, moved,
                    page1.projects[0].name, page2.projects[0].name, page2.next_cursor.is_none(),
                    g0.status.as_str(), st_of(a1), st_of(a2)
                ]))
            })?
        }
        "rt_queue_attach_read_logs" => {
            let (att_type, att_key, log_msg): (String, String, String) = serde_json::from_str(data)?;
            rt_tokio.block_on(async {
                let dir = make_temp_dir("qarl");
                let cfg = SqliteConfig::new_for_testing(AbsolutePathBuf::from_absolute_path(&dir)?);
                let rt = StateRuntime::init(cfg, "openai".to_string()).await?;
                let t1 = ThreadId::from_string("00000000-0000-0000-0000-000000000401")?;
                rt.upsert_thread(&make_meta(t1, 1_700_000_001_000, "t1", Some("p1"), SessionSource::Cli)).await?;
                // Queue
                let q1 = rt.thread_queue().enqueue(t1, "{\"m\":1}").await?;
                let q2 = rt.thread_queue().enqueue(t1, "{\"m\":2}").await?;
                rt.thread_queue().reorder(t1, &[q2.id.clone(), q1.id.clone()]).await?;
                let bad_reorder = rt.thread_queue().reorder(t1, &[q1.id.clone()]).await.is_err();
                let qlist: Vec<String> = rt.thread_queue().list_page(t1, 0, 10).await?.into_iter().map(|x| x.payload).collect();
                // Attachment
                let att_p1 = serde_json::from_str(r#"{"x":1}"#)?;
                let att_p2 = serde_json::from_str(r#"{"x":2}"#)?;
                let add1 = rt.add_thread_attachment(t1, &att_type, &att_key, &att_p1).await?;
                let add2 = rt.add_thread_attachment(t1, &att_type, &att_key, &att_p2).await?;
                let add_kinds = json!([
                    matches!(add1, AddThreadAttachmentOutcome::Created(_)),
                    matches!(add2, AddThreadAttachmentOutcome::Existing(_)),
                ]);
                // Read state
                let rs0 = rt.thread_read_states(&[t1]).await?.remove(&t1).unwrap();
                let pub1 = rt.publish_thread_attention(t1, "turn-1").await?;
                let pub2 = rt.publish_thread_attention(t1, "turn-1").await?;
                let conf = rt.update_thread_read_state(t1, &rs0.revision, ReadStateOperation::Read).await?;
                let conf_rev = match &conf { ReadStateUpdate::Conflict(s) => s.revision.clone(), _ => String::new() };
                let app = rt.update_thread_read_state(t1, &conf_rev, ReadStateOperation::Read).await?;
                // Logs
                rt.insert_log(&LogEntry {
                    ts: 1_700_000_000, ts_nanos: 500_000, level: "INFO".to_string(),
                    target: "codex_core".to_string(), message: Some(log_msg.clone()),
                    feedback_log_body: None, thread_id: Some(t1.to_string()),
                    process_uuid: Some("proc-a".to_string()), module_path: None, file: None, line: None,
                }).await?;
                let fb = String::from_utf8(rt.query_feedback_logs(&t1.to_string()).await?)?;
                let max_id = rt.max_log_id(&LogQuery::default()).await?;
                rt.close().await;
                let _ = std::fs::remove_dir_all(&dir);
                Ok::<Value, anyhow::Error>(json!([
                    bad_reorder, qlist, add_kinds, pub1, pub2,
                    matches!(conf, ReadStateUpdate::Conflict(_)),
                    matches!(app, ReadStateUpdate::Applied(s) if s.first_unread_turn.is_none()),
                    max_id, fb
                ]))
            })?
        }
        "rt_memories_and_images" => {
            let payload_bytes: Vec<u8> = serde_json::from_str(data)?;
            rt_tokio.block_on(async {
                let dir = make_temp_dir("memimg");
                let cfg = SqliteConfig::new_for_testing(AbsolutePathBuf::from_absolute_path(&dir)?);
                let rt = StateRuntime::init(cfg.clone(), "openai".to_string()).await?;
                let tid = ThreadId::from_string("00000000-0000-0000-0000-000000000501")?;
                let wid = ThreadId::from_string("00000000-0000-0000-0000-000000000502")?;
                let now = Utc::now().timestamp();
                rt.upsert_thread(&make_meta(tid, now * 1000, "mem", Some("mem"), SessionSource::Cli)).await?;
                let claim = rt.memories().try_claim_stage1_job(tid, wid, now, 600, 4).await?;
                let tok = match claim { Stage1JobClaimOutcome::Claimed { ownership_token } => ownership_token, _ => unreachable!() };
                let s1_ok = rt.memories().mark_stage1_job_succeeded(tid, &tok, now, "raw", "sum", Some("slug")).await?;
                let outs = rt.memories().list_stage1_outputs_for_global(10).await?;
                let used = rt.memories().record_stage1_output_usage(&[tid]).await?;
                let p2 = rt.memories().try_claim_global_phase2_job(wid, 600).await?;
                let p2_tok = match p2 { Phase2JobClaimOutcome::Claimed { ownership_token, .. } => ownership_token, _ => unreachable!() };
                let p2_ok = rt.memories().mark_global_phase2_job_succeeded(&p2_tok, 10, &outs).await?;
                let max_c = rt.memories().max_consolidated_thread_count().await?;
                rt.memories().clear_memory_data().await?;
                let after_clear = rt.memories().max_consolidated_thread_count().await?;
                // Rollout images
                let img_db = rollout_images::RolloutImageDb::create(&dir, &cfg).await?;
                let owner = rollout_images::RolloutImageOwner::new(SessionId::from(tid), tid);
                let digest = blake3::hash(&payload_bytes).to_hex().to_string();
                let mut w = img_db.start_write(owner).await?;
                w.store(&digest, payload_bytes.clone()).await?;
                w.commit().await?;
                let has1 = rollout_images::has_thread_images(&dir, &[tid]).await?;
                let loaded = img_db.load(owner, &digest, 4096).await?;
                let del_img = img_db.delete_thread_images(&[tid]).await?;
                let has2 = rollout_images::has_thread_images(&dir, &[tid]).await?;
                img_db.close().await;
                rt.close().await;
                let _ = std::fs::remove_dir_all(&dir);
                Ok::<Value, anyhow::Error>(json!([
                    s1_ok, outs.len(), used, p2_ok, max_c, after_clear,
                    has1, loaded == payload_bytes, del_img, has2
                ]))
            })?
        }
        _ => anyhow::bail!("unknown op {op}"),
    })
}

fn main() {
    let rt = tokio::runtime::Builder::new_multi_thread()
        .enable_all()
        .build()
        .unwrap();
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let (op, data) = line.split_once(' ').unwrap();
        match run(&rt, op, data) {
            Ok(value) => println!("{value}"),
            Err(_) => println!("!"),
        }
    }
}
