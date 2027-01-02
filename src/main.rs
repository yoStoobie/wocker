mod cargo_worker;
mod plan;
mod provider;

use std::env;

fn main() {
    let args: Vec<_> = env::args_os().skip(1).collect();
    match args.as_slice() {
        [command, cargo, rustc, target] if command == "cargo-test" => {
            std::process::exit(
                cargo_worker::run(cargo.as_ref(), rustc.as_ref(), target.as_ref()).unwrap_or(1),
            );
        }
        [command] if command == "doctor" => {
            println!("{}", serde_json::to_string(&provider::probe()).unwrap());
        }
        [command, path] if command == "plan" => {
            let catalog =
                match env::var_os("TITAN_CATALOG").or_else(|| env::var_os("WOCKER_CATALOG")) {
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
        #[cfg(windows)]
        [command, path] if command == "broker-service" => {
            if titan::broker::windows::run_service(path).is_err() {
                eprintln!("Broker service failed to start");
                std::process::exit(1);
            }
        }
        #[cfg(windows)]
        [command, input] if command == "broker-status" || command == "broker-request" => {
            let result = if command == "broker-status" {
                input
                    .to_str()
                    .ok_or_else(|| std::io::Error::from(std::io::ErrorKind::InvalidInput))
                    .and_then(titan::broker::windows::status)
            } else {
                use std::io::Read;
                std::fs::File::open(input).and_then(|file| {
                    let mut payload = Vec::new();
                    file.take(4097).read_to_end(&mut payload)?;
                    titan::broker::windows::request(&payload)
                })
            };
            match result {
                Ok(response) => {
                    println!("{response}");
                    if response["code"] != "OK" && response["code"] != "STARTING" {
                        std::process::exit(1);
                    }
                }
                Err(error) => {
                    eprintln!("Broker request failed: {error}");
                    std::process::exit(1);
                }
            }
        }
        _ => {
            eprintln!(
                "Usage: titan doctor | titan plan job.json | titan cargo-test CARGO RUSTC TARGET | titan broker-status PROJECT | titan broker-request FILE"
            );
            std::process::exit(2);
        }
    }
}
