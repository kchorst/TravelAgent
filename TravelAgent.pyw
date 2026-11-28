"""Double-click this file to start TravelAgent with no console window. It opens the page in your browser.
If it cannot start, a message box says why (the same text is written to data\\helper.log)."""
import os, sys, traceback
here = os.path.dirname(os.path.abspath(__file__))
code = 1
try:
    os.chdir(here)
    sys.path.insert(0, here)
    import travelagent
    code = travelagent.main()
except SystemExit:
    raise
except BaseException:
    msg = "TravelAgent could not start.\n\n" + traceback.format_exc()[-1500:]
    try:
        os.makedirs(os.path.join(here, "data"), exist_ok=True)
        with open(os.path.join(here, "data", "helper.log"), "a", encoding="utf-8") as f:
            f.write(msg + "\n")
    except OSError:
        pass
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, msg[:1800], "TravelAgent could not start", 0x10)
    except Exception:
        print(msg)
sys.exit(code)
