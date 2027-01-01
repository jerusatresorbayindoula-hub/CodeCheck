// Sonde isolee CodeCheck pour Dart 3 SDK (executee dans Docker --network none)
// A02 : le nonce CODECHECK_PROBE_MARKER n'est JAMAIS injecte dans harness.dart ni transmis au processus enfant.
// A03 : echappement strict de `$` dans _dartLiteral.
// A27 : suppression des commentaires + ancrage sur declaration de fonction + normalisation NaN/Infinity.
import 'dart:convert';
import 'dart:io';

const String _defaultMarker = '___CODECHECK_PROBE_JSON___';

void _emit(String marker, Map<String, dynamic> payload) {
  stdout.write('\n$marker\n${jsonEncode(payload)}\n');
}

String _safeResolve(String workspaceRoot, String rawTarget) {
  var cleaned = rawTarget.trim().replaceAll('\\', '/');
  while (cleaned.startsWith('./')) {
    cleaned = cleaned.substring(2);
  }
  if (cleaned.isEmpty ||
      cleaned.startsWith('/') ||
      cleaned.contains(':') ||
      cleaned.contains('\x00') ||
      cleaned.split('/').any((p) => p == '.' || p == '..')) {
    throw const FormatException('InvalidTargetPath');
  }
  final sep = Platform.pathSeparator;
  final candidatePath = '$workspaceRoot$sep${cleaned.replaceAll('/', sep)}';
  final type = FileSystemEntity.typeSync(candidatePath, followLinks: false);
  if (type == FileSystemEntityType.notFound) {
    throw const FileSystemException('TargetFileNotFoundError');
  }
  if (type == FileSystemEntityType.link) {
    throw const FormatException('InvalidTargetPath');
  }
  final rootReal = Directory(workspaceRoot).resolveSymbolicLinksSync();
  final resolved = File(candidatePath).resolveSymbolicLinksSync();
  final normRoot = rootReal.replaceAll('\\', '/').replaceAll(RegExp(r'/+$'), '');
  final normResolved = resolved.replaceAll('\\', '/');
  final isWin = Platform.isWindows;
  final rCheck = isWin ? normRoot.toLowerCase() : normRoot;
  final fCheck = isWin ? normResolved.toLowerCase() : normResolved;
  if (fCheck != rCheck && !fCheck.startsWith('$rCheck/')) {
    throw const FormatException('InvalidTargetPath');
  }
  return resolved;
}

String _dartStringLiteral(String s) {
  // A03 : neutralise l'interpolation Dart ($var, ${expr}) dans les litteraux de chaine
  return jsonEncode(s).replaceAll(r'$', r'\$');
}

String _dartLiteral(dynamic val, {String? typeHint}) {
  if (val == null) return 'null';
  if (val is bool || val is int) return '$val';
  if (val is double) {
    if (val.isNaN) return 'double.nan';
    if (val.isInfinite) return val.isNegative ? 'double.negativeInfinity' : 'double.infinity';
    return '$val';
  }
  if (val is String) return _dartStringLiteral(val);
  if (val is List) {
    final hint = (typeHint ?? '').replaceAll(' ', '');
    final items = val.map((e) {
      if (hint.startsWith('List<double>') && e is int) return '${e.toDouble()}';
      return _dartLiteral(e);
    }).join(', ');
    if (hint.startsWith('List<int>')) return '<int>[$items]';
    if (hint.startsWith('List<double>')) return '<double>[$items]';
    if (hint.startsWith('List<num>')) return '<num>[$items]';
    if (hint.startsWith('List<String>')) return '<String>[$items]';
    return '[$items]';
  }
  if (val is Map) {
    final entries = val.entries
        .map((e) => '${_dartStringLiteral(e.key.toString())}: ${_dartLiteral(e.value)}')
        .join(', ');
    return '{$entries}';
  }
  return _dartStringLiteral(val.toString());
}

String _stripDartCommentsAndStrings(String source) {
  final out = StringBuffer();
  var i = 0;
  final n = source.length;
  String? quote;
  while (i < n) {
    final ch = source[i];
    final nxt = i + 1 < n ? source[i + 1] : '';
    if (quote != null) {
      if (ch == '\\' && i + 1 < n) {
        out.write('  ');
        i += 2;
        continue;
      }
      if (ch == quote) {
        quote = null;
      }
      out.write(ch == '\n' ? '\n' : ' ');
      i++;
      continue;
    }
    if (ch == '"' || ch == "'") {
      quote = ch;
      out.write(' ');
      i++;
      continue;
    }
    if (ch == '/' && nxt == '/') {
      while (i < n && source[i] != '\n') {
        out.write(' ');
        i++;
      }
      continue;
    }
    if (ch == '/' && nxt == '*') {
      out.write('  ');
      i += 2;
      while (i < n) {
        if (source[i] == '*' && i + 1 < n && source[i + 1] == '/') {
          out.write('  ');
          i += 2;
          break;
        }
        out.write(source[i] == '\n' ? '\n' : ' ');
        i++;
      }
      continue;
    }
    out.write(ch);
    i++;
  }
  return out.toString();
}

List<String> _extractParamTypes(String source, String funcName) {
  // A27 : supprime commentaires/chaines et ancre sur une declaration de fonction ({ ou =>)
  final cleaned = _stripDartCommentsAndStrings(source);
  final re = RegExp(
    r'(?:^|[\n;{}])[ \t]*(?:external\s+)?(?:static\s+)?(?:[A-Za-z_][A-Za-z0-9_<>,\s?]*\s+)?' +
        RegExp.escape(funcName) +
        r'\s*(?:<[^>]*>)?\s*\(([^)]*)\)\s*(?:async\*?|sync\*)?\s*(?:\{|=>)',
    multiLine: true,
  );
  final m = re.firstMatch(cleaned);
  if (m == null) return [];
  final raw = (m.group(1) ?? '').trim();
  if (raw.isEmpty) return [];
  final types = <String>[];
  var depth = 0;
  var buf = StringBuffer();
  for (var i = 0; i < raw.length; i++) {
    final ch = raw[i];
    if (ch == '<' || ch == '(' || ch == '[') depth++;
    if (ch == '>' || ch == ')' || ch == ']') depth--;
    if (ch == ',' && depth == 0) {
      types.add(buf.toString().trim());
      buf = StringBuffer();
    } else {
      buf.write(ch);
    }
  }
  if (buf.isNotEmpty) types.add(buf.toString().trim());
  return types.map((p) {
    final cleanedParam = p.replaceAll(RegExp(r'^[\[\{]|[\]\}]$'), '').trim().split('=')[0].trim();
    final parts = cleanedParam.split(RegExp(r'\s+'));
    return parts.length >= 2 ? parts.sublist(0, parts.length - 1).join(' ') : '';
  }).toList();
}

Future<void> main(List<String> args) async {
  final marker = (Platform.environment['CODECHECK_PROBE_MARKER'] ?? '').isNotEmpty
      ? Platform.environment['CODECHECK_PROBE_MARKER']!
      : _defaultMarker;

  if (args.length < 3) {
    _emit(marker, {'ok': false, 'value': null, 'exception': 'InvalidProbeArgs'});
    return;
  }
  final rawTarget = args[0];
  final funcName = args[1].trim();
  if (!RegExp(r'^[A-Za-z_][A-Za-z0-9_]*$').hasMatch(funcName)) {
    _emit(marker, {'ok': false, 'value': null, 'exception': 'InvalidProbeArgs'});
    return;
  }

  List<dynamic> parsedArgs;
  try {
    final decoded = jsonDecode(args[2]);
    if (decoded is! List) {
      _emit(marker, {'ok': false, 'value': null, 'exception': 'InvalidProbeArgs'});
      return;
    }
    parsedArgs = decoded;
  } catch (_) {
    _emit(marker, {'ok': false, 'value': null, 'exception': 'InvalidProbeArgs'});
    return;
  }

  final workspaceRoot = Directory('/workspace').existsSync() ? '/workspace' : Directory.current.path;
  String resolvedFile;
  try {
    resolvedFile = _safeResolve(workspaceRoot, rawTarget);
  } on FileSystemException {
    _emit(marker, {'ok': false, 'value': null, 'exception': 'TargetFileNotFoundError'});
    return;
  } catch (_) {
    _emit(marker, {'ok': false, 'value': null, 'exception': 'InvalidTargetPath'});
    return;
  }

  final source = File(resolvedFile).readAsStringSync();
  final paramTypes = _extractParamTypes(source, funcName);
  final callArgs = <String>[];
  for (var i = 0; i < parsedArgs.length; i++) {
    final hint = i < paramTypes.length ? paramTypes[i] : null;
    callArgs.add(_dartLiteral(parsedArgs[i], typeHint: hint));
  }

  final tmpBase = Directory('/tmp').existsSync() ? Directory('/tmp') : Directory.systemTemp;
  final tmpDir = tmpBase.createTempSync('cc_dart_');
  final harness = File('${tmpDir.path}${Platform.pathSeparator}harness.dart');
  final resultFile = File('${tmpDir.path}${Platform.pathSeparator}result.json');
  final importUri = Uri.file(resolvedFile).toString();
  final resultPathLit = _dartStringLiteral(resultFile.path);

  // A02 : aucun marqueur nonce dans harness.dart ; ecriture JSON dans un fichier dedie lu par le parent
  harness.writeAsStringSync('''
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import '$importUri' as student;

dynamic _ccSanitize(dynamic v) {
  if (v is double) {
    if (v.isNaN) return 'NaN';
    if (v.isInfinite) return v.isNegative ? '-Infinity' : 'Infinity';
    return v;
  }
  if (v is List) return v.map(_ccSanitize).toList();
  if (v is Map) return v.map((k, val) => MapEntry(k.toString(), _ccSanitize(val)));
  return v;
}

void _ccWriteResult(Map<String, dynamic> payload) {
  File($resultPathLit).writeAsStringSync(jsonEncode(payload));
}

Future<void> main() async {
  await runZonedGuarded(() async {
    try {
      final dynamic res = await Future.sync(() => student.$funcName(${callArgs.join(', ')}));
      _ccWriteResult({'ok': true, 'value': _ccSanitize(res), 'exception': null});
    } catch (e) {
      _ccWriteResult({'ok': false, 'value': null, 'exception': e.runtimeType.toString()});
    }
  }, (e, _) {
    _ccWriteResult({'ok': false, 'value': null, 'exception': e.runtimeType.toString()});
  }, zoneSpecification: ZoneSpecification(print: (_, __, ___, ____) {}));
}
''');

  final childEnv = Map<String, String>.from(Platform.environment)
    ..remove('CODECHECK_PROBE_MARKER');

  try {
    final proc = await Process.run(
      'dart',
      ['run', harness.path],
      environment: childEnv,
      includeParentEnvironment: false,
    );
    if (resultFile.existsSync()) {
      final raw = resultFile.readAsStringSync().trim();
      final decoded = jsonDecode(raw);
      if (decoded is Map<String, dynamic> && decoded.containsKey('ok')) {
        _emit(marker, decoded);
      } else {
        _emit(marker, {'ok': false, 'value': null, 'exception': 'ExecutionError'});
      }
    } else if (proc.exitCode != 0) {
      _emit(marker, {'ok': false, 'value': null, 'exception': 'CompileError'});
    } else {
      _emit(marker, {'ok': false, 'value': null, 'exception': 'ExecutionError'});
    }
  } catch (_) {
    _emit(marker, {'ok': false, 'value': null, 'exception': 'SandboxError'});
  } finally {
    try {
      tmpDir.deleteSync(recursive: true);
    } catch (_) {}
  }
}
