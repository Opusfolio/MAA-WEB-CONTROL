import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.version import _describe_version, _package_label, _web_version


class WebVersionTest(unittest.TestCase):
    def test_tag_and_subsequent_commits(self):
        for tag, label, next_dev in (
            ('v0.4.0-beta.1', '0.4.0-beta.1', '0.4.0-beta.2.dev'),
            ('v0.4.0-rc.9', '0.4.0-rc.9', '0.4.0-rc.10.dev'),
            ('v1.5.9', '1.5.9', '1.5.10-dev'),
        ):
            with self.subTest(tag=tag):
                self.assertEqual(_describe_version(tag), label)
                self.assertEqual(_describe_version(tag + '-0-gabc123456789'), label)
                self.assertEqual(_describe_version(tag + '-0-gabc123456789-dirty'), next_dev + '0+gabc123456789.dirty')
                self.assertEqual(_describe_version(tag + '-3-gabc123456789'), next_dev + '3+gabc123456789')
                self.assertEqual(_describe_version(tag + '-4-g123456789abc'), next_dev + '4+g123456789abc')

    def test_unversioned_sources_never_claim_a_release(self):
        self.assertEqual(_describe_version('abc123456789-dirty'), '0.0.0-dev0+gabc123456789.dirty')
        for invalid in ('v1', 'v1.2.3-rc.01', 'v1.2.3\nsecret', 'v01.2.3', 'v1.2.3-4-g<img>', 'other'):
            self.assertEqual(_describe_version(invalid), '0.0.0-dev0+unknown')

    def test_package_spelling_round_trip_including_hex_hash(self):
        for version, label in (
            ('1.2.3', '1.2.3'), ('0.4.0b1', '0.4.0-beta.1'), ('0.4.0rc2', '0.4.0-rc.2'),
            ('0.4.0b2.dev3+g123456789abc', '0.4.0-beta.2.dev3+g123456789abc'),
            ('0.4.1.dev101+g21b23d456789.dirty', '0.4.1-dev101+g21b23d456789.dirty'),
        ):
            self.assertEqual(_package_label(version), label)

    def test_archive_and_source_distribution_without_git(self):
        with tempfile.TemporaryDirectory() as tmp, patch('app.version.subprocess.run') as git:
            root = Path(tmp) / 'MAA-WEB-CONTROL-0.4.0-beta.1'
            root.mkdir()
            (root / 'pyproject.toml').touch()
            archive = root / '.git_archival.txt'
            archive.write_text('v0.4.0-beta.1-2-gabcdef123456\n' + 'a' * 40 + '\n')
            self.assertEqual(_web_version(root), '0.4.0-beta.2.dev2+gabcdef123456')
            archive.write_text('\n' + 'b' * 40 + '\n')
            self.assertEqual(_web_version(root), '0.4.0-beta.1')
            archive.write_text('$Format:%(describe)$\n$Format:%H$\n')
            self.assertEqual(_web_version(root), '0.0.0-dev0+unknown')
            (root / 'PKG-INFO').write_text('Name: maa-web-control\nVersion: 0.4.0b3\n')
            self.assertEqual(_web_version(root), '0.4.0-beta.3')
            git.assert_not_called()

    def test_worktree_git_unavailable_or_timed_out(self):
        with tempfile.TemporaryDirectory() as tmp, patch('app.version.subprocess.run') as git:
            root = Path(tmp)
            (root / '.git').touch()
            git.return_value.stdout = 'v0.4.0-beta.1-0-gabcdef123456\n'
            self.assertEqual(_web_version(root), '0.4.0-beta.1')
            self.assertEqual(git.call_args.kwargs['cwd'], root)
            for error in (FileNotFoundError(), subprocess.TimeoutExpired('git', 2)):
                git.side_effect = error
                self.assertEqual(_web_version(root), '0.0.0-dev0+unknown')
