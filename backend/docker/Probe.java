import java.io.*;
import java.lang.reflect.*;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;

/**
 * Sonde isolee CodeCheck pour Java (JDK 21).
 * Compile le fichier cible dans /tmp, appelle la methode par reflexion, et renvoie le JSON
 * apres le marqueur CODECHECK_PROBE_MARKER en capturant System.out.
 */
public class Probe {
    private static final String MARKER =
            System.getenv("CODECHECK_PROBE_MARKER") != null && !System.getenv("CODECHECK_PROBE_MARKER").isEmpty()
                    ? System.getenv("CODECHECK_PROBE_MARKER")
                    : "___CODECHECK_PROBE_JSON___";

    private static void emit(PrintStream realOut, boolean ok, String valueJson, String exception) {
        String excJson = exception == null ? "null" : quoteJson(exception);
        realOut.print("\n" + MARKER + "\n{\"ok\":" + ok + ",\"value\":" + valueJson + ",\"exception\":" + excJson + "}\n");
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

    public static void main(String[] args) {
        PrintStream realOut = System.out;
        if (args.length < 3) {
            emit(realOut, false, "null", "InvalidProbeArgs");
            return;
        }
        String rawTarget = args[0].trim().replace("\\", "/");
        while (rawTarget.startsWith("./")) rawTarget = rawTarget.substring(2);
        String funcName = args[1].trim();
        String argsJson = args[2];

        List<Object> parsedArgs;
        try {
            Object parsed = new MiniJson(argsJson).parse();
            if (!(parsed instanceof List<?>)) {
                emit(realOut, false, "null", "InvalidProbeArgs");
                return;
            }
            @SuppressWarnings("unchecked")
            List<Object> cast = (List<Object>) parsed;
            parsedArgs = cast;
        } catch (Exception e) {
            emit(realOut, false, "null", "InvalidProbeArgs");
            return;
        }

        Path workspaceRoot = Files.exists(Path.of("/workspace")) ? Path.of("/workspace") : Path.of("").toAbsolutePath();
        Path targetPath;
        try {
            if (rawTarget.isEmpty() || rawTarget.startsWith("/") || rawTarget.contains(":") || rawTarget.contains("..")) {
                emit(realOut, false, "null", "InvalidTargetPath");
                return;
            }
            targetPath = workspaceRoot.resolve(rawTarget);
            if (!Files.exists(targetPath)) {
                emit(realOut, false, "null", "FileNotFoundError");
                return;
            }
            Path curCheck = targetPath;
            while (curCheck != null && !curCheck.equals(workspaceRoot) && curCheck.startsWith(workspaceRoot)) {
                if (Files.isSymbolicLink(curCheck)) {
                    emit(realOut, false, "null", "InvalidTargetPath");
                    return;
                }
                curCheck = curCheck.getParent();
            }
            if (!targetPath.toRealPath().startsWith(workspaceRoot.toRealPath())) {
                emit(realOut, false, "null", "InvalidTargetPath");
                return;
            }
        } catch (Exception e) {
            emit(realOut, false, "null", "InvalidTargetPath");
            return;
        }

        Path buildDir = null;
        try {
            buildDir = Files.createTempDirectory(Path.of("/tmp"), "cc_java_");
            List<String> javacCmd = new ArrayList<>();
            javacCmd.add("javac");
            javacCmd.add("-d");
            javacCmd.add(buildDir.toString());
            try (var stream = Files.walk(workspaceRoot)) {
                stream.filter(p -> Files.isRegularFile(p) && !Files.isSymbolicLink(p) && p.toString().endsWith(".java"))
                      .forEach(p -> javacCmd.add(p.toString()));
            }
            Process p = new ProcessBuilder(javacCmd).redirectErrorStream(true).start();
            p.waitFor();
            if (p.exitValue() != 0) {
                emit(realOut, false, "null", "CompileError");
                return;
            }

            // Detecte package + nom de classe depuis le fichier cible
            String src = Files.readString(targetPath, StandardCharsets.UTF_8);
            String pkgName = "";
            for (String line : src.split("\\R")) {
                String trimmed = line.trim();
                if (trimmed.startsWith("package ") && trimmed.endsWith(";")) {
                    pkgName = trimmed.substring(8, trimmed.length() - 1).trim();
                    break;
                }
            }
            String simpleClass = targetPath.getFileName().toString().replaceFirst("\\.java$", "");
            String fqcn = pkgName.isEmpty() ? simpleClass : pkgName + "." + simpleClass;

            System.setOut(new PrintStream(OutputStream.nullOutputStream()));
            try (URLClassLoader loader = new URLClassLoader(new URL[]{buildDir.toUri().toURL()})) {
                Class<?> cls = loader.loadClass(fqcn);
                Method chosen = null;
                for (Method m : cls.getDeclaredMethods()) {
                    if (m.getName().equals(funcName) && m.getParameterCount() == parsedArgs.size()) {
                        chosen = m;
                        break;
                    }
                }
                if (chosen == null) {
                    emit(realOut, false, "null", "NoSuchMethodError");
                    return;
                }
                chosen.setAccessible(true);
                Class<?>[] paramTypes = chosen.getParameterTypes();
                Type[] genericParamTypes = chosen.getGenericParameterTypes();
                Object[] invokeArgs = new Object[paramTypes.length];
                for (int i = 0; i < paramTypes.length; i++) {
                    Type gType = i < genericParamTypes.length ? genericParamTypes[i] : paramTypes[i];
                    invokeArgs[i] = coerceArg(parsedArgs.get(i), paramTypes[i], gType);
                }
                Object instance = Modifier.isStatic(chosen.getModifiers()) ? null : cls.getDeclaredConstructor().newInstance();
                Object result = chosen.invoke(instance, invokeArgs);
                emit(realOut, true, toJson(result), null);
            } catch (InvocationTargetException ite) {
                Throwable cause = ite.getCause() != null ? ite.getCause() : ite;
                emit(realOut, false, "null", cause.getClass().getSimpleName());
            } catch (Throwable t) {
                emit(realOut, false, "null", t.getClass().getSimpleName());
            } finally {
                System.setOut(realOut);
            }
        } catch (Throwable t) {
            System.setOut(realOut);
            emit(realOut, false, "null", t.getClass().getSimpleName());
        }
    }
}
