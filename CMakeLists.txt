cmake_minimum_required(VERSION 3.16.3...3.19.7 FATAL_ERROR)

project(UroSeg)

#-----------------------------------------------------------------------------
# Extension meta-information
set(EXTENSION_HOMEPAGE "https://github.com/yw7/SlicerUroSeg")
set(EXTENSION_CATEGORY "Segmentation")
set(EXTENSION_CONTRIBUTORS "Dr. Yehuda Warszawer (Shaare Zedek Medical Center)")
set(EXTENSION_DESCRIPTION "3D Slicer extension for fully automatic segmentation of urological anatomy (prostate with transition and peripheral zones, bladder) in CT and MRI using the UroSeg AI models. License: LGPL-3.0.")
set(EXTENSION_ICONURL "https://raw.githubusercontent.com/yw7/SlicerUroSeg/main/UroSeg/Resources/Icons/UroSeg.png")
set(EXTENSION_SCREENSHOTURLS "https://github.com/user-attachments/assets/f0620729-ade3-4409-b4d8-12974ae88c7e")
set(EXTENSION_DEPENDS "PyTorch NNUNet")

#-----------------------------------------------------------------------------
# Extension dependencies
find_package(Slicer REQUIRED)
include(${Slicer_USE_FILE})

#-----------------------------------------------------------------------------
# Extension modules
add_subdirectory(UroSeg)

#-----------------------------------------------------------------------------
include(${Slicer_EXTENSION_GENERATE_CONFIG})
include(${Slicer_EXTENSION_CPACK})
