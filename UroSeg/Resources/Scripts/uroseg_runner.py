"""Run the UroSeg command-line interface from 3D Slicer.

Usage: PythonSlicer uroseg_runner.py <uroseg arguments...>

Weight archives released before the fix contain folders that differ only in letter case
(Dataset101_Prostate, Dataset101_prostate). They are merged on Windows and macOS but stay
separate on Linux, where UroSeg could pick the folder without the checkpoint. Users who
installed such an archive keep it, so the fold folder holding a checkpoint is preferred.
"""

import sys


def _patch_fold_dir_lookup():
    """Prefer a fold folder that contains a checkpoint.

    Some weight archives contain folders that differ only in letter case (merged on Windows and macOS,
    but separate on Linux), and only one of them holds the checkpoint.
    """
    try:
        import uroseg.nnunet.helpers as helpers
    except ImportError:
        return

    original_resolve = helpers._resolve_fold_dir

    def resolve_with_checkpoint(model_dir, fold):
        from pathlib import Path

        for fold_dir in sorted(Path(model_dir).glob(f"**/fold_{fold}")):
            for name in ("checkpoint_best.pth", "checkpoint_final.pth"):
                if (fold_dir / name).exists():
                    return fold_dir.parent, name
        return original_resolve(model_dir, fold)

    helpers._resolve_fold_dir = resolve_with_checkpoint


def main():
    _patch_fold_dir_lookup()
    from uroseg.cli import main as uroseg_main

    sys.argv = ["uroseg"] + sys.argv[1:]
    uroseg_main()


if __name__ == "__main__":
    main()
