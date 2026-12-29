mod provider;

use std::env;

fn main() {
    let args: Vec<_> = env::args_os().skip(1).collect();
    match args.as_slice() {
        [command] if command == "doctor" => {
            println!("{}", serde_json::to_string(&provider::probe()).unwrap());
        }
        _ => {
            eprintln!("Usage: wocker doctor");
            std::process::exit(2);
        }
    }
}
