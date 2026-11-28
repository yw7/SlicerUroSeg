"""Run the UroSeg command-line interface from 3D Slicer.

Usage: PythonSlicer uroseg_runner.py <uroseg arguments...>

UroSeg models are trained with AugLab trainers (e.g. nnUNetTrainerDAExtGPU).
nnU-Net looks the trainer class up by name when it restores a trained model,
but at inference time only ``build_network_architecture`` is used, which these
trainers inherit unchanged from ``nnUNetTrainer``. To avoid installing AugLab
and its training-only dependencies (kornia, torchio, ...) into Slicer, a
trainer class that cannot be found falls back to the base ``nnUNetTrainer``.
"""

import sys


def _patch_trainer_lookup():
    try:
        import nnunetv2.inference.predict_from_raw_data as predict_module
    except ImportError:
        return

    def base_trainer(class_name):
        from nnunetv2.training.nnUNetTrainer.nnUNetTrainer import nnUNetTrainer

        print(f"Trainer class {class_name} is not installed, using nnUNetTrainer for inference.")
        return nnUNetTrainer

    if hasattr(predict_module, "recursive_find_trainer_class_by_name"):
        # nnunetv2 >= 2.7
        original_find_trainer = predict_module.recursive_find_trainer_class_by_name

        def find_trainer_with_fallback(trainer_name, *args, **kwargs):
            try:
                found = original_find_trainer(trainer_name, *args, **kwargs)
            except Exception:
                found = None
            return found if found is not None else base_trainer(trainer_name)

        predict_module.recursive_find_trainer_class_by_name = find_trainer_with_fallback

    if hasattr(predict_module, "recursive_find_python_class"):
        # nnunetv2 < 2.7
        original_find = predict_module.recursive_find_python_class

        def find_with_fallback(folder, class_name, current_module, *args, **kwargs):
            found = original_find(folder, class_name, current_module, *args, **kwargs)
            if found is None and class_name.startswith("nnUNetTrainer"):
                found = base_trainer(class_name)
            return found

        predict_module.recursive_find_python_class = find_with_fallback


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
    _patch_trainer_lookup()
    _patch_fold_dir_lookup()
    from uroseg.cli import main as uroseg_main

    sys.argv = ["uroseg"] + sys.argv[1:]
    uroseg_main()


if __name__ == "__main__":
    main()
