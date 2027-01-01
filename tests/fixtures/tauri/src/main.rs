#![cfg_attr(windows, windows_subsystem = "windows")]

use tauri::{WebviewUrl, WebviewWindowBuilder};

fn main() {
    let mut context = tauri::generate_context!();
    let (version, page) = if cfg!(feature = "second") {
        ("2.0.0", "second.html")
    } else {
        ("1.0.0", "index.html")
    };
    context.package_info_mut().version = version.parse().unwrap();
    tauri::Builder::default()
        .setup(move |app| {
            WebviewWindowBuilder::new(app, "main", WebviewUrl::App(page.into()))
                .title(format!("Titan Window {version}"))
                .inner_size(1100.0, 710.0)
                .build()?;
            Ok(())
        })
        .run(context)
        .expect("window failed");
}
