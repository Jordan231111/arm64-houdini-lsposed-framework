import com.template.lsposed.FeatureRegistry;
import com.template.lsposed.ModuleEntry;
import com.template.lsposed.TemplateConfig;
import com.template.lsposed.engine.EngineDetector;
import io.github.libxposed.api.XposedModule;
import java.io.File;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Map;

/** Each case runs in a fresh JVM so process-scoped state matches a fresh app process. */
public class ContractChecks {
    private static void check(boolean condition, String description) {
        if (!condition) throw new AssertionError(description);
    }

    private static void parse(String text) throws Exception {
        Method method = FeatureRegistry.class.getDeclaredMethod("parseAndApply", String.class);
        method.setAccessible(true);
        method.invoke(null, text);
    }

    private static File storage() throws Exception {
        File file = Files.createTempDirectory("feature-state").resolve("state.json").toFile();
        Field field = FeatureRegistry.class.getDeclaredField("storage");
        field.setAccessible(true);
        field.set(null, file);
        file.getParentFile().deleteOnExit();
        file.deleteOnExit();
        return file;
    }

    private static void load() throws Exception {
        Method method = FeatureRegistry.class.getDeclaredMethod("load");
        method.setAccessible(true);
        method.invoke(null);
    }

    @SuppressWarnings("unchecked")
    public static void main(String[] args) throws Exception {
        String test = args[0];
        if (test.equals("settings_writer")) {
            Path directory = Path.of(args[1]);
            FeatureRegistry.initialize(new android.content.Context() {
                @Override public File getFilesDir() { return directory.toFile(); }
            });
            Files.createFile(directory.resolve(args[2] + ".ready"));
            long deadline = System.nanoTime() + 5_000_000_000L;
            while (!Files.exists(directory.resolve("start"))) {
                check(System.nanoTime() < deadline, "Writer startup timed out");
                Thread.sleep(5);
            }
            if (args[2].equals("number")) FeatureRegistry.setFloat("multiplier", 5.4f);
            else FeatureRegistry.setBool("enabled", false);
            return;
        }
        if (test.equals("hold_settings_lock")) {
            Path directory = Path.of(args[1]);
            String lockName = TemplateConfig.FEATURE_STATE_FILE_NAME + ".lock";
            try (var stream = new java.io.FileOutputStream(directory.resolve(lockName).toFile());
                 var lock = stream.getChannel().lock()) {
                Files.createFile(directory.resolve("ready"));
                long deadline = System.nanoTime() + 5_000_000_000L;
                while (!Files.exists(directory.resolve("release"))) {
                    check(System.nanoTime() < deadline, "A UI write waited for the file lock");
                    Thread.sleep(5);
                }
            }
            return;
        }
        if (test.startsWith("hook")) {
            XposedModule.failFirst = test.equals("hook_retry");
            ModuleEntry module = new ModuleEntry();
            module.onModuleLoaded(() -> TemplateConfig.TARGET_PACKAGES[0]);
            module.onPackageLoaded(() -> TemplateConfig.TARGET_PACKAGES[0]);
            module.onPackageReady(() -> TemplateConfig.TARGET_PACKAGES[0]);
            System.out.println("attempts=" + XposedModule.attempts + " installed=" + XposedModule.installed);
            for (String method : new String[]{"attach"}) {
                check(XposedModule.installed.getOrDefault(method, 0) == 1,
                      "Each hook must register once; a failed registration must retry at package-ready");
            }
            check(!XposedModule.installed.containsKey("onResume"),
                  "The module must not install the Activity smoke-test hook");
            return;
        }
        if (test.equals("process_scope")) {
            String target = TemplateConfig.TARGET_PACKAGES[0];
            check(!TemplateConfig.shouldHookProcess(target, null), "Unknown process is not assumed to be main");
            String original = TemplateConfig.TARGET_PROCESS_SUFFIXES[0];
            TemplateConfig.TARGET_PROCESS_SUFFIXES[0] = "*";
            check(!TemplateConfig.shouldHookProcess(target, target + ":sandboxed_process0:renderer"), "Indexed sandbox process remains excluded");
            check(!TemplateConfig.shouldHookProcess(target, target + ":isolated_process4"), "Indexed isolated process remains excluded");
            check(TemplateConfig.shouldHookProcess(target, target), "Main process remains eligible");
            TemplateConfig.TARGET_PROCESS_SUFFIXES[0] = original;
            return;
        }
        if (test.startsWith("engine_")) {
            File directory = Files.createTempDirectory("engine-fixture").toFile();
            File apk = new File(directory, "base.apk");
            File split = new File(directory, "split.apk");
            try (var zip = new java.util.zip.ZipOutputStream(new java.io.FileOutputStream(apk))) {
                zip.putNextEntry(new java.util.zip.ZipEntry("assets/placeholder")); zip.closeEntry();
            }
            String library = switch (test) {
                case "engine_unity_split" -> "libil2cpp.so";
                case "engine_unreal_split" -> "libUnreal.so";
                case "engine_mixed", "engine_ue4" -> "libUE4.so";
                case "engine_javascript" -> "libjsc.so";
                case "engine_react" -> "libreactnative.so";
                case "engine_native" -> "libcustom.so";
                default -> null;
            };
            if (library != null) try (var zip = new java.util.zip.ZipOutputStream(new java.io.FileOutputStream(split))) {
                zip.putNextEntry(new java.util.zip.ZipEntry("lib/arm64-v8a/" + library)); zip.closeEntry();
                if (test.equals("engine_mixed")) {
                    zip.putNextEntry(new java.util.zip.ZipEntry("lib/armeabi-v7a/libunity.so")); zip.closeEntry();
                }
            }
            var info = new android.content.pm.ApplicationInfo();
            info.sourceDir = apk.getPath();
            info.splitSourceDirs = library == null ? null : new String[]{split.getPath()};
            var context = new android.content.Context() {
                @Override public android.content.pm.ApplicationInfo getApplicationInfo() { return info; }
            };
            EngineDetector.Engine expected = switch (test) {
                case "engine_unity_split", "engine_mixed" -> EngineDetector.Engine.UNITY;
                case "engine_unreal_split", "engine_ue4" -> EngineDetector.Engine.UNREAL;
                case "engine_javascript" -> EngineDetector.Engine.JAVASCRIPT;
                case "engine_react" -> EngineDetector.Engine.REACT_NATIVE;
                case "engine_native" -> EngineDetector.Engine.NATIVE;
                default -> EngineDetector.Engine.JAVA;
            };
            check(EngineDetector.detect(context) == expected, "Packaged engine evidence: " + test);
            if (test.equals("engine_mixed")) {
                var session = new EngineDetector.Session();
                var result = session.inspect(context);
                check(result.candidates.size() == 2 && result.label().contains("unreal")
                        && result.label().contains("unity"), "Mixed libraries must remain visible");
                check(result.packagedByAbi.get("arm64-v8a").equals(java.util.List.of("libUE4.so"))
                        && result.packagedByAbi.get("armeabi-v7a").equals(java.util.List.of("libunity.so")),
                        "Each APK marker keeps its ABI");
                check(result.mapped.isEmpty(), "Packaging does not imply loading");
                info.splitSourceDirs = null;
                check(session.inspect(context).candidates.isEmpty(), "Removed split still contributed markers");
                check(result.candidates.size() == 2, "Subsequent scan changed a prior result");
            }
            if (test.equals("engine_late_split")) {
                var session = new EngineDetector.Session();
                info.splitSourceDirs = new String[]{split.getPath()};
                var incomplete = session.inspect(context);
                check(incomplete.engine == EngineDetector.Engine.UNKNOWN && !incomplete.archivesComplete,
                        "Incomplete split is inconclusive");
                try (var zip = new java.util.zip.ZipOutputStream(new java.io.FileOutputStream(split))) {
                    zip.putNextEntry(new java.util.zip.ZipEntry("lib/arm64-v8a/libgodot_android.so"));
                    zip.closeEntry();
                }
                var detection = session.inspect(context);
                check(detection.engine == EngineDetector.Engine.GODOT && detection.evidence.contains("libgodot_android.so"),
                      "Late readable split must contribute evidence in the same session");
                info.splitSourceDirs = null;
                check(session.inspect(context).engine == EngineDetector.Engine.JAVA, "Removed split must leave the evidence set");
            }
            if (split.exists()) check(split.delete(), "Remove split fixture");
            check(apk.delete() && directory.delete(), "Remove engine fixture");
            return;
        }
        FeatureRegistry.initialize(null);
        switch (test) {
            case "shared_settings": {
                Path dir = Files.createTempDirectory("shared-settings");
                Path state = dir.resolve(TemplateConfig.FEATURE_STATE_FILE_NAME);
                Files.writeString(state, "{\"late\":3.5}");
                Process[] writers = new Process[2];
                try {
                    String[] kinds = {"number", "toggle"};
                    for (int i = 0; i < kinds.length; i++) {
                        writers[i] = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                                "-cp", System.getProperty("java.class.path"), "ContractChecks", "settings_writer",
                                dir.toString(), kinds[i]).inheritIO().start();
                    }
                    long deadline = System.nanoTime() + 5_000_000_000L;
                    while (!(Files.exists(dir.resolve("number.ready")) && Files.exists(dir.resolve("toggle.ready")))) {
                        check(System.nanoTime() < deadline, "Writers did not load the shared settings");
                        Thread.sleep(5);
                    }
                    Files.createFile(dir.resolve("start"));
                    for (Process writer : writers) check(writer.waitFor() == 0, "Writer failed");
                    String result = Files.readString(state);
                    check(result.contains("\"enabled\":false") && result.contains("\"multiplier\":5.4") &&
                            result.contains("\"late\":3.5"), "Independent process edits were lost: " + result);
                } finally {
                    for (Process writer : writers) if (writer != null) writer.destroyForcibly();
                    try (var files = Files.list(dir)) {
                        for (Path file : files.toList()) Files.delete(file);
                    }
                    Files.delete(dir);
                }
                break;
            }
            case "native_snapshot":
                FeatureRegistry.setBool("enabled", false);
                FeatureRegistry.setFloat("multiplier", 5.4f);
                var values = FeatureRegistry.nativeSnapshot();
                check(!values.enabled, "Snapshot missed the master setting");
                var stamp = values.getClass().getDeclaredField("revision");
                stamp.setAccessible(true);
                var since = FeatureRegistry.class.getDeclaredMethod("nativeSnapshotSince", long.class);
                since.setAccessible(true);
                long published = stamp.getLong(values);
                check(since.invoke(null, published) == null, "An unchanged snapshot was rebuilt");
                int index = java.util.Arrays.asList(values.keys).indexOf("multiplier");
                check(index >= 0 && values.values[index] == (double) 5.4f, "Snapshot lost a native numeric setting");
                FeatureRegistry.setFloat("multiplier", 2f);
                check(values.values[index] == (double) 5.4f, "Published settings changed after capture");
                check(since.invoke(null, published) != null, "A newer settings snapshot was suppressed");
                break;
            case "nan_write":
                FeatureRegistry.setFloat("multiplier", 2f);
                FeatureRegistry.setFloat("multiplier", Float.NaN);
                check(FeatureRegistry.getFloat("multiplier") == 2f, "NaN must not replace a finite setting");
                break;
            case "infinite_write":
                FeatureRegistry.setFloat("multiplier", 2f);
                FeatureRegistry.setFloat("multiplier", Float.POSITIVE_INFINITY);
                check(FeatureRegistry.getFloat("multiplier") == 2f, "Infinity must not replace a finite setting");
                break;
            case "malformed_bool":
                parse("{\"enabled\":garbage}");
                check(FeatureRegistry.getBool("enabled"), "Malformed booleans must not disable the module");
                break;
            case "nan_load":
                parse("{\"multiplier\":NaN}");
                check(FeatureRegistry.getFloat("multiplier") == 1f, "Non-finite persisted values must be ignored");
                break;
            case "precision_roundtrip":
                storage();
                String preciseKey = "precise_value";
                FeatureRegistry.register(FeatureRegistry.Feature.number(preciseKey, "Precise", 1f, 1f, 30f));
                float original = 1.2345678f;
                FeatureRegistry.setFloat(preciseKey, original);
                Field field = FeatureRegistry.class.getDeclaredField("FLOATS");
                field.setAccessible(true);
                ((Map<String, Float>) field.get(null)).put(preciseKey, 1f);
                load();
                float restored = FeatureRegistry.getFloat(preciseKey);
                System.out.println("saved=" + original + " restored=" + restored);
                check(restored == original, "Persistence must preserve the float value exactly");
                break;
            case "bounded_load":
                File file = storage();
                Files.writeString(file.toPath(), "{\"multiplier\":3,\"padding\":" + " ".repeat(70_000) + "0}");
                load();
                check(FeatureRegistry.getFloat("multiplier") == 1f, "Ignore oversized state files before applying values");
                break;
            case "finite_clamp":
                storage();
                FeatureRegistry.setFloat("multiplier", -2f);
                check(FeatureRegistry.getFloat("multiplier") == 1f, "Lower bound");
                FeatureRegistry.setFloat("multiplier", 300f);
                check(FeatureRegistry.getFloat("multiplier") == 30f, "Upper bound");
                parse("{\"enabled\":false,\"multiplier\":2.5}");
                check(!FeatureRegistry.getBool("enabled") && FeatureRegistry.getFloat("multiplier") == 2.5f,
                      "Valid existing state stays compatible");
                break;
            case "integer_steps":
                storage();
                FeatureRegistry.register(FeatureRegistry.Feature.integer("integer", "Integer", 1, 1, 100));
                FeatureRegistry.setFloat("integer", 17.6f);
                check(FeatureRegistry.getFloat("integer") == 18f, "Whole-number step");
                parse("{\"integer\":19.2}");
                check(FeatureRegistry.getFloat("integer") == 19f, "Stored and live values share normalization");
                FeatureRegistry.setFloat("integer", 200f);
                check(FeatureRegistry.getFloat("integer") == 100f, "Inclusive maximum");
                boolean rejectedWideInteger = false;
                try { FeatureRegistry.Feature.integer("wide", "Wide", 1, 1, 20_000_000); }
                catch (IllegalArgumentException expected) { rejectedWideInteger = true; }
                check(rejectedWideInteger, "Float-backed integer controls must reject inexact integer ranges");
                break;
            case "atomic_parse":
                parse("{\"enabled\":false,\"multiplier\":}");
                check(FeatureRegistry.getBool("enabled"), "Invalid document must not partially apply");
                parse("{\"enabled\":false,\"enabled\":true}");
                check(FeatureRegistry.getBool("enabled"), "Duplicate keys are rejected atomically");
                parse("{\"enabled\":false,}");
                check(FeatureRegistry.getBool("enabled"), "Trailing comma is rejected");
                break;
            case "late_registration":
                parse("{\"later\":2.5}");
                FeatureRegistry.register(FeatureRegistry.Feature.number("later", "Later", 1f, 1f, 10f));
                check(FeatureRegistry.getFloat("later") == 2.5f, "Late registration must retain loaded state");
                FeatureRegistry.setFloat("later", 3f);
                FeatureRegistry.register(FeatureRegistry.Feature.number("later", "Renamed", 1f, 1f, 10f));
                check(FeatureRegistry.getFloat("later") == 3f, "Re-registering must not overwrite current state");
                break;
            case "narrowed_bounds":
                File saved = storage();
                FeatureRegistry.register(FeatureRegistry.Feature.number("bounded", "Amount", 1, 0, 20));
                FeatureRegistry.setFloat("bounded", 18);
                long previousCatalog = FeatureRegistry.catalogRevision();
                java.util.concurrent.atomic.AtomicInteger updates = new java.util.concurrent.atomic.AtomicInteger();
                FeatureRegistry.Listener listener = key -> updates.incrementAndGet();
                FeatureRegistry.addListener(listener);
                FeatureRegistry.addListener(listener);
                FeatureRegistry.register(FeatureRegistry.Feature.number("bounded", "Revised", 1, 0, 5));
                check(FeatureRegistry.getFloat("bounded") == 5, "New bounds must apply to the live value");
                check(Files.readString(saved.toPath()).contains("\"bounded\":5.0"), "Corrected value must persist");
                check(FeatureRegistry.catalogRevision() != previousCatalog && updates.get() == 1,
                      "A definition change must notify a registered listener exactly once");
                break;
            case "preview_commit":
                File destination = storage();
                FeatureRegistry.previewFloat("multiplier", 2f);
                FeatureRegistry.previewFloat("multiplier", 3f);
                check(!destination.exists(), "Slider previews must avoid synchronous file writes");
                FeatureRegistry.commit();
                String prior = Files.readString(destination.toPath());
                File temporary = new File(destination.getPath() + ".tmp");
                check(temporary.mkdir(), "Create write failure fixture");
                FeatureRegistry.setFloat("multiplier", 4f);
                check(Files.readString(destination.toPath()).equals(prior), "Failed save must preserve old file");
                check(temporary.delete(), "Remove failure fixture");
                FeatureRegistry.commit();
                check(Files.readString(destination.toPath()).contains("4.0"), "Failed save remains retryable without another value change");
                break;
            case "numeric_choices": {
                File target = storage();
                float[] presets = {0.5f, 1f, 1.5f, 3f, 5f};
                var control = FeatureRegistry.Feature.choice("scale", "Scale", 1f, "x", presets);
                presets[1] = 8f;
                check(control.hasChoices() && control.choiceCount() == 5 && control.choiceAt(1) == 1f,
                        "Control must own a stable copy of its choices");
                check(control.choiceIndex(2.25f) == 2 && control.choiceIndex(2.3f) == 3,
                        "Nearest preset with ties going to the lower value");
                check(control.formatValue(3).equals("3x") && control.formatValue(1.5f).equals("1.5x"),
                        "Preset formatting");
                FeatureRegistry.register(control);
                FeatureRegistry.setFloat("scale", 4.8f);
                var snap = FeatureRegistry.nativeSnapshot();
                check(snap.values[java.util.Arrays.asList(snap.keys).indexOf("scale")] == 5,
                        "Native snapshot must carry the value");
                check(Files.readString(target.toPath()).contains("\"scale\":5.0"), "Persist the actual value");
                parse("{\"scale\":0.1}");
                check(FeatureRegistry.getFloat("scale") == 0.5f, "Clamp stale settings to the nearest preset");
                FeatureRegistry.resetToDefaults();
                check(FeatureRegistry.getFloat("scale") == 1f, "Reset the preset");
                for (float[] invalid : new float[][]{{1}, {1, 1}, {1, 0}, {2, 3}, {1, Float.NaN}}) {
                    try {
                        FeatureRegistry.Feature.choice("bad", "Test", 1f, "", invalid);
                        throw new AssertionError("Invalid preset accepted");
                    } catch (IllegalArgumentException expected) { }
                }
                break;
            }
            case "storage_retry": {
                File target = storage();
                for (String invalid : new String[]{"{broken", "{\"other\":" + " ".repeat(67000) + "4}"}) {
                    Files.writeString(target.toPath(), invalid);
                    FeatureRegistry.setBool("enabled", false);
                    check(FeatureRegistry.hasSaveFailure(), "Failed save should be visible");
                    check(Files.readString(target.toPath()).equals(invalid), "Existing bytes lost");
                }
                Files.writeString(target.toPath(), "{\"other\":4}");
                FeatureRegistry.commit();
                String result = Files.readString(target.toPath());
                check(!FeatureRegistry.hasSaveFailure() && result.contains("\"other\":4")
                        && result.contains("\"enabled\":false"), "Failed edit did not merge on retry");
                break;
            }
            case "late_edit": {
                FeatureRegistry.setBool("enabled", false);
                Path dir = Files.createTempDirectory("early-edit");
                Path target = dir.resolve(TemplateConfig.FEATURE_STATE_FILE_NAME);
                Files.writeString(target, "{\"enabled\":true,\"multiplier\":3.5}");
                FeatureRegistry.initialize(new android.content.Context() {
                    @Override public File getFilesDir() { return dir.toFile(); }
                });
                FeatureRegistry.commit();
                check(!FeatureRegistry.getBool("enabled") && FeatureRegistry.getFloat("multiplier") == 3.5f,
                        "Late context must merge stored and pending edits");
                check(Files.readString(target).contains("\"enabled\":false"), "Early choice was lost");
                break;
            }
            case "busy_storage": {
                Path dir = Files.createTempDirectory("settings-contention");
                FeatureRegistry.initialize(new android.content.Context() {
                    @Override public File getFilesDir() { return dir.toFile(); }
                });
                Process holder = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                        "-cp", System.getProperty("java.class.path"), "ContractChecks", "hold_settings_lock",
                        dir.toString()).inheritIO().start();
                try {
                    long deadline = System.nanoTime() + 5_000_000_000L;
                    while (!Files.exists(dir.resolve("ready"))) {
                        check(System.nanoTime() < deadline, "Lock holder failed to start");
                        Thread.sleep(5);
                    }
                    android.os.Looper.setMainThreadForTest();
                    FeatureRegistry.setBool("enabled", false);
                    FeatureRegistry.previewFloat("multiplier", 7f);
                    FeatureRegistry.setBool("enabled", true);
                    check(FeatureRegistry.nativeSnapshot().enabled, "Queued settings must stay live");
                    Files.createFile(dir.resolve("release"));
                    check(holder.waitFor() == 0, "UI waited for the holder");
                    Path target = dir.resolve(TemplateConfig.FEATURE_STATE_FILE_NAME);
                    while (!Files.exists(target) || !Files.readString(target).contains("\"enabled\":true")) {
                        check(System.nanoTime() < deadline, "Last queued value missing");
                        Thread.sleep(5);
                    }
                    check(!Files.readString(target).contains("\"multiplier\":7.0"), "Unfinished preview leaked");
                    FeatureRegistry.commitAsync();
                    FeatureRegistry.commit();
                    check(Files.readString(target).contains("\"multiplier\":7.0"), "Final preview lost");
                } finally {
                    holder.destroyForcibly();
                }
                break;
            }
            case "late_context":
                File directory = Files.createTempDirectory("late-context").toFile();
                File settings = new File(directory, com.template.lsposed.TemplateConfig.FEATURE_STATE_FILE_NAME);
                Files.writeString(settings.toPath(), "{\"multiplier\":3.5}");
                FeatureRegistry.initialize(new android.content.Context() {
                    @Override public File getFilesDir() { return directory; }
                });
                check(FeatureRegistry.getFloat("multiplier") == 3.5f, "Context-free initialization must not suppress later load");
                check(settings.delete() && directory.delete(), "Clean context fixture");
                break;
            default: throw new IllegalArgumentException(test);
        }
        System.out.println(test + ": passed");
    }
}
