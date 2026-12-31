mod agent_path;

use agent_path::AgentPath;
use std::io::BufRead;

fn main() {
    for line in std::io::stdin().lock().lines() {
        let [op, base, arg]: [String; 3] = serde_json::from_str(&line.unwrap()).unwrap();
        let base = AgentPath::from_string(base).expect("invalid fixture base");
        let result = match op.as_str() {
            "parse" => AgentPath::from_string(arg),
            "join" => base.join(&arg),
            "resolve" => base.resolve(&arg),
            "json" => serde_json::from_str(&arg).map_err(|_| "invalid".to_string()),
            _ => panic!("unknown operation: {op}"),
        };
        let row = match result {
            Ok(path) => vec![
                path.as_str().to_owned(),
                path.name().to_owned(),
                path.is_root().to_string(),
                serde_json::to_string(&path).unwrap(),
            ],
            Err(error) => vec![error],
        };
        println!("{}", serde_json::to_string(&row).unwrap());
    }
}
