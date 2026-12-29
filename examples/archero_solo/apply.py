#!/usr/bin/env python3
"""Apply the optional Archero scalar starter to an already-configured module copy."""
from pathlib import Path
import argparse
import re

ROOT = Path(__file__).resolve().parents[2]


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    configs = list((ROOT / 'app/src/main/java').rglob('TemplateConfig.java'))
    if len(configs) != 1:
        raise ValueError('Expected one configured module')
    config = configs[0]
    source = config.read_text()
    if '"com.habby.archero"' not in source:
        raise ValueError('Configure a distinct module ID targeting com.habby.archero first')
    namespace = re.search(r'^package ([\w.]+);', source, re.M)[1]
    if namespace == 'com.template.lsposed':
        raise ValueError('Choose a distinct module package before applying an example')
    source, count = re.subn(r'ENABLE_IL2CPP_RUNTIME\s*=\s*(?:true|false);',
                           'ENABLE_IL2CPP_RUNTIME = true;', source)
    if count != 1:
        raise ValueError('Expected one IL2CPP configuration flag')
    example = ROOT / 'examples/archero_solo'
    java = (example / 'ModuleFeatures.java').read_text().replace('com.template.lsposed', namespace)
    cpp = (example / 'module_features.cpp').read_text()
    config.write_text(source)
    (config.parent / 'ModuleFeatures.java').write_text(java)
    (ROOT / 'app/src/main/cpp/module_features.cpp').write_text(cpp)
    print('Applied Archero scalar example; build the ARM64 guest variant.')


if __name__ == '__main__':
    main()
