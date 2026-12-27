include!(env!("CIB_JSON_TOML_RS"));

fn main() {
    for line in std::io::stdin().lines() {
        let json = serde_json::from_str(&line.unwrap()).unwrap();
        let value = json_to_toml(json);
        println!("{}", serde_json::to_string(&value).unwrap());
    }
}
