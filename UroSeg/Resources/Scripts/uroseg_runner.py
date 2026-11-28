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


def _patch_progress_output():
    """Show model loading and nnU-Net sliding-window progress in the Slicer log.

    UroSeg silences nnU-Net (prints and progress bars) during inference, so the longest step shows no progress.
    Here only stdout prints and Python warnings are silenced; progress bars (stderr) are kept and enabled.
    """
    try:
        import uroseg.nnunet.helpers as helpers
    except ImportError:
        return
    import contextlib
    import io
    import os
    import warnings

    @contextlib.contextmanager
    def quiet_nnunet():
        env_keys = ("nnUNet_raw", "nnUNet_preprocessed", "nnUNet_results")
        saved = {k: os.environ.get(k) for k in env_keys}
        for k in env_keys:
            os.environ.setdefault(k, "")
        try:
            with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()):
                warnings.simplefilter("ignore")
                yield
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    helpers._suppress_nnunet = quiet_nnunet

    original_init_predictor = helpers._init_predictor
    original_run_inference = helpers._run_inference

    def init_predictor(model_dir, fold=0, device="cuda"):
        print(f"Loading model from {model_dir} (device: {device})...", flush=True)
        predictor = original_init_predictor(model_dir, fold=fold, device=device)
        predictor.allow_tqdm = True
        print(f"Model loaded (running on {predictor.device}).", flush=True)
        return predictor

    def run_inference(predictor, img):
        print(f"Running inference on image of shape {tuple(img.data.shape[:3])} (1 mm)...", flush=True)
        return original_run_inference(predictor, img)

    helpers._init_predictor = init_predictor
    helpers._run_inference = run_inference

    # Slicer runs one image at a time: drop UroSeg's per-file progress bar so nnU-Net's bar is not nested under it
    try:
        import uroseg.models.base as models_base

        real_tqdm = models_base.tqdm

        def tqdm_without_file_loop(*args, **kwargs):
            # Bars over an iterable are the per-file loop; others (weight download) are kept
            if args or "iterable" in kwargs:
                kwargs["disable"] = True
            return real_tqdm(*args, **kwargs)

        models_base.tqdm = tqdm_without_file_loop
    except ImportError:
        pass


def main():
    _patch_fold_dir_lookup()
    _patch_progress_output()
    from uroseg.cli import main as uroseg_main

    sys.argv = ["uroseg"] + sys.argv[1:]
    uroseg_main()


if __name__ == "__main__":
    main()
