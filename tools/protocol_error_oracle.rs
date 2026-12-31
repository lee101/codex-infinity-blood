use http::StatusCode;
use serde_json::{Value, json};
use std::io;

include!("unexpected.rs");

fn main() {
    let cases: Vec<Value> = serde_json::from_reader(io::stdin()).unwrap();
    for case in cases {
        let field = |key: &str| case[key].as_str().map(str::to_owned);
        let response = UnexpectedResponseError {
            status: http::StatusCode::from_u16(case["status"].as_u64().unwrap() as u16).unwrap(),
            body: field("body").unwrap(),
            user_message: field("user_message"),
            url: field("url"),
            cf_ray: field("cf_ray"),
            request_id: field("request_id"),
            identity_authorization_error: field("identity_authorization_error"),
            identity_error_code: field("identity_error_code"),
        };
        println!(
            "{}",
            json!([response.extract_error_message(), response.to_string()])
        );
    }
}
