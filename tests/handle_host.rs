mod handles;
use handles::*;

fn main() -> Result<(), String> {
    assert!(try_create("error", &[]).unwrap_err().contains("error"));
    let mut live = create("?объект", &[0, 7, 0, 255])?;
    let mut bad = try_create("?bad", &[0])?;
    assert_eq!(label(&mut live)?, "объект");
    assert_eq!(fetch(&mut live)?, &[7, 0, 255]);
    assert!(fail(&mut live, "ожидается").unwrap_err().contains("ожидается"));
    assert!(crash(&mut bad).unwrap_err().contains("cache trap"));
    assert!(fetch(&mut bad).unwrap_err().contains("closed"));
    drop(bad);
    assert_eq!(replace_data(&mut live, &[0, 1, 2], false)?, &[1, 2]);
    std::thread::spawn(move || -> Result<(), String> {
        assert_eq!(fetch(&mut live)?, &[1, 2]);
        change(&mut live, &[0, 4])?;
        assert_eq!(fetch(&mut live)?, &[0, 4]);
        Ok(())
    }).join().unwrap()?;
    assert_eq!(ping(41)?, 42);
    Ok(())
}
