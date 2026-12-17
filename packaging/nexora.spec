# PyInstaller spec: builds a single Nexora.exe (windowed).
# Run from the repository root:  pyinstaller packaging/nexora.spec --noconfirm
from PyInstaller.utils.hooks import collect_submodules

hidden = collect_submodules("nexora") + collect_submodules("uiautomation") + [
    "pynput.keyboard._win32", "pynput.mouse._win32", "keyring.backends.Windows",
]

a = Analysis(
    ["launcher.py"],
    hiddenimports=hidden,
    excludes=["faster_whisper", "torch", "ctranslate2", "tkinter"],  # voice extras stay optional
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas,
    name="Nexora",
    console=False,
    upx=False,
)
