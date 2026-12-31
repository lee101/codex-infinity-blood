use codex_user_verification::{
    UserVerificationCancellationReason, UserVerificationError, UserVerificationFailureReason,
    UserVerificationKeyInfo, UserVerificationKeyNamespace, UserVerificationRequest,
    UserVerificationRequestGuard, UserVerificationUnavailableReason, device_supported,
    platform_provider, platform_supported,
};
use p256::ProjectivePoint;
use p256::elliptic_curve::sec1::ToEncodedPoint;
use std::io::BufRead;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};

fn fixtures() {
    // Public multiples of the standard generator, without key generation or disk I/O.
    let mut point = ProjectivePoint::GENERATOR;
    for _ in 0..32 {
        for compressed in [true, false] {
            let sec1 = point.to_affine().to_encoded_point(compressed);
            println!("{}", hex::encode(sec1.as_bytes()));
        }
        point += ProjectivePoint::GENERATOR;
    }
}

fn result<T>(outcome: Result<T, UserVerificationError>) -> &'static str {
    match outcome {
        Err(UserVerificationError::Unavailable {
            reason: UserVerificationUnavailableReason::ProviderUnavailable,
            ..
        }) => "unavailable",
        Err(UserVerificationError::Cancelled {
            reason: UserVerificationCancellationReason::Interrupted,
            ..
        }) => "interrupted",
        _ => panic!("unexpected Linux provider result"),
    }
}

fn provider() {
    println!("platform {}", platform_supported());
    println!("device {}", device_supported());
    let provider = platform_provider(UserVerificationKeyNamespace::new("fixture"));
    let request = UserVerificationRequest {
        challenge: vec![1],
        title: "Test".into(),
        description: "Check the unsupported provider".into(),
    };
    let active = UserVerificationRequestGuard::default();
    let cancelled = UserVerificationRequestGuard::default();
    cancelled.clone().cancel();
    let identity = Arc::new(AtomicBool::new(true));
    let captured = Arc::clone(&identity);
    let inactive =
        UserVerificationRequestGuard::with_activity_check(move || captured.load(Ordering::Acquire));
    assert!(inactive.is_active());
    identity.store(false, Ordering::Release);
    assert!(!inactive.clone().is_active());
    identity.store(true, Ordering::Release);
    for (label, guard) in [
        ("active", active),
        ("cancelled", cancelled),
        ("inactive", inactive),
    ] {
        let status = match provider.status(&guard) {
            Ok(s) => {
                assert!(s.credential.is_none());
                assert_eq!(
                    s.unavailable_reason,
                    Some(UserVerificationUnavailableReason::ProviderUnavailable)
                );
                assert_eq!(
                    s.unavailable_message.as_deref(),
                    Some("this platform does not support user verification")
                );
                "absent"
            }
            err => result(err),
        };
        println!("{label} status {status}");
        println!("{label} ensure {}", result(provider.ensure_key(&guard)));
        println!("{label} delete {}", result(provider.delete(&guard)));
        println!(
            "{label} verify {}",
            result(provider.verify(&request, &guard))
        );
    }
}

fn main() {
    match std::env::args().nth(1).as_deref() {
        Some("provider") => provider(),
        Some("fixtures") => fixtures(),
        None => {
            for line in std::io::stdin().lock().lines() {
                let bytes = hex::decode(line.unwrap()).expect("expected hex input");
                match UserVerificationKeyInfo::from_sec1_public_key(&bytes) {
                    Ok(info) => println!(
                        "ok {} {} {}",
                        info.credential_id, info.algorithm, info.public_key
                    ),
                    Err(UserVerificationError::Failed {
                        reason: UserVerificationFailureReason::ProviderError,
                        ..
                    }) => println!("invalid"),
                    _ => panic!("unexpected public key error"),
                }
            }
        }
        _ => panic!("expected fixtures, provider or no arguments"),
    }
}
