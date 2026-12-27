use codex_extension_items::{ExtensionItem, image_generation::*, sleep::*, web_search::*};
use serde_json::{Value, json};
use ts_rs::TS;
fn main() {
    macro_rules! contract {
        ($($t:ty),+) => {
            json!({$(stringify!($t): {
                "ts": <$t>::decl(),
                "inline": <$t>::inline(),
                "schema": schemars::schema_for!($t)
            }),+})
        }
    }
    let contracts = contract!(
        ExtensionItem,
        ImageGenerationItem,
        GeneratedImageRef,
        ImageGenerationFailure,
        ImageGenerationInputImage,
        SleepItem,
        WebSearchItem,
        WebSearchAction
    );
    println!("{contracts}");
    for line in std::io::stdin().lines() {
        let item = serde_json::from_str::<Value>(&line.unwrap())
            .ok()
            .and_then(|v| serde_json::from_value::<ExtensionItem>(v).ok());
        println!(
            "{}",
            serde_json::to_string(&item.map(|x| json!([x.id(), x]))).unwrap()
        );
    }
}
