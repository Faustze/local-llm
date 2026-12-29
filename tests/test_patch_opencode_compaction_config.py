import contextlib
import copy
import importlib.util
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "runtimes/opencode/patch_opencode_compaction_config.py"
README = REPO / "runtimes/opencode/README.md"

TARGET_CAPS = {
    ("strata", "qwen4-35b-a3b-ud-iq4_xs"): 8192,
    ("strata", "qwen4-35b-a3b-compact"): 8192,
    ("strata", "strata"): 4096,
    ("strata", "inkling-2-mini-sq-10"): 8192,
    ("ornith", "ornith-1.5-9b"): 8192,
}


def load_script_module():
    spec = importlib.util.spec_from_file_location("patch_opencode_compaction_config", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_cli(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=REPO,
        text=True,
        capture_output=True,
    )


def make_config():
    return {
        "theme": "dark",
        "compaction": {"buffer": "25%", "auto": True, "keep_tokens": 123},
        "agents": {
            "compaction": {"system": "keep me"},
            "other": {"x": 1},
        },
        "providers": {
            "strata": {
                "options": {
                    "apiKey": "dummy-secret-do-not-print",
                    "baseURL": "http://redacted.invalid",
                },
                "models": {
                    "qwen4-35b-a3b-ud-iq4_xs": {
                        "limit": {"context": 65536, "input": 61440, "output": 32768},
                        "reasoning": True,
                    },
                    "qwen4-35b-a3b-compact": {
                        "limit": {"context": 65536, "input": 57344, "output": 32768}
                    },
                    "strata": {
                        "limit": {"context": 32768, "input": 28672, "output": 32768}
                    },
                    "inkling-2-mini-sq-10": {
                        "limit": {"context": 65536, "output": 32768}
                    },
                    "unknown-model": {
                        "limit": {"context": 4096, "output": 777},
                        "options": {"x": "y"},
                    },
                },
            },
            "ornith": {
                "models": {
                    "ornith-1.5-9b": {
                        "limit": {"context": 131072, "output": 32768}
                    },
                    "other-model": {"limit": {"output": 1234}},
                }
            },
            "other-provider": {
                "models": {
                    "strata": {"limit": {"output": 32768}},
                    "qwen4-35b-a3b-ud-iq4_xs": {"limit": {"output": 32768}},
                }
            },
        },
        "mcp": {"server": {"type": "local", "command": ["echo", "keep"]}},
    }


def expected_patched(original):
    expected = copy.deepcopy(original)
    expected["compaction"]["buffer"] = "48%"
    for (provider_id, model_id), output in TARGET_CAPS.items():
        expected["providers"][provider_id]["models"][model_id]["limit"]["output"] = output
    return expected


def write_json(path, doc):
    path.write_text(json.dumps(doc, indent=2) + "\n")
    os.chmod(path, 0o600)


def backups(directory):
    return sorted(directory.glob("opencode.json.bak-compaction-fix-*"))


def temp_files(directory):
    return sorted(directory.glob("*tmp-compaction-fix*"))


class PatchScriptTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.cfg = self.dir / "opencode.json"
        self.original = make_config()
        write_json(self.cfg, self.original)
        self.original_bytes = self.cfg.read_bytes()

    def test_apply_changes_only_exact_provider_model_pairs_and_preserves_other_parameters(self):
        result = run_cli("--path", str(self.cfg))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("dummy-secret-do-not-print", result.stdout + result.stderr)
        self.assertEqual(json.loads(self.cfg.read_text()), expected_patched(self.original))
        self.assertEqual(stat.S_IMODE(self.cfg.stat().st_mode), 0o600)

        created = backups(self.dir)
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].read_bytes(), self.original_bytes)
        self.assertEqual(stat.S_IMODE(created[0].stat().st_mode), 0o600)
        self.assertEqual(temp_files(self.dir), [])

    def test_dry_run_does_not_write_and_reports_changes(self):
        result = run_cli("--path", str(self.cfg), "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("dry-run: no files written", result.stdout)
        self.assertIn("compaction.buffer: 25% -> 48%", result.stdout)
        self.assertIn("strata/qwen4-35b-a3b-ud-iq4_xs.output: 32768 -> 8192", result.stdout)
        self.assertEqual(self.cfg.read_bytes(), self.original_bytes)
        self.assertEqual(backups(self.dir), [])
        self.assertEqual(temp_files(self.dir), [])

    def test_idempotent_second_apply_does_not_rewrite_or_create_backup(self):
        first = run_cli("--path", str(self.cfg))
        self.assertEqual(first.returncode, 0, first.stderr)
        applied_bytes = self.cfg.read_bytes()
        created = backups(self.dir)
        self.assertEqual(len(created), 1)

        second = run_cli("--path", str(self.cfg))
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("none (already patched)", second.stdout)
        self.assertEqual(self.cfg.read_bytes(), applied_bytes)
        self.assertEqual(backups(self.dir), created)

        dry = run_cli("--path", str(self.cfg), "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("none (already patched)", dry.stdout)
        self.assertEqual(self.cfg.read_bytes(), applied_bytes)
        self.assertEqual(backups(self.dir), created)

    def test_rollback_restores_original_bytes_and_mode(self):
        self.assertEqual(run_cli("--path", str(self.cfg)).returncode, 0)
        backup = backups(self.dir)[0]
        result = run_cli("--path", str(self.cfg), "--restore", str(backup))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.cfg.read_bytes(), self.original_bytes)
        self.assertEqual(stat.S_IMODE(self.cfg.stat().st_mode), 0o600)
        self.assertEqual(temp_files(self.dir), [])

    def test_rollback_failure_is_atomic_and_preserves_target(self):
        self.assertEqual(run_cli("--path", str(self.cfg)).returncode, 0)
        patched_bytes = self.cfg.read_bytes()
        backup = backups(self.dir)[0]
        module = load_script_module()

        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(module.os, "replace", side_effect=OSError("simulated failure")):
            with mock.patch.object(sys, "argv", ["script", "--path", str(self.cfg), "--restore", str(backup)]):
                with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    rc = module.main()

        self.assertEqual(rc, 2)
        self.assertIn("simulated failure", stderr.getvalue())
        self.assertEqual(self.cfg.read_bytes(), patched_bytes)
        self.assertEqual(temp_files(self.dir), [])

    def test_dry_run_and_restore_are_mutually_exclusive(self):
        backup = self.dir / "backup.json"
        backup.write_bytes(self.original_bytes)
        result = run_cli("--path", str(self.cfg), "--dry-run", "--restore", str(backup))
        self.assertEqual(result.returncode, 2)
        self.assertIn("not allowed with argument", result.stderr)
        self.assertEqual(self.cfg.read_bytes(), self.original_bytes)
        self.assertEqual(backups(self.dir), [])

    def test_apply_rejects_provider_key_and_ambiguous_provider_configuration(self):
        provider_only = {
            "theme": "dark",
            "compaction": {"buffer": "25%", "keep_tokens": 123},
            "provider": copy.deepcopy(self.original["providers"]),
            "mcp": copy.deepcopy(self.original["mcp"]),
        }
        ambiguous = copy.deepcopy(self.original)
        ambiguous["provider"] = copy.deepcopy(self.original["providers"])
        cases = [
            ("provider-only", provider_only, "unsupported"),
            ("provider-and-providers", ambiguous, "ambiguous"),
        ]
        for name, doc, expected_error in cases:
            with self.subTest(name=name):
                path = self.dir / f"{name}.json"
                write_json(path, doc)
                original_bytes = path.read_bytes()
                for extra_args in ((), ("--dry-run",)):
                    result = run_cli("--path", str(path), *extra_args)
                    self.assertEqual(result.returncode, 2)
                    self.assertIn(expected_error, result.stderr)
                    self.assertEqual(path.read_bytes(), original_bytes)
                    self.assertEqual(backups(self.dir), [])
                    self.assertEqual(temp_files(self.dir), [])

    def test_apply_rejects_invalid_json_and_incompatible_structure(self):
        cases = {
            "invalid-json": "{not json",
            "top-level-array": "[]",
            "duplicate-json-key": (
                '{"compaction": {"buffer": "25%", "buffer": "25%"},'
                ' "providers": {"strata": {"models": {"strata":'
                ' {"limit": {"output": 32768}}}}}}'
            ),
            "nan-constant": (
                '{"compaction": {"buffer": "25%"}, "providers": {"strata":'
                ' {"models": {"strata": {"limit": {"output": NaN}}}}}}'
            ),
            "infinity-constant": (
                '{"compaction": {"buffer": "25%"}, "providers": {"strata":'
                ' {"models": {"strata": {"limit": {"output": Infinity}}}}}}'
            ),
            "compaction-not-object": json.dumps({"compaction": []}),
            "buffer-not-string": json.dumps({"compaction": {"buffer": 25}}),
            "providers-not-object": json.dumps({"providers": []}),
            "provider-not-object": json.dumps({"providers": {"strata": "bad"}}),
            "models-not-object": json.dumps({"providers": {"strata": {"models": []}}}),
            "model-not-object": json.dumps(
                {"providers": {"strata": {"models": {"strata": "bad"}}}}
            ),
            "limit-not-object": json.dumps(
                {"providers": {"strata": {"models": {"strata": {"limit": []}}}}}
            ),
            "output-not-integer": json.dumps(
                {
                    "providers": {
                        "strata": {
                            "models": {"strata": {"limit": {"output": "8192"}}}
                        }
                    }
                }
            ),
        }
        for name, content in cases.items():
            with self.subTest(name=name):
                path = self.dir / f"{name}.json"
                path.write_text(content)
                os.chmod(path, 0o600)
                result = run_cli("--path", str(path))
                self.assertEqual(result.returncode, 2)
                self.assertEqual(path.read_text(), content)
                self.assertEqual(temp_files(self.dir), [])
        self.assertEqual(backups(self.dir), [])

    def test_restore_rejects_invalid_json_and_incompatible_structure(self):
        self.assertEqual(run_cli("--path", str(self.cfg)).returncode, 0)
        patched_bytes = self.cfg.read_bytes()
        cases = {
            "invalid-json": "{not json",
            "top-level-array": "[]",
            "duplicate-json-key": (
                '{"compaction": {"buffer": "25%", "buffer": "25%"},'
                ' "providers": {"strata": {"models": {"strata":'
                ' {"limit": {"output": 32768}}}}}}'
            ),
            "nan-constant": (
                '{"compaction": {"buffer": "25%"}, "providers": {"strata":'
                ' {"models": {"strata": {"limit": {"output": NaN}}}}}}'
            ),
            "infinity-constant": (
                '{"compaction": {"buffer": "25%"}, "providers": {"strata":'
                ' {"models": {"strata": {"limit": {"output": Infinity}}}}}}'
            ),
            "provider-only": json.dumps(
                {
                    "compaction": {"buffer": "25%"},
                    "provider": self.original["providers"],
                }
            ),
            "provider-and-providers": json.dumps(
                {
                    "compaction": {"buffer": "25%"},
                    "provider": copy.deepcopy(self.original["providers"]),
                    "providers": copy.deepcopy(self.original["providers"]),
                }
            ),
            "providers-not-object": json.dumps({"providers": []}),
            "provider-not-object": json.dumps({"providers": {"strata": []}}),
            "models-not-object": json.dumps({"providers": {"ornith": {"models": []}}}),
            "limit-not-object": json.dumps(
                {"providers": {"ornith": {"models": {"ornith-1.5-9b": {"limit": "bad"}}}}}
            ),
        }
        for name, content in cases.items():
            with self.subTest(name=name):
                backup = self.dir / f"bad-backup-{name}.json"
                backup.write_text(content)
                os.chmod(backup, 0o600)
                result = run_cli("--path", str(self.cfg), "--restore", str(backup))
                self.assertEqual(result.returncode, 2)
                self.assertEqual(self.cfg.read_bytes(), patched_bytes)
                self.assertEqual(temp_files(self.dir), [])

    def test_unique_files_use_0600_and_do_not_overwrite_symlinks(self):
        module = load_script_module()
        sentinel_backup_target = self.dir / "sentinel-backup"
        sentinel_temp_target = self.dir / "sentinel-temp"
        sentinel_backup_target.write_text("SENTINEL-BACKUP")
        sentinel_temp_target.write_text("SENTINEL-TEMP")
        os.chmod(sentinel_backup_target, 0o600)
        os.chmod(sentinel_temp_target, 0o600)

        fixed_time = "20261229-000000"
        legacy_backup = self.dir / f"opencode.json.bak-compaction-fix-{fixed_time}"
        legacy_temp = self.dir / "opencode.json.tmp-compaction-fix"
        legacy_backup.symlink_to(sentinel_backup_target)
        legacy_temp.symlink_to(sentinel_temp_target)

        observed = {}
        real_replace = module.os.replace

        def checking_replace(src, dst):
            observed["temp_path"] = Path(src)
            observed["temp_mode"] = stat.S_IMODE(os.stat(src).st_mode)
            return real_replace(src, dst)

        stdout = io.StringIO()
        stderr = io.StringIO()
        with mock.patch.object(module.time, "strftime", return_value=fixed_time):
            with mock.patch.object(module.os, "replace", side_effect=checking_replace):
                with mock.patch.object(sys, "argv", ["script", "--path", str(self.cfg)]):
                    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                        rc = module.main()
        self.assertEqual(rc, 0, stderr.getvalue())
        self.assertEqual(observed["temp_mode"], 0o600)
        self.assertNotEqual(observed["temp_path"], legacy_temp)
        self.assertTrue(legacy_backup.is_symlink())
        self.assertTrue(legacy_temp.is_symlink())
        self.assertEqual(sentinel_backup_target.read_text(), "SENTINEL-BACKUP")
        self.assertEqual(sentinel_temp_target.read_text(), "SENTINEL-TEMP")
        self.assertEqual(temp_files(self.dir), [legacy_temp])

        unique_backups = [
            path for path in backups(self.dir)
            if path.name.startswith(f"opencode.json.bak-compaction-fix-{fixed_time}-")
        ]
        self.assertEqual(len(unique_backups), 1)
        self.assertEqual(stat.S_IMODE(unique_backups[0].stat().st_mode), 0o600)
        self.assertEqual(unique_backups[0].read_bytes(), self.original_bytes)

        write_json(self.cfg, self.original)
        with mock.patch.object(module.time, "strftime", return_value=fixed_time):
            with mock.patch.object(sys, "argv", ["script", "--path", str(self.cfg)]):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    rc = module.main()
        self.assertEqual(rc, 0)
        unique_backups = [
            path for path in backups(self.dir)
            if path.name.startswith(f"opencode.json.bak-compaction-fix-{fixed_time}-")
        ]
        self.assertEqual(len(unique_backups), 2)
        self.assertEqual(len({path.name for path in unique_backups}), 2)
        for path in unique_backups:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_symlink_targets_and_backup_are_rejected(self):
        sentinel = self.dir / "sentinel.json"
        write_json(sentinel, self.original)
        sentinel_bytes = sentinel.read_bytes()

        link_target = self.dir / "linked.json"
        link_target.symlink_to(sentinel)
        result = run_cli("--path", str(link_target))
        self.assertEqual(result.returncode, 2)
        self.assertIn("symlink", result.stderr)
        self.assertEqual(sentinel.read_bytes(), sentinel_bytes)
        self.assertEqual(backups(self.dir), [])
        self.assertEqual(temp_files(self.dir), [])

        backup = self.dir / "valid-backup.json"
        backup.write_bytes(self.original_bytes)
        os.chmod(backup, 0o600)
        result = run_cli("--path", str(link_target), "--restore", str(backup))
        self.assertEqual(result.returncode, 2)
        self.assertIn("symlink", result.stderr)
        self.assertEqual(sentinel.read_bytes(), sentinel_bytes)
        self.assertEqual(temp_files(self.dir), [])

        write_json(self.cfg, expected_patched(self.original))
        patched_bytes = self.cfg.read_bytes()
        backup_link = self.dir / "linked-backup.json"
        backup_link.symlink_to(backup)
        result = run_cli("--path", str(self.cfg), "--restore", str(backup_link))
        self.assertEqual(result.returncode, 2)
        self.assertIn("symlink", result.stderr)
        self.assertEqual(self.cfg.read_bytes(), patched_bytes)
        self.assertEqual(temp_files(self.dir), [])

    def test_missing_known_models_are_skipped(self):
        partial = self.dir / "partial.json"
        doc = {
            "compaction": {"buffer": "25%"},
            "providers": {
                "strata": {"models": {"strata": {"limit": {"output": 32768}}}}
            },
        }
        write_json(partial, doc)
        result = run_cli("--path", str(partial))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("known models not present", result.stdout)
        self.assertEqual(
            json.loads(partial.read_text()),
            {
                "compaction": {"buffer": "48%"},
                "providers": {
                    "strata": {"models": {"strata": {"limit": {"output": 4096}}}}
                },
            },
        )

    def test_docs_require_closing_before_apply_and_restart_after(self):
        text = README.read_text()
        self.assertIn("Закройте OpenCode", text)
        self.assertIn("После применения запустите OpenCode снова", text)
        self.assertIn("48%", text)


if __name__ == "__main__":
    unittest.main()
