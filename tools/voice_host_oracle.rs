use std::collections::HashSet;
use std::io::{self, BufRead, Write};
use std::num::NonZeroU16;
use std::time::{Duration, Instant};

use codex_realtime_webrtc::{
    AudioControls, AudioDevice, AudioDeviceSelection, HelperExitStage, Message, SessionDescription,
    encode_frame,
};
use serde_json::{Value, json};

const BLOCK: usize = 256;
const QUEUE_CAPACITY: usize = 32;
const MAX_CALLBACK_FRAMES: usize = BLOCK * QUEUE_CAPACITY;
const DEVICE_SERVICE_INTERVAL: Duration = Duration::from_millis(5);
const MAX_CAPTURE_AGE: Duration = Duration::from_secs(1);
const MAX_PROCESSING_DELAY: Duration = Duration::from_millis(500);
const SEND_TIMEOUT: Duration = Duration::from_millis(100);
const LINUX_48K_PERIOD: u32 = 3840;
const LINUX_48K_LIMIT: u32 = 2 * LINUX_48K_PERIOD + BLOCK as u32 - 1;
const MAX_REMOTE_CANDIDATES: usize = 32;

fn input_channel_mix(selected: Option<Vec<u16>>, channels: u16, samples_f32: &[f32]) -> Value {
    let mut indices: Vec<usize> = match selected {
        None => (0..usize::from(channels)).collect(),
        Some(sel) => {
            let mut v = Vec::with_capacity(sel.len());
            for c in sel {
                let Some(nz) = NonZeroU16::new(c) else {
                    return json!({"ok": false});
                };
                v.push(usize::from(nz.get() - 1));
            }
            v
        }
    };
    if indices.is_empty() || indices.iter().any(|i| *i >= usize::from(channels)) {
        return json!({"ok": false});
    }
    indices.sort_unstable();
    indices.dedup();
    let avg: f32 = indices.iter().map(|i| samples_f32[*i]).sum::<f32>() / indices.len() as f32;
    json!({"ok": true, "indices": indices, "sample": (avg as f64 * 1_000_000.0).round() as i64})
}

fn input_channel_i16(selected: Option<Vec<u16>>, channels: u16, samples_i16: &[i16]) -> Value {
    let mut indices: Vec<usize> = match selected {
        None => (0..usize::from(channels)).collect(),
        Some(sel) => sel.into_iter().map(|c| usize::from(c - 1)).collect(),
    };
    indices.sort_unstable();
    indices.dedup();
    // Exact CPAL / dasp_sample i16 -> f32 conversion (s as f32 / 32768.0).
    let avg: f32 = indices
        .iter()
        .map(|i| samples_i16[*i] as f32 / 32768.0)
        .sum::<f32>()
        / indices.len() as f32;
    json!({"ok": true, "sample": (avg as f64 * 1_000_000.0).round() as i64})
}

fn clock_timestamp_at(frequency: u64, callback_ns: u64, capture_ns: u64, ticks: u64) -> Value {
    if frequency == 0 {
        return json!({"ok": false});
    }
    let nanos = u128::from(ticks) * 1_000_000_000 / u128::from(frequency);
    let Ok(now_ns) = u64::try_from(nanos) else {
        return json!({"ok": false});
    };
    let callback = callback_ns.max(now_ns);
    if capture_ns <= callback {
        json!({"ok": true, "callbackNs": callback, "captureNs": capture_ns})
    } else {
        json!({"ok": false})
    }
}

fn capture_boundary_seq(events: &[Value]) -> Value {
    let mut generation: Option<u64> = None;
    let mut cutoff: Option<u64> = None;
    let mut previous_capture: Option<u64> = None;
    let mut results = Vec::new();
    for ev in events {
        let epoch = ev["gen"].as_u64().unwrap();
        let cb = ev["cb"].as_u64().unwrap();
        let cap = ev["cap"].as_u64().unwrap();
        let accepted = if epoch % 2 == 1 || generation != Some(epoch) {
            generation = Some(epoch);
            cutoff = None;
            previous_capture = None;
            false
        } else {
            let cut = *cutoff.get_or_insert(cb);
            let ok = cap >= cut && previous_capture.is_none_or(|prev| cap >= prev);
            if ok {
                previous_capture = Some(cap);
            }
            ok
        };
        results.push(accepted);
    }
    json!({"results": results})
}

fn bounded_stream_config(
    channels: u16,
    sample_rate: u32,
    min_frames: u32,
    max_frames: u32,
    is_linux: bool,
) -> Value {
    if channels == 0 || channels > 32 || !(8_000..=384_000).contains(&sample_rate) {
        return json!({"ok": false});
    }
    let min = min_frames.max(1);
    let max = max_frames.min(MAX_CALLBACK_FRAMES as u32);
    if min > max {
        return json!({"ok": false});
    }
    let periods_per_second = if is_linux { 20 } else { 100 };
    let target = if is_linux && sample_rate == 48_000 {
        LINUX_48K_PERIOD
    } else {
        sample_rate / periods_per_second
    };
    let frames = target.clamp(min, max);
    let callback_duration = Duration::from_secs_f64(f64::from(frames) / f64::from(sample_rate));
    let packing_duration = Duration::from_secs_f64(BLOCK as f64 / f64::from(sample_rate));
    let queue_duration = packing_duration * QUEUE_CAPACITY as u32;
    if callback_duration + packing_duration + DEVICE_SERVICE_INTERVAL >= MAX_CAPTURE_AGE
        || queue_duration <= DEVICE_SERVICE_INTERVAL
    {
        return json!({"ok": false});
    }
    json!({"ok": true, "frames": frames})
}

fn buffer_capacity(rate: u32) -> u64 {
    let budget = MAX_PROCESSING_DELAY + SEND_TIMEOUT + 2 * DEVICE_SERVICE_INTERVAL;
    let samples = (u128::from(rate) * budget.as_nanos()).div_ceil(1_000_000_000);
    (samples as usize + MAX_CALLBACK_FRAMES + BLOCK).div_ceil(BLOCK) as u64
}

fn playback_limit(rate: u32, is_linux: bool) -> u32 {
    let windows_per_second = if is_linux { 10 } else { 25 };
    let budget = if is_linux && rate == 48_000 {
        LINUX_48K_LIMIT
    } else {
        rate / windows_per_second
    };
    budget.min((BLOCK * QUEUE_CAPACITY) as u32)
}

fn validate_sdp_candidates(sdp: &str) -> Value {
    if sdp.is_empty() {
        return json!({"ok": false, "err": "invalid voice answer"});
    }
    let mut has_v = false;
    let mut has_o = false;
    let mut has_s = false;
    let mut in_media = false;
    let mut total = 0usize;
    let mut seen = HashSet::new();
    let mut candidates = Vec::new();
    for raw_line in sdp.split('\n') {
        let line = raw_line.strip_suffix('\r').unwrap_or(raw_line);
        if line.is_empty() {
            continue;
        }
        let bytes = line.as_bytes();
        if bytes.len() < 2 || bytes[1] != b'=' {
            return json!({"ok": false, "err": "invalid voice answer"});
        }
        match bytes[0] {
            b'v' => has_v = true,
            b'o' => has_o = true,
            b's' => has_s = true,
            b'm' => in_media = true,
            b'a' if in_media => {
                let attr = &line[2..];
                if attr == "candidate" {
                    if total >= MAX_REMOTE_CANDIDATES {
                        return json!({"ok": false, "err": "too many voice candidates"});
                    }
                    return json!({"ok": false, "err": "invalid voice candidate"});
                }
                if let Some(val) = attr.strip_prefix("candidate:") {
                    if total >= MAX_REMOTE_CANDIDATES {
                        return json!({"ok": false, "err": "too many voice candidates"});
                    }
                    total += 1;
                    let parts: Vec<&str> = val.split_whitespace().collect();
                    if parts.len() < 8 || parts[6] != "typ" {
                        return json!({"ok": false, "err": "invalid voice candidate"});
                    }
                    let Ok(comp) = parts[1].parse::<u16>() else {
                        return json!({"ok": false, "err": "invalid voice candidate"});
                    };
                    if comp == 0 || comp > 256 || parts[3].parse::<u32>().is_err() || parts[5].parse::<u16>().is_err() {
                        return json!({"ok": false, "err": "invalid voice candidate"});
                    }
                    let tr = parts[2].to_ascii_uppercase();
                    if tr != "UDP" && tr != "TCP" {
                        return json!({"ok": false, "err": "invalid voice candidate"});
                    }
                    if !matches!(parts[7], "host" | "srflx" | "prflx" | "relay") {
                        return json!({"ok": false, "err": "invalid voice candidate"});
                    }
                    if comp == 1 && seen.insert(val.to_string()) {
                        candidates.push(format!("candidate:{val}"));
                    }
                }
            }
            _ => {}
        }
    }
    if !has_v || !has_o || !has_s {
        return json!({"ok": false, "err": "invalid voice answer"});
    }
    json!({"ok": true, "candidates": candidates})
}

fn rtp_roundtrip(pt: u8, seq: u16, ts: u32, ssrc: u32, payload: Vec<u8>) -> Value {
    let mut bytes = Vec::with_capacity(12 + payload.len());
    bytes.push(0x80);
    bytes.push(pt & 0x7F);
    bytes.extend_from_slice(&seq.to_be_bytes());
    bytes.extend_from_slice(&ts.to_be_bytes());
    bytes.extend_from_slice(&ssrc.to_be_bytes());
    bytes.extend_from_slice(&payload);
    json!({"size": bytes.len(), "bytes": bytes})
}

fn audio_track_grid(times_ms: &[u64]) -> Value {
    let base = Instant::now();
    let mut end: Option<Instant> = None;
    let mut rtp_ts: u32 = 0;
    let mut timestamps = Vec::new();
    let mut advances = 0u64;
    let duration = Duration::from_millis(20);
    for &t_ms in times_ms {
        let at = base + Duration::from_millis(t_ms);
        let elapsed = end.map(|e| at.saturating_duration_since(e)).unwrap_or_default();
        let skipped_ms = (elapsed.as_millis() / duration.as_millis() * duration.as_millis()) as u64;
        let skipped = Duration::from_millis(skipped_ms);
        if skipped_ms > 0 {
            let pkts = skipped_ms / 20;
            advances += pkts;
            rtp_ts = rtp_ts.wrapping_add((pkts * 960) as u32);
        }
        timestamps.push(rtp_ts);
        rtp_ts = rtp_ts.wrapping_add(960);
        end = Some(end.unwrap_or(at) + skipped + duration);
    }
    let final_end_ms = end.map(|e| e.duration_since(base).as_millis() as u64);
    json!({"timestamps": timestamps, "advances": advances, "endMs": final_end_ms})
}

fn record_peak_u16(samples: &[f32]) -> u16 {
    let mut peak = 0u16;
    for &s in samples {
        let v = (s.abs().min(1.0) * f32::from(u16::MAX)) as u16;
        if v > peak {
            peak = v;
        }
    }
    peak
}

fn handle(op: &str, data: &Value) -> Value {
    match op {
        "input_channel_f32" => {
            let selected = data["selected"].as_array().map(|arr| {
                arr.iter().map(|v| v.as_u64().unwrap() as u16).collect()
            });
            let channels = data["channels"].as_u64().unwrap() as u16;
            let frame: Vec<f32> = data["frame"]
                .as_array()
                .unwrap()
                .iter()
                .map(|v| v.as_f64().unwrap() as f32)
                .collect();
            input_channel_mix(selected, channels, &frame)
        }
        "input_channel_i16" => {
            let selected = data["selected"].as_array().map(|arr| {
                arr.iter().map(|v| v.as_u64().unwrap() as u16).collect()
            });
            let channels = data["channels"].as_u64().unwrap() as u16;
            let frame: Vec<i16> = data["frame"]
                .as_array()
                .unwrap()
                .iter()
                .map(|v| v.as_i64().unwrap() as i16)
                .collect();
            input_channel_i16(selected, channels, &frame)
        }
        "clock" => clock_timestamp_at(
            data["frequency"].as_u64().unwrap(),
            data["callbackNs"].as_u64().unwrap(),
            data["captureNs"].as_u64().unwrap(),
            data["ticks"].as_u64().unwrap(),
        ),
        "boundary" => capture_boundary_seq(data["events"].as_array().unwrap()),
        "stream_config" => bounded_stream_config(
            data["channels"].as_u64().unwrap() as u16,
            data["sampleRate"].as_u64().unwrap() as u32,
            data["minFrames"].as_u64().unwrap() as u32,
            data["maxFrames"].as_u64().unwrap() as u32,
            data["isLinux"].as_bool().unwrap(),
        ),
        "buffer_cap" => {
            let rate = data["rate"].as_u64().unwrap() as u32;
            let is_linux = data["isLinux"].as_bool().unwrap();
            json!({
                "capacity": buffer_capacity(rate),
                "playbackLimit": playback_limit(rate, is_linux),
            })
        }
        "sdp_candidates" => validate_sdp_candidates(data["sdp"].as_str().unwrap()),
        "rtp" => rtp_roundtrip(
            data["pt"].as_u64().unwrap() as u8,
            data["seq"].as_u64().unwrap() as u16,
            data["ts"].as_u64().unwrap() as u32,
            data["ssrc"].as_u64().unwrap() as u32,
            data["payload"]
                .as_array()
                .unwrap()
                .iter()
                .map(|v| v.as_u64().unwrap() as u8)
                .collect(),
        ),
        "track_grid" => {
            let times: Vec<u64> = data["timesMs"]
                .as_array()
                .unwrap()
                .iter()
                .map(|v| v.as_u64().unwrap())
                .collect();
            audio_track_grid(&times)
        }
        "peak" => {
            let samples: Vec<f32> = data["samples"]
                .as_array()
                .unwrap()
                .iter()
                .map(|v| v.as_f64().unwrap() as f32)
                .collect();
            json!({"peak": record_peak_u16(&samples)})
        }
        "exit_stages" => {
            // Link and exercise real codex-realtime-webrtc wire types & HelperExitStage codes.
            let _ = encode_frame(&Message::Ready {}).unwrap();
            let _ = (
                AudioControls { microphone_muted: true, speaker_suppressed: true },
                AudioDevice { name: String::new(), channels: 1, is_default: false },
                AudioDeviceSelection::default(),
                SessionDescription::try_from("v=0\r\n".to_string()).unwrap(),
            );
            let codes = [
                HelperExitStage::Playout.code(),
                HelperExitStage::Render.code(),
                HelperExitStage::Capture.code(),
                HelperExitStage::Device.code(),
                HelperExitStage::Send.code(),
            ];
            json!({"codes": codes})
        }
        other => panic!("unknown op {other}"),
    }
}

fn main() {
    let stdin = io::stdin();
    let mut out = io::BufWriter::new(io::stdout().lock());
    for line in stdin.lock().lines() {
        let line = line.unwrap();
        let line = line.trim();
        if line.is_empty() {
            continue;
        }
        let (op, rest) = line.split_once(' ').unwrap();
        let data: Value = serde_json::from_str(rest).unwrap();
        let res = handle(op, &data);
        writeln!(out, "{}", serde_json::to_string(&res).unwrap()).unwrap();
    }
    out.flush().unwrap();
}
