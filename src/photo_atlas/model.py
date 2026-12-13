"""Optional local OpenCLIP adapter. Importing this module needs only Python."""
import hashlib
from importlib.util import find_spec
import os
import platform
from .metadata import exiftool
import ssl
import sys
import subprocess
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

ARCH = "ViT-L-14"
SHA = "7d129ed747e0ed53e82dfcc140382b51be66b56e6a9bdc3258afd2846e3bb019"
SIZE = 1_710_517_748
URL = ("https://huggingface.co/laion/CLIP-ViT-L-14-laion2B-s32B-b82K/resolve/"
       "1627032197142fbe2a7cfec626f4ced3ae60d07a/open_clip_pytorch_model.safetensors")
VERSION = "openclip-l14-" + SHA[:12] + "-v2"
EXTRAS = ("torch", "torchvision", "open_clip", "safetensors", "cv2", "numpy", "certifi")
INSTALL = 'python -m pip install -e ".[ai]"'
# Keep hard negatives, including movable subjects, in the same comparison.
LANDMARKS = ("a distinctive mountain skyline with peaks", "a recognizable building facade",
             "a street sign with lettering", "a distinctive rock formation or cliff",
             "a bridge or historic monument", "a city skyline and architecture",
             "a distinctive waterfall over rocks")
GENERIC = ("a dense forest of trees", "tree branches and leaves", "an empty sky or clouds",
           "a sunset over the horizon", "open water with waves", "a lake or ocean",
           "a field of grass", "snow or sand", "a featureless landscape",
           "a closeup of an animal or bird", "a person or group portrait",
           "a vehicle", "an everyday object or food", "an abstract repeated pattern")


def available():
    return all(find_spec(mod) is not None for mod in EXTRAS)


def weights(root):
    return root / "models" / (ARCH + ".safetensors")


def valid_file(path):
    if not path.is_file() or path.stat().st_size != SIZE:
        return False
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest() == SHA


def download(root, progress):
    path = weights(root)
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError("Choose a library without a linked model cache.")
    if valid_file(path):
        return path
    import certifi
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    progress("Downloading OpenCLIP (MB)", 0, SIZE // 10**6)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = tmp.name
    try:
        context = ssl.create_default_context(cafile=certifi.where())
        with urlopen(URL, timeout=90, context=context) as src, open(temp, "wb") as dest:
            while chunk := src.read(2**20):
                dest.write(chunk)
                if dest.tell() > SIZE:
                    raise ValueError("Unexpected OpenCLIP download size.")
                digest.update(chunk)
                progress("Downloading OpenCLIP (MB)", dest.tell() // 10**6, SIZE // 10**6)
        if digest.hexdigest() != SHA:
            raise ValueError("OpenCLIP checksum failed. Check the connection and retry.")
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return path


def device_for(torch):
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def doctor(root):
    python = platform.python_version()
    lines = ["Python " + python + (" · OK" if sys.version_info >= (3, 11) else " · Install Python 3.12")]
    tool = exiftool()
    fix = "brew install exiftool" if sys.platform == "darwin" else (
        "winget install --id OliverBetz.ExifTool -e" if sys.platform == "win32" else "install libimage-exiftool-perl")
    if tool:
        try:
            version = subprocess.run([tool, "-ver"], capture_output=True, text=True,
                                     check=True, timeout=10, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout.strip()
            lines.append(f"ExifTool {version} · {tool}")
        except (OSError, subprocess.SubprocessError):
            lines.append("ExifTool · found but unavailable. Reinstall with " + fix)
    else:
        lines.append("ExifTool · optional, Python reader active. For ExifTool run " + fix)
    missing = [name for name in EXTRAS if find_spec(name) is None]
    try:
        import torch
        cuda, mps = torch.cuda.is_available(), torch.backends.mps.is_available()
        lines.append(f"Torch {torch.__version__} · using {device_for(torch).upper()}")
        lines.append("CUDA · " + (torch.cuda.get_device_name(0) if cuda else
                     "unavailable. On NVIDIA update the driver and use the CUDA wheels in README."))
        lines.append("MPS · " + ("available" if mps else
                     "unavailable. On Apple Silicon use native arm64 Python and update macOS."))
    except Exception as exc:
        lines.append(f"CUDA / MPS · unavailable ({exc}). Run {INSTALL}")
    if missing:
        lines.append(f"AI · missing {', '.join(missing)}. Run {INSTALL}")
    else:
        try:
            import cv2
            import open_clip
            cv2.SIFT_create()
            lines.append(f"AI · OpenCLIP {open_clip.__version__}, OpenCV {cv2.__version__} with SIFT")
        except Exception as exc:
            lines.append(f"AI · import failed ({exc}). Reinstall in a fresh environment with {INSTALL}")
    lines.append("OpenCLIP ViT-L/14 · " + ("downloaded, SHA-256 verified" if valid_file(weights(root))
                 else "missing or incomplete. Install AI and run photo-atlas index."))
    return "\n".join(lines)


class OpenCLIP:
    version = VERSION

    def __init__(self, root, progress, *, offline=False):
        if not available():
            raise ValueError("Install local AI with " + INSTALL)
        if offline:
            path = weights(root)
            if not valid_file(path):
                raise ValueError("Offline mode needs cached weights. Run photo-atlas index online first.")
        else:
            path = download(root, progress)
        progress("Loading OpenCLIP", 0, 1)
        import torch
        import open_clip
        self.torch = torch
        self.device = device_for(torch)
        self.net, _, self.transform = open_clip.create_model_and_transforms(
            ARCH, pretrained=str(path), device="cpu", image_mean=(.5,) * 3, image_std=(.5,) * 3)
        self.net.eval()
        self.tokenize = open_clip.get_tokenizer(ARCH)
        try:
            self.net.to(self.device)
        except (RuntimeError, NotImplementedError):
            self.fallback()
        self.batch_size = {"cuda": 32, "mps": 12, "cpu": 6}[self.device]

    def fallback(self):
        if self.device == "cpu":
            raise
        self.device = "cpu"
        self.net.to("cpu")

    def encode(self, tensor, encoder):
        torch = self.torch
        with torch.inference_mode():
            try:
                if self.device == "cuda":
                    with torch.autocast("cuda", dtype=torch.float16):
                        out = encoder(tensor.to("cuda"))
                else:
                    out = encoder(tensor.to(self.device))
            except (RuntimeError, NotImplementedError):
                self.fallback()
                out = encoder(tensor.cpu())
            return torch.nn.functional.normalize(out.float(), dim=-1).cpu().numpy()

    def images(self, photos):
        return self.encode(self.torch.stack([self.transform(p) for p in photos]), self.net.encode_image)

    def texts(self, prompts):
        return self.encode(self.tokenize(prompts), self.net.encode_text)
