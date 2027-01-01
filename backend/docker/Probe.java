import java.io.*;
import java.lang.reflect.*;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;

/**
 * Sonde isolee CodeCheck pour Java (JDK 21).
 * A02 : le processus parent compile le code etudiant puis execute l'appel par reflexion
 * dans une JVM enfant sans CODECHECK_PROBE_MARKER ; seul le parent emet le marqueur final.
 * A25 : drainage du pipe javac avant waitFor, exclusion *Test.java, resolution deterministe
 * des surcharges, setAccessible(true) sur le constructeur et extraction regex de `package`.
 */
public class Probe {
    private static final String DEFAULT_MARKER = "___CODECHECK_PROBE_JSON___";
    private static final Set<String> SKIP_DIR_NAMES = Set.of(
            "test", "tests", "tests_publics", "tests_caches", ".git", "target", "build"
    );

    private static void emit(PrintStream realOut, String marker, boolean ok, String valueJson, String exception) {
        String excJson = exception == null ? "null" : quoteJson(exception);
        realOut.print("\n" + marker + "\n{\"ok\":" + ok + ",\"value\":" + valueJson + ",\"exception\":" + excJson + "}\n");
        realOut.flush();
    }

    private static void emitRawLine(PrintStream realOut, boolean ok, String valueJson, String exception) {
        String excJson = exception == null ? "null" : quoteJson(exception);
        realOut.print("{\"ok\":" + ok + ",\"value\":" + valueJson + ",\"exception\":" + excJson + "}\n");
        realOut.flush();
    }

    private static String quoteJson(String s) {
        StringBuilder sb = new StringBuilder("\"");
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"': sb.append("\\\""); break;
                case '\\': sb.append("\\\\"); break;
                case '\n': sb.append("\\n"); break;
                case '\r': sb.append("\\r"); break;
                case '\t': sb.append("\\t"); break;
                default:
                    if (c < 0x20) sb.append(String.format("\\u%04x", (int) c));
                    else sb.append(c);
            }
        }
        sb.append("\"");
        return sb.toString();
    }

    private static String toJson(Object obj) {
        if (obj == null) return "null";
        if (obj instanceof Boolean || obj instanceof Integer || obj instanceof Long || obj instanceof Short || obj instanceof Byte) {
            return String.valueOf(obj);
        }
        if (obj instanceof Double || obj instanceof Float) {
            double d = ((Number) obj).doubleValue();
            if (!Double.isFinite(d)) return quoteJson(String.valueOf(d));
            return String.valueOf(obj);
        }
        if (obj instanceof CharSequence || obj instanceof Character) {
            return quoteJson(String.valueOf(obj));
        }
        if (obj.getClass().isArray()) {
            int len = Array.getLength(obj);
            StringBuilder sb = new StringBuilder("[");
            for (int i = 0; i < len; i++) {
                if (i > 0) sb.append(",");
                sb.append(toJson(Array.get(obj, i)));
            }
            sb.append("]");
            return sb.toString();
        }
        if (obj instanceof Collection<?>) {
            StringBuilder sb = new StringBuilder("[");
            boolean first = true;
            for (Object item : (Collection<?>) obj) {
                if (!first) sb.append(",");
                first = false;
                sb.append(toJson(item));
            }
            sb.append("]");
            return sb.toString();
        }
        if (obj instanceof Map<?, ?>) {
            StringBuilder sb = new StringBuilder("{");
            boolean first = true;
            for (Map.Entry<?, ?> e : ((Map<?, ?>) obj).entrySet()) {
                if (!first) sb.append(",");
                first = false;
                sb.append(quoteJson(String.valueOf(e.getKey()))).append(":").append(toJson(e.getValue()));
            }
            sb.append("}");
            return sb.toString();
        }
        return quoteJson(String.valueOf(obj));
    }

    // Mini parseur JSON recursif sans dependance externe
    private static class MiniJson {
        final String s;
        int pos = 0;
        MiniJson(String s) { this.s = s == null ? "" : s; }
        void skipWs() { while (pos < s.length() && Character.isWhitespace(s.charAt(pos))) pos++; }
        Object parse() {
            skipWs();
            if (pos >= s.length()) throw new IllegalArgumentException("empty");
            char c = s.charAt(pos);
            if (c == '[') return parseArray();
            if (c == '{') return parseObject();
            if (c == '"') return parseString();
            if (c == 't' && s.startsWith("true", pos)) { pos += 4; return Boolean.TRUE; }
            if (c == 'f' && s.startsWith("false", pos)) { pos += 5; return Boolean.FALSE; }
            if (c == 'n' && s.startsWith("null", pos)) { pos += 4; return null; }
            return parseNumber();
        }
        List<Object> parseArray() {
            pos++; // [
            List<Object> list = new ArrayList<>();
            skipWs();
            if (pos < s.length() && s.charAt(pos) == ']') { pos++; return list; }
            while (pos < s.length()) {
                list.add(parse());
                skipWs();
                if (pos < s.length() && s.charAt(pos) == ',') { pos++; continue; }
                if (pos < s.length() && s.charAt(pos) == ']') { pos++; return list; }
                throw new IllegalArgumentException("bad array");
            }
            throw new IllegalArgumentException("unclosed array");
        }
        Map<String, Object> parseObject() {
            pos++; // {
            Map<String, Object> map = new LinkedHashMap<>();
            skipWs();
            if (pos < s.length() && s.charAt(pos) == '}') { pos++; return map; }
            while (pos < s.length()) {
                skipWs();
                String k = parseString();
                skipWs();
                if (pos >= s.length() || s.charAt(pos) != ':') throw new IllegalArgumentException("expected :");
                pos++;
                map.put(k, parse());
                skipWs();
                if (pos < s.length() && s.charAt(pos) == ',') { pos++; continue; }
                if (pos < s.length() && s.charAt(pos) == '}') { pos++; return map; }
                throw new IllegalArgumentException("bad object");
            }
            throw new IllegalArgumentException("unclosed object");
        }
        String parseString() {
            pos++; // "
            StringBuilder sb = new StringBuilder();
            while (pos < s.length()) {
                char c = s.charAt(pos++);
                if (c == '"') return sb.toString();
                if (c == '\\' && pos < s.length()) {
                    char e = s.charAt(pos++);
                    switch (e) {
                        case '"': sb.append('"'); break;
                        case '\\': sb.append('\\'); break;
                        case '/': sb.append('/'); break;
                        case 'n': sb.append('\n'); break;
                        case 'r': sb.append('\r'); break;
                        case 't': sb.append('\t'); break;
                        case 'u':
                            String hex = s.substring(pos, pos + 4);
                            pos += 4;
                            sb.append((char) Integer.parseInt(hex, 16));
                            break;
                        default: sb.append(e);
                    }
                } else {
                    sb.append(c);
                }
            }
            throw new IllegalArgumentException("unclosed string");
        }
        Number parseNumber() {
            int start = pos;
            if (pos < s.length() && s.charAt(pos) == '-') pos++;
            while (pos < s.length() && (Character.isDigit(s.charAt(pos)) || s.charAt(pos) == '.' || s.charAt(pos) == 'e' || s.charAt(pos) == 'E' || s.charAt(pos) == '+' || s.charAt(pos) == '-')) {
                if ((s.charAt(pos) == '+' || s.charAt(pos) == '-') && pos > start && s.charAt(pos - 1) != 'e' && s.charAt(pos - 1) != 'E') break;
                pos++;
            }
            String num = s.substring(start, pos);
            if (num.contains(".") || num.contains("e") || num.contains("E")) return Double.parseDouble(num);
            long lv = Long.parseLong(num);
            if (lv >= Integer.MIN_VALUE && lv <= Integer.MAX_VALUE) return (int) lv;
            return lv;
        }
    }

    private static Object coerceArg(Object raw, Class<?> targetType, Type genericType) {
        if (raw == null) return null;
        if (targetType == int.class || targetType == Integer.class) return ((Number) raw).intValue();
        if (targetType == long.class || targetType == Long.class) return ((Number) raw).longValue();
        if (targetType == double.class || targetType == Double.class) return ((Number) raw).doubleValue();
        if (targetType == float.class || targetType == Float.class) return ((Number) raw).floatValue();
        if (targetType == boolean.class || targetType == Boolean.class) return (Boolean) raw;
        if (targetType == String.class) return String.valueOf(raw);
        if (raw instanceof List<?>) {
            List<?> list = (List<?>) raw;
            if (targetType == int[].class) {
                int[] arr = new int[list.size()];
                for (int i = 0; i < list.size(); i++) arr[i] = ((Number) list.get(i)).intValue();
                return arr;
            }
            if (targetType == double[].class) {
                double[] arr = new double[list.size()];
                for (int i = 0; i < list.size(); i++) arr[i] = ((Number) list.get(i)).doubleValue();
                return arr;
            }
            if (targetType == long[].class) {
                long[] arr = new long[list.size()];
                for (int i = 0; i < list.size(); i++) arr[i] = ((Number) list.get(i)).longValue();
                return arr;
            }
            if (targetType == String[].class) {
                String[] arr = new String[list.size()];
                for (int i = 0; i < list.size(); i++) arr[i] = String.valueOf(list.get(i));
                return arr;
            }
            if (List.class.isAssignableFrom(targetType) || targetType == Collection.class || targetType == Object.class) {
                if (genericType instanceof ParameterizedType) {
                    Type[] typeArgs = ((ParameterizedType) genericType).getActualTypeArguments();
                    if (typeArgs.length == 1 && typeArgs[0] instanceof Class<?>) {
                        Class<?> elemCls = (Class<?>) typeArgs[0];
                        List<Object> converted = new ArrayList<>(list.size());
                        for (Object item : list) {
                            converted.add(coerceArg(item, elemCls, elemCls));
                        }
                        return converted;
                    }
                }
                return list;
            }
        }
        return raw;
    }

    private static int scoreParamMatch(Object arg, Class<?> targetType) {
        if (arg == null) return targetType.isPrimitive() ? -100 : 1;
        if (arg instanceof Boolean) {
            return (targetType == boolean.class || targetType == Boolean.class) ? 10 : (targetType == Object.class ? 2 : -50);
        }
        if (arg instanceof Integer || arg instanceof Long) {
            if (targetType == int.class || targetType == Integer.class) return 10;
            if (targetType == long.class || targetType == Long.class) return 9;
            if (targetType == double.class || targetType == Double.class) return 6;
            if (targetType == float.class || targetType == Float.class) return 5;
            if (targetType == Number.class || targetType == Object.class) return 2;
            return -50;
        }
        if (arg instanceof Double || arg instanceof Float) {
            if (targetType == double.class || targetType == Double.class) return 10;
            if (targetType == float.class || targetType == Float.class) return 8;
            if (targetType == Number.class || targetType == Object.class) return 2;
            return -50;
        }
        if (arg instanceof String) {
            if (targetType == String.class) return 10;
            if (CharSequence.class.isAssignableFrom(targetType) || targetType == Object.class) return 3;
            return -50;
        }
        if (arg instanceof List<?>) {
            List<?> list = (List<?>) arg;
            boolean hasDouble = list.stream().anyMatch(x -> x instanceof Double || x instanceof Float);
            boolean hasString = list.stream().anyMatch(x -> x instanceof String);
            if (hasString && targetType == String[].class) return 10;
            if (hasDouble && targetType == double[].class) return 10;
            if (!hasDouble && !hasString && targetType == int[].class) return 10;
            if (targetType == double[].class || targetType == long[].class || targetType == int[].class) return 7;
            if (List.class.isAssignableFrom(targetType) || Collection.class.isAssignableFrom(targetType)) return 8;
            if (targetType == Object.class) return 2;
            return -50;
        }
        if (arg instanceof Map<?, ?>) {
            return Map.class.isAssignableFrom(targetType) ? 10 : (targetType == Object.class ? 2 : -50);
        }
        return targetType.isInstance(arg) ? 5 : 0;
    }

    private static int scoreMethod(Method m, List<Object> args) {
        Class<?>[] params = m.getParameterTypes();
        int score = 0;
        for (int i = 0; i < params.length; i++) {
            score += scoreParamMatch(args.get(i), params[i]);
        }
        if (Modifier.isPublic(m.getModifiers())) score += 2;
        if (Modifier.isStatic(m.getModifiers())) score += 1;
        return score;
    }

    private static String extractPackageName(String src) {
        // A25 : supprime les commentaires bloc/ligne avant d'extraire `package ...;` par regex
        String noBlock = src.replaceAll("/\\*[\\s\\S]*?\\*/", " ");
        String noLine = noBlock.replaceAll("//[^\\r\\n]*", "");
        Matcher m = Pattern.compile("^\\s*package\\s+([A-Za-z_][A-Za-z0-9_.]*)\\s*;", Pattern.MULTILINE).matcher(noLine);
        return m.find() ? m.group(1).trim() : "";
    }

    private static boolean shouldSkipSourceFile(Path workspaceRoot, Path candidate, Path targetPath) {
        if (candidate.equals(targetPath)) return false;
        String fname = candidate.getFileName().toString().toLowerCase(Locale.ROOT);
        if (fname.endsWith("test.java") || fname.startsWith("test_")) return true;
        Path rel = workspaceRoot.relativize(candidate);
        for (int i = 0; i < rel.getNameCount() - 1; i++) {
            String dir = rel.getName(i).toString().toLowerCase(Locale.ROOT);
            if (SKIP_DIR_NAMES.contains(dir)) return true;
        }
        return false;
    }

    private static void deleteRecursive(Path dir) {
        if (dir == null || !Files.exists(dir)) return;
        try (var stream = Files.walk(dir)) {
            stream.sorted(Comparator.reverseOrder()).forEach(p -> {
                try { Files.deleteIfExists(p); } catch (IOException ignored) {}
            });
        } catch (IOException ignored) {}
    }

    private static void runWorker(String[] args) {
        PrintStream realOut = System.out;
        if (args.length < 5) {
            emitRawLine(realOut, false, "null", "InvalidProbeArgs");
            return;
        }
        Path buildDir = Path.of(args[1]);
        String fqcn = args[2];
        String funcName = args[3];
        String argsJson = args[4];

        List<Object> parsedArgs;
        try {
            Object parsed = new MiniJson(argsJson).parse();
            if (!(parsed instanceof List<?>)) {
                emitRawLine(realOut, false, "null", "InvalidProbeArgs");
                return;
            }
            @SuppressWarnings("unchecked")
            List<Object> cast = (List<Object>) parsed;
            parsedArgs = cast;
        } catch (Exception e) {
            emitRawLine(realOut, false, "null", "InvalidProbeArgs");
            return;
        }

        System.setOut(new PrintStream(OutputStream.nullOutputStream()));
        try (URLClassLoader loader = new URLClassLoader(new URL[]{buildDir.toUri().toURL()})) {
            Class<?> cls = loader.loadClass(fqcn);
            List<Method> candidates = new ArrayList<>();
            for (Method m : cls.getDeclaredMethods()) {
                if (!m.isSynthetic() && !m.isBridge() && m.getName().equals(funcName) && m.getParameterCount() == parsedArgs.size()) {
                    candidates.add(m);
                }
            }
            if (candidates.isEmpty()) {
                emitRawLine(realOut, false, "null", "NoSuchMethodError");
                return;
            }
            // A25 : tri deterministe par score de compatibilite de types puis signature canonique
            candidates.sort((a, b) -> {
                int cmp = Integer.compare(scoreMethod(b, parsedArgs), scoreMethod(a, parsedArgs));
                if (cmp != 0) return cmp;
                return Arrays.toString(a.getParameterTypes()).compareTo(Arrays.toString(b.getParameterTypes()));
            });
            Method chosen = candidates.get(0);
            chosen.setAccessible(true);

            Class<?>[] paramTypes = chosen.getParameterTypes();
            Type[] genericParamTypes = chosen.getGenericParameterTypes();
            Object[] invokeArgs = new Object[paramTypes.length];
            for (int i = 0; i < paramTypes.length; i++) {
                Type gType = i < genericParamTypes.length ? genericParamTypes[i] : paramTypes[i];
                invokeArgs[i] = coerceArg(parsedArgs.get(i), paramTypes[i], gType);
            }
            Object instance = null;
            if (!Modifier.isStatic(chosen.getModifiers())) {
                Constructor<?> ctor = cls.getDeclaredConstructor();
                ctor.setAccessible(true);
                instance = ctor.newInstance();
            }
            Object result = chosen.invoke(instance, invokeArgs);
            emitRawLine(realOut, true, toJson(result), null);
        } catch (InvocationTargetException ite) {
            Throwable cause = ite.getCause() != null ? ite.getCause() : ite;
            emitRawLine(realOut, false, "null", cause.getClass().getSimpleName());
        } catch (Throwable t) {
            emitRawLine(realOut, false, "null", t.getClass().getSimpleName());
        } finally {
            System.setOut(realOut);
        }
    }

    public static void main(String[] args) {
        if (args.length > 0 && "--worker".equals(args[0])) {
            runWorker(args);
            return;
        }

        PrintStream realOut = System.out;
        String envMarker = System.getenv("CODECHECK_PROBE_MARKER");
        String marker = (envMarker != null && !envMarker.isEmpty()) ? envMarker : DEFAULT_MARKER;

        if (args.length < 3) {
            emit(realOut, marker, false, "null", "InvalidProbeArgs");
            return;
        }
        String rawTarget = args[0].trim().replace("\\", "/");
        while (rawTarget.startsWith("./")) rawTarget = rawTarget.substring(2);
        String funcName = args[1].trim();
        String argsJson = args[2];

        try {
            Object parsed = new MiniJson(argsJson).parse();
            if (!(parsed instanceof List<?>)) {
                emit(realOut, marker, false, "null", "InvalidProbeArgs");
                return;
            }
        } catch (Exception e) {
            emit(realOut, marker, false, "null", "InvalidProbeArgs");
            return;
        }

        Path workspaceRoot = Files.exists(Path.of("/workspace")) ? Path.of("/workspace") : Path.of("").toAbsolutePath();
        Path targetPath;
        try {
            if (rawTarget.isEmpty() || rawTarget.startsWith("/") || rawTarget.contains(":") || rawTarget.contains("..")) {
                emit(realOut, marker, false, "null", "InvalidTargetPath");
                return;
            }
            targetPath = workspaceRoot.resolve(rawTarget);
            if (!Files.exists(targetPath)) {
                emit(realOut, marker, false, "null", "TargetFileNotFoundError");
                return;
            }
            Path curCheck = targetPath;
            while (curCheck != null && !curCheck.equals(workspaceRoot) && curCheck.startsWith(workspaceRoot)) {
                if (Files.isSymbolicLink(curCheck)) {
                    emit(realOut, marker, false, "null", "InvalidTargetPath");
                    return;
                }
                curCheck = curCheck.getParent();
            }
            if (!targetPath.toRealPath().startsWith(workspaceRoot.toRealPath())) {
                emit(realOut, marker, false, "null", "InvalidTargetPath");
                return;
            }
        } catch (Exception e) {
            emit(realOut, marker, false, "null", "InvalidTargetPath");
            return;
        }

        Path buildDir = null;
        try {
            Path tmpParent = Files.exists(Path.of("/tmp")) ? Path.of("/tmp") : Path.of(System.getProperty("java.io.tmpdir"));
            buildDir = Files.createTempDirectory(tmpParent, "cc_java_");
            List<String> javacCmd = new ArrayList<>();
            javacCmd.add("javac");
            javacCmd.add("-d");
            javacCmd.add(buildDir.toString());
            try (var stream = Files.walk(workspaceRoot)) {
                stream.filter(p -> Files.isRegularFile(p) && !Files.isSymbolicLink(p) && p.toString().endsWith(".java"))
                      .filter(p -> !shouldSkipSourceFile(workspaceRoot, p, targetPath))
                      .sorted()
                      .forEach(p -> javacCmd.add(p.toString()));
            }
            ProcessBuilder javacPb = new ProcessBuilder(javacCmd).redirectErrorStream(true);
            javacPb.environment().remove("CODECHECK_PROBE_MARKER");
            Process p = javacPb.start();
            // A25 : draine integralement le flux avant waitFor() pour eviter tout deadlock > 64 Ko
            p.getInputStream().readAllBytes();
            p.waitFor();
            if (p.exitValue() != 0) {
                emit(realOut, marker, false, "null", "CompileError");
                return;
            }

            String src = Files.readString(targetPath, StandardCharsets.UTF_8);
            String pkgName = extractPackageName(src);
            String simpleClass = targetPath.getFileName().toString().replaceFirst("\\.java$", "");
            String fqcn = pkgName.isEmpty() ? simpleClass : pkgName + "." + simpleClass;

            String cp = System.getProperty("java.class.path", "/opt/codecheck");
            ProcessBuilder workerPb = new ProcessBuilder(
                    "java", "-cp", cp, "Probe", "--worker", buildDir.toString(), fqcn, funcName, argsJson
            );
            // A02 : supprime strictement CODECHECK_PROBE_MARKER de l'environnement de la JVM enfant
            workerPb.environment().remove("CODECHECK_PROBE_MARKER");
            workerPb.redirectError(ProcessBuilder.Redirect.DISCARD);
            Process worker = workerPb.start();
            byte[] workerOutBytes = worker.getInputStream().readAllBytes();
            int exitCode = worker.waitFor();

            if (exitCode != 0) {
                emit(realOut, marker, false, "null", "ExecutionError");
                return;
            }
            String workerOut = new String(workerOutBytes, StandardCharsets.UTF_8);
            String lastLine = "";
            for (String ln : workerOut.split("\\R")) {
                String t = ln.trim();
                if (!t.isEmpty()) lastLine = t;
            }
            if (lastLine.startsWith("{") && lastLine.endsWith("}")) {
                realOut.print("\n" + marker + "\n" + lastLine + "\n");
                realOut.flush();
            } else {
                emit(realOut, marker, false, "null", "ExecutionError");
            }
        } catch (Throwable t) {
            emit(realOut, marker, false, "null", t.getClass().getSimpleName());
        } finally {
            deleteRecursive(buildDir);
        }
    }
}
