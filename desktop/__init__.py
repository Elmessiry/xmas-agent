"""Pick the Desktop implementation for this operating system."""
import platform


def get_desktop():
    system = platform.system()
    if system == "Windows":
        from desktop.windows import WindowsDesktop
        return WindowsDesktop()
    raise RuntimeError(f"No desktop support for {system} yet (see desktop/base.py)")
