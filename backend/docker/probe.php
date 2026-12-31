<?php
// Sonde isolee CodeCheck pour PHP 8.3 CLI (executee dans Docker --network none)
declare(strict_types=1);

$marker = getenv('CODECHECK_PROBE_MARKER') ?: '___CODECHECK_PROBE_JSON___';

function cc_emit(string $marker, array $payload): void {
    while (ob_get_level() > 0) {
        ob_end_clean();
    }
    fwrite(STDOUT, "\n" . $marker . "\n" . json_encode($payload, JSON_UNESCAPED_UNICODE | JSON_PRESERVE_ZERO_FRACTION) . "\n");
}

function cc_short_class(Throwable $e): string {
    $name = get_class($e);
    $pos = strrpos($name, '\\');
    return $pos === false ? $name : substr($name, $pos + 1);
}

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
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'FileNotFoundError']);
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

// Convertit les warnings/notices PHP (ex. division par zero) en exceptions propres
set_error_handler(static function (int $severity, string $message, string $file, int $line): bool {
    throw new ErrorException($message, 0, $severity, $file, $line);
});

ob_start();
try {
    $classesBefore = get_declared_classes();
    require_once $resolved;
    $classesAfter = get_declared_classes();
    $newClasses = array_values(array_diff($classesAfter, $classesBefore));

    $callable = null;
    if (function_exists($funcName)) {
        $callable = $funcName;
    } else {
        foreach ($newClasses as $cls) {
            if (method_exists($cls, $funcName)) {
                $ref = new ReflectionMethod($cls, $funcName);
                $callable = $ref->isStatic() ? [$cls, $funcName] : [new $cls(), $funcName];
                break;
            }
        }
    }

    if ($callable === null) {
        cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => 'UndefinedFunctionError']);
        exit(0);
    }

    $result = call_user_func_array($callable, $parsedArgs);
    cc_emit($marker, ['ok' => true, 'value' => $result, 'exception' => null]);
} catch (Throwable $e) {
    cc_emit($marker, ['ok' => false, 'value' => null, 'exception' => cc_short_class($e)]);
}
