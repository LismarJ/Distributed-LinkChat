"""The phase 2 runtime: every distributed mechanism, written by us.

The only package that opens sockets, and only `transport.py` and `server.py` in it
do. Implements the ports of `linkchat.core.ports`; never imports Ray.
"""
