include!(env!("CIB_REDACTED_RS"));

fn main() {
    let sample = "fixture-only 猫";
    let inner = RedactedString::from(sample);
    let wrapped = SerdeRedactedString::from(inner.clone());
    let mut changed = RedactedString::default();
    changed.push_str(sample);
    assert!(changed == inner);
    assert_eq!(changed.into_inner(), sample);
    let value = serde_json::json!({
        "schema": schemars::schema_for!(RedactedString),
        "inner": inner,
        "outer": wrapped,
        "debugInner": format!("{inner:?}"),
        "debugOuter": format!("{wrapped:?}"),
        "placeholder": SerdeRedactedString::PLACEHOLDER,
    });
    println!("{value}");
}
