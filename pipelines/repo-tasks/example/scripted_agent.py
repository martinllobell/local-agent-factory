"""Stands in for the model: copies a reference solution into the current repository."""
import shutil
import sys

shutil.copytree(sys.argv[1], ".", dirs_exist_ok=True)
print("DONE")
