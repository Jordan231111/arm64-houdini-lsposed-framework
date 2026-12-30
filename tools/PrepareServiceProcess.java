import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Objects;
import java.util.zip.ZipFile;
import pxb.android.axml.Axml;
import pxb.android.axml.AxmlReader;
import pxb.android.axml.AxmlWriter;
import pxb.android.axml.NodeVisitor;

/** Edit only a reviewed, standalone service in the outer loader manifest. */
class PrepareServiceProcess {
    private static final String ANDROID = "http://schemas.android.com/apk/res/android";

    private static Object attribute(Axml.Node node, String namespace, String name) {
        var attrs = node.attrs.stream()
                .filter(a -> Objects.equals(namespace, a.ns) && name.equals(a.name)).toList();
        if (attrs.size() > 1) throw new IllegalArgumentException("Duplicate " + name);
        return attrs.isEmpty() ? null : attrs.get(0).value;
    }

    private static Axml.Node service(Axml xml, String host, String owner, String process) {
        if (xml.firsts.size() != 1 || !"manifest".equals(xml.firsts.get(0).name)
                || !host.equals(attribute(xml.firsts.get(0), null, "package")))
            throw new IllegalArgumentException("Unexpected manifest or package");
        var apps = xml.firsts.get(0).children.stream().filter(n -> "application".equals(n.name)).toList();
        if (apps.size() != 1) throw new IllegalArgumentException("Expected one application");
        var services = apps.get(0).children.stream().filter(n -> "service".equals(n.name)
                && owner.equals(attribute(n, ANDROID, "name"))).toList();
        if (services.size() != 1) throw new IllegalArgumentException("Expected one matching service");
        var node = services.get(0);
        boolean original = process == null;
        if (!node.children.isEmpty() || node.attrs.size() != (original ? 4 : 5)
                || !Boolean.TRUE.equals(attribute(node, ANDROID, "enabled"))
                || !Boolean.valueOf(original).equals(attribute(node, ANDROID, "exported"))
                || !Boolean.valueOf(original).equals(attribute(node, ANDROID, "isolatedProcess"))
                || !Objects.equals(process, attribute(node, ANDROID, "process")))
            throw new IllegalArgumentException("Unexpected service declaration");
        return node;
    }

    static byte[] prepare(byte[] manifest, String host, String owner, String process) throws Exception {
        Axml xml = new Axml();
        new AxmlReader(manifest).accept(xml);
        var node = service(xml, host, owner, null);
        // A service running with the app's permissions must stay private to its UID.
        node.attrs.removeIf(a -> "isolatedProcess".equals(a.name) || "exported".equals(a.name));
        node.attr(ANDROID, "exported", 0x01010010, NodeVisitor.TYPE_INT_BOOLEAN, 0);
        node.attr(ANDROID, "process", 0x01010011, NodeVisitor.TYPE_STRING, process);
        node.attr(ANDROID, "isolatedProcess", 0x010103a9, NodeVisitor.TYPE_INT_BOOLEAN, 0);
        AxmlWriter writer = new AxmlWriter();
        xml.accept(writer);
        byte[] result = writer.toByteArray();
        Axml check = new Axml();
        new AxmlReader(result).accept(check);
        service(check, host, owner, process);
        return result;
    }

    public static void main(String[] args) throws Exception {
        if (args.length != 5) throw new IllegalArgumentException("Expected APK, output, host, service, process");
        try (var zip = new ZipFile(args[0])) {
            byte[] manifest = zip.getInputStream(zip.getEntry("AndroidManifest.xml")).readAllBytes();
            Files.write(Path.of(args[1]), prepare(manifest, args[2], args[3], args[4]));
        }
    }
}
