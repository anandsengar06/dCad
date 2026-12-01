# PyInstaller spec: one-folder build of the DroneCAD desktop app.  Build with:  pyinstaller desktop/dronecad.spec
from PyInstaller.utils.hooks import collect_all, collect_submodules
from pathlib import Path

root = Path(SPECPATH).parent
datas, binaries, hidden = [], [], []
for pkg in ("cadquery", "OCP", "trimesh", "shapely", "ezdxf", "openpyxl", "pygltflib", "jsonschema", "jsonschema_specifications", "referencing", "fast_simplification", "ruamel.yaml"):
    try:
        d, b, h = collect_all(pkg)
        datas += d; binaries += b; hidden += h
    except Exception:
        pass
hidden += collect_submodules("dronecad") + collect_submodules("uvicorn") + ["sqlalchemy.dialects.sqlite"]
datas += [(str(root / "samples" / "cad" / "wing_rough.step"), "samples/cad"), (str(root / "config"), "config"), (str(root / "frontend" / "dist"), "frontend/dist")]

a = Analysis([str(root / "desktop" / "launcher.py")], pathex=[str(root / "backend")], binaries=binaries, datas=datas, hiddenimports=hidden, noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="DroneCAD", console=True)      # console shows the local address and lets the user close the app
coll = COLLECT(exe, a.binaries, a.datas, name="DroneCAD")
