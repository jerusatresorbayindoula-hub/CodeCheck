<?php
// Sonde isolee CodeCheck pour PHP 8.3 CLI (executee dans Docker --network none)
// A02 : le parent lance le code etudiant dans un sous-processus php depourvu de CODECHECK_PROBE_MARKER
// et emet seul le marqueur final. A29 : normalisation NAN/INF + resolution de fonctions dans un namespace.
declare(strict_types=1);

const CC_DEFAULT_MARKER = '___CODECHECK_PROBE_JSON___';

function cc_sanitize_value(mixed $val): mixed {
    if (is_float($val)) {
        if (is_nan($val)) {
            return 'NaN';
        }
        if (is_infinite($val)) {
            return $val > 0 ? 'Infinity' : '-Infinity';
        }
        return $val;
    }
    if (is_array($val)) {
        $out = [];
        foreach ($val as $k => $v) {
            $out[$k] = cc_sanitize_value($v);
        }
        return $out;
    }
    return $val;
}

function cc_encode_json(array $payload): string {
    $sanitized = cc_sanitize_value($payload);
    $encoded = json_encode(
        $sanitized,
        JSON_UNESCAPED_UNICODE | JSON_PRESERVE_ZERO_FRACTION | JSON_INVALID_UTF8_SUBSTITUTE
    );
    if ($encoded === false) {
        return '{"ok":false,"value":null,"exception":"SerializationError"}';
    }
    return $encoded;
}

function cc_emit(string $marker, array $payload): void {
    while (ob_get_level() > 0) {
        ob_end_clean();
    }
    fwrite(STDOUT, "\n" . $marker . "\n" . cc_encode_json($payload) . "\n");
}

function cc_short_class(Throwable $e): string {
    $name = get_class($e);
    $pos = strrpos($name, '\\');
    return $pos === false ? $name : substr($name, $pos + 1);
}

function cc_write_worker_result(array $payload): void {
    while (ob_get_level() > 0) {
        ob_end_clean();
    }
    $line = cc_encode_json($payload) . "\n";
    $fd3 = @fopen('php://fd/3', 'wb');
    if ($fd3 !== false) {
        fwrite($fd3, $line);
        fclose($fd3);
        return;
    }
    fwrite(STDOUT, $line);
}

if (($argv[1] ?? '') === '--worker') {
    if ($argc < 5) {
        cc_write_worker_result(['ok' => false, 'value' => null, 'exception' => 'InvalidProbeArgs']);
        exit(0);
    }
    $resolved = $argv[2];
    $funcName = $argv[3];
    $parsedArgs = json_decode($argv[4], true);
    if (!is_array($parsedArgs)) {
        cc_write_worker_result(['ok' => false, 'value' => null, 'exception' => 'InvalidProbeArgs']);
        exit(0);
    }

    set_error_handler(static function (int $severity, string $message, string $file, int $line): bool {
        throw new ErrorException($message, 0, $severity, $file, $line);
    });

    ob_start();
    try {
        $funcsBefore = get_defined_functions()['user'];
        $classesBefore = get_declared_classes();
        require_once $resolved;
        $funcsAfter = get_defined_functions()['user'];
        $classesAfter = get_declared_classes();
        $newFuncs = array_values(array_diff($funcsAfter, $funcsBefore));
        $newClasses = array_values(array_diff($classesAfter, $classesBefore));

        $callable = null;
        if (function_exists($funcName)) {
            $callable = $funcName;
        } else {
            // A29 : resout aussi les fonctions declarees dans un namespace (ex: App\moyenne)
            $needle = strtolower($funcName);
            foreach (array_merge($newFuncs, $funcsAfter) as $fqFn) {
                $pos = strrpos($fqFn, '\\');
                $short = $pos === false ? $fqFn : substr($fqFn, $pos + 1);
                if (strtolower($short) === $needle) {
                    $callable = $fqFn;
                    break;
                }
            }
        }

        if ($callable === null) {
            foreach ($newClasses as $cls) {
                if (method_exists($cls, $funcName)) {
                    $ref = new ReflectionMethod($cls, $funcName);
                    $callable = $ref->isStatic() ? [$cls, $funcName] : [new $cls(), $funcName];
                    break;
                }
            }
        }

        if ($callable === null) {
            cc_write_worker_result(['ok' => false, 'value' => null, 'exception' => 'UndefinedFunctionError']);
            exit(0);
        }

        $result = call_user_func_array($callable, $parsedArgs);
        cc_write_worker_result(['ok' => true, 'value' => $result, 'exception' => null]);
    } catch (Throwable $e) {
        cc_write_worker_result(['ok' => false, 'value' => null, 'exception' => cc_short_class($e)]);
    }
    exit(0);
}

// --- Mode parent de confiance ---
$marker = getenv('CODECHECK_PROBE_MARKER') ?: CC_DEFAULT_MARKER;

if ($argc < 4) {
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'InvalidProbeArgs']);
    exit(0);
}

$rawTarget = trim(str_replace('\\', '/', $argv[1]));
while (str_starts_with($rawTarget, './')) {
    $rawTarget = substr($rawTarget, 2);
}
$funcName = trim($argv[2]);
$argsJson = $argv[3];

$parsedArgs = json_decode($argsJson, true);
if (!is_array($parsedArgs)) {
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'InvalidProbeArgs']);
    exit(0);
}

if ($rawTarget === '' || str_starts_with($rawTarget, '/') || str_contains($rawTarget, ':') || str_contains($rawTarget, "\0") || str_contains($rawTarget, '..')) {
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'InvalidTargetPath']);
    exit(0);
}

$workspaceRoot = is_dir('/workspace') ? '/workspace' : getcwd();
$rootReal = realpath($workspaceRoot);
$candidate = $workspaceRoot . DIRECTORY_SEPARATOR . $rawTarget;

if (!file_exists($candidate)) {
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'TargetFileNotFoundError']);
    exit(0);
}
if (is_link($candidate)) {
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'InvalidTargetPath']);
    exit(0);
}
$curParent = dirname($candidate);
while (strlen($curParent) >= strlen($workspaceRoot) && $curParent !== dirname($curParent)) {
    if (is_link($curParent)) {
        cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'InvalidTargetPath']);
        exit(0);
    }
    if ($curParent === $workspaceRoot) {
        break;
    }
    $curParent = dirname($curParent);
}
$resolved = realpath($candidate);
if ($resolved === false || $rootReal === false || ($resolved !== $rootReal && !str_starts_with($resolved, $rootReal . DIRECTORY_SEPARATOR))) {
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'InvalidTargetPath']);
    exit(0);
}

// A02 : supprime strictement CODECHECK_PROBE_MARKER de l'environnement du processus enfant
$childEnv = getenv();
if (!is_array($childEnv)) {
    $childEnv = [];
}
unset($childEnv['CODECHECK_PROBE_MARKER']);

$descriptors = [
    0 => ['file', PHP_OS_FAMILY === 'Windows' ? 'NUL' : '/dev/null', 'r'],
    1 => ['pipe', 'w'],
    2 => ['pipe', 'w'],
    3 => ['pipe', 'w'],
];
$cmd = [PHP_BINARY, __FILE__, '--worker', $resolved, $funcName, $argsJson];
$proc = proc_open($cmd, $descriptors, $pipes, null, $childEnv);
if (!is_resource($proc)) {
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'SandboxError']);
    exit(0);
}

$fd3Out = stream_get_contents($pipes[3]);
$stdoutOut = stream_get_contents($pipes[1]);
$stderrOut = stream_get_contents($pipes[2]);
fclose($pipes[1]);
fclose($pipes[2]);
fclose($pipes[3]);
$exitCode = proc_close($proc);

if ($exitCode !== 0) {
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'ExecutionError']);
    exit(0);
}

$rawResult = trim((string)($fd3Out !== '' ? $fd3Out : $stdoutOut));
$lines = array_values(array_filter(array_map('trim', preg_split('/\R/', $rawResult) ?: []), static fn(string $l): bool => $l !== ''));
$lastLine = $lines ? $lines[count($lines) - 1] : '';
$decoded = json_decode($lastLine, true);
if (!is_array($decoded) || !array_key_exists('ok', $decoded)) {
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'ExecutionError']);
    exit(0);
}

cc_emit($marker, $decoded);
