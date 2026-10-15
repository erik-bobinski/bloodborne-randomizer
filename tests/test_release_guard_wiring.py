"""The content gate must execute before release-producing commands."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ReleaseGuardWiringTests(unittest.TestCase):
    def test_packagers_block_before_success_or_archive(self):
        for name in ('build_standalone.ps1', 'build_launcher.ps1', 'build_fork_bundle.ps1'):
            with self.subTest(name=name):
                text = (ROOT / 'packaging' / name).read_text()
                guard = text.index("'release_guard.py'")
                self.assertIn('$package', text[guard:text.index('\n', guard)])
                self.assertIn('if ($LASTEXITCODE -ne 0)', text[guard:guard + 250])
                self.assertIn('throw', text[guard:guard + 250])
                if 'Compress-Archive' in text:
                    self.assertLess(guard, text.index('Compress-Archive'))
                self.assertLess(guard, text.rindex('Write-Host'))

    def test_workflow_checks_all_exact_uploads(self):
        text = (ROOT / '.github/workflows/release.yaml').read_text()
        publish = text[text.index('- name: Publish the release with the package zip'):]
        invocation = next(line for line in publish.splitlines() if 'python packaging/release_guard.py' in line)
        for artifact in ('BloodborneAPLauncher-win-x64.zip', 'BBLauncher-AP-win-x64.zip', 'bloodborne.apworld'):
            self.assertIn('build/' + artifact, invocation)
        self.assertLess(publish.index('release_guard.py'), publish.index('gh release upload'))
        self.assertIn('if ($LASTEXITCODE -ne 0) { throw "Public release content check failed" }', publish)


if __name__ == '__main__':
    unittest.main()
