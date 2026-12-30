import com.android.apksig.ApkVerifier;
import com.google.gson.Gson;
import com.google.gson.JsonParser;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.Map;
import java.util.TreeMap;
import java.util.Objects;
import java.util.Set;
import java.util.zip.ZipFile;
import pxb.android.axml.Axml;
import pxb.android.axml.AxmlReader;
import pxb.android.axml.AxmlVisitor;
import pxb.android.axml.AxmlWriter;
import pxb.android.axml.NodeVisitor;

/** Derive authentication identities from verified inputs; never replace the embedded original. */
class PrepareGoogleAuth {
    private static final String ANDROID = "http://schemas.android.com/apk/res/android";

    private static byte[] signer(Path apk) throws Exception {
        var result = new ApkVerifier.Builder(apk.toFile()).build().verify();
        if (!result.isVerified() || result.getSignerCertificates().size() != 1)
            throw new IllegalStateException("Require one verified APK signer: " + apk.getFileName());
        return result.getSignerCertificates().get(0).getEncoded();
    }

    private static String digest(String algorithm, byte[] value) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance(algorithm).digest(value));
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 7) throw new IllegalArgumentException("Original, patched, output directory, module package, companion, profile, target required");
        Path original = Path.of(args[0]), patched = Path.of(args[1]), output = Path.of(args[2]), companion = Path.of(args[4]);
        byte[] publisher = signer(original), companionSigner = signer(companion);
        String provider;
        Set<String> actions = new HashSet<>();
        try (var zip = new ZipFile(companion.toFile())) {
            byte[] bytes = zip.getInputStream(zip.getEntry("AndroidManifest.xml")).readAllBytes();
            Axml manifest = new Axml();
            new AxmlReader(bytes).accept(manifest);
            if (manifest.firsts.size() != 1) throw new IllegalStateException("Ambiguous companion manifest");
            provider = (String) manifest.firsts.get(0).attrs.stream()
                    .filter(attr -> attr.ns == null && "package".equals(attr.name)).findFirst().orElseThrow().value;
            new AxmlReader(bytes).accept(new AxmlVisitor() {
                @Override public NodeVisitor child(String ns, String name) { return visit(name); }
                NodeVisitor visit(String element) {
                    return new NodeVisitor() {
                        @Override public NodeVisitor child(String ns, String name) { return visit(name); }
                        @Override public void attr(String ns, String name, int resourceId, int type, Object value) {
                            if (element.equals("action") && ANDROID.equals(ns) && name.equals("name")) actions.add(String.valueOf(value));
                        }
                    };
                }
            });
        }
        if (!provider.equals("app.morphe.android.gms") || provider.equals(args[3])
                || !actions.contains(provider + ".auth.GOOGLE_SIGN_IN")
                || !actions.contains(provider + ".auth.api.signin.service.START"))
            throw new IllegalStateException("Companion does not declare the supported authentication protocol");
        String publisherSha1 = digest("SHA-1", publisher), companionSha256 = digest("SHA-256", companionSigner);
        String module = args[3], profile = args[5], target = args[6];
        Map<String, Object> values = new TreeMap<>();
        boolean credentials = profile.equals("microg-credentials-v2") || profile.equals("microg-play-games-v2");
        values.put(provider + ".SPOOFED_PACKAGE_SIGNATURE", publisherSha1);
        values.put("app.revanced.MICROG_PACKAGE_NAME", provider);
        switch (profile) {
            case "microg-sign-in-v2" -> {
                values.put(module + ".auth.provider", provider);
                values.put(module + ".auth.certificate", companionSha256);
            }
            case "microg-legacy-v2", "microg-credentials-v2" -> {
                values.put(provider + ".SPOOFED_PACKAGE_NAME", target);
                values.put(provider + ".COMPANION_CERTIFICATE_SHA256", companionSha256);
            }
            case "microg-play-games-v2" -> {
                values.put(provider + ".SPOOFED_PACKAGE_NAME", target);
                values.put(provider + ".SPOOFED_PACKAGE_SIGNATURE", publisherSha1.toUpperCase(java.util.Locale.ROOT));
                values.put(module + ".MICROG_PLAY_GAMES", -1);
                values.put(module + ".MICROG_IDENTITY_SIGN_IN", -1);
                values.put(module + ".MICROG_COMPANION_CERTIFICATE", companionSha256.toUpperCase(java.util.Locale.ROOT));
            }
            default -> throw new IllegalArgumentException("Unsupported host profile");
        }
        Axml xml = new Axml();
        try (var zip = new ZipFile(patched.toFile())) {
            var config = JsonParser.parseString(new String(zip.getInputStream(zip.getEntry("assets/lspatch/config.json"))
                    .readAllBytes(), StandardCharsets.UTF_8)).getAsJsonObject();
            var embedded = config.get("originalSignature");
            boolean stock = profile.equals("microg-credentials-v2");
            if (config.get("sigBypassLevel").getAsInt() != (stock ? 0 : 2))
                throw new IllegalStateException("Unexpected loader signature mode");
            if (embedded == null || embedded.isJsonNull() || embedded.getAsString().isEmpty()) {
                if (!stock) throw new IllegalStateException("Missing publisher identity");
            } else if (!MessageDigest.isEqual(HexFormat.of().parseHex(embedded.getAsString()), publisher)) {
                throw new IllegalStateException("LSPatch publisher identity differs");
            }
            var replacement = config.get("gmsReplacementPackage");
            if (replacement != null && !replacement.isJsonNull() && !replacement.getAsString().isEmpty())
                throw new IllegalStateException("Conflicting authentication routing");
            new AxmlReader(zip.getInputStream(zip.getEntry("AndroidManifest.xml")).readAllBytes()).accept(xml);
        }
        var root = root(xml);
        if (!target.equals(attribute(root, null, "package"))) throw new IllegalStateException("Wrong host");
        var app = single(root, "application");
        for (var item : values.entrySet()) {
            int type = item.getValue() instanceof String ? NodeVisitor.TYPE_STRING : NodeVisitor.TYPE_INT_BOOLEAN;
            metadata(app, item.getKey(), type, item.getValue());
        }
        String permission = "android.permission.CREDENTIAL_MANAGER_SET_ALLOWED_PROVIDERS";
        // Manifest mergers may keep multiple queries blocks. Preserve all of them.
        if (!visible(root, provider)) {
            var queries = root.children.stream().filter(n -> "queries".equals(n.name)).findFirst()
                    .orElseGet(() -> (Axml.Node) root.child(null, "queries"));
            ensureNamed(queries, "package", provider);
        }
        if (credentials) ensureNamed(root, "uses-permission", permission);
        AxmlWriter writer = new AxmlWriter();
        xml.accept(writer);
        byte[] manifest = writer.toByteArray();
        Axml check = new Axml();
        new AxmlReader(manifest).accept(check);
        var result = root(check);
        if (!target.equals(attribute(result, null, "package"))
                || !visible(result, provider)
                || (credentials && !hasName(result, "uses-permission", permission)))
            throw new IllegalStateException("Incomplete host visibility or permissions");
        var finalApp = single(result, "application");
        for (var item : values.entrySet()) {
            var nodes = finalApp.children.stream().filter(n -> "meta-data".equals(n.name)
                    && item.getKey().equals(attribute(n, ANDROID, "name"))).toList();
            Object actual = nodes.size() == 1 ? attribute(nodes.get(0), ANDROID, "value") : null;
            // The AXML reader decodes TYPE_INT_BOOLEAN as Boolean.
            Object expected = item.getValue() instanceof Integer ? Boolean.TRUE : item.getValue();
            if (!expected.equals(actual))
                throw new IllegalStateException("Incorrect host metadata for " + item.getKey());
        }
        Files.createDirectories(output);
        Files.write(output.resolve("AndroidManifest.xml"), manifest);
        Files.writeString(output.resolve("identity.json"), new Gson().toJson(Map.of(
                "profile", profile, "provider", provider, "publisher_certificate_sha1", publisherSha1,
                "publisher_certificate_sha256", digest("SHA-256", publisher), "companion_certificate_sha256", companionSha256)) + "\n");
    }

    private static boolean hasName(Axml.Node parent, String element, String name) {
        return parent.children.stream().anyMatch(n -> element.equals(n.name) && name.equals(attribute(n, ANDROID, "name")));
    }

    private static void ensureNamed(Axml.Node parent, String element, String name) {
        if (!hasName(parent, element, name))
            parent.child(null, element).attr(ANDROID, "name", 0x01010003, NodeVisitor.TYPE_STRING, name);
    }

    private static boolean visible(Axml.Node root, String provider) {
        return root.children.stream().filter(n -> "queries".equals(n.name))
                .anyMatch(n -> hasName(n, "package", provider));
    }

    private static Axml.Node single(Axml.Node parent, String name) {
        var nodes = parent.children.stream().filter(n -> name.equals(n.name)).toList();
        if (nodes.size() != 1) throw new IllegalStateException("Expected one " + name);
        return nodes.get(0);
    }

    private static Axml.Node root(Axml xml) {
        if (xml.firsts.size() != 1 || !"manifest".equals(xml.firsts.get(0).name)) {
            throw new IllegalArgumentException("Expected one manifest root");
        }
        return xml.firsts.get(0);
    }

    private static Object attribute(Axml.Node node, String namespace, String name) {
        return node.attrs.stream().filter(a -> Objects.equals(namespace, a.ns) && name.equals(a.name))
                .map(a -> a.value).findFirst().orElse(null);
    }

    private static void metadata(Axml.Node app, String name, int type, Object value) {
        app.children.removeIf(n -> "meta-data".equals(n.name) && name.equals(attribute(n, ANDROID, "name")));
        Axml.Node meta = (Axml.Node) app.child(null, "meta-data");
        meta.attr(ANDROID, "name", 0x01010003, NodeVisitor.TYPE_STRING, name);
        meta.attr(ANDROID, "value", 0x01010024, type, value);
    }
}
