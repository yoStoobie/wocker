mod plan;
mod provider;

use std::env;

fn main() {
    let args: Vec<_> = env::args_os().skip(1).collect();
    match args.as_slice() {
        [command] if command == "doctor" => {
            println!("{}", serde_json::to_string(&provider::probe()).unwrap());
        }
        [command, path] if command == "plan" => {
            let catalog = match env::var_os("WOCKER_CATALOG") {
                Some(path) => std::fs::read_to_string(path),
                None => Ok(include_str!("../examples/profiles.json").to_owned()),
            };
            let result = match (std::fs::read_to_string(path), catalog) {
                (Ok(input), Ok(catalog)) => {
                    let host = provider::probe();
                    plan::resolve(&input, &catalog, &host, provider::now())
                }
                (Err(_), _) => plan::refusal("REQUEST_UNREADABLE"),
                (_, Err(_)) => plan::refusal("CATALOG_UNREADABLE"),
            };
            println!("{result}");
            if result["eligible"] != true {
                std::process::exit(1);
            }
        }
        _ => {
            eprintln!("Usage: wocker doctor | wocker plan job.json");
            std::process::exit(2);
        }
    }
}
