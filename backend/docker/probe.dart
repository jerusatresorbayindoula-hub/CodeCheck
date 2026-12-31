// Sonde isolee CodeCheck pour Dart 3 SDK (executee dans Docker --network none)
import 'dart:convert';
import 'dart:io';

final String _marker =
    Platform.environment['CODECHECK_PROBE_MARKER'] ?? '___CODECHECK_PROBE_JSON___';

void _emit(Map<String, dynamic> payload) {
  stdout.write('\n$_marker\n${jsonEncode(payload)}\n');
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
    throw const FileSystemException('FileNotFoundError');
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

String _dartLiteral(dynamic val, {String? typeHint}) {
  if (val == null) return 'null';
  if (val is bool || val is int || val is double) return '$val';
  if (val is String) return jsonEncode(val);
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
        .map((e) => '${jsonEncode(e.key.toString())}: ${_dartLiteral(e.value)}')
        .join(', ');
    return '{$entries}';
  }
  return jsonEncode(val.toString());
}

List<String> _extractParamTypes(String source, String funcName) {
  final re = RegExp(r'\b' + RegExp.escape(funcName) + r'\s*\(([^)]*)\)');
  final m = re.firstMatch(source);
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
    final cleaned = p.replaceAll(RegExp(r'^[\[\{]|[\]\}]$'), '').trim().split('=')[0].trim();
    final parts = cleaned.split(RegExp(r'\s+'));
    return parts.length >= 2 ? parts.sublist(0, parts.length - 1).join(' ') : '';
  }).toList();
}

Future<void> main(List<String> args) async {
  if (args.length < 3) {
    _emit({'ok': false, 'value': null, 'exception': 'InvalidProbeArgs'});
    return;
  }
  final rawTarget = args[0];
  final funcName = args[1].trim();
  if (!RegExp(r'^[A-Za-z_][A-Za-z0-9_]*$').hasMatch(funcName)) {
    _emit({'ok': false, 'value': null, 'exception': 'InvalidProbeArgs'});
    return;
  }

  List<dynamic> parsedArgs;
  try {
    final decoded = jsonDecode(args[2]);
    if (decoded is! List) {
      _emit({'ok': false, 'value': null, 'exception': 'InvalidProbeArgs'});
      return;
    }
    parsedArgs = decoded;
  } catch (_) {
    _emit({'ok': false, 'value': null, 'exception': 'InvalidProbeArgs'});
    return;
  }

  final workspaceRoot = Directory('/workspace').existsSync() ? '/workspace' : Directory.current.path;
  String resolvedFile;
  try {
    resolvedFile = _safeResolve(workspaceRoot, rawTarget);
  } on FileSystemException {
    _emit({'ok': false, 'value': null, 'exception': 'FileNotFoundError'});
    return;
  } catch (_) {
    _emit({'ok': false, 'value': null, 'exception': 'InvalidTargetPath'});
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
  final importUri = Uri.file(resolvedFile).toString();
  final markerEsc = jsonEncode(_marker);

  harness.writeAsStringSync('''
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import '$importUri' as student;

Future<void> main() async {
  final marker = $markerEsc;
  await runZonedGuarded(() async {
    try {
      final dynamic res = await Future.sync(() => student.$funcName(${callArgs.join(', ')}));
      stdout.write('\\n\$marker\\n\${jsonEncode({'ok': true, 'value': res, 'exception': null})}\\n');
    } catch (e) {
      stdout.write('\\n\$marker\\n\${jsonEncode({'ok': false, 'value': null, 'exception': e.runtimeType.toString()})}\\n');
    }
  }, (e, _) {
    stdout.write('\\n\$marker\\n\${jsonEncode({'ok': false, 'value': null, 'exception': e.runtimeType.toString()})}\\n');
  }, zoneSpecification: ZoneSpecification(print: (_, __, ___, ____) {}));
}
''');

  try {
    final proc = await Process.run('dart', ['run', harness.path]);
    final out = proc.stdout.toString();
    if (out.contains(_marker)) {
      final idx = out.lastIndexOf(_marker);
      stdout.write('\n${out.substring(idx)}');
    } else {
      _emit({'ok': false, 'value': null, 'exception': 'CompileError'});
    }
  } catch (_) {
    _emit({'ok': false, 'value': null, 'exception': 'SandboxError'});
  } finally {
    try {
      tmpDir.deleteSync(recursive: true);
    } catch (_) {}
  }
}
