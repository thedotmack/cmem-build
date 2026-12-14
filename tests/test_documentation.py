from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DocumentationTests(unittest.TestCase):
    def test_start_here_links_to_root_pillars(self):
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')
        _, heading, following = readme.partition('\n## Start here\n')
        self.assertTrue(heading)
        section = following.partition('\n## ')[0]
        self.assertIn('- [Pillars](PILLARS.md)', section.splitlines())
        self.assertTrue((ROOT / 'PILLARS.md').is_file())
