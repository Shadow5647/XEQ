"""Where the app's files are: the project folder (development) or XEQ.app/Contents/Resources (built app).

py2app sets sys.frozen = "macosx_app" and RESOURCEPATH; scripts/build_app.sh copies ui/ and the
native helper there.
"""

import os
import sys

FROZEN = getattr(sys, "frozen", None) == "macosx_app"
ROOT = os.environ["RESOURCEPATH"] if FROZEN else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
UI_INDEX = os.path.join(ROOT, "ui", "index.html")
NATIVE_LIB = os.path.join(ROOT, "native", "libtapbridge.dylib" if FROZEN else os.path.join("build", "libtapbridge.dylib"))
