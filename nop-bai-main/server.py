"""Compatibility entrypoint for the modular group task web server."""

import server6

Handler = server6.RequestHandler
run = server6.main


if __name__ == "__main__":
    server6.main()
