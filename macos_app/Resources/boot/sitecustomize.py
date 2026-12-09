"""Starts the shared Qt app (app.py) when macOS launches Course Summarizer.app.

The bundle's main program is Python itself (a copy signed as part of the app; see build.sh), so
the process macOS starts *is* the app: same name, same identity, and its menu bar icon is shown.
macOS can't pass it a script to run, so build.sh puts this file in the bundle's own copy of
Python's library (where Python imports it at startup) and Info.plist's LSEnvironment sets
COURSE_SUMMARIZER_BOOT. Only with that flag and no script given does it run app.py from the app's own
clone of the repo. Every other run of this Python (main.py, which the app starts with it) finds the
flag gone and does nothing here.
"""
import os
import sys

if os.environ.pop("COURSE_SUMMARIZER_BOOT", "") and len(sys.argv) <= 1 and not sys.argv[0]:
    support = os.path.expanduser("~/Library/Application Support/CourseSummarizer")
    repo, venv = os.path.join(support, "repo"), os.path.join(support, "venv")
    os.environ.setdefault("COURSE_SUMMARIZER_DATA", os.path.join(support, "output"))  # settings, caches, costs
    os.environ.setdefault("COURSE_SUMMARIZER_PYTHON", os.path.join(venv, "bin", "python"))  # where updates pip-install
    os.environ.setdefault("MPLCONFIGDIR", os.path.join(support, "mpl"))
    os.environ["PATH"] = ":".join(["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin",
                                   os.path.expanduser("~/.local/bin"), os.environ.get("PATH", "")])
    code = 0
    try:
        app = os.path.join(repo, "app.py")
        if not os.path.isfile(app):
            import subprocess
            subprocess.run(["osascript", "-e", 'display alert "Course Summarizer isn\'t set up" '
                            'message "Run macos_app/build.sh from the project once."'])
            code = 1
        else:
            import runpy
            os.chdir(repo)
            sys.path.insert(0, repo)
            sys.argv = [app]
            runpy.run_path(app, run_name="__main__")
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except BaseException:
        import traceback
        traceback.print_exc()
        code = 1
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        # Leave here, not through the rest of Python's startup: there's no script to run after this.
        os._exit(code)
