"""Live attribution rejects stale identities and provider guesses before symbolization."""
import copy
import struct
import unittest
from test_guest_pc import image
from elf_utils import ElfImage
from live_jit import mapped, process_start, validated_pair, validate_provider, INTERPRETER_SITES
from check_jit_capture import check_record


class LiveJitChecks(unittest.TestCase):
    def setUp(self):
        self.event={'schema':2,'verified':True,'resolution':3,'hostPc':'0x1000',
                    'resumePc':'0x1004','guestPc':'0x2080','guestBytes':'1f2003d5','hostBytes':'498b5700',
                    'recordAddress':'0x5000','recordHostEntry':'0xf00','recordGuestEntry':'0x2080',
                    'recordBytes':struct.pack('<QQQQ',0,0x2080,0xf00,0x180).hex()}

    def test_candidates_and_changed_code_fail_closed(self):
        elf=ElfImage(image())
        self.assertEqual(validated_pair(self.event,elf,0x2000),(0x1000,0x80))
        for key,value in [('verified',False),('resolution',4),('guestBytes','00000000'),
                          ('guestPc','0x2081'),('guestPc','0x3080'),('hostBytes',''),('resumePc','0x1005'),
                          ('recordAddress','0x0'),('recordGuestEntry','0x2084'),('recordHostEntry','0x1100'),('recordBytes','00')]:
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

    def test_old_or_ambiguous_cleanup_protocol_is_rejected(self):
        current={'schema':1,'eventSchema':2,'cleanupVersion':2,'maxWatchBytes':32}
        validate_provider(current)
        for value in [None,{},dict(current,cleanupVersion=1),dict(current,eventSchema=3),dict(current,maxWatchBytes=64)]:
            with self.subTest(value=value),self.assertRaises(ValueError):validate_provider(value)

    def test_reused_translation_slot_and_changed_code_are_rejected(self):
        event=self.event
        original={0x5000:bytes.fromhex(event['recordBytes']),
                  0xf00:bytes.fromhex('c785300b0000')+struct.pack('<I',0x5000),
                  0x1000:bytes.fromhex(event['hostBytes']),0x2080:bytes.fromhex(event['guestBytes'])}
        def reader(memory):
            def read(location,size):
                value=memory[location]
                if len(value)!=size: raise ValueError('Unexpected extent')
                return value
            return read
        check_record(event,reader(original),0)
        changes=[(0x5000,struct.pack('<QQQQ',0,0x2084,0xf00,0x180)),
                 (0xf00,bytes.fromhex('c785300b0000')+struct.pack('<I',0x6000)),
                 (0x1000,b'\x90'*4),(0x2080,b'\x00'*4)]
        for location,value in changes:
            changed=dict(original); changed[location]=value
            with self.subTest(location=location),self.assertRaises(ValueError):
                check_record(event,reader(changed),0)

    def test_interpreter_requires_the_profile_and_advanced_pc(self):
        event={'schema':2,'verified':True,'resolution':7,'inJit':False,'hostKind':2,'size':8,
               'hostPc':'0x31102bf','resumePc':'0x31102c2','interpreterBase':'0x3000000','interpreterSite':'0x1102bf',
               'hostBytes':'4d8b36','direction':'read','guestPc':'0x2080','snapshotPc':'0x2084','guestBytes':'090040f9'}
        elf=ElfImage(image(instruction=0xf9400009))
        self.assertEqual(validated_pair(event,elf,0x2000),(0x31102bf,0x80))
        for key,value in [('snapshotPc','0x2080'),('interpreterSite','0x1102c0'),('size',4),('direction','write'),('inJit',True)]:
            changed=dict(event); changed[key]=value
            with self.subTest(key=key),self.assertRaises(ValueError):
                validated_pair(changed,elf,0x2000)

    def test_integer_helper_width_and_direction_match_guest_opcode(self):
        for site,(direction,native,width) in INTERPRETER_SITES.items():
            word=0x39000009+({1:0,2:1,4:2,8:3}[width]<<30)+(0x400000 if direction=='read' else 0)
            event={'schema':2,'verified':True,'resolution':7,'inJit':False,'hostKind':2,'size':width,
                   'hostPc':hex(0x3000000+site),'resumePc':hex(0x3000000+site+len(bytes.fromhex(native))),
                   'interpreterBase':'0x3000000','interpreterSite':hex(site),'hostBytes':native,
                   'direction':direction,'guestPc':'0x2080','snapshotPc':'0x2084',
                   'guestBytes':word.to_bytes(4,'little').hex()}
            elf=ElfImage(image(instruction=word))
            with self.subTest(site=hex(site)):
                self.assertEqual(validated_pair(event,elf,0x2000),(0x3000000+site,0x80))
                for field,value in [('size',16),('direction','write' if direction=='read' else 'read'),
                                    ('hostBytes','90'*len(bytes.fromhex(native)))]:
                    changed=dict(event); changed[field]=value
                    with self.subTest(field=field),self.assertRaises(ValueError):
                        validated_pair(changed,elf,0x2000)
                signed=word|0x800000
                changed=dict(event); changed['guestBytes']=signed.to_bytes(4,'little').hex()
                with self.assertRaises(ValueError):
                    validated_pair(changed,ElfImage(image(instruction=signed)),0x2000)


if __name__=='__main__':
    unittest.main()
