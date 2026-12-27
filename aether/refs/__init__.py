"""Reference engine: who points at a file or folder, and what a file points at.

No Qt in here. It is read-only: it indexes text and links, and never rewrites anything.
Limits are part of the contract: it finds references *written in text*, so a path assembled at run
time is not found, and files that hold secrets are reported by path only.
"""
