# Slicer module for UroSeg

<img width="1470" height="700" alt="UroSeg segmentation preview" src="https://github.com/user-attachments/assets/c8af9851-a7b8-4de1-bffc-db45839e1f59" />

3D Slicer extension for fully automatic segmentation of urological anatomy in CT and MRI using the [UroSeg AI models](https://github.com/yw7/UroSeg).

## Modules

- **UroSeg** (Segmentation category): segments the selected anatomy in a loaded CT or MRI volume, loads the result as a Slicer segmentation, and reports the volume of each structure.

## Models

| Model | Modality | Segments |
|-------|----------|----------|
| `prostate` | CT/MRI | transition zone (`prostate_tz`), peripheral zone (`prostate_pz`); whole-gland volume reported in the volumes table |

The model list is read from the installed UroSeg package, so new UroSeg models appear automatically after the package is updated.

## License

This extension is distributed under the [GNU LGPL v3.0](LICENSE.txt) license.

## Acknowledgement

This extension is based on the [UroSeg](https://github.com/yw7/UroSeg) tool.
It is adapted from the [SlicerTotalSpineSeg](https://github.com/neuropoly/SlicerTotalSpineSeg) extension, itself adapted from the [SlicerTotalSegmentator](https://github.com/lassoan/SlicerTotalSegmentator) extension.

If you use this extension in your research, please cite:

**nnU-Net:**
> Isensee, F., Jaeger, P.F., Kohl, S.A.A. et al. nnU-Net: a self-configuring method for deep learning-based biomedical image segmentation. Nat Methods 18, 203-211 (2021). [https://doi.org/10.1038/s41592-020-01008-z](https://doi.org/10.1038/s41592-020-01008-z)

## Setup

1. **Install 3D Slicer**: Download and install the latest version of [3D Slicer](https://slicer.readthedocs.io/en/latest/user_guide/getting_started.html#installing-3d-slicer).
2. **Install Extension**:
    *   **Via Extension Manager**: Install `UroSeg` extension via the Extension Manager (once available).
    *   **Manual Installation**:
        1.  Download or clone this repository.
        2.  Open 3D Slicer.
        3.  Click on the search icon (magnifying glass) next to the Modules menu in the toolbar (or press `Ctrl+F`).
        4.  Search for **Extension Wizard** and open it.
        5.  Click on **Select Extension**.
        6.  Navigate to and select the `SlicerUroSeg` folder (the root folder of this repository).
        7.  Confirm that you want to load the extension.
3. **GPU Setup (Recommended)**: A CUDA-capable GPU (or Apple Silicon on macOS) is recommended for fast processing. CPU works but is slower.

## Usage

1. Open 3D Slicer.
2. Switch to the **UroSeg** module (under Segmentation).
3. **Installation (First Run)**:
    - If required packages are missing, you will see an **Install Dependencies** button instead of the main interface.
    - Click it to install the PyTorch and NNUNet extensions, nnU-Net and the UroSeg Python package. Slicer may ask to restart.
4. **Inputs**:
    - Select the **Input** volume (choose a loaded volume or load from file using `...`).
    - Use the **Eye** and **3D** icons next to the selector to toggle visibility.
    - Select the **Model** (e.g. `prostate`).
5. **Outputs**:
    - **Segmentation**: select or create the output segmentation node, or load an existing segmentation file with `...`.
    - **Volumes** (optional): select or create a table to store the volume of each structure (mm³ and mL). The table button opens it in the view layout. Volumes are always printed in the log.
    - **Apply anatomical terminology**: rename segments to anatomical names (e.g. `prostate_tz`) and apply standard colors.
    - **Isotropic output**: keep the output at 1mm³ resolution (as used by the model) instead of resampling back to the input space.
6. Click **Apply**.
   - On the first run with a model, its weights are downloaded to `~/uroseg/` (or to the folder set in the `UROSEG_DATA` environment variable). This may take several minutes.
   - Subsequent runs are faster.

## Advanced

- **Device**: `auto` (default) uses a CUDA GPU, or the Apple Silicon GPU on macOS, and falls back to CPU if none is available. Choose `cpu` if GPU memory is insufficient.
- **Force reinstall** / **Get UroSeg package information**: manage the UroSeg Python package installed in Slicer.

## Troubleshooting

- **First Run Delay**: The first run downloads the model weights. Please be patient.
- **CUDA Errors**: Ensure your PyTorch installation matches your CUDA version. Use the "PyTorch Util" module in Slicer to manage the PyTorch installation if needed.
- **Memory Issues**: If you run out of memory, crop the volume around the pelvis using the "Crop Volume" module before segmentation, or switch the device to `cpu`.

## Notes for developers

- UroSeg is not on PyPI; the extension installs it with `pip install --no-deps` from a pinned GitHub commit (`UroSegLogic.uroSegCommit`). Bump that commit to ship a newer UroSeg.
- Models listed in `HIDDEN_MODELS` in `UroSeg.py` (currently `bladder`, weights not released) are not offered in the model selector.
- Inference runs `Resources/Scripts/uroseg_runner.py` in a separate `PythonSlicer` process. The runner:
    - lets nnU-Net fall back to the base `nnUNetTrainer` when the AugLab training class is not installed, for both nnunetv2 < 2.7 and >= 2.7 (Slicer's NNUNet extension installs the latest nnunetv2, where the trainer lookup moved to `recursive_find_trainer_class_by_name`);
    - picks the fold folder that contains a checkpoint, because the prostate weight archive has folders that differ only in letter case (`Dataset101_Prostate`, `Dataset101_prostate`), which stay separate on Linux.
