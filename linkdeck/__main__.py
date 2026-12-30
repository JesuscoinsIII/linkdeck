"""python -m linkdeck [--host H] [--port P] | python -m linkdeck password | config | dna-install"""
import argparse
import os
import subprocess
import sys

from . import config, create_app, shell


def main():
    ap = argparse.ArgumentParser(prog="linkdeck", description=__doc__)
    ap.add_argument("command", nargs="?", default="serve", choices=["serve", "password", "config", "dna-install"])
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--debug", action="store_true", help="reload on code changes (development only)")
    args = ap.parse_args()

    if args.command == "password":
        print(config.password())
        return
    if args.command == "config":
        print("# from %s" % config.config_file())
        for key, value in config.load().env().items():
            print("%s=%s" % (key, value))
        return

    if args.command == "dna-install":       # fetch or update the pages the DNA tool shows
        env = dict(os.environ, **config.load().env())
        sys.exit(subprocess.call([str(shell.SCRIPTS / "dna-install")], env=env))

    app = create_app()
    cfg = app.config["LINKDECK"]
    host, port = args.host or cfg["host"], args.port or cfg["port"]
    print("LinkDeck on http://%s:%d  (password: run `python -m linkdeck password`)" % (host, port), flush=True)
    app.run(host=host, port=port, debug=args.debug, threaded=True)


if __name__ == "__main__":
    main()
