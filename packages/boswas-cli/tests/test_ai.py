"""boswas ai (ADR-0094): doctor, the pinned build, verified models, a local-only server."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from boswas_cli import ai  # noqa: E402


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.environ = {"HOME": str(self.root / "home")}

    def pci(self, devices):
        base = self.root / "pci"
        for slot, (cls, vendor, device, driver) in devices.items():
            d = base / slot
            d.mkdir(parents=True)
            (d / "class").write_text(cls + "\n")
            (d / "vendor").write_text(vendor + "\n")
            (d / "device").write_text(device + "\n")
            if driver:
                (self.root / "drivers" / driver).mkdir(parents=True, exist_ok=True)
                os.symlink(self.root / "drivers" / driver, d / "driver")
        return str(base)

    def built(self, backend="vulkan"):
        base = Path(ai.data_dir(self.environ))
        (base / "llama.cpp" / "build" / "bin").mkdir(parents=True)
        server = Path(ai.binary(self.environ))
        server.write_text("#!/bin/sh\n")
        server.chmod(0o755)
        (base / "llama.cpp.json").write_text(json.dumps({"tag": ai.LLAMA_TAG, "commit": ai.LLAMA_COMMIT,
                                                         "backend": backend}))


class DoctorTest(Case):
    def test_this_laptop(self):
        sysfs = self.pci({"0000:00:02.0": ("0x030000", "0x8086", "0x46a6", "i915"),
                          "0000:01:00.0": ("0x030200", "0x10de", "0x25e2", "nouveau"),
                          "0000:00:1f.3": ("0x040380", "0x8086", "0x51c8", "snd_hda_intel")})
        icd = self.root / "icd"
        icd.mkdir()
        for name in ("intel", "nouveau", "lvp"):
            (icd / f"{name}_icd.json").write_text("{}")
        meminfo = self.root / "meminfo"
        meminfo.write_text("MemTotal:       24000000 kB\n")
        found = ai.doctor(self.environ, which=lambda t: f"/usr/bin/{t}", exists=lambda p: p == ai.VULKAN_HEADER,
                          sysfs=sysfs, icd_dirs=(str(icd),), meminfo=str(meminfo))
        self.assertEqual([(g["vendor"], g["driver"]) for g in found["gpus"]], [("Intel", "i915"), ("NVIDIA", "nouveau")])
        self.assertIn("NVK", found["gpus"][1]["use"])
        self.assertIn("ANV", found["gpus"][0]["use"])
        self.assertEqual(found["memory_bytes"], 24000000 * 1024)
        self.assertEqual(found["next"][:2], ["boswas ai setup", "boswas ai pull qwen3-4b"])
        self.assertTrue(found["next"][2].startswith("boswas ai chat "), "then the assistant (ADR-0099)")
        self.assertIn("boswas ai serve", found["next"][2])

    def test_notes_for_each_case(self):
        nvidia = {"vendor": "NVIDIA", "driver": "nvidia"}
        self.assertIn("NVIDIA's driver", ai.gpu_note(nvidia, []))
        self.assertIn("mesa-vulkan-drivers", ai.gpu_note({"vendor": "NVIDIA", "driver": "nouveau"}, []))
        self.assertIn("RADV", ai.gpu_note({"vendor": "AMD", "driver": "amdgpu"}, ["radeon"]))
        found = ai.doctor(self.environ, which=lambda t: None, exists=lambda p: False, sysfs=str(self.root / "none"),
                          icd_dirs=(), meminfo=str(self.root / "none"))
        self.assertEqual(found["next"][0], "boswas dev setup ai   (the tools to build llama.cpp)")
        self.assertIn("boswas ai pull qwen2.5-coder-1.5b", found["next"], "little memory: the small model")


class SetupTest(Case):
    def fake(self, head=ai.LLAMA_COMMIT, fail_on=None):
        ran = []

        def run(command, **kw):
            ran.append(command)
            if command[:2] == ["git", "clone"]:
                os.makedirs(os.path.join(command[-1], ".git"))
            if command[:1] == ["git"] and "rev-parse" in command:
                return subprocess.CompletedProcess(command, 0, head + "\n", "")
            if command[:2] == ["cmake", "--build"]:
                server = Path(ai.binary(self.environ))
                server.parent.mkdir(parents=True, exist_ok=True)
                server.write_text("#!/bin/sh\n")
                server.chmod(0o755)
            code = 1 if fail_on and command[:len(fail_on)] == fail_on else 0
            return subprocess.CompletedProcess(command, code, "", "boom" if code else "")
        return run, ran

    def test_the_pinned_release_is_built_with_vulkan_when_it_can(self):
        run, ran = self.fake()
        info = ai.setup(self.environ, run=run, which=lambda t: f"/usr/bin/{t}", exists=lambda p: True, jobs=4,
                        log=io.StringIO())
        self.assertEqual(info, {"tag": ai.LLAMA_TAG, "commit": ai.LLAMA_COMMIT, "backend": "vulkan"})
        clone = next(c for c in ran if c[:2] == ["git", "clone"])
        self.assertIn(ai.LLAMA_TAG, clone)
        self.assertEqual(clone[-2], "https://github.com/ggml-org/llama.cpp")
        configure = next(c for c in ran if c[:2] == ["cmake", "-S"])
        for flag in ("-DGGML_VULKAN=ON", "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_OPENSSL=OFF"):
            self.assertIn(flag, configure)
        build = next(c for c in ran if c[:2] == ["cmake", "--build"])
        self.assertEqual(build[-3:], list(ai.TARGETS))
        self.assertEqual(ai.installed(self.environ)["backend"], "vulkan")
        run, ran = self.fake()
        ai.setup(self.environ, run=run, which=lambda t: f"/usr/bin/{t}", exists=lambda p: True, log=io.StringIO())
        self.assertFalse(any(c[:2] == ["git", "clone"] for c in ran), "already at the commit: no new clone")

    def test_another_commit_is_refused_and_cpu_without_vulkan_tools(self):
        run, _ran = self.fake(head="0" * 40)
        with self.assertRaises(ai.AIError):
            ai.setup(self.environ, run=run, which=lambda t: f"/usr/bin/{t}", exists=lambda p: True, log=io.StringIO())
        self.assertFalse(os.path.exists(os.path.join(ai.data_dir(self.environ), "llama.cpp")), "removed")
        run, ran = self.fake()
        info = ai.setup(self.environ, run=run, which=lambda t: None if t == "glslc" else f"/usr/bin/{t}",
                        exists=lambda p: False, log=io.StringIO())
        self.assertEqual(info["backend"], "cpu")
        self.assertIn("-DGGML_VULKAN=OFF", next(c for c in ran if c[:2] == ["cmake", "-S"]))
        with self.assertRaises(ai.AIError):
            ai.setup(self.environ, run=run, which=lambda t: None, log=io.StringIO())
        run, _ran = self.fake(fail_on=["cmake", "--build"])
        with self.assertRaises(ai.AIError):
            ai.setup(self.environ, run=run, which=lambda t: f"/usr/bin/{t}", exists=lambda p: True, log=io.StringIO())


class PullTest(Case):
    def opener(self, data):
        class Response(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False
        seen = []

        def open_(request, timeout):
            seen.append(request.full_url)
            return Response(data)
        return open_, seen

    def test_a_verified_download_and_a_wrong_one(self):
        data = b"GGUF" + b"x" * 1000
        model = ai.Model("tiny", "Tiny", "org/tiny-GGUF", "a" * 40, "tiny.gguf", hashlib.sha256(data).hexdigest(),
                         len(data), "test")
        with unittest.mock.patch.dict(ai.MODELS, {"tiny": model}):
            opener, seen = self.opener(data)
            path = ai.pull(self.environ, "tiny", opener=opener, log=io.StringIO())
            self.assertEqual(Path(path).read_bytes(), data)
            self.assertEqual(seen, ["https://huggingface.co/org/tiny-GGUF/resolve/" + "a" * 40 + "/tiny.gguf"])
            os.unlink(path)
            opener, _seen = self.opener(b"GGUF" + b"y" * 1000)
            with self.assertRaises(ai.AIError):
                ai.pull(self.environ, "tiny", opener=opener, log=io.StringIO())
            self.assertEqual(os.listdir(os.path.dirname(path)), [], "nothing left behind")
        with self.assertRaises(ai.AIError):
            ai.pull(self.environ, "nope")

    def test_a_model_from_a_file_is_verified_like_a_download(self):
        """`boswas ai pull NAME --from FILE`: for a device that is offline, or a repository that is not public."""
        data = b"GGUF" + b"x" * 1000
        model = ai.Model("tiny", "Tiny", "org/tiny-GGUF", "a" * 40, "tiny.gguf", hashlib.sha256(data).hexdigest(),
                         len(data), "test")
        mine = Path(self.environ["HOME"]) / "Downloads" / "tiny.gguf"
        mine.parent.mkdir(parents=True)
        mine.write_bytes(data)

        def no_network(request, timeout):
            self.fail("the network was used")

        with unittest.mock.patch.dict(ai.MODELS, {"tiny": model}):
            path = ai.pull(self.environ, "tiny", source=str(mine), opener=no_network, log=io.StringIO())
            self.assertEqual(Path(path).read_bytes(), data)
            self.assertEqual(mine.read_bytes(), data, "the person's file stays where it was")
            os.unlink(path)
            mine.write_bytes(b"GGUF" + b"y" * 1000)                 # another file under the right name
            with self.assertRaisesRegex(ai.AIError, "not installed"):
                ai.pull(self.environ, "tiny", source=str(mine), opener=no_network, log=io.StringIO())
            self.assertEqual(os.listdir(os.path.dirname(path)), [], "nothing left behind")
            self.assertTrue(mine.exists(), "and the person's file is not removed for being wrong")
            with self.assertRaisesRegex(ai.AIError, "is not a file"):
                ai.pull(self.environ, "tiny", source=str(mine.parent / "none.gguf"), opener=no_network, log=io.StringIO())

    def test_a_repository_that_is_not_public_says_so_and_what_to_do(self):
        data = b"GGUF"
        model = ai.Model("tiny", "Tiny", "org/private-GGUF", "a" * 40, "tiny.gguf", hashlib.sha256(data).hexdigest(),
                         len(data), "test")

        def refused(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, io.BytesIO(b""))

        with unittest.mock.patch.dict(ai.MODELS, {"tiny": model}):
            with self.assertRaisesRegex(ai.AIError, r"not public.*boswas ai pull tiny --from FILE"):
                ai.pull(self.environ, "tiny", opener=refused, log=io.StringIO())
            self.assertEqual(os.listdir(os.path.dirname(ai.model_path(self.environ, model))), [])

    def test_boswas_ais_own_model_is_in_the_catalogue_as_a_preview(self):
        model = ai.MODELS["boswas-ai-4b"]
        self.assertEqual((model.repo, model.file), ("BoswasGroup/Boswas-AI-4B-GGUF", "Boswas-AI-4B-Q4_K_M.gguf"))
        self.assertIn("preview", model.title)
        self.assertIn("not yet checked on a device", model.note)
        self.assertEqual(list(ai.MODELS)[-1], "boswas-ai-4b", "last: `boswas ai serve` without a name keeps its choice")

    def test_the_catalogue_is_pinned(self):
        for model in ai.MODELS.values():
            self.assertRegex(model.revision, r"^[0-9a-f]{40}$")
            self.assertRegex(model.sha256, r"^[0-9a-f]{64}$")
            self.assertTrue(model.file.endswith(".gguf"))
            self.assertTrue(model.url.startswith(f"https://huggingface.co/{model.repo}/resolve/{model.revision}/"))
            self.assertGreater(model.size, 10 ** 8)


class ServeTest(Case):
    def test_only_this_computer_and_the_gpu_when_built_for_it(self):
        with self.assertRaises(ai.AIError):
            ai.serve_argv(self.environ, None)
        self.built()
        with self.assertRaises(ai.AIError):
            ai.serve_argv(self.environ, None, exists=lambda p: False)
        argv = ai.serve_argv(self.environ, None, exists=lambda p: p.endswith("Qwen3-4B-Q4_K_M.gguf"))
        self.assertEqual(argv[0], ai.binary(self.environ))
        self.assertEqual(argv[argv.index("--host") + 1], "127.0.0.1")
        self.assertEqual(argv[argv.index("--alias") + 1], "qwen3-4b")
        self.assertIn("--n-gpu-layers", argv)
        with self.assertRaises(ai.AIError):
            ai.serve_argv(self.environ, "qwen3-8b", exists=lambda p: False)
        with self.assertRaises(ai.AIError):
            ai.serve_argv(self.environ, "qwen3-4b", port=80, exists=lambda p: True)


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
