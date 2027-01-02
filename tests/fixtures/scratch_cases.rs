use std::{env, fs};

#[test]
fn quota() {
    let dir = env::temp_dir();
    fs::write(dir.join("first"), vec![1; 600000]).unwrap();
    assert!(fs::write(dir.join("second"), vec![2; 500000]).is_err());
    assert!(fs::read(dir.join("second")).is_err());
    assert_eq!(fs::read(dir.join("first")).unwrap().len(), 600000);
    fs::remove_file(dir.join("first")).unwrap();
}

#[test]
fn unexpected_value() {
    assert_eq!(
        env::var("TITAN_FAKE_TEST_VALUE").ok(),
        Some("missing".to_owned())
    );
}
