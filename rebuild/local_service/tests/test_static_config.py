from contextlib import redirect_stderr
from functools import partial
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from megapolis_local_service import gateway
from static_config import load_static_config


class StaticConfigTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = Path(temp.name)
        self.version = self.service / "content/static_revision.txt"
        self.version.parent.mkdir()
        self.db = self.service / "test.db"

    def cli(self, *args):
        with (
            patch.object(gateway, "load_static_config", partial(load_static_config, self.service)),
            patch.object(gateway, "_serve") as serve,
        ):
            gateway.main(["--db", str(self.db), *args])
            return serve.call_args.args[0]

    def test_cli_and_local_assets_follow_each_release(self):
        self.version.write_text("305\n", encoding="ascii")
        config = load_static_config(self.service)
        config.root.mkdir(parents=True)
        config.cdn_cache.mkdir()
        config.catalog.touch()
        (config.root / "def_apps_ios.yml").touch()
        for version in (305, 306):
            self.version.write_text(f"{version}\n", encoding="ascii")
            standalone = self.cli()
            local = self.cli("--local-assets")
            self.assertEqual((standalone.revision, local.revision), (version, version))
            self.assertIsNone(standalone.static_root)
            self.assertEqual(
                (local.static_root, local.legacy_catalog, local.cdn_cache_dir),
                (config.root, config.catalog, config.cdn_cache),
            )
        self.assertEqual(config.revision, 305)

    def test_override_needs_no_file_and_invalid_config_fails_before_opening_db(self):
        self.assertEqual(self.cli("--revision", "42").revision, 42)
        for value in (None, "", "0", "-2", "1.5", "bad"):
            if value is not None:
                self.version.write_text(value, encoding="ascii")
            with (
                self.subTest(value=value),
                redirect_stderr(StringIO()) as errors,
                patch.object(gateway, "gateway_lease", side_effect=AssertionError("opened database lease")),
            ):
                with self.assertRaises(SystemExit):
                    self.cli()
                self.assertIn("static_revision.txt", errors.getvalue())
