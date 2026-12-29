"""Compile maintained examples and reject broken local documentation links."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from urllib.parse import unquote

ROOT = Path(os.environ.get("TEMPLATE_TEST_ROOT", Path(__file__).resolve().parents[1]))


class DocumentationTests(unittest.TestCase):
    def test_il2cpp_example_compiles_against_production_header(self):
        doc = (ROOT / "docs/ENGINE_IL2CPP.md").read_text()
        blocks = re.findall(r"```cpp\n(.*?)```", doc, re.S)
        self.assertTrue(blocks)
        with tempfile.TemporaryDirectory() as folder:
            for index, code in enumerate(blocks):
                source = Path(folder) / f"example-{index}.cpp"
                source.write_text(code)
                result = subprocess.run(["clang++", "-std=c++20", "-Wall", "-Wextra", "-Werror",
                    "-fsyntax-only", "-I", str(ROOT / "app/src/main/cpp"), str(source)],
                    capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_java_control_examples(self):
        namespace = re.search(r'namespace\s*=\s*"([^"]+)"', (ROOT / "app/build.gradle.kts").read_text())[1]
        java = ROOT / "app/src/main/java" / namespace.replace(".", "/")
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            sources = []
            for original in (ROOT / "tests/java/stubs").rglob("*.java"):
                copy = tmp / original.name
                copy.write_text(original.read_text().replace("com.template.lsposed", namespace))
                sources.append(copy)
            for name in ("TemplateConfig", "FeatureState", "FeatureRegistry", "ModuleFeatures"):
                sources.append(java / f"{name}.java")
            for number, document in enumerate(("README.md", "docs/MOD_MENU_STYLE.md")):
                blocks = re.findall(r"```java\n(.*?)```", (ROOT / document).read_text(), re.S)
                self.assertTrue(blocks, document)
                example = tmp / f"Example{number}.java"
                methods = "".join(blocks[1:])
                example.write_text(f"package {namespace}; class Example{number} {{\n"
                                   "static void register() {\n" + blocks[0] + "}\n" + methods + "}\n")
                sources.append(example)
            result = subprocess.run(["javac", "--release", "17", "-d", tmp, *sources],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_signing_guide_uses_project_pin(self):
        example = re.search(r"```json\n(.*?)```", (ROOT / "SIGNING.md").read_text(), re.S)
        self.assertIsNotNone(example)
        self.assertEqual(json.loads(example[1])["certificateSha256"],
                         (ROOT / "gradle/signing-certificate.sha256").read_text().strip())

    def test_local_markdown_links_exist(self):
        documents = [*ROOT.glob("*.md"), *ROOT.glob("docs/*.md"), ROOT / "tools/README.md",
                     ROOT / "tests/README.md", ROOT / ".github/PULL_REQUEST_TEMPLATE.md"]
        for document in documents:
            for link in re.findall(r"\]\(([^)]+)\)", document.read_text()):
                if re.match(r"[a-zA-Z]+:", link):
                    continue
                path, _, fragment = link.strip("<>").partition("#")
                target = (document.parent / unquote(path)) if path else document
                reason = f"{document.name}: {link}"
                self.assertTrue(target.exists(), reason)
                if fragment and target.suffix == ".md":
                    text = re.sub(r"```.*?```", "", target.read_text(), flags=re.S)
                    titles = re.findall(r"^#{1,6}\s+(.+)$", text, re.M)
                    anchors = {re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-") for title in titles}
                    self.assertIn(unquote(fragment), anchors, reason)


if __name__ == "__main__":
    unittest.main()
