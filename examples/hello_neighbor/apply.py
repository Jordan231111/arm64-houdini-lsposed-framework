#!/usr/bin/env python3
"""Apply the optional, build-pinned Unreal acceptance adapter to a configured copy."""
from pathlib import Path
import re

root = Path(__file__).resolve().parents[2]
configs = list((root / 'app/src/main/java').rglob('TemplateConfig.java'))
if len(configs) != 1:
    raise ValueError('Expected one configured module')
config = configs[0]
source = config.read_text()
namespace = re.search(r'^package ([\w.]+);', source, re.M)[1]
if namespace == 'com.template.lsposed' or '"com.tinybuildgames.helloneighbor"' not in source:
    raise ValueError('Configure a distinct module ID targeting Hello Neighbor first')
example = Path(__file__).resolve().parent
(config.parent / 'ModuleFeatures.java').write_text(
    (example / 'ModuleFeatures.java').read_text().replace('com.template.lsposed', namespace))
for name in ['module_features.cpp', 'profile.h']:
    (root / 'app/src/main/cpp' / name).write_text((example / name).read_text())
print('Applied optional Unreal validation adapter; build the ARM64 guest variant.')
