import hashlib
import json
from pathlib import Path
import shutil
import sys

backup=Path(sys.argv[1]).resolve(strict=True)
receipt=json.loads((backup/'receipt.json').read_text())
for item in receipt:
    p=Path(item['path'])
    if hashlib.sha256(p.read_bytes()).hexdigest()!=item['after']:
        raise RuntimeError('File changed; refusing overwrite: '+str(p))
for item in receipt:
    p=Path(item['path'])
    if item['backup'] is None:
        p.unlink()
    else:
        shutil.copy2(backup/item['backup'],p)
print('Restored; daemon-reload and Agent restart required.')
