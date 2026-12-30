"""Live attribution rejects stale identities and provider guesses before symbolization."""
import copy
import unittest
from test_guest_pc import image
from elf_utils import ElfImage
from live_jit import mapped, process_start, validated_pair


class LiveJitChecks(unittest.TestCase):
    def setUp(self):
        self.event={'schema':1,'verified':True,'resolution':3,'hostPc':'0x1000',
                    'resumePc':'0x1004','guestPc':'0x2080','guestBytes':'1f2003d5','hostBytes':'498b5700'}

    def test_candidates_and_changed_code_fail_closed(self):
        elf=ElfImage(image())
        self.assertEqual(validated_pair(self.event,elf,0x2000),(0x1000,0x80))
        for key,value in [('verified',False),('resolution',4),('guestBytes','00000000'),
                          ('guestPc','0x2081'),('guestPc','0x3080'),('hostBytes',''),('resumePc','0x1005')]:
            event=copy.deepcopy(self.event)
            event[key]=value
            with self.subTest(key=key,value=value),self.assertRaises(ValueError):
                validated_pair(event,elf,0x2000)

    def test_dead_identity_and_non_code_maps(self):
        for stat in ['', 'cat: /proc/99/stat: No such file', '99 (task) S 1 2']:
            with self.assertRaises(ValueError):
                process_start(stat)
        line='1000-2000 r-xp 00000000 00:00 0 [jit]'
        self.assertEqual(mapped(line,0x1000,4,'x'),line)
        for pc,size,permission in [(0x1fff,4,'x'),(0xfff,4,'x'),(0x1000,4,'w')]:
            with self.assertRaises(ValueError):
                mapped(line,pc,size,permission)


if __name__=='__main__':
    unittest.main()
