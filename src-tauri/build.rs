//! On macOS, compiles the Objective-C parts of the shell and links the frameworks they use.

fn main() {
    if std::env::var("CARGO_CFG_TARGET_OS").as_deref() == Ok("macos") {
        for name in ["notifications", "glass"] {
            let source = format!("src/{name}.m");
            println!("cargo:rerun-if-changed={source}");
            cc::Build::new()
                .file(&source)
                .flag("-fobjc-arc")
                .flag("-fblocks")
                .compile(&format!("sensor_{name}"));
        }
        for framework in ["AppKit", "Foundation", "UserNotifications"] {
            println!("cargo:rustc-link-lib=framework={framework}");
        }
    }
    tauri_build::build()
}
