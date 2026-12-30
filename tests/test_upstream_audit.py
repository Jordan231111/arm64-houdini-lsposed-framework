import os,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from audit_upstream import compare,normalized,reference_files

class UpstreamAuditChecks(unittest.TestCase):
    def test_git_batch_reads_binary_and_text_from_the_pinned_commit(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            def git(*args):
                try:return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.STDOUT,env=dict(os.environ)).strip()
                except subprocess.CalledProcessError as error:self.fail(error.output.decode(errors='replace'))
            git('init','-q');(root/'one.txt').write_bytes(b'first\nsecond\n');(root/'two.bin').write_bytes(b'\0\r\n\xff')
            git('add','.')
            git('-c','user.name=Fixture','-c','user.email=fixture@example.invalid','-c','commit.gpgsign=false',
                '-c','core.hooksPath=disabled-hooks','commit','-qm','fixture')
            revision=git('rev-parse','HEAD').decode();(root/'one.txt').write_bytes(b'new worktree content')
            with patch.dict(os.environ,{'GIT_CONFIG_COUNT':'1','GIT_CONFIG_KEY_0':'core.fsmonitor','GIT_CONFIG_VALUE_0':''}):
                files=reference_files(root,revision)
            self.assertEqual({name:data for _,name,data in files},{'one.txt':b'first\nsecond\n','two.bin':b'\0\r\n\xff'})
            with self.assertRaisesRegex(ValueError,'commit object'):reference_files(root,git('rev-parse','HEAD^{tree}').decode())

    def test_text_endings_do_not_hide_binary_changes(self):
        self.assertEqual(normalized(b'a\r\nb'),normalized(b'a\nb'))
        self.assertNotEqual(normalized(b'\0\r\n'),normalized(b'\0\n'))
        self.assertNotEqual(normalized(b'\xff\r\n'),normalized(b'\xff\n'))

    def test_missing_and_adapted_files_are_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);(root/'same.txt').write_bytes(b'first\r\n');(root/'changed.txt').write_bytes(b'new')
            result=compare(root,[('100644','same.txt',b'first\n'),('100644','changed.txt',b'old'),('100644','missing.txt',b'needed')])
            self.assertEqual(result['identical'],['same.txt'])
            self.assertEqual(result['adapted'],['changed.txt'])
            self.assertEqual(result['missing'],['missing.txt'])

    def test_floating_revision_and_escaping_paths_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'full upstream commit'):reference_files(Path('.'),'main')
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError,'leaves the checkout'):compare(Path(folder),[('100644','../outside',b'')])

if __name__=='__main__':unittest.main()
