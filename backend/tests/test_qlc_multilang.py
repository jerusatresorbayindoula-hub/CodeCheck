from app.questions.qlc_nextgen import (
    _generate_text_mutations,
    _instrument_multilang_loop_counter,
)


def test_text_mutations_generate_operator_changes_for_other_languages():
    fn = {"name": "calcul", "lineno": 2, "length": 4}
    source = "function calcul(x) {\n  if (x <= 10) {\n    return x + 1;\n  }\n}\n"
    mutations = _generate_text_mutations(source, fn, "javascript")
    assert any("x < 10" in code for code, _, _, _ in mutations)
    assert any("x - 1" in code for code, _, _, _ in mutations)


def test_loop_instrumentation_generates_wrapper_for_js_php_dart():
    js = "function calcul(x) {\n  for (let i = 0; i < x; i++) {\n    console.log(i);\n  }\n  return x;\n}\n"
    js_result = _instrument_multilang_loop_counter(
        js, {"name": "calcul", "lineno": 1, "length": 6, "args": ["x"]}, "javascript"
    )
    assert js_result is not None
    assert "__cc_count_iters_calcul" in js_result[0]
    assert "_cc_iter_box[0] += 1" in js_result[0]

    php = "<?php\nfunction calcul($x) {\n  for ($i = 0; $i < $x; $i++) {\n    echo $i;\n  }\n  return $x;\n}\n"
    php_result = _instrument_multilang_loop_counter(
        php, {"name": "calcul", "lineno": 2, "length": 6, "args": ["x"]}, "php"
    )
    assert php_result is not None
    assert "__cc_count_iters_calcul" in php_result[0]
    assert "$_cc_iter_box += 1" in php_result[0]

    dart = "int calcul(int x) {\n  for (int i = 0; i < x; i++) {\n    print(i);\n  }\n  return x;\n}\n"
    dart_result = _instrument_multilang_loop_counter(
        dart, {"name": "calcul", "lineno": 1, "length": 6, "args": ["x"]}, "dart"
    )
    assert dart_result is not None
    assert "__cc_count_iters_calcul" in dart_result[0]
    assert "_cc_iter_box += 1" in dart_result[0]


def test_loop_instrumentation_generates_wrapper_for_java_rust():
    java = (
        "public class Stats {\n"
        "  public static int calcul(int x) {\n"
        "    for (int i = 0; i < x; i++) {\n"
        "      System.out.println(i);\n"
        "    }\n"
        "    return x;\n"
        "  }\n"
        "}\n"
    )
    java_result = _instrument_multilang_loop_counter(
        java, {"name": "calcul", "lineno": 2, "length": 7, "args": ["x"]}, "java"
    )
    assert java_result is not None
    assert "__cc_count_iters_calcul" in java_result[0]
    assert "static int _cc_iter_box" in java_result[0]

    rust = (
        "pub fn calcul(x: i32) -> i32 {\n"
        "  for i in 0..x {\n"
        "    println!(\"{}\", i);\n"
        "  }\n"
        "  x\n"
        "}\n"
    )
    rust_result = _instrument_multilang_loop_counter(
        rust, {"name": "calcul", "lineno": 1, "length": 6, "args": ["x"]}, "rust"
    )
    assert rust_result is not None
    assert "__cc_count_iters_calcul" in rust_result[0]
    assert "_CC_ITER_BOX += 1" in rust_result[0]
