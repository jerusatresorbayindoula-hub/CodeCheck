// Sonde isolee CodeCheck pour Rust (compilee en /opt/codecheck/cc_rust_probe)
// Genere un harness Rust dans /tmp, compile avec rustc --edition 2021, et capture panics + retour JSON.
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
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn emit_err(exc: &str) {
    println!(
        "\n{}\n{{\"ok\":false,\"value\":null,\"exception\":{}}}",
        marker(),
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
    let meta = fs::symlink_metadata(&candidate).map_err(|_| "FileNotFoundError")?;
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

fn extract_param_types(source: &str, func_name: &str) -> Vec<String> {
    let needle = format!("fn {}", func_name);
    let mut search_from = 0usize;
    let mut found_after: Option<&str> = None;
    while let Some(rel) = source[search_from..].find(&needle) {
        let start = search_from + rel;
        let after_name = &source[start + needle.len()..];
        let next_ch = after_name.chars().next();
        let valid_boundary = matches!(next_ch, Some('(' | '<' | ' ' | '\t' | '\n' | '\r'));
        let prev_ok = start == 0
            || !source[..start]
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
    let open = match rest.find('(') {
        Some(i) => i,
        None => return vec![],
    };
    let after = &rest[open + 1..];
    let close = match after.find(')') {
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

fn rust_expr_for_arg(raw_json: &str, ty: &str) -> String {
    let t = ty.replace(' ', "");
    let r = raw_json.trim();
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

// Supprime un eventuel `fn main() { ... }` ou `pub fn main() { ... }` du fichier etudiant
fn strip_student_main(src: &str) -> String {
    let mut out = String::new();
    let bytes = src.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        let is_main = src[i..].starts_with("pub fn main(")
            || src[i..].starts_with("pub fn main (")
            || src[i..].starts_with("fn main(")
            || src[i..].starts_with("fn main (");
        if is_main {
            if let Some(brace_rel) = src[i..].find('{') {
                let mut j = i + brace_rel + 1;
                let mut depth = 1i32;
                while j < bytes.len() && depth > 0 {
                    if bytes[j] == b'{' { depth += 1; }
                    else if bytes[j] == b'}' { depth -= 1; }
                    j += 1;
                }
                i = j;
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
    let args: Vec<String> = env::args().collect();
    if args.len() < 4 {
        emit_err("InvalidProbeArgs");
        return;
    }
    let raw_target = &args[1];
    let func_name = args[2].trim();
    if func_name.is_empty() || !func_name.chars().all(|c| c.is_ascii_alphanumeric() || c == '_') {
        emit_err("InvalidProbeArgs");
        return;
    }
    let parsed_args = match split_json_array(&args[3]) {
        Ok(v) => v,
        Err(e) => { emit_err(e); return; }
    };

    let workspace = if Path::new("/workspace").is_dir() {
        PathBuf::from("/workspace")
    } else {
        env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
    };
    let resolved = match resolve_safe(&workspace, raw_target) {
        Ok(p) => p,
        Err(e) => { emit_err(e); return; }
    };
    let student_src = match fs::read_to_string(&resolved) {
        Ok(s) => strip_student_main(&s),
        Err(_) => { emit_err("FileNotFoundError"); return; }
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

    let m = marker();
    let harness_src = format!(
        r#"#![allow(dead_code, unused_variables, unused_imports)]
{student_src}

trait CcToJson {{
    fn cc_to_json(&self) -> (bool, String, Option<String>);
}}

impl CcToJson for i32 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for i64 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for isize {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for u32 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for u64 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for usize {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for f32 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ if self.is_finite() {{ (true, format!("{{}}", self), None) }} else {{ (true, format!("\"{{}}\"", self), None) }} }} }}
impl CcToJson for f64 {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ if self.is_finite() {{ (true, format!("{{}}", self), None) }} else {{ (true, format!("\"{{}}\"", self), None) }} }} }}
impl CcToJson for bool {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, self.to_string(), None) }} }}
impl CcToJson for String {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, format!("{{:?}}", self), None) }} }}
impl CcToJson for &str {{ fn cc_to_json(&self) -> (bool, String, Option<String>) {{ (true, format!("{{:?}}", self), None) }} }}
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
    let marker = {marker_lit};
    std::panic::set_hook(Box::new(|_| {{}}));
    let outcome = std::panic::catch_unwind(|| {{
        let res = {func_name}({call_args_str});
        res.cc_to_json()
    }});
    match outcome {{
        Ok((true, val_json, None)) => {{
            println!("\n{{}}\n{{{{\"ok\":true,\"value\":{{}},\"exception\":null}}}}", marker, val_json);
        }}
        Ok((_, _, Some(exc))) => {{
            println!("\n{{}}\n{{{{\"ok\":false,\"value\":null,\"exception\":{{:?}}}}}}", marker, exc);
        }}
        _ => {{
            println!("\n{{}}\n{{{{\"ok\":false,\"value\":null,\"exception\":\"PanicError\"}}}}", marker);
        }}
    }}
}}
"#,
        student_src = student_src,
        marker_lit = json_escape(&m),
        func_name = func_name,
        call_args_str = call_args.join(", "),
    );

    let pid = std::process::id();
    let rs_path = format!("/tmp/cc_rust_h_{}.rs", pid);
    let bin_path = format!("/tmp/cc_rust_b_{}", pid);
    if fs::write(&rs_path, harness_src).is_err() {
        emit_err("SandboxError");
        return;
    }

    let compile = Command::new("rustc")
        .args(["--edition", "2021", &rs_path, "-o", &bin_path])
        .output();
    let _ = fs::remove_file(&rs_path);

    match compile {
        Ok(out) if out.status.success() => {
            let run = Command::new(&bin_path).output();
            let _ = fs::remove_file(&bin_path);
            match run {
                Ok(rout) => {
                    let stdout = String::from_utf8_lossy(&rout.stdout);
                    if let Some(pos) = stdout.rfind(&m) {
                        println!("\n{}", &stdout[pos..]);
                    } else {
                        emit_err("PanicError");
                    }
                }
                Err(_) => emit_err("SandboxError"),
            }
        }
        _ => {
            let _ = fs::remove_file(&bin_path);
            emit_err("CompileError");
        }
    }
}
