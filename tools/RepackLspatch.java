import com.android.tools.build.apkzlib.sign.SigningExtension;
import com.android.tools.build.apkzlib.sign.SigningOptions;
import com.android.tools.build.apkzlib.zip.AlignmentRules;
import com.android.tools.build.apkzlib.zip.NestedZip;
import com.android.tools.build.apkzlib.zip.ZFile;
import com.android.tools.build.apkzlib.zip.ZFileOptions;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.KeyStore;
import java.security.cert.X509Certificate;
import java.util.Arrays;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.zip.CRC32;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/** Use the pinned LSPatch ZIP/signing API so unchanged entries share the nested original. */
class RepackLspatch {
    private static final String ORIGIN = "assets/lspatch/origin.apk";

    // ZipFile supplies independent, bounded streams for legitimate nested entries.
    // Unlike ZipInputStream, its entry streams need an explicit CRC/length check.
    private static InputStream checked(ZipFile zip, ZipEntry entry) throws IOException {
        return new FilterInputStream(zip.getInputStream(entry)) {
            final CRC32 crc = new CRC32();
            long size;

            @Override public int read(byte[] bytes, int offset, int length) throws IOException {
                int count = in.read(bytes, offset, length);
                if (count < 0) {
                    if (size != entry.getSize() || crc.getValue() != entry.getCrc()) {
                        throw new IOException("ZIP entry checksum/size mismatch: " + entry.getName());
                    }
                } else {
                    crc.update(bytes, offset, count);
                    size += count;
                }
                return count;
            }

            @Override public int read() throws IOException {
                byte[] one = new byte[1];
                return read(one, 0, 1) < 0 ? -1 : one[0] & 255;
            }
        };
    }

    private static boolean equal(InputStream left, InputStream right) throws IOException {
        byte[] a = new byte[65536], b = new byte[65536];
        while (true) {
            int x = left.readNBytes(a, 0, a.length), y = right.readNBytes(b, 0, b.length);
            if (x != y || !Arrays.equals(a, 0, x, b, 0, y)) return false;
            if (x == 0) return true;
        }
    }

    private static boolean same(ZipFile source, ZipEntry entry, ZipFile original) throws IOException {
        ZipEntry other = original.getEntry(entry.getName());
        if (other == null || entry.getSize() != other.getSize() || entry.getCrc() != other.getCrc()
                || entry.getMethod() != other.getMethod()) return false;
        // Equal CRCs alone are insufficient: only byte-identical entries may share storage.
        try (var left = checked(source, entry); var right = checked(original, other)) {
            return equal(left, right);
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 4 || args.length % 2 != 0) {
            throw new IllegalArgumentException("source original output keystore [entry replacement]...");
        }
        Path source = Path.of(args[0]), original = Path.of(args[1]), output = Path.of(args[2]);
        if (Files.exists(output)) throw new IOException("Output already exists");
        Map<String, Path> replacements = new HashMap<>();
        for (int i = 4; i < args.length; i += 2) {
            if (replacements.put(args[i], Path.of(args[i + 1])) != null
                    || args[i].equals(ORIGIN) || !Files.isRegularFile(Path.of(args[i + 1]))) {
                throw new IOException("Invalid replacement: " + args[i]);
            }
        }
        KeyStore store = KeyStore.getInstance(KeyStore.getDefaultType());
        try (var keyFile = Files.newInputStream(Path.of(args[3]))) {
            store.load(keyFile, System.getenv("TEMPLATE_KS_PASS").toCharArray());
        }
        var key = (KeyStore.PrivateKeyEntry) store.getEntry(System.getenv("TEMPLATE_KEY_ALIAS"),
                new KeyStore.PasswordProtection(System.getenv("TEMPLATE_KEY_PASS").toCharArray()));
        var options = new ZFileOptions().setNoTimestamps(true).setAlignmentRule(AlignmentRules.compose(
                AlignmentRules.constantForSuffix(".so", 16384),
                AlignmentRules.constantForSuffix(ORIGIN, 16384), AlignmentRules.constant(4)));
        int links = 0, copies = 0;
        try (var input = new ZipFile(source.toFile()); var origin = new ZipFile(original.toFile())) {
            ZipEntry nestedOriginal = input.getEntry(ORIGIN);
            if (nestedOriginal == null || nestedOriginal.getMethod() != ZipEntry.STORED
                    || nestedOriginal.getSize() != Files.size(original)) {
                throw new IOException("Embedded original is missing or changed");
            }
            try (var left = checked(input, nestedOriginal); var right = Files.newInputStream(original)) {
                if (!equal(left, right)) throw new IOException("Embedded original is not exact");
            }
            for (String name : replacements.keySet()) {
                if (input.getEntry(name) == null) throw new IOException("Replacement entry absent: " + name);
            }
            try (ZFile target = ZFile.openReadWrite(output.toFile(), options);
                 NestedZip nested = target.addNestedZip(z -> ORIGIN, original.toFile(), false)) {
                new SigningExtension(SigningOptions.builder().setMinSdkVersion(28)
                        .setV1SigningEnabled(false).setV2SigningEnabled(true)
                        .setKey(key.getPrivateKey())
                        .setCertificates((X509Certificate[]) key.getCertificateChain()).build()).register(target);
                var names = new HashSet<String>();
                var entries = input.entries();
                while (entries.hasMoreElements()) {
                    ZipEntry entry = entries.nextElement();
                    String name = entry.getName();
                    if (!names.add(name)) throw new IOException("Duplicate ZIP entry: " + name);
                    if (name.equals(ORIGIN)
                            || name.matches("META-INF/(?:MANIFEST\\.MF|[^/]+\\.(?:SF|RSA|DSA|EC))")) continue;
                    Path replacement = replacements.get(name);
                    if (replacement != null) {
                        try (var data = Files.newInputStream(replacement)) {
                            target.add(name, data, entry.getMethod() != ZipEntry.STORED);
                        }
                        copies++;
                    } else if (same(input, entry, origin)) {
                        if (!nested.addFileLink(name, name)) throw new IOException("Cannot link " + name);
                        links++;
                    } else {
                        try (var data = checked(input, entry)) {
                            target.add(name, data, entry.getMethod() != ZipEntry.STORED);
                        }
                        copies++;
                    }
                }
                target.realign();
            }
        }
        // Verify the final signed output before callers reuse the separately verified
        // original for analysis. Never materialize the large asset split in memory.
        try (var finished = new ZipFile(output.toFile())) {
            ZipEntry embedded = finished.getEntry(ORIGIN);
            if (embedded == null || embedded.getMethod() != ZipEntry.STORED
                    || embedded.getSize() != Files.size(original)) {
                throw new IOException("Final embedded original is missing or changed");
            }
            try (var left = checked(finished, embedded); var right = Files.newInputStream(original)) {
                if (!equal(left, right)) throw new IOException("Final embedded original is not exact");
            }
        }
        System.out.println("Shared " + links + " entries; copied " + copies + "; " + Files.size(output) + " bytes");
    }
}
