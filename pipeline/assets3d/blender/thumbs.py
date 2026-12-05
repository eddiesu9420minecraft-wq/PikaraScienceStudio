# -*- coding: utf-8 -*-
"""Re-render thumbnails of already built GLBs without rebuilding the model.

  blender -b --python assets3d/blender/thumbs.py -- <id> [view,view...] [--work] [--hdri studio_neutral]

--work writes into out/models_work/<id>/ instead of public/assets/models/thumbs/.
"""
import os
import sys
import importlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pk_common as pk


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    work = "--work" in argv
    hdri = "studio_dark_gold"
    if "--hdri" in argv:
        hdri = argv[argv.index("--hdri") + 1]
        argv.remove("--hdri"); argv.remove(hdri)
    argv = [a for a in argv if not a.startswith("--")]
    mid = argv[0]
    mod = importlib.import_module("build_" + mid)
    views = dict(mod.VIEWS)
    if len(argv) > 1:
        want = argv[1].split(",")
        views = {k: v for k, v in views.items() if k in want}
    pk.MODEL_ID = mid
    pk.render_views(os.path.join(pk.MODELS_DIR, mid + ".glb"), mid, views, hdri=hdri,
                    out_dir=os.path.join(pk.WORK_DIR, mid) if work else None)


if __name__ == "__main__":
    main()
