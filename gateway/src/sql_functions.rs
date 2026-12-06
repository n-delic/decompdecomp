//! The app's SQL functions, for the connections this process opens to write the app's databases.
//!
//! The app registers Python functions on every connection it opens (`payload_storage.register`) and its schema's triggers call them:
//! `reuse_trials`, `functions` and `attempts` have triggers that move text of 512 bytes or more into `text_payloads` through
//! `payload_digest`, `payload_pack` and `unhex`. SQLite compiles a trigger's body when it prepares the statement that fires it, so
//! on a connection without these functions *every* write to such a table fails ("no such function: payload_digest"), even of a
//! short value whose trigger would not run. A native search's remembered misses and records were lost that way.
//!
//! What is here is exactly what the schema's triggers use, with the app's semantics (tests/golden/sql_functions.json, made by
//! tools/gen_sql_golden.py from the app's own functions, and replayed by the tests below): a value that is not text is an error, as
//! Python's `str.encode` / `bytes.fromhex` make it, and NULL is NULL only where the app's function returns it. Functions only
//! reads need (`payload_read`, `header_*`, `repair_archive_*`, `repair_metadata`, `library_text`) are not here: no statement this
//! process runs uses them, and tests/test_gateway_sql_functions.py fails when a trigger on a table written here starts to.

use std::io::Write;

use flate2::write::ZlibEncoder;
use flate2::Compression;
use rusqlite::functions::FunctionFlags;
use rusqlite::types::ValueRef;
use rusqlite::{Connection, Error};
use sha2::{Digest, Sha256};

/// `payload_storage.FAST_PACK_BYTES`: above this many bytes the app packs at zlib level 1.
const FAST_PACK_BYTES: usize = 1024 * 1024;

/// The functions `register` installs, for the test that compares them with the app's schema.
pub const NAMES: [&str; 3] = ["payload_digest", "payload_pack", "unhex"];

fn failed(message: &str) -> Error {
    Error::UserFunctionError(message.to_string().into())
}

/// `payload_storage.digest`: the SHA-256 of the text's UTF-8, lowercase hex. NULL is NULL; anything but text is an error.
pub fn payload_digest(value: ValueRef) -> Result<Option<String>, Error> {
    match value {
        ValueRef::Null => Ok(None),
        ValueRef::Text(bytes) => {
            let digest = Sha256::digest(bytes);
            Ok(Some(digest.iter().map(|byte| format!("{byte:02x}")).collect()))
        }
        _ => Err(failed("payload_digest needs text")),
    }
}

/// `payload_storage.pack`: the text's UTF-8 as a zlib stream (level 1 above a mebibyte, the default level otherwise). NULL and anything
/// but text are errors, as `None.encode` is.
pub fn payload_pack(value: ValueRef) -> Result<Vec<u8>, Error> {
    let ValueRef::Text(bytes) = value else { return Err(failed("payload_pack needs text")) };
    let level = if bytes.len() > FAST_PACK_BYTES { Compression::new(1) } else { Compression::default() };
    let mut encoder = ZlibEncoder::new(Vec::new(), level);
    encoder.write_all(bytes).map_err(|error| failed(&error.to_string()))?;
    encoder.finish().map_err(|error| failed(&error.to_string()))
}

/// Python's `bytes.fromhex`: pairs of hex digits (either case), ASCII whitespace allowed between pairs and at either end, never inside
/// one. NULL is NULL; anything but text, an odd digit or a stray character is an error.
pub fn unhex(value: ValueRef) -> Result<Option<Vec<u8>>, Error> {
    let bytes = match value {
        ValueRef::Null => return Ok(None),
        ValueRef::Text(bytes) => bytes,
        _ => return Err(failed("unhex needs text")),
    };
    let digit = |byte: u8| (byte as char).to_digit(16).map(|digit| digit as u8);
    let (mut out, mut index) = (Vec::with_capacity(bytes.len() / 2), 0);
    while index < bytes.len() {
        if matches!(bytes[index], b' ' | b'\t' | b'\n' | b'\r' | 0x0b | 0x0c) {
            index += 1;
            continue;
        }
        let (Some(high), Some(low)) = (digit(bytes[index]), bytes.get(index + 1).copied().and_then(digit)) else {
            return Err(failed("non-hexadecimal number found in fromhex() arg"));
        };
        out.push(high << 4 | low);
        index += 2;
    }
    Ok(Some(out))
}

/// Install the functions on `connection`. Safe to call twice.
pub fn register(connection: &Connection) -> rusqlite::Result<()> {
    let flags = FunctionFlags::SQLITE_UTF8 | FunctionFlags::SQLITE_DETERMINISTIC;
    connection.create_scalar_function("payload_digest", 1, flags, |context| payload_digest(context.get_raw(0)))?;
    connection.create_scalar_function("payload_pack", 1, flags, |context| payload_pack(context.get_raw(0)))?;
    connection.create_scalar_function("unhex", 1, flags, |context| unhex(context.get_raw(0)))?;
    Ok(())
}

/// `Connection::open` with the app's functions, for a connection that writes.
pub fn open(path: &std::path::Path) -> Result<Connection, String> {
    let connection = Connection::open(path).map_err(|error| format!("cannot open {}: {error}", path.display()))?;
    register(&connection).map_err(|error| format!("cannot register the app's SQL functions: {error}"))?;
    Ok(connection)
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use serde_json::Value;

    /// The app's schema for the tables written here, with their triggers (tools/gen_sql_golden.py).
    pub const APP_SCHEMA: &str = include_str!("../../tests/golden/reuse_trials_schema.sql");
    const GOLDEN: &str = include_str!("../../tests/golden/sql_functions.json");

    fn golden() -> Value {
        serde_json::from_str(GOLDEN).unwrap()
    }

    fn sql_value(value: &Value) -> rusqlite::types::Value {
        use rusqlite::types::Value as Sql;
        match value["t"].as_str().unwrap() {
            "null" => Sql::Null,
            "int" => Sql::Integer(value["v"].as_i64().unwrap()),
            "real" => Sql::Real(value["v"].as_f64().unwrap()),
            "blob" => Sql::Blob((0..value["v"].as_str().unwrap().len() / 2)
                .map(|i| u8::from_str_radix(&value["v"].as_str().unwrap()[2 * i..2 * i + 2], 16).unwrap()).collect()),
            _ => Sql::Text(value["v"].as_str().unwrap().to_string()),
        }
    }

    fn registered() -> Connection {
        let connection = Connection::open_in_memory().unwrap();
        register(&connection).unwrap();
        connection
    }

    #[test]
    fn each_function_answers_as_the_apps_does() {
        let connection = registered();
        let cases = golden();
        let mut checked = 0;
        for case in cases["functions"].as_array().unwrap() {
            let name = case["fn"].as_str().unwrap();
            let argument = sql_value(&case["arg"]);
            let answer = connection.query_row(&format!("SELECT {name}(?1)"), [&argument], |row| row.get::<_, rusqlite::types::Value>(0));
            let label = format!("{name}({:?})", case["arg"]);
            if case.get("error").is_some() {
                assert!(answer.is_err(), "{label} must be an error, as the app's is; got {answer:?}");
            } else if let Some(text) = case.get("inflates_to") {
                let rusqlite::types::Value::Blob(packed) = answer.unwrap() else { panic!("{label}: not a blob") };
                let mut out = String::new();
                std::io::Read::read_to_string(&mut flate2::read::ZlibDecoder::new(&packed[..]), &mut out).unwrap();
                assert_eq!(Some(out.as_str()), text.as_str(), "{label}");
            } else {
                assert_eq!(answer.unwrap(), sql_value(&case["result"]), "{label}");
            }
            checked += 1;
        }
        assert!(checked >= 25, "the golden file has {checked} cases");
    }

    #[test]
    fn exactly_the_functions_the_schemas_triggers_use_are_registered() {
        let connection = registered();
        let mut names: Vec<String> = connection.prepare("SELECT name FROM pragma_function_list WHERE name IN ('payload_digest','payload_pack','unhex','payload_read')")
            .unwrap().query_map([], |row| row.get(0)).unwrap().map(Result::unwrap).collect();
        names.sort();
        names.dedup();
        let wanted: Vec<String> = golden()["registered"].as_array().unwrap().iter().map(|name| name.as_str().unwrap().to_string()).collect();
        assert_eq!(names, wanted);
        assert_eq!(NAMES.to_vec(), wanted.iter().map(String::as_str).collect::<Vec<_>>());
    }

    /// The reproduction: without the functions, any write to a table whose triggers call them fails to PREPARE, so even a feedback too short
    /// for the trigger to run is lost ("no such function: payload_digest": what a native search logged as 4 candidates not remembered).
    #[test]
    fn without_the_functions_a_write_to_reuse_trials_fails_even_for_a_short_feedback() {
        let bare = Connection::open_in_memory().unwrap();
        bare.execute_batch(APP_SCHEMA).unwrap();
        let error = bare.execute("INSERT INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(1,'s','miss','r','12')", []).unwrap_err();
        assert!(error.to_string().contains("no such function"), "{error}");
        let with = registered();
        with.execute_batch(APP_SCHEMA).unwrap();
        with.execute("INSERT INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(1,'s','miss','r','12')", []).unwrap();
    }

    /// Parity with the app's own triggers: 600 bytes of feedback become the blob key of a `text_payloads` row, exactly as the app's functions
    /// leave them (the compressed bytes may differ between zlib builds; the text they inflate to, the key and the size may not).
    #[test]
    fn the_apps_triggers_leave_the_same_rows_with_the_gateways_functions() {
        let golden = golden();
        let expected = &golden["trigger"];
        let connection = registered();
        connection.execute_batch(APP_SCHEMA).unwrap();
        connection.execute("INSERT INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(1,'sig','miss','r',?1)",
            [expected["feedback_in"].as_str().unwrap()]).unwrap();
        let stored: Vec<u8> = connection.query_row("SELECT feedback FROM reuse_trials", [], |row| row.get(0)).unwrap();
        let hex: String = stored.iter().map(|byte| format!("{byte:02x}")).collect();
        assert_eq!(hex, expected["feedback_stored_hex"].as_str().unwrap());
        let payloads: Vec<(String, Vec<u8>, i64)> = connection.prepare("SELECT hash,payload,raw_bytes FROM text_payloads").unwrap()
            .query_map([], |row| Ok((row.get(0)?, row.get(1)?, row.get(2)?))).unwrap().map(Result::unwrap).collect();
        assert_eq!(payloads.len(), expected["payloads"].as_array().unwrap().len());
        for ((hash, packed, raw), want) in payloads.iter().zip(expected["payloads"].as_array().unwrap()) {
            let mut text = String::new();
            std::io::Read::read_to_string(&mut flate2::read::ZlibDecoder::new(&packed[..]), &mut text).unwrap();
            assert_eq!((hash.as_str(), text.as_str(), *raw), (want["hash"].as_str().unwrap(), want["text"].as_str().unwrap(), want["raw_bytes"].as_i64().unwrap()));
        }
    }
}
