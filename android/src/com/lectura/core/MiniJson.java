package com.lectura.core;

import java.util.ArrayList;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Zero-dependency RFC 8259 JSON parser and serializer (Java 8 / Android API 26+ compatible). */
public final class MiniJson {
    private MiniJson() {}

    public static final class JsonException extends RuntimeException {
        private static final long serialVersionUID = 1L;

        public JsonException(String message) {
            super(message);
        }
    }

    public static Object parse(String text) {
        if (text == null) {
            throw new JsonException("JSON input is null");
        }
        Parser p = new Parser(text);
        p.skipWs();
        Object val = p.parseValue();
        p.skipWs();
        if (p.pos < p.len) {
            throw new JsonException("Trailing characters after JSON root at position " + p.pos);
        }
        return val;
    }

    @SuppressWarnings("unchecked")
    public static Map<String, Object> parseObject(String text) {
        Object val = parse(text);
        if (!(val instanceof Map)) {
            throw new JsonException("Expected JSON object");
        }
        return (Map<String, Object>) val;
    }

    @SuppressWarnings("unchecked")
    public static List<Object> parseArray(String text) {
        Object val = parse(text);
        if (!(val instanceof List)) {
            throw new JsonException("Expected JSON array");
        }
        return (List<Object>) val;
    }

    @SuppressWarnings("unchecked")
    public static Map<String, Object> asMap(Object obj) {
        return (obj instanceof Map) ? (Map<String, Object>) obj : null;
    }

    @SuppressWarnings("unchecked")
    public static List<Object> asList(Object obj) {
        return (obj instanceof List) ? (List<Object>) obj : null;
    }

    public static String asString(Object obj, String fallback) {
        if (obj == null) {
            return fallback;
        }
        return (obj instanceof String) ? (String) obj : String.valueOf(obj);
    }

    public static String asStrictString(Object obj) {
        return (obj instanceof String) ? (String) obj : null;
    }

    public static boolean asBool(Object obj, boolean fallback) {
        if (obj instanceof Boolean) {
            return ((Boolean) obj).booleanValue();
        }
        return fallback;
    }

    public static Integer asIntOrNull(Object obj) {
        if (obj instanceof Number) {
            return Integer.valueOf(((Number) obj).intValue());
        }
        return null;
    }

    public static String stringify(Object obj, boolean pretty) {
        StringBuilder sb = new StringBuilder();
        writeValue(obj, sb, pretty, 0);
        return sb.toString();
    }

    @SuppressWarnings("unchecked")
    private static void writeValue(Object val, StringBuilder sb, boolean pretty, int depth) {
        if (val == null) {
            sb.append("null");
            return;
        }
        if (val instanceof Boolean) {
            sb.append(((Boolean) val).booleanValue() ? "true" : "false");
            return;
        }
        if (val instanceof Number) {
            sb.append(val.toString());
            return;
        }
        if (val instanceof String) {
            writeQuoted((String) val, sb);
            return;
        }
        if (val instanceof Map) {
            Map<String, Object> map = (Map<String, Object>) val;
            if (map.isEmpty()) {
                sb.append("{}");
                return;
            }
            sb.append('{');
            Iterator<Map.Entry<String, Object>> it = map.entrySet().iterator();
            boolean first = true;
            while (it.hasNext()) {
                Map.Entry<String, Object> entry = it.next();
                if (!first) {
                    sb.append(',');
                }
                first = false;
                if (pretty) {
                    sb.append('\n');
                    indent(sb, depth + 1);
                }
                writeQuoted(String.valueOf(entry.getKey()), sb);
                sb.append(pretty ? ": " : ":");
                writeValue(entry.getValue(), sb, pretty, depth + 1);
            }
            if (pretty) {
                sb.append('\n');
                indent(sb, depth);
            }
            sb.append('}');
            return;
        }
        if (val instanceof List) {
            List<Object> list = (List<Object>) val;
            if (list.isEmpty()) {
                sb.append("[]");
                return;
            }
            sb.append('[');
            for (int i = 0; i < list.size(); i++) {
                if (i > 0) {
                    sb.append(',');
                }
                if (pretty) {
                    sb.append('\n');
                    indent(sb, depth + 1);
                }
                writeValue(list.get(i), sb, pretty, depth + 1);
            }
            if (pretty) {
                sb.append('\n');
                indent(sb, depth);
            }
            sb.append(']');
            return;
        }
        writeQuoted(String.valueOf(val), sb);
    }

    private static void indent(StringBuilder sb, int depth) {
        for (int i = 0; i < depth; i++) {
            sb.append("  ");
        }
    }

    private static void writeQuoted(String s, StringBuilder sb) {
        sb.append('"');
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"':
                    sb.append("\\\"");
                    break;
                case '\\':
                    sb.append("\\\\");
                    break;
                case '\b':
                    sb.append("\\b");
                    break;
                case '\f':
                    sb.append("\\f");
                    break;
                case '\n':
                    sb.append("\\n");
                    break;
                case '\r':
                    sb.append("\\r");
                    break;
                case '\t':
                    sb.append("\\t");
                    break;
                default:
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
                    break;
            }
        }
        sb.append('"');
    }

    private static final class Parser {
        final String s;
        final int len;
        int pos = 0;

        Parser(String s) {
            this.s = s;
            this.len = s.length();
            if (this.len > 0 && s.charAt(0) == '\uFEFF') {
                this.pos = 1;
            }
        }

        void skipWs() {
            while (pos < len) {
                char c = s.charAt(pos);
                if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
                    pos++;
                } else {
                    break;
                }
            }
        }

        Object parseValue() {
            skipWs();
            if (pos >= len) {
                throw new JsonException("Unexpected end of JSON input");
            }
            char c = s.charAt(pos);
            if (c == '{') {
                return parseObjectInternal();
            }
            if (c == '[') {
                return parseArrayInternal();
            }
            if (c == '"') {
                return parseStringInternal();
            }
            if (c == 't' && s.startsWith("true", pos)) {
                pos += 4;
                return Boolean.TRUE;
            }
            if (c == 'f' && s.startsWith("false", pos)) {
                pos += 5;
                return Boolean.FALSE;
            }
            if (c == 'n' && s.startsWith("null", pos)) {
                pos += 4;
                return null;
            }
            if (c == '-' || (c >= '0' && c <= '9')) {
                return parseNumberInternal();
            }
            throw new JsonException("Unexpected character '" + c + "' at position " + pos);
        }

        Map<String, Object> parseObjectInternal() {
            pos++; // '{'
            skipWs();
            Map<String, Object> map = new LinkedHashMap<>();
            if (pos < len && s.charAt(pos) == '}') {
                pos++;
                return map;
            }
            while (true) {
                skipWs();
                if (pos >= len || s.charAt(pos) != '"') {
                    throw new JsonException("Expected object key string at position " + pos);
                }
                String key = parseStringInternal();
                skipWs();
                if (pos >= len || s.charAt(pos) != ':') {
                    throw new JsonException("Expected ':' after key at position " + pos);
                }
                pos++;
                Object val = parseValue();
                map.put(key, val);
                skipWs();
                if (pos >= len) {
                    throw new JsonException("Unterminated JSON object");
                }
                char next = s.charAt(pos);
                if (next == '}') {
                    pos++;
                    return map;
                }
                if (next != ',') {
                    throw new JsonException("Expected ',' or '}' at position " + pos);
                }
                pos++;
            }
        }

        List<Object> parseArrayInternal() {
            pos++; // '['
            skipWs();
            List<Object> list = new ArrayList<>();
            if (pos < len && s.charAt(pos) == ']') {
                pos++;
                return list;
            }
            while (true) {
                list.add(parseValue());
                skipWs();
                if (pos >= len) {
                    throw new JsonException("Unterminated JSON array");
                }
                char next = s.charAt(pos);
                if (next == ']') {
                    pos++;
                    return list;
                }
                if (next != ',') {
                    throw new JsonException("Expected ',' or ']' at position " + pos);
                }
                pos++;
            }
        }

        String parseStringInternal() {
            pos++; // '"'
            StringBuilder sb = new StringBuilder();
            while (pos < len) {
                char c = s.charAt(pos++);
                if (c == '"') {
                    return sb.toString();
                }
                if (c == '\\') {
                    if (pos >= len) {
                        throw new JsonException("Unterminated escape sequence");
                    }
                    char esc = s.charAt(pos++);
                    switch (esc) {
                        case '"':
                            sb.append('"');
                            break;
                        case '\\':
                            sb.append('\\');
                            break;
                        case '/':
                            sb.append('/');
                            break;
                        case 'b':
                            sb.append('\b');
                            break;
                        case 'f':
                            sb.append('\f');
                            break;
                        case 'n':
                            sb.append('\n');
                            break;
                        case 'r':
                            sb.append('\r');
                            break;
                        case 't':
                            sb.append('\t');
                            break;
                        case 'u':
                            if (pos + 4 > len) {
                                throw new JsonException("Incomplete unicode escape");
                            }
                            String hex = s.substring(pos, pos + 4);
                            pos += 4;
                            try {
                                sb.append((char) Integer.parseInt(hex, 16));
                            } catch (NumberFormatException ex) {
                                throw new JsonException("Invalid unicode escape: \\u" + hex);
                            }
                            break;
                        default:
                            throw new JsonException("Invalid escape '\\" + esc + "'");
                    }
                } else {
                    if (c < 0x20) {
                        throw new JsonException("Unescaped control char in JSON string");
                    }
                    sb.append(c);
                }
            }
            throw new JsonException("Unterminated JSON string");
        }

        Number parseNumberInternal() {
            int start = pos;
            if (s.charAt(pos) == '-') {
                pos++;
            }
            if (pos >= len) {
                throw new JsonException("Invalid JSON number at " + start);
            }
            if (s.charAt(pos) == '0') {
                pos++;
            } else if (s.charAt(pos) >= '1' && s.charAt(pos) <= '9') {
                while (pos < len && s.charAt(pos) >= '0' && s.charAt(pos) <= '9') {
                    pos++;
                }
            } else {
                throw new JsonException("Invalid JSON number at " + start);
            }
            boolean isFloat = false;
            if (pos < len && s.charAt(pos) == '.') {
                isFloat = true;
                pos++;
                if (pos >= len || s.charAt(pos) < '0' || s.charAt(pos) > '9') {
                    throw new JsonException("Invalid fraction in JSON number at " + start);
                }
                while (pos < len && s.charAt(pos) >= '0' && s.charAt(pos) <= '9') {
                    pos++;
                }
            }
            if (pos < len && (s.charAt(pos) == 'e' || s.charAt(pos) == 'E')) {
                isFloat = true;
                pos++;
                if (pos < len && (s.charAt(pos) == '+' || s.charAt(pos) == '-')) {
                    pos++;
                }
                if (pos >= len || s.charAt(pos) < '0' || s.charAt(pos) > '9') {
                    throw new JsonException("Invalid exponent in JSON number at " + start);
                }
                while (pos < len && s.charAt(pos) >= '0' && s.charAt(pos) <= '9') {
                    pos++;
                }
            }
            String numStr = s.substring(start, pos);
            try {
                if (isFloat) {
                    return Double.valueOf(numStr);
                }
                long l = Long.parseLong(numStr);
                if (l >= Integer.MIN_VALUE && l <= Integer.MAX_VALUE) {
                    return Integer.valueOf((int) l);
                }
                return Long.valueOf(l);
            } catch (NumberFormatException ex) {
                throw new JsonException("Number parse error: " + numStr);
            }
        }
    }
}
