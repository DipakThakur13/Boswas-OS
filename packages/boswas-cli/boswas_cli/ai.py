"""`boswas ai`: language models on this computer, for the person and their AI agents (ADR-0094).

    boswas ai doctor           graphics, Vulkan, memory and what is installed; what to do next
    boswas ai setup            build llama.cpp (a pinned release, checked by commit) as the person, in
                               ~/.local/share/boswas/ai, with Vulkan when its tools are there (any GPU with a
                               Vulkan driver: Intel, AMD, NVIDIA through Mesa's NVK or NVIDIA's driver), else CPU
    boswas ai models           the catalogue: the models' makers' own GGUF files, pinned by commit and SHA-256
    boswas ai pull NAME        download a model, verified, into ~/.local/share/boswas/ai/models
    boswas ai serve [NAME]     llama-server on 127.0.0.1 only: an OpenAI-compatible API at
                               http://127.0.0.1:8080/v1 for editors and agents; nothing leaves the computer

Debian 13 has no llama.cpp (it comes with Debian 14); until then this builds the upstream release that the
Debian package will follow. Nothing here runs as root.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

LLAMA_REPO = "https://github.com/ggml-org/llama.cpp"
LLAMA_TAG = "v1.1.1"
LLAMA_COMMIT = "1579b02545274244eb159d204218d8dfab37baf0"
TARGETS = ("llama-server", "llama-cli", "llama-bench")
DEFAULT_PORT = 8080
VULKAN_HEADER = "/usr/include/vulkan/vulkan.h"
ICD_DIRS = ("/usr/share/vulkan/icd.d", "/etc/vulkan/icd.d")
VENDORS = {"0x8086": "Intel", "0x10de": "NVIDIA", "0x1002": "AMD"}
BUILD_PACKAGES = ("build-essential", "cmake", "git", "glslc", "libvulkan-dev")


class Model:
    def __init__(self, name, title, repo, revision, files, sha256, size, note):
        self.name, self.title, self.repo, self.revision = name, title, repo, revision
        self.file, self.sha256, self.size, self.note = files, sha256, size, note

    @property
    def url(self) -> str:
        return f"https://huggingface.co/{self.repo}/resolve/{self.revision}/{self.file}"

    def to_dict(self) -> dict:
        return {"name": self.name, "title": self.title, "repo": self.repo, "revision": self.revision,
                "file": self.file, "sha256": self.sha256, "bytes": self.size, "note": self.note, "url": self.url}


# Checked 2026-12-09 on huggingface.co (Apache-2.0, not gated). The revision pins the repository's commit; the
# SHA-256 is the file's (its Git LFS object id), checked after the download.
#
# The last entry is Boswas AI's own model (ADR-0099), a fine-tune of Qwen3.5 4B (Apache-2.0) made by the
# boswas-ai repository's training run, which prints this entry. It is a preview: trained on examples not yet
# checked on a device. Added 2026-12-11, and downloaded and verified with `boswas ai pull` that day.
MODELS = {m.name: m for m in (
    Model("qwen2.5-coder-1.5b", "Qwen2.5 Coder 1.5B Instruct (Q4_K_M)", "Qwen/Qwen2.5-Coder-1.5B-Instruct-GGUF",
          "f86cb2c1fa58255f8052cc32aeede1b7482d4361", "qwen2.5-coder-1.5b-instruct-q4_k_m.gguf",
          "cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046", 1117320768,
          "code completion and small edits; fast on any GPU and on the CPU"),
    Model("qwen3-4b", "Qwen3 4B (Q4_K_M)", "Qwen/Qwen3-4B-GGUF", "bc640142c66e1fdd12af0bd68f40445458f3869b",
          "Qwen3-4B-Q4_K_M.gguf", "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5", 2497280256,
          "chat and reasoning; fits a 4 GB GPU"),
    Model("qwen2.5-coder-7b", "Qwen2.5 Coder 7B Instruct (Q4_K_M)", "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF",
          "13fb94bfda8c8cf22497dc57b78f391a9acb426a", "qwen2.5-coder-7b-instruct-q4_k_m.gguf",
          "509287f78cb4d4cf6b3843734733b914b2c158e43e22a7f4bf5e963800894d3c", 4683073536,
          "better code; wants a GPU with 6 GB or more (else partly on the CPU)"),
    Model("qwen3-8b", "Qwen3 8B (Q4_K_M)", "Qwen/Qwen3-8B-GGUF", "7c41481f57cb95916b40956ab2f0b139b296d974",
          "Qwen3-8B-Q4_K_M.gguf", "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785", 5027783488,
          "better chat and reasoning; wants a GPU with 6 GB or more (else partly on the CPU)"),
    Model("boswas-ai-4b", "Boswas AI 4B preview (Q4_K_M)", "BoswasGroup/Boswas-AI-4B-GGUF",
          "d8c573c0fa65ed3aef45daac8cb01308a7751aca", "Boswas-AI-4B-Q4_K_M.gguf",
          "56244d48d0bddc6f1c7b4433f2fc3930a5aeaaa22319a30b9e21920e21ca21ba", 2741241824,
          "Boswas OS's own assistant; a preview, trained on examples not yet checked on a device; fits a 4 GB GPU"),
)}


class AIError(Exception):
    pass


# --- where things are --------------------------------------------------------------------------------

def data_dir(environ) -> str:
    base = environ.get("XDG_DATA_HOME") or ""
    if not os.path.isabs(base):
        base = os.path.join(environ.get("HOME") or os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "boswas", "ai")


def binary(environ, name: str = "llama-server") -> str:
    return os.path.join(data_dir(environ), "llama.cpp", "build", "bin", name)


def model_path(environ, model: Model) -> str:
    return os.path.join(data_dir(environ), "models", model.file)


def installed(environ) -> dict | None:
    try:
        with open(os.path.join(data_dir(environ), "llama.cpp.json"), encoding="utf-8") as handle:
            info = json.load(handle)
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) and os.access(binary(environ), os.X_OK) else None


# --- doctor -----------------------------------------------------------------------------------------

def gpus(sysfs: str = "/sys/bus/pci/devices") -> list[dict]:
    """Display controllers: vendor, PCI ids and the kernel driver in use."""
    found = []
    try:
        names = sorted(os.listdir(sysfs))
    except OSError:
        return []
    for name in names:
        base = os.path.join(sysfs, name)
        cls = _read(os.path.join(base, "class"))
        if not cls.startswith("0x03"):
            continue
        vendor, device = _read(os.path.join(base, "vendor")), _read(os.path.join(base, "device"))
        driver = os.path.basename(os.readlink(os.path.join(base, "driver"))) \
            if os.path.islink(os.path.join(base, "driver")) else ""
        found.append({"slot": name, "vendor": VENDORS.get(vendor, vendor), "vendor_id": vendor, "device_id": device,
                      "driver": driver})
    return found


def vulkan_drivers(dirs=ICD_DIRS) -> list[str]:
    names = []
    for directory in dirs:
        try:
            names += [n[:-len("_icd.json")] for n in os.listdir(directory) if n.endswith("_icd.json")]
        except OSError:
            continue
    return sorted(set(names))


def _read(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read(256).strip()
    except OSError:
        return ""


def memory_bytes(meminfo: str = "/proc/meminfo") -> int:
    for line in _read_all(meminfo).splitlines():
        if line.startswith("MemTotal:"):
            return int(line.split()[1]) * 1024
    return 0


def _read_all(path: str) -> str:
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read(64 * 1024)
    except OSError:
        return ""


def gpu_note(gpu: dict, drivers: list[str]) -> str:
    """How llama.cpp can use this GPU."""
    driver, vendor = gpu["driver"], gpu["vendor"]
    if vendor == "NVIDIA":
        if driver == "nvidia":
            return "NVIDIA's driver: Vulkan (nvidia-vulkan-icd); CUDA would need building llama.cpp with it"
        if driver == "nouveau":
            return ("Mesa's NVK (Vulkan) on nouveau: works for Turing (RTX 20) and newer; NVIDIA's own driver is "
                    "faster" if "nouveau" in drivers else "nouveau without its Vulkan driver (mesa-vulkan-drivers)")
        return "no driver in use"
    if vendor == "Intel":
        return "Vulkan (Mesa's ANV)" if "intel" in drivers else "no Vulkan driver (mesa-vulkan-drivers)"
    if vendor == "AMD":
        return "Vulkan (Mesa's RADV)" if "radeon" in drivers else "no Vulkan driver (mesa-vulkan-drivers)"
    return "unknown to Boswas OS"


def doctor(environ, *, which=shutil.which, exists=os.path.exists, sysfs="/sys/bus/pci/devices",
           icd_dirs=ICD_DIRS, meminfo="/proc/meminfo") -> dict:
    found = gpus(sysfs)
    drivers = vulkan_drivers(icd_dirs)
    tools = {"cmake": which("cmake") is not None, "c++": which("c++") is not None, "git": which("git") is not None,
             "glslc": which("glslc") is not None, "vulkan-headers": exists(VULKAN_HEADER)}
    build = installed(environ)
    models = [m.name for m in MODELS.values() if exists(model_path(environ, m))]
    memory = memory_bytes(meminfo)
    steps = []
    if not all(tools[t] for t in ("cmake", "c++", "git")):
        steps.append("boswas dev setup ai   (the tools to build llama.cpp)")
    elif not (tools["glslc"] and tools["vulkan-headers"]):
        steps.append("boswas dev setup ai   (glslc and the Vulkan headers, for the GPU; without them: CPU only)")
    if not build:
        steps.append("boswas ai setup")
    if not models:
        steps.append("boswas ai pull " + ("qwen3-4b" if memory >= 12 * 1024 ** 3 else "qwen2.5-coder-1.5b"))
    ready = "boswas ai chat   (talk to Boswas AI; boswas ai serve gives other programs the model)"
    steps.append(ready)
    return {"gpus": [{**g, "use": gpu_note(g, drivers)} for g in found], "vulkan_drivers": drivers,
            "memory_bytes": memory, "build_tools": tools, "llama_cpp": build, "models": models,
            "next": steps if (not build or not models) else [ready]}


# --- setup ------------------------------------------------------------------------------------------

def build_commands(source: str, *, vulkan: bool, jobs: int) -> list[list[str]]:
    configure = ["cmake", "-S", source, "-B", os.path.join(source, "build"), "-DCMAKE_BUILD_TYPE=Release",
                 "-DLLAMA_BUILD_TESTS=OFF", "-DLLAMA_BUILD_EXAMPLES=OFF", "-DLLAMA_OPENSSL=OFF",
                 f"-DGGML_VULKAN={'ON' if vulkan else 'OFF'}", "-DGGML_NATIVE=ON"]
    build = ["cmake", "--build", os.path.join(source, "build"), "--config", "Release", "-j", str(jobs),
             "--target", *TARGETS]
    return [configure, build]


def setup(environ, *, vulkan: bool | None = None, run=subprocess.run, which=shutil.which,
          exists=os.path.exists, jobs: int | None = None, log=sys.stderr) -> dict:
    """Fetch the pinned release (checked by commit) and build it as the person."""
    for tool in ("git", "cmake", "c++"):
        if which(tool) is None:
            raise AIError(f"{tool} is missing: boswas dev setup ai")
    if vulkan is None:
        vulkan = which("glslc") is not None and exists(VULKAN_HEADER)
    base = data_dir(environ)
    os.makedirs(base, mode=0o755, exist_ok=True)
    source = os.path.join(base, "llama.cpp")
    current = _git_head(source, run)
    if current != LLAMA_COMMIT:
        if os.path.exists(source):
            shutil.rmtree(source)
        log.write(f"Fetching llama.cpp {LLAMA_TAG}...\n")
        _run(run, ["git", "clone", "--quiet", "--depth", "1", "--branch", LLAMA_TAG, LLAMA_REPO, source])
        head = _git_head(source, run)
        if head != LLAMA_COMMIT:
            shutil.rmtree(source, ignore_errors=True)
            raise AIError(f"llama.cpp {LLAMA_TAG} is commit {head}, not {LLAMA_COMMIT}: refused.")
    log.write(f"Building llama.cpp {LLAMA_TAG} ({'Vulkan' if vulkan else 'CPU only'}); this takes a few "
              "minutes...\n")
    for command in build_commands(source, vulkan=vulkan, jobs=jobs or os.cpu_count() or 2):
        _run(run, command, quiet=False)
    info = {"tag": LLAMA_TAG, "commit": LLAMA_COMMIT, "backend": "vulkan" if vulkan else "cpu"}
    with open(os.path.join(base, "llama.cpp.json"), "w", encoding="utf-8") as handle:
        json.dump(info, handle)
    return info


def _git_head(source: str, run) -> str:
    if not os.path.isdir(os.path.join(source, ".git")):
        return ""
    proc = run(["git", "-C", source, "rev-parse", "HEAD"], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _run(run, command: list[str], quiet: bool = True) -> None:
    proc = run(command, capture_output=quiet, text=True)
    if proc.returncode != 0:
        detail = ((proc.stderr or "") if quiet else "").strip()[-500:]
        raise AIError(f"{' '.join(command[:3])}... failed (exit {proc.returncode}). {detail}".strip())


# --- models -----------------------------------------------------------------------------------------

def pull(environ, name: str, *, source: str | None = None, opener=urllib.request.urlopen, log=sys.stderr) -> str:
    """Download a model of the catalogue, verify its SHA-256, and put it in place; its path.

    With `source`, the model is taken from that file instead of the network (a device that is offline, a
    repository that is not public): it is copied and verified in the same way, and stays where it was.
    """
    model = MODELS.get(name)
    if model is None:
        raise AIError(f"No model {name!r}; see boswas ai models.")
    path = model_path(environ, model)
    if os.path.exists(path):
        return path
    if source is not None and not os.path.isfile(source):
        raise AIError(f"{source} is not a file.")
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    free = shutil.disk_usage(os.path.dirname(path)).free
    if free < model.size + 512 * 1024 ** 2:
        raise AIError(f"{model.title} needs {model.size // 1024 ** 2} MB; {free // 1024 ** 2} MB are free.")
    partial = path + ".part"
    digest, done, shown = hashlib.sha256(), 0, -1
    request = urllib.request.Request(model.url, headers={"User-Agent": "boswas-ai"})
    try:
        with (open(source, "rb") if source is not None else opener(request, timeout=60)) as response, \
                open(partial, "wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                out.write(chunk)
                done += len(chunk)
                percent = done * 100 // model.size if model.size else 0
                if percent != shown and percent % 5 == 0:
                    log.write(f"\r{model.title}: {percent}% of {model.size // 1024 ** 2} MB")
                    log.flush()
                    shown = percent
    except urllib.error.HTTPError as exc:
        _remove(partial)
        if exc.code in (401, 403, 404):
            raise AIError(f"{model.title} cannot be downloaded without an account (HTTP {exc.code}): its "
                          f"repository is not public. With the file itself: boswas ai pull {name} --from FILE") from None
        raise AIError(f"Downloading {model.title} failed: {exc}") from None
    except OSError as exc:
        _remove(partial)
        raise AIError((f"Reading {source} failed" if source is not None else f"Downloading {model.title} failed")
                      + f": {exc}") from None
    log.write("\n")
    if digest.hexdigest() != model.sha256 or done != model.size:
        _remove(partial)
        if source is not None:
            raise AIError(f"{source} is not {model.file} as its makers published it (SHA-256 or size differs): "
                          "not installed.")
        raise AIError(f"{model.file} is not the file its makers published (SHA-256 or size differs): removed.")
    os.replace(partial, path)
    return path


def _remove(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


# --- serve ------------------------------------------------------------------------------------------

def serve_argv(environ, name: str | None, *, port: int = DEFAULT_PORT, context: int = 8192,
               exists=os.path.exists) -> list[str]:
    build = installed(environ)
    if not build:
        raise AIError("llama.cpp is not built yet: boswas ai setup")
    if name is None:
        present = [m for m in MODELS.values() if exists(model_path(environ, m))]
        if not present:
            raise AIError("No model yet: boswas ai pull qwen2.5-coder-1.5b (see boswas ai models)")
        model = present[0]
    else:
        model = MODELS.get(name)
        if model is None or not exists(model_path(environ, model)):
            raise AIError(f"{name} is not downloaded: boswas ai pull {name}")
    if not 1024 <= port <= 65535:
        raise AIError("The port is a number from 1024 to 65535.")
    argv = [binary(environ), "--model", model_path(environ, model), "--alias", model.name,
            "--host", "127.0.0.1", "--port", str(port), "--ctx-size", str(context)]
    if build.get("backend") == "vulkan":
        argv += ["--n-gpu-layers", "999"]
    return argv
