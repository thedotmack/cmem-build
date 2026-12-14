import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch


@contextmanager
def crlf_skill_source(runner, name):
    with tempfile.TemporaryDirectory() as tmp:
        skills = shutil.copytree(runner.SKILLS, Path(tmp) / 'skills')
        shutil.copy(runner.SKILLS.parent / 'PILLARS.md', tmp)
        source = skills / name / 'SKILL.md'
        source.write_bytes(source.read_text(encoding='utf-8').replace('\n', '\r\n').encode('utf-8'))
        with patch.object(runner, 'SKILLS', skills):
            yield source
