"""The desktop engine cockpit: a window over the Terminal's own launch machinery.

`python terminal/gui/app.py` opens it (needs pywebview, see terminal/requirements-gui.txt).
The window is one web page (web/) whose only Python is this package's bridge (bridge.py);
it reuses the launch presets, the launch Runner and `strata_control.runtime`, so the
window shows the same truth `strata launch` sees, and nothing here starts an engine of
its own or keeps a second opinion about one.
"""
