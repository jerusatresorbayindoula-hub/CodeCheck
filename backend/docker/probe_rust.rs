// Sonde isolee CodeCheck pour Rust (compilee en /opt/codecheck/cc_rust_probe)
// Genere un harness Rust dans /tmp sans JAMAIS y injecter CODECHECK_PROBE_MARKER (A02),
// compile avec rustc --edition 2021, et capture panics + retour JSON RFC 8259 (A26).
use std::env;
use std::fs;
use std::path::{Component, Path, PathBuf};
use std::process::Command;

fn marker() -> String {
    env::var("CODECHECK_PROBE_MARKER").unwrap_or_else(|_| "___CODECHECK_PROBE_JSON___".to_string())
}

fn json_escape(s: &str) -> String {
    let mut out = String::from("\"");
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{0008}' => out.push_str("\\b"),
            '\u{000c}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn emit_err(m: &str, exc: &str) {
    println!(
        "\n{}\n{{\"ok\":false,\"value\":null,\"exception\":{}}}",
        m,
        json_escape(exc)
    );
}

fn resolve_safe(workspace: &Path, raw: &str) -> Result<PathBuf, &'static str> {
    let cleaned = raw.trim().replace('\\', "/");
    let cleaned = cleaned.trim_start_matches("./");
    if cleaned.is_empty() || cleaned.starts_with('/') || cleaned.contains(':') || cleaned.contains('\0') {
        return Err("InvalidTargetPath");
    }
    let rel = Path::new(cleaned);
    for comp in rel.components() {
        if matches!(comp, Component::ParentDir | Component::RootDir | Component::Prefix(_)) {
            return Err("InvalidTargetPath");
        }
    }
    let candidate = workspace.join(rel);
    let meta = fs::symlink_metadata(&candidate).map_err(|_| "TargetFileNotFoundError")?;
    if meta.file_type().is_symlink() {
        return Err("InvalidTargetPath");
    }
    let resolved = fs::canonicalize(&candidate).map_err(|_| "InvalidTargetPath")?;
    let root_real = fs::canonicalize(workspace).map_err(|_| "InvalidTargetPath")?;
    if !resolved.starts_with(&root_real) {
        return Err("InvalidTargetPath");
    }
    Ok(resolved)
}

// Decoupe un tableau JSON de premier niveau `[a, [1,2], "x"]` en elements bruts
fn split_json_array(raw: &str) -> Result<Vec<String>, &'static str> {
    let s = raw.trim();
    if !s.starts_with('[') || !s.ends_with(']') {
        return Err("InvalidProbeArgs");
    }
    let inner = s[1..s.len() - 1].trim();
    if inner.is_empty() {
        return Ok(vec![]);
    }
    let mut items = Vec::new();
    let mut cur = String::new();
    let mut depth = 0i32;
    let mut in_str = false;
    let mut esc = false;
    for ch in inner.chars() {
        if in_str {
            cur.push(ch);
            if esc {
                esc = false;
            } else if ch == '\\' {
                esc = true;
            } else if ch == '"' {
                in_str = false;
            }
            continue;
        }
        match ch {
            '"' => {
                in_str = true;
                cur.push(ch);
            }
            '[' | '{' => {
                depth += 1;
                cur.push(ch);
            }
            ']' | '}' => {
                depth -= 1;
                cur.push(ch);
            }
            ',' if depth == 0 => {
                items.push(cur.trim().to_string());
                cur.clear();
            }
            _ => cur.push(ch),
        }
    }
    if !cur.trim().is_empty() {
        items.push(cur.trim().to_string());
    }
    Ok(items)
}

// Saute un token non-code Rust a l'index octet `i` (commentaire //, /* */ imbrique, chaine, raw string, char).
// Retourne Some(new_index) si un tel token a ete consomme, sinon None.
fn skip_rust_non_code(src: &str, i: usize) -> Option<usize> {
    let bytes = src.as_bytes();
    let n = bytes.len();
    if i >= n {
        return None;
    }
    // Commentaire ligne //
    if i + 1 < n && bytes[i] == b'/' && bytes[i + 1] == b'/' {
        let mut j = i + 2;
        while j < n && bytes[j] != b'\n' {
            j += 1;
        }
        return Some(j);
    }
    // Commentaire bloc /* ... */ (supporte l'imbrication Rust)
    if i + 1 < n && bytes[i] == b'/' && bytes[i + 1] == b'*' {
        let mut j = i + 2;
        let mut depth = 1i32;
        while j + 1 < n && depth > 0 {
            if bytes[j] == b'/' && bytes[j + 1] == b'*' {
                depth += 1;
                j += 2;
            } else if bytes[j] == b'*' && bytes[j + 1] == b'/' {
                depth -= 1;
                j += 2;
            } else {
                j += 1;
            }
        }
        return Some(if depth == 0 { j } else { n });
    }
    // Raw string r"..." / r#"..."# / br#"..."#
    let raw_start = if bytes[i] == b'r' {
        Some(i + 1)
    } else if bytes[i] == b'b' && i + 1 < n && bytes[i + 1] == b'r' {
        Some(i + 2)
    } else {
        None
    };
    if let Some(mut j) = raw_start {
        let prev_ident = i > 0 && (bytes[i - 1].is_ascii_alphanumeric() || bytes[i - 1] == b'_');
        if !prev_ident {
            let mut hashes = 0usize;
            while j < n && bytes[j] == b'#' {
                hashes += 1;
                j += 1;
            }
            if j < n && bytes[j] == b'"' {
                j += 1;
                while j < n {
                    if bytes[j] == b'"' {
                        let mut k = j + 1;
                        let mut matched = 0usize;
                        while matched < hashes && k < n && bytes[k] == b'#' {
                            matched += 1;
                            k += 1;
                        }
                        if matched == hashes {
                            return Some(k);
                        }
                    }
                    j += 1;
                }
                return Some(n);
            }
        }
    }
    // Chaine normale "..." (ou b"...")
    let str_quote = if bytes[i] == b'"' {
        Some(i)
    } else if bytes[i] == b'b' && i + 1 < n && bytes[i + 1] == b'"' {
        let prev_ident = i > 0 && (bytes[i - 1].is_ascii_alphanumeric() || bytes[i - 1] == b'_');
        if !prev_ident { Some(i + 1) } else { None }
    } else {
        None
    };
    if let Some(q) = str_quote {
        let mut j = q + 1;
        while j < n {
            if bytes[j] == b'\\' {
                j += 2;
                continue;
            }
            if bytes[j] == b'"' {
                return Some(j + 1);
            }
            j += 1;
        }
        return Some(n);
    }
    // Litteral char 'x' / '\n' / '\u{...}' (sans confondre avec une lifetime 'a / 'static)
    if bytes[i] == b'\'' {
        let after = &src[i + 1..];
        let mut chars = after.char_indices();
        if let Some((_, first)) = chars.next() {
            if first == '\\' {
                for (off, ch) in chars {
                    if ch == '\'' {
                        return Some(i + 1 + off + 1);
                    }
                    if ch == '\n' || off > 14 {
                        break;
                    }
                }
            } else if first != '\'' && first != '\n' {
                if let Some((off, second)) = chars.next() {
                    if second == '\'' {
                        return Some(i + 1 + off + 1);
                    }
                }
            }
        }
    }
    None
}

fn strip_rust_comments_and_strings(src: &str) -> String {
    let mut out = String::with_capacity(src.len());
    let mut i = 0usize;
    while i < src.len() {
        if let Some(end) = skip_rust_non_code(src, i) {
            for ch in src[i..end].chars() {
                out.push(if ch == '\n' { '\n' } else { ' ' });
            }
            i = end;
        } else {
            let ch = src[i..].chars().next().unwrap();
            out.push(ch);
            i += ch.len_utf8();
        }
    }
    out
}

fn extract_param_types(source: &str, func_name: &str) -> Vec<String> {
    let cleaned = strip_rust_comments_and_strings(source);
    let needle = format!("fn {}", func_name);
    let mut search_from = 0usize;
    let mut found_after: Option<&str> = None;
    while let Some(rel) = cleaned[search_from..].find(&needle) {
        let start = search_from + rel;
        let after_name = &cleaned[start + needle.len()..];
        let next_ch = after_name.chars().next();
        let valid_boundary = matches!(next_ch, Some('(' | '<' | ' ' | '\t' | '\n' | '\r'));
        let prev_ok = start == 0
            || !cleaned[..start]
                .chars()
                .next_back()
                .map(|c| c.is_ascii_alphanumeric() || c == '_')
                .unwrap_or(false);
        if valid_boundary && prev_ok {
            found_after = Some(after_name);
            break;
        }
        search_from = start + needle.len();
    }
    let rest = match found_after {
        Some(r) => r,
        None => return vec![],
    };
    // Saute un eventuel bloc generique <...> avant '('
    let mut open_idx: Option<usize> = None;
    let mut angle_depth = 0i32;
    for (idx, ch) in rest.char_indices() {
        match ch {
            '<' => angle_depth += 1,
            '>' if angle_depth > 0 => angle_depth -= 1,
            '(' if angle_depth == 0 => {
                open_idx = Some(idx);
                break;
            }
            '{' if angle_depth == 0 => break,
            _ => {}
        }
    }
    let open = match open_idx {
        Some(i) => i,
        None => return vec![],
    };
    // A26 : appariement des parentheses par profondeur (supporte les parametres tuples `(i32, i32)`)
    let after = &rest[open + 1..];
    let mut paren_depth = 1i32;
    let mut close_idx: Option<usize> = None;
    for (idx, ch) in after.char_indices() {
        match ch {
            '(' => paren_depth += 1,
            ')' => {
                paren_depth -= 1;
                if paren_depth == 0 {
                    close_idx = Some(idx);
                    break;
                }
            }
            _ => {}
        }
    }
    let close = match close_idx {
        Some(i) => i,
        None => return vec![],
    };
    let params_str = after[..close].trim();
    if params_str.is_empty() {
        return vec![];
    }
    let mut out = Vec::new();
    let mut depth = 0i32;
    let mut cur = String::new();
    for ch in params_str.chars() {
        match ch {
            '<' | '[' | '(' => { depth += 1; cur.push(ch); }
            '>' | ']' | ')' => { depth -= 1; cur.push(ch); }
            ',' if depth == 0 => { out.push(cur.trim().to_string()); cur.clear(); }
            _ => cur.push(ch),
        }
    }
    if !cur.trim().is_empty() {
        out.push(cur.trim().to_string());
    }
    out.into_iter()
        .map(|p| p.splitn(2, ':').nth(1).unwrap_or("").trim().to_string())
        .collect()
}

// A26 : supprime les lifetimes Rust (`'a`, `'static`, `'_`) dans une signature de type
fn strip_rust_lifetimes(ty: &str) -> String {
    let chars: Vec<char> = ty.chars().collect();
    let mut out = String::new();
    let mut i = 0usize;
    while i < chars.len() {
        if chars[i] == '\'' {
            let mut j = i + 1;
            if j < chars.len() && (chars[j].is_ascii_alphabetic() || chars[j] == '_') {
                j += 1;
                while j < chars.len() && (chars[j].is_ascii_alphanumeric() || chars[j] == '_') {
                    j += 1;
                }
                i = j;
                continue;
            }
        }
        if !chars[i].is_whitespace() {
            out.push(chars[i]);
        }
        i += 1;
    }
    out
}

fn rust_expr_for_arg(raw_json: &str, ty: &str) -> String {
    let t = strip_rust_lifetimes(ty);
    let r = raw_json.trim();
    if t.starts_with("&mut[") || t.starts_with("&mutVec<") {
        let elem_ty = t
            .trim_start_matches("&mut[")
            .trim_start_matches("&mutVec<")
            .trim_end_matches(']')
            .trim_end_matches('>');
        let elems = split_json_array(r).unwrap_or_default();
        let mapped: Vec<String> = elems.iter().map(|e| rust_expr_for_arg(e, elem_ty)).collect();
        return format!("&mut vec![{}]", mapped.join(", "));
    }
    if t.starts_with("&[") || t.starts_with("&Vec<") {
        let elem_ty = t
            .trim_start_matches("&[")
            .trim_start_matches("&Vec<")
            .trim_end_matches(']')
            .trim_end_matches('>');
        let elems = split_json_array(r).unwrap_or_default();
        let mapped: Vec<String> = elems.iter().map(|e| rust_expr_for_arg(e, elem_ty)).collect();
        return format!("&vec![{}]", mapped.join(", "));
    }
    if t.starts_with("Vec<") {
        let elem_ty = t.trim_start_matches("Vec<").trim_end_matches('>');
        let elems = split_json_array(r).unwrap_or_default();
        let mapped: Vec<String> = elems.iter().map(|e| rust_expr_for_arg(e, elem_ty)).collect();
        return format!("vec![{}]", mapped.join(", "));
    }
    if t == "String" {
        return format!("String::from({})", r);
    }
    if t == "&str" {
        return r.to_string();
    }
    if t == "f64" || t == "f32" {
        if !r.contains('.') && !r.contains('e') && !r.contains('E') {
            return format!("{}.0_{}", r, t);
        }
        return format!("{}_{}", r, t);
    }
    if matches!(t.as_str(), "i32" | "i64" | "isize" | "u32" | "u64" | "usize") {
        return format!("{}_{}", r, t);
    }
    r.to_string()
}

// A26 : supprime `fn main() { ... }` / `pub fn main() { ... }` en lexant chaines, raw strings, chars et commentaires
fn strip_student_main(src: &str) -> String {
    let mut out = String::with_capacity(src.len());
    let bytes = src.as_bytes();
    let n = bytes.len();
    let mut i = 0usize;
    while i < n {
        if let Some(end) = skip_rust_non_code(src, i) {
            out.push_str(&src[i..end]);
            i = end;
            continue;
        }
        let prev_ok = i == 0 || !(bytes[i - 1].is_ascii_alphanumeric() || bytes[i - 1] == b'_');
        let is_main = prev_ok
            && (src[i..].starts_with("pub fn main(")
                || src[i..].starts_with("pub fn main (")
                || src[i..].starts_with("fn main(")
                || src[i..].starts_with("fn main ("));
        if is_main {
            // Trouve l'accolade ouvrante de main() en sautant chaines et commentaires
            let mut j = i;
            let mut found_open: Option<usize> = None;
            while j < n {
                if let Some(end) = skip_rust_non_code(src, j) {
                    j = end;
                    continue;
                }
                if bytes[j] == b'{' {
                    found_open = Some(j);
                    break;
                }
                j += 1;
            }
            if let Some(open_brace) = found_open {
                let mut k = open_brace + 1;
                let mut depth = 1i32;
                while k < n && depth > 0 {
                    if let Some(end) = skip_rust_non_code(src, k) {
                        k = end;
                        continue;
                    }
                    if bytes[k] == b'{' {
                        depth += 1;
                    } else if bytes[k] == b'}' {
                        depth -= 1;
                    }
                    k += 1;
                }
                i = k;
                continue;
            }
        }
        let ch = src[i..].chars().next().unwrap();
        out.push(ch);
        i += ch.len_utf8();
    }
    out
}

fn main() {
    let m = marker();
    let args: Vec<String> = env::args().collect();
    if args.len() < 4 {
        emit_err(&m, "InvalidProbeArgs");
        return;
    }
    let raw_target = &args[1];
    let func_name = args[2].trim();
    if func_name.is_empty() || !func_name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') {
        emit_err(&m, "InvalidProbeArgs");
        return;
    }
    let parsed_args = match split_json_array(&args[3]) {
        Ok(v) => v,
        Err(e) => { emit_err(&m, e); return; }
    };

    let workspace = if Path::new("/workspace").is_dir() {
        PathBuf::from("/workspace")
    } else {
        env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
    };
    let resolved = match resolve_safe(&workspace, raw_target) {
        Ok(p) => p,
        Err(e) => { emit_err(&m, e); return; }
    };
    let student_src = match fs::read_to_string(&resolved) {
        Ok(s) => strip_student_main(&s),
        Err(_) => { emit_err(&m, "TargetFileNotFoundError"); return; }
    };

    let param_types = extract_param_types(&student_src, func_name);
    let call_args: Vec<String> = parsed_args
        .iter()
        .enumerate()
        .map(|(idx, raw)| {
            let ty = param_types.get(idx).map(|s| s.as_str()).unwrap_or("");
            rust_expr_for_arg(raw, ty)
        })
        .collect();

    let pid = std::process::id();
    let rs_path = format!("/tmp/cc_rust_h_{}.rs", pid);
    let bin_path = format!("/tmp/cc_rust_b_{}", pid);
    let res_path = format!("/tmp/cc_rust_r_{}.json", pid);

    // A02 : le marqueur nonce n'est JAMAIS present dans harness_src ; le binaire ecrit dans un fichier JSON dedie
    let harness_src = format!(
        r#"#![allow(dead_code, unused_variables, unused_imports)]
{student_src}

fn cc_json_str(s: &str) -> String {{
    let mut out = String::from("\"");
    for ch in s.chars() {{
        match ch {{
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
            '\u{{0008}}' => out.push_str("\\b"),
            '\u{{000c}}' => out.push_str("\\f"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{{:04x}}", c as u32)),
            c => out.push(c),
        }}
    }}
    out.push('"');
    out
}}

trait CcToJson {{
    fn cc_to_json(&self) -> (bool, String, Option<String>);
}}

impl CcToJson for i32 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for i64 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for isize {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for u32 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for u64 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for usize {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for f32 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ if self.is_finite() {{ (true, format!("{{}}", self), None) }} else {{ (true, cc_json_str(&format!("{{}}", self)), None) }} }} }}
impl CcToJson for f64 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ if self.is_finite() {{ (true, format!("{{}}", self), None) }} else {{ (true, cc_json_str(&format!("{{}}", self)), None) }} }} }}
impl CcToJson for bool {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for String {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, cc_json_str(self), None) }} }}
impl CcToJson for &str {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, cc_json_str(self), None) }} }}
impl<T: CcToJson> CcToJson for Vec<T> {{
    fn cc_to_json(&self) -> (bool, String, Option<String>) {{
        let parts: Vec<String> = self.iter().map(|x| x.cc_to_json().1).collect();
        (true, format!("[{{}}]", parts.join(",")), None)
    }}
}}
impl<T: CcToJson> CcToJson for Option<T> {{
    fn cc_to_json(&self) -> (bool, String, Option<String>) {{
        match self {{
            Some(v) => v.cc_to_json(),
            None => (true, "null".to_string(), None),
        }}
    }}
}}
impl<T: CcToJson, E: std::fmt::Debug> CcToJson for Result<T, E> {{
    fn cc_to_json(&self) -> (bool, String, Option<String>) {{
        match self {{
            Ok(v) => v.cc_to_json(),
            Err(_) => (false, "null".to_string(), Some("Err".to_string())),
        }}
    }}
}}

fn main() {{
    std::panic::set_hook(Box::new(|_| {{}}));
    let outcome = std::panic::catch_unwind(|| {{
        let res = {func_name}({call_args_str});
        res.cc_to_json()
    }});
    let payload = match outcome {{
        Ok((true, val_json, None)) => {{
            format!("{{{{\"ok\":true,\"value\":{{}},\"exception\":null}}}}", val_json)
        }}
        Ok((_, _, Some(exc))) => {{
            format!("{{{{\"ok\":false,\"value\":null,\"exception\":{{}}}}}}", cc_json_str(&exc))
        }}
        _ => "{{\"ok\":false,\"value\":null,\"exception\":\"PanicError\"}}".to_string(),
    }};
    let _ = std::fs::write({res_path_lit}, payload);
}}
"#,
        student_src = student_src,
        func_name = func_name,
        call_args_str = call_args.join(", "),
        res_path_lit = json_escape(&res_path),
    );

    if fs::write(&rs_path, harness_src).is_err() {
        emit_err(&m, "SandboxError");
        return;
    }

    let compile = Command::new("rustc")
        .env_remove("CODECHECK_PROBE_MARKER")
        .args(["--edition", "2021", &rs_path, "-o", &bin_path])
        .output();
    let _ = fs::remove_file(&rs_path);

    match compile {
        Ok(out) if out.status.success() => {
            let run = Command::new(&bin_path)
                .env_remove("CODECHECK_PROBE_MARKER")
                .output();
            let _ = fs::remove_file(&bin_path);
            let res_json = fs::read_to_string(&res_path).ok();
            let _ = fs::remove_file(&res_path);
            match (run, res_json) {
                (Ok(rout), Some(payload)) if rout.status.success() && payload.trim().starts_with('{') => {
                    println!("\n{}\n{}", m, payload.trim());
                }
                (Ok(_), _) => emit_err(&m, "PanicError"),
                (Err(_), _) => emit_err(&m, "SandboxError"),
            }
        }
        _ => {
            let _ = fs::remove_file(&bin_path);
            let _ = fs::remove_file(&res_path);
            emit_err(&m, "CompileError");
        }
    }
}
