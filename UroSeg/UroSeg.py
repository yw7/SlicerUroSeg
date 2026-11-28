import csv
import logging
import os
import re
import vtk
import qt
import slicer
from slicer.i18n import tr as _
from slicer.i18n import translate
from slicer.ScriptedLoadableModule import *
from slicer.util import VTKObservationMixin

# Models offered when the uroseg package is not installed yet (the list is read from uroseg once it is installed)
DEFAULT_MODELS = ["prostate"]

# UroSeg models not offered yet (weights not released)
HIDDEN_MODELS = {"bladder"}

# Label maps used when the uroseg package cannot be imported. Region entries (lists) are named after their first label.
DEFAULT_LABELS = {
    "prostate": {"background": 0, "prostate": [1, 2, 3], "prostate_tz": 2, "prostate_pz": 3},
    "bladder": {"background": 0, "bladder": 1},
}

# Segment display colors (RGB, 0-1)
SEGMENT_COLORS = {
    "prostate": (0.49, 0.23, 0.93),
    "prostate_tz": (0.96, 0.62, 0.04),
    "prostate_pz": (0.49, 0.23, 0.93),
    "bladder": (0.96, 0.80, 0.30),
}


class UroSeg(ScriptedLoadableModule):
    def __init__(self, parent):
        ScriptedLoadableModule.__init__(self, parent)
        self.parent.title = _("UroSeg")
        self.parent.categories = [translate("qSlicerAbstractCoreModule", "Segmentation")]
        self.parent.dependencies = []
        self.parent.contributors = ["Yehuda Warszawer (Shaare Zedek Medical Center)"]
        self.parent.helpText = _("""
3D Slicer extension for fully automatic segmentation of urological anatomy (prostate and its zones) in CT and MRI using the UroSeg AI models.
See more information in the <a href="https://github.com/yw7/SlicerUroSeg">extension documentation</a>.
""")
        self.parent.acknowledgementText = _("""
This module uses <a href="https://github.com/yw7/UroSeg">UroSeg</a> and <a href="https://github.com/MIC-DKFZ/nnUNet">nnU-Net</a>.
It is adapted from the <a href="https://github.com/neuropoly/SlicerTotalSpineSeg">SlicerTotalSpineSeg</a> extension.
""")


class UroSegWidget(ScriptedLoadableModuleWidget, VTKObservationMixin):
    def __init__(self, parent=None):
        ScriptedLoadableModuleWidget.__init__(self, parent)
        VTKObservationMixin.__init__(self)
        self.logic = None
        self._parameterNode = None
        self._updatingGUIFromParameterNode = False

        self.installAnimationTimer = qt.QTimer()
        self.installAnimationTimer.setInterval(500)
        self.installAnimationTimer.connect('timeout()', self.onInstallAnimationTimer)
        self.installAnimationCounter = 0

    def setup(self):
        ScriptedLoadableModuleWidget.setup(self)
        uiWidget = slicer.util.loadUI(self.resourcePath('UI/UroSeg.ui'))
        self.layout.addWidget(uiWidget)
        self.ui = slicer.util.childWidgetVariables(uiWidget)
        uiWidget.setMRMLScene(slicer.mrmlScene)

        # Create Install Widget (initially hidden)
        self.installWidget = qt.QWidget()
        self.installLayout = qt.QVBoxLayout(self.installWidget)

        self.installLabel = qt.QLabel("Some required Python packages are missing.")
        self.installLabel.setAlignment(qt.Qt.AlignCenter)
        self.installLabel.wordWrap = True
        self.installLayout.addWidget(self.installLabel)

        self.installButton = qt.QPushButton("Install Dependencies")
        self.installButton.connect('clicked(bool)', self.onInstallButton)
        self.installLayout.addWidget(self.installButton)

        self.installStatusLabel = qt.QLabel("")
        self.installStatusLabel.setAlignment(qt.Qt.AlignCenter)
        self.installLayout.addWidget(self.installStatusLabel)

        # Insert installWidget into the main UI layout before the statusLabel (output box)
        uiLayout = uiWidget.layout()
        statusLabelIndex = uiLayout.indexOf(self.ui.statusLabel)
        if statusLabelIndex != -1:
            uiLayout.insertWidget(statusLabelIndex, self.installWidget)
        else:
            self.layout.addWidget(self.installWidget)

        self.installWidget.hide()

        self.logic = UroSegLogic()
        self.logic.logCallback = self.addLog
        self.logic.processingFinishedCallback = self.onProcessingFinished

        # Setup Icons
        self.eyeIcon = qt.QIcon(":/Icons/VisibleOn.png")
        self.eyeOffIcon = qt.QIcon(":/Icons/VisibleOff.png")
        threeDIcon = qt.QIcon(":/Icons/MakeModel.png")

        for btn in [self.ui.visibleInputButton, self.ui.visibleSegmentationButton]:
            btn.setIcon(self.eyeIcon)
            btn.setText("👁" if self.eyeIcon.isNull() else "")
            btn.setToolTip(_("Show/Hide"))
            btn.setFixedSize(24, 24)

        for btn in [self.ui.show3DInputButton, self.ui.show3DSegmentationButton]:
            btn.setIcon(threeDIcon)
            btn.setText("3D" if threeDIcon.isNull() else "")
            btn.setToolTip(_("Show/Hide 3D"))
            btn.setFixedSize(24, 24)

        for btn in [self.ui.inputVolumeFileButton, self.ui.loadSegmentationFileButton]:
            btn.setIcon(qt.QIcon())
            btn.setText("...")
            btn.setToolTip(_("Load from file"))
            btn.setFixedSize(24, 24)

        tableIcon = qt.QIcon(":/Icons/Medium/SlicerTable.png")
        if not tableIcon.isNull():
            self.ui.showVolumesTableButton.setIcon(tableIcon)
            self.ui.showVolumesTableButton.setText("")
        self.ui.showVolumesTableButton.setToolTip(_("Show the volumes table"))
        self.ui.showVolumesTableButton.setFixedSize(24, 24)

        # Fix Width Issues
        for combo in [self.ui.inputVolumeSelector, self.ui.outputSegmentationSelector, self.ui.outputVolumesTableSelector]:
            combo.setSizePolicy(qt.QSizePolicy.Ignored, qt.QSizePolicy.Fixed)

        self.populateModelComboBox()

        self.addObserver(slicer.mrmlScene, slicer.mrmlScene.StartCloseEvent, self.onSceneStartClose)
        self.addObserver(slicer.mrmlScene, slicer.mrmlScene.EndCloseEvent, self.onSceneEndClose)

        self.ui.inputVolumeSelector.connect("currentNodeChanged(vtkMRMLNode*)", self.updateParameterNodeFromGUI)
        self.ui.outputSegmentationSelector.connect("currentNodeChanged(vtkMRMLNode*)", self.updateParameterNodeFromGUI)
        self.ui.outputVolumesTableSelector.connect("currentNodeChanged(vtkMRMLNode*)", self.updateParameterNodeFromGUI)
        self.ui.modelComboBox.connect("currentIndexChanged(int)", self.updateParameterNodeFromGUI)
        self.ui.deviceComboBox.connect("currentIndexChanged(int)", self.updateParameterNodeFromGUI)

        self.ui.applyTerminologyCheckBox.connect('toggled(bool)', self.onApplyTerminologyToggled)
        self.ui.isoCheckBox.connect('toggled(bool)', self.updateParameterNodeFromGUI)

        self.ui.applyButton.connect('clicked(bool)', self.onApplyButton)
        self.ui.packageInfoUpdateButton.connect('clicked(bool)', self.onPackageInfoUpdate)
        self.ui.packageUpgradeButton.connect('clicked(bool)', self.onPackageUpgrade)

        # Apply terminology when a segmentation is selected
        self.ui.outputSegmentationSelector.connect("currentNodeChanged(vtkMRMLNode*)", self.onOutputNodeChanged)

        self.ui.visibleInputButton.connect('clicked(bool)', lambda b: self.onVisibilityToggled(self.ui.visibleInputButton, self.ui.inputVolumeSelector.currentNode()))
        self.ui.visibleSegmentationButton.connect('clicked(bool)', lambda b: self.onVisibilityToggled(self.ui.visibleSegmentationButton, self.ui.outputSegmentationSelector.currentNode()))

        self.ui.show3DInputButton.connect('clicked(bool)', lambda b: self.on3DToggled(self.ui.inputVolumeSelector.currentNode()))
        self.ui.show3DSegmentationButton.connect('clicked(bool)', lambda b: self.on3DToggled(self.ui.outputSegmentationSelector.currentNode()))

        self.ui.inputVolumeFileButton.connect('clicked(bool)', lambda b: self.onLoadFile(self.ui.inputVolumeSelector))
        self.ui.loadSegmentationFileButton.connect('clicked(bool)', lambda b: self.onLoadFile(self.ui.outputSegmentationSelector))
        self.ui.showVolumesTableButton.connect('clicked(bool)', self.onShowVolumesTable)

        self.initializeParameterNode()
        self.onSelect()

        # Check dependencies immediately if the module is already entered (e.g. on reload)
        if self.parent.isEntered:
            self.checkDependenciesAndToggleUI()

    def cleanup(self):
        self.removeObservers()
        self.installAnimationTimer.stop()

    def enter(self):
        self.initializeParameterNode()
        self.checkDependenciesAndToggleUI()

    def populateModelComboBox(self):
        currentModel = self.ui.modelComboBox.currentText
        wasBlocked = self.ui.modelComboBox.blockSignals(True)
        self.ui.modelComboBox.clear()
        for model in self.logic.availableModels():
            self.ui.modelComboBox.addItem(model)
        index = self.ui.modelComboBox.findText(currentModel) if currentModel else -1
        self.ui.modelComboBox.setCurrentIndex(index if index >= 0 else 0)
        self.ui.modelComboBox.blockSignals(wasBlocked)

    def setMainUIVisible(self, visible):
        for name in ['inputsCollapsibleButton', 'outputsCollapsibleButton']:
            if hasattr(self.ui, name):
                getattr(self.ui, name).setVisible(visible)

    def checkDependenciesAndToggleUI(self):
        try:
            slicer.app.setOverrideCursor(qt.Qt.WaitCursor)
            missingPackages = self.logic.checkDependencies()
            slicer.app.restoreOverrideCursor()
        except Exception as e:
            slicer.app.restoreOverrideCursor()
            import traceback
            traceback.print_exc()
            self.installLabel.setText(f"Error checking dependencies:\n{str(e)}")
            self.setMainUIVisible(False)
            self.installWidget.show()
            return

        if missingPackages:
            self.setMainUIVisible(False)
            self.installWidget.show()
            self.installLabel.setText(f"The following packages are missing:\n{', '.join(missingPackages)}\n\nPlease install them to use this module.")
            self.installButton.show()
        else:
            self.installWidget.hide()
            self.setMainUIVisible(True)
            self.populateModelComboBox()
            self.updateGUIFromParameterNode()

    def onInstallButton(self):
        missingPackages = self.logic.checkDependencies()
        if not missingPackages:
            self.checkDependenciesAndToggleUI()
            return

        self.installButton.enabled = False
        self.installStatusLabel.setText("Installing packages")
        self.installAnimationCounter = 0
        self.installAnimationTimer.start()
        slicer.app.processEvents()

        try:
            restartNeeded = self.logic.installPackages(missingPackages)
            self.installAnimationTimer.stop()
            self.installStatusLabel.setText("Installation complete.")

            if restartNeeded:
                if slicer.util.confirmOkCancelDisplay("Extensions installed. Slicer needs to be restarted. Restart now?"):
                    slicer.util.restart()
                self.installButton.enabled = True
                return

            import importlib
            importlib.invalidate_caches()

            stillMissing = self.logic.checkDependencies(force=True)
            if stillMissing:
                if slicer.util.confirmOkCancelDisplay(f"Installation completed, but the following packages are not yet loaded: {', '.join(stillMissing)}.\n\nA restart is required to complete the setup. Restart now?"):
                    slicer.util.restart()
                else:
                    self.checkDependenciesAndToggleUI()
            else:
                self.checkDependenciesAndToggleUI()

            self.installButton.enabled = True

        except Exception as e:
            self.installAnimationTimer.stop()
            self.installStatusLabel.setText(f"Installation failed: {str(e)}")
            self.installButton.enabled = True
            import traceback
            traceback.print_exc()

    def exit(self):
        if self._parameterNode:
            self.removeObserver(self._parameterNode, vtk.vtkCommand.ModifiedEvent, self.updateGUIFromParameterNode)

    def onSceneStartClose(self, caller, event):
        self.setParameterNode(None)
        # Explicitly clear selectors to prevent Subject Hierarchy warnings during close
        for selector in [self.ui.inputVolumeSelector, self.ui.outputSegmentationSelector, self.ui.outputVolumesTableSelector]:
            selector.setCurrentNode(None)

    def onSceneEndClose(self, caller, event):
        if self.parent.isEntered:
            self.initializeParameterNode()

    def initializeParameterNode(self):
        self.setParameterNode(self.logic.getParameterNode())
        if not self._parameterNode.GetNodeReference("InputVolume"):
            firstVolumeNode = slicer.mrmlScene.GetFirstNodeByClass("vtkMRMLScalarVolumeNode")
            if firstVolumeNode:
                self._parameterNode.SetNodeReferenceID("InputVolume", firstVolumeNode.GetID())

    def setParameterNode(self, inputParameterNode):
        if inputParameterNode:
            self.logic.setDefaultParameters(inputParameterNode)
        if self._parameterNode is not None:
            self.removeObserver(self._parameterNode, vtk.vtkCommand.ModifiedEvent, self.updateGUIFromParameterNode)
        self._parameterNode = inputParameterNode
        if self._parameterNode is not None:
            self.addObserver(self._parameterNode, vtk.vtkCommand.ModifiedEvent, self.updateGUIFromParameterNode)
        self.updateGUIFromParameterNode()

    def updateGUIFromParameterNode(self, caller=None, event=None):
        if self._parameterNode is None or self._updatingGUIFromParameterNode:
            return
        self._updatingGUIFromParameterNode = True

        self.ui.inputVolumeSelector.setCurrentNode(self._parameterNode.GetNodeReference("InputVolume"))
        self.ui.outputSegmentationSelector.setCurrentNode(self._parameterNode.GetNodeReference("OutputSegmentation"))
        self.ui.outputVolumesTableSelector.setCurrentNode(self._parameterNode.GetNodeReference("OutputVolumesTable"))

        modelIndex = self.ui.modelComboBox.findText(self._parameterNode.GetParameter("Model"))
        if modelIndex >= 0:
            self.ui.modelComboBox.setCurrentIndex(modelIndex)
        deviceIndex = self.ui.deviceComboBox.findText(self._parameterNode.GetParameter("Device"))
        if deviceIndex >= 0:
            self.ui.deviceComboBox.setCurrentIndex(deviceIndex)

        self.ui.applyTerminologyCheckBox.checked = self._parameterNode.GetParameter("UseStandardSegmentNames") == "true"
        self.ui.isoCheckBox.checked = self._parameterNode.GetParameter("Iso") == "true"

        self.updateAllButtonsState()
        self.onSelect()
        self._updatingGUIFromParameterNode = False

    def updateParameterNodeFromGUI(self, caller=None, event=None):
        if self._parameterNode is None or self._updatingGUIFromParameterNode:
            return

        wasModified = self._parameterNode.StartModify()

        self._parameterNode.SetNodeReferenceID("InputVolume", self.ui.inputVolumeSelector.currentNodeID)
        self._parameterNode.SetNodeReferenceID("OutputSegmentation", self.ui.outputSegmentationSelector.currentNodeID)
        self._parameterNode.SetNodeReferenceID("OutputVolumesTable", self.ui.outputVolumesTableSelector.currentNodeID)

        if self.ui.modelComboBox.currentText:
            self._parameterNode.SetParameter("Model", self.ui.modelComboBox.currentText)
        self._parameterNode.SetParameter("Device", self.ui.deviceComboBox.currentText)
        self._parameterNode.SetParameter("UseStandardSegmentNames", "true" if self.ui.applyTerminologyCheckBox.checked else "false")
        self._parameterNode.SetParameter("Iso", "true" if self.ui.isoCheckBox.checked else "false")

        self._parameterNode.EndModify(wasModified)

    def onSelect(self):
        self.ui.applyButton.enabled = self.ui.inputVolumeSelector.currentNode() is not None and bool(self.ui.modelComboBox.currentText)

    def onLoadFile(self, selector):
        file_path = qt.QFileDialog.getOpenFileName(
            self.parent.parent(),
            _("Load File"),
            "",
            _("Medical Images (*.nii.gz *.nii *.nrrd *.seg.nrrd *.mha *.mhd);;All Files (*)")
        )
        if not file_path:
            return

        if selector == self.ui.outputSegmentationSelector:
            # Load as labelmap, convert to segmentation
            labelNode = slicer.util.loadLabelVolume(file_path, {"show": False})
            if labelNode:
                segNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentationNode")
                name = os.path.basename(file_path)
                for ext in (".seg.nrrd", ".nii.gz", ".nii", ".nrrd", ".mha", ".mhd"):
                    if name.lower().endswith(ext):
                        name = name[:-len(ext)]
                        break
                segNode.SetName(name)
                slicer.modules.segmentations.logic().ImportLabelmapToSegmentationNode(labelNode, segNode)
                slicer.mrmlScene.RemoveNode(labelNode)

                if self.ui.applyTerminologyCheckBox.checked:
                    self.logic.applyUroSegTerminology(segNode, self.ui.modelComboBox.currentText)

                segNode.CreateDefaultDisplayNodes()
                slicer.app.processEvents()
                selector.setCurrentNodeID(segNode.GetID())
        else:
            # Input volume: load as background
            volNode = slicer.util.loadVolume(file_path, {"show": True})
            if volNode:
                selector.setCurrentNode(volNode)

        slicer.app.processEvents()
        self.updateAllButtonsState()

    def onInstallAnimationTimer(self):
        self.installAnimationCounter = (self.installAnimationCounter + 1) % 4
        dots = "." * self.installAnimationCounter
        text = f"Installing packages{dots}"
        if self.installWidget.isVisible():
            self.installStatusLabel.setText(text)
        else:
            self.ui.statusLabel.plainText = text

    def onApplyButton(self):
        self.ui.statusLabel.plainText = ''

        if not self.ui.outputSegmentationSelector.currentNode():
            self.ui.outputSegmentationSelector.addNode()

        # Check dependencies (failsafe)
        try:
            slicer.app.setOverrideCursor(qt.Qt.WaitCursor)
            missingPackages = self.logic.checkDependencies()
            slicer.app.restoreOverrideCursor()
        except Exception as e:
            slicer.app.restoreOverrideCursor()
            import traceback
            traceback.print_exc()
            self.ui.statusLabel.plainText = f"Failed to check dependencies:\n{str(e)}"
            return

        if missingPackages:
            displayPackages = [p for p in missingPackages if p not in ["PyTorch", "NNUNet"]]
            if displayPackages:
                if not slicer.util.confirmOkCancelDisplay(f"The following packages are missing and will be installed:\n{', '.join(displayPackages)}\n\nClick OK to install."):
                    self.ui.statusLabel.plainText = "Installation cancelled by user."
                    return

            self.ui.statusLabel.plainText = "Installing packages"
            self.installAnimationCounter = 0
            self.installAnimationTimer.start()
            slicer.app.processEvents()

            try:
                restartNeeded = self.logic.installPackages(missingPackages)
                self.installAnimationTimer.stop()
                self.ui.statusLabel.plainText = "Installation complete."

                if restartNeeded:
                    if slicer.util.confirmOkCancelDisplay("Extensions installed. Slicer needs to be restarted. Restart now?"):
                        slicer.util.restart()
                    return
            except Exception as e:
                self.installAnimationTimer.stop()
                self.ui.statusLabel.plainText = f"Installation failed: {str(e)}"
                import traceback
                traceback.print_exc()
                return

        model = self.ui.modelComboBox.currentText

        # The first segmentation with a model downloads its weights (UroSeg does the download), so ask once per model
        settings = slicer.app.userSettings()
        modelDownloadConfirmedKey = f"UroSeg/ModelDownloadConfirmed/{model}"
        if settings.value(modelDownloadConfirmedKey) != "true":
            if not slicer.util.confirmOkCancelDisplay(
                _("The first segmentation with the '{model}' model downloads its weights if they are not already installed (stored in the 'uroseg' folder of your home directory, or in UROSEG_DATA if set), which may take several minutes. Click OK to proceed.").format(model=model),
                _("Confirm model download")):
                self.ui.statusLabel.plainText = _("Model download cancelled.")
                return
            settings.setValue(modelDownloadConfirmedKey, "true")

        self.ui.applyButton.enabled = False
        self.ui.statusLabel.plainText = "Processing started..."
        slicer.app.processEvents()

        try:
            self.logic.process(
                inputVolume=self.ui.inputVolumeSelector.currentNode(),
                outputSegmentation=self.ui.outputSegmentationSelector.currentNode(),
                outputVolumesTable=self.ui.outputVolumesTableSelector.currentNode(),
                model=model,
                device=self.ui.deviceComboBox.currentText,
                iso=self.ui.isoCheckBox.checked,
                useStandardNames=self.ui.applyTerminologyCheckBox.checked,
                waitForCompletion=False
            )
        except Exception as e:
            self.ui.applyButton.enabled = True
            self.ui.statusLabel.plainText = f"Processing failed: {str(e)}"
            import traceback
            traceback.print_exc()

    def onProcessingFinished(self, success):
        self.ui.applyButton.enabled = True
        if success:
            self.ui.statusLabel.appendPlainText("\n" + _("Processing finished."))
            segmentation = self.ui.outputSegmentationSelector.currentNode()
            if segmentation and segmentation.GetDisplayNode():
                segmentation.GetDisplayNode().SetVisibility(True)
            self.updateAllButtonsState()
        else:
            self.ui.statusLabel.appendPlainText("\n" + _("Processing failed."))

    def onApplyTerminologyToggled(self, checked):
        self.updateParameterNodeFromGUI()
        if checked:
            node = self.ui.outputSegmentationSelector.currentNode()
            if node and node.IsA("vtkMRMLSegmentationNode"):
                self.logic.applyUroSegTerminology(node, self.ui.modelComboBox.currentText)

    def onOutputNodeChanged(self, node):
        if node and self.ui.applyTerminologyCheckBox.checked and node.IsA("vtkMRMLSegmentationNode"):
            self.logic.applyUroSegTerminology(node, self.ui.modelComboBox.currentText)
        self.updateAllButtonsState()

    def onShowVolumesTable(self):
        tableNode = self.ui.outputVolumesTableSelector.currentNode()
        if tableNode:
            self.logic.showTable(tableNode)

    def onVisibilityToggled(self, button, node):
        if not node:
            return
        if node.IsA("vtkMRMLSegmentationNode"):
            displayNode = node.GetDisplayNode()
            if displayNode:
                displayNode.SetVisibility(not displayNode.GetVisibility())
        elif node.IsA("vtkMRMLScalarVolumeNode"):
            layoutManager = slicer.app.layoutManager()
            sliceLogic = layoutManager.sliceWidget("Red").sliceLogic()
            bg = sliceLogic.GetBackgroundLayer().GetVolumeNode()
            if bg == node:
                slicer.util.setSliceViewerLayers(background=None)
            else:
                slicer.util.setSliceViewerLayers(background=node)
        self.updateAllButtonsState()

    def on3DToggled(self, node):
        if not node:
            return
        if node.IsA("vtkMRMLSegmentationNode"):
            displayNode = node.GetDisplayNode()
            if not displayNode:
                node.CreateDefaultDisplayNodes()
                displayNode = node.GetDisplayNode()
            if displayNode.GetPreferredDisplayRepresentationName3D() != 'Closed surface':
                displayNode.SetPreferredDisplayRepresentationName3D('Closed surface')
            segmentation = node.GetSegmentation()
            if segmentation.GetNumberOfSegments() > 0:
                if not segmentation.ContainsRepresentation('Closed surface'):
                    node.CreateClosedSurfaceRepresentation()
                    displayNode.SetVisibility3D(True)
                else:
                    displayNode.SetVisibility3D(not displayNode.GetVisibility3D())
        elif node.IsA("vtkMRMLScalarVolumeNode"):
            volRenLogic = slicer.modules.volumerendering.logic()
            displayNode = volRenLogic.GetFirstVolumeRenderingDisplayNode(node)
            if displayNode:
                displayNode.SetVisibility(not displayNode.GetVisibility())
            else:
                displayNode = volRenLogic.CreateDefaultVolumeRenderingNodes(node)
                displayNode.SetVisibility(True)

        self.updateAllButtonsState()

    def updateAllButtonsState(self):
        self.updateButtonWidgets(self.ui.visibleInputButton, self.ui.show3DInputButton, self.ui.inputVolumeSelector.currentNode())
        self.updateButtonWidgets(self.ui.visibleSegmentationButton, self.ui.show3DSegmentationButton, self.ui.outputSegmentationSelector.currentNode())

    def updateButtonWidgets(self, eyeBtn, threeDBtn, node):
        if not node:
            eyeBtn.setChecked(False)
            eyeBtn.setIcon(self.eyeOffIcon)
            threeDBtn.setChecked(False)
            return

        isVisible = False
        if node.IsA("vtkMRMLSegmentationNode"):
            dn = node.GetDisplayNode()
            if dn:
                isVisible = dn.GetVisibility()
        elif node.IsA("vtkMRMLScalarVolumeNode"):
            layoutManager = slicer.app.layoutManager()
            if layoutManager:
                sliceLogic = layoutManager.sliceWidget("Red").sliceLogic()
                isVisible = (sliceLogic.GetBackgroundLayer().GetVolumeNode() == node)

        eyeBtn.setChecked(isVisible)
        icon = self.eyeIcon if isVisible else self.eyeOffIcon
        if not icon.isNull():
            eyeBtn.setIcon(icon)
            eyeBtn.setText("")
        else:
            eyeBtn.setText("👁" if isVisible else "○")

        is3DVisible = False
        if node.IsA("vtkMRMLSegmentationNode"):
            dn = node.GetDisplayNode()
            if dn:
                is3DVisible = dn.GetVisibility3D()
        elif node.IsA("vtkMRMLScalarVolumeNode"):
            volRenLogic = slicer.modules.volumerendering.logic()
            dn = volRenLogic.GetFirstVolumeRenderingDisplayNode(node)
            if dn:
                is3DVisible = dn.GetVisibility()

        threeDBtn.setChecked(is3DVisible)

    def onPackageInfoUpdate(self):
        self.ui.packageInfoTextBrowser.plainText = ''
        with slicer.util.tryWithErrorDisplay(_("Failed to get UroSeg package version information"), waitCursor=True):
            self.ui.packageInfoTextBrowser.plainText = self.logic.installedUroSegPythonPackageInfo().rstrip()

    def onPackageUpgrade(self):
        with slicer.util.tryWithErrorDisplay(_("Failed to upgrade UroSeg"), waitCursor=True):
            self.logic.installUroSegPackage(force=True)
        self.onPackageInfoUpdate()
        if not slicer.util.confirmOkCancelDisplay(_("This UroSeg update requires a 3D Slicer restart. Press OK to restart.")):
            raise ValueError(_("Restart was cancelled."))
        else:
            slicer.util.restart()

    def addLog(self, text, replaceLast=False):
        if replaceLast:
            cursor = self.ui.statusLabel.textCursor()
            cursor.movePosition(qt.QTextCursor.End)
            cursor.select(qt.QTextCursor.BlockUnderCursor)
            cursor.removeSelectedText()
        self.ui.statusLabel.appendPlainText(text)
        slicer.app.processEvents()


class InstallError(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message

    def __str__(self):
        return self.message


class UroSegLogic(ScriptedLoadableModuleLogic):
    # UroSeg is not published on PyPI; it is installed from a pinned GitHub snapshot.
    # The package version comes from setuptools-scm, which cannot read it from an archive, so it is set explicitly.
    uroSegCommit = "617a2603da3620df804849ddb3d38df4db7c0563"
    uroSegVersion = "0.0.0+g617a260"

    def __init__(self):
        ScriptedLoadableModuleLogic.__init__(self)
        self.logCallback = None
        self.clearOutputFolder = True
        self.uroSegPythonPackageDownloadUrl = f"https://github.com/yw7/UroSeg/archive/{self.uroSegCommit}.zip"
        self.processRunner = None
        self.processOutputBuffer = ""
        self.progressLineShown = False
        self.processingFinishedCallback = None

    def log(self, text, replaceLast=False):
        if not replaceLast:
            logging.info(text)
        if self.logCallback:
            if replaceLast:
                self.logCallback(text, replaceLast=True)
            else:
                self.logCallback(text)

    def setDefaultParameters(self, parameterNode):
        if not parameterNode.GetParameter("UseStandardSegmentNames"):
            parameterNode.SetParameter("UseStandardSegmentNames", "true")
        if not parameterNode.GetParameter("Model"):
            parameterNode.SetParameter("Model", "prostate")
        if not parameterNode.GetParameter("Device"):
            parameterNode.SetParameter("Device", "auto")

    def runnerScriptPath(self):
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "Resources", "Scripts", "uroseg_runner.py")

    def availableModels(self):
        try:
            from uroseg.pipelines import list_pipelines
            models = [m for m in list_pipelines() if m not in HIDDEN_MODELS]
            if models:
                return models
        except Exception:
            pass
        return list(DEFAULT_MODELS)

    def modelLabels(self, model):
        try:
            from uroseg.models import get_model
            return dict(get_model(model).labels)
        except Exception:
            return dict(DEFAULT_LABELS.get(model, {}))

    def installedUroSegPythonPackageDownloadUrl(self):
        import importlib.metadata
        import json
        try:
            metadataPath = [p for p in importlib.metadata.files('uroseg') if 'direct_url.json' in str(p)][0]
            with open(metadataPath.locate()) as json_file:
                data = json.load(json_file)
            return data['url']
        except Exception:
            return None

    def installedUroSegPythonPackageInfo(self):
        import shutil
        import subprocess
        versionInfo = subprocess.check_output([shutil.which('PythonSlicer'), "-m", "pip", "show", "uroseg"]).decode()
        downloadUrl = self.installedUroSegPythonPackageDownloadUrl()
        if downloadUrl:
            versionInfo += "Download URL: " + downloadUrl
        return versionInfo

    def checkDependencies(self, force=False):
        import importlib.util
        importlib.invalidate_caches()
        from packaging.requirements import Requirement

        settings = slicer.app.userSettings()
        settingsKey = "UroSeg/DependencyCheckPassed"
        # User settings survive a Slicer reinstall, so the cached result is only trusted if the package is still present
        if not force and settings.value(settingsKey) == "true" and importlib.util.find_spec("uroseg"):
            return []

        missingPackages = []
        em = slicer.app.extensionsManagerModel()

        # 1. Extensions
        if not em.isExtensionInstalled("PyTorch"):
            missingPackages.append("PyTorch")
        else:
            try:
                import PyTorchUtils
                torchLogic = PyTorchUtils.PyTorchUtilsLogic()
                if not torchLogic.torchInstalled():
                    missingPackages.append("PyTorch")
            except ImportError:
                missingPackages.append("PyTorch")

        if not em.isExtensionInstalled("NNUNet"):
            missingPackages.append("NNUNet")
        else:
            try:
                import SlicerNNUNetLib
                nnunetlogic = SlicerNNUNetLib.InstallLogic(doAskConfirmation=False)
                if not nnunetlogic.isPackageInstalled(Requirement("nnunetv2")):
                    missingPackages.append("nnunetv2")
            except ImportError:
                missingPackages.append("NNUNet")

        # 2. Python packages (import name -> pip name)
        for importName, pipName in [("nibabel", "nibabel"), ("scipy", "scipy"), ("PIL", "pillow"), ("pydicom", "pydicom"), ("tqdm", "tqdm")]:
            if importlib.util.find_spec(importName) is None:
                missingPackages.append(pipName)

        if importlib.util.find_spec("uroseg") is None:
            missingPackages.append("uroseg")

        settings.setValue(settingsKey, "false" if missingPackages else "true")

        return list(dict.fromkeys(missingPackages))

    def installUroSegPackage(self, force=False):
        """Install the uroseg package without its dependencies.

        Dependencies are installed separately so that pip does not replace packages that Slicer manages
        (PyTorch, nnunetv2, SimpleITK, numpy) and does not need git for the training-only AugLab dependency.
        """
        import shutil
        import subprocess
        pythonSlicerExecutablePath = shutil.which('PythonSlicer')
        if not pythonSlicerExecutablePath:
            raise RuntimeError("Python was not found")
        cmd = [pythonSlicerExecutablePath, "-m", "pip", "install", "--no-deps"]
        if force:
            cmd += ["--force-reinstall"]
        cmd.append(self.uroSegPythonPackageDownloadUrl)
        env = slicer.util.startupEnvironment()
        env["SETUPTOOLS_SCM_PRETEND_VERSION_FOR_UROSEG"] = self.uroSegVersion
        self.log(_("Installing UroSeg from {url}").format(url=self.uroSegPythonPackageDownloadUrl))
        proc = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in proc.stdout.splitlines():
            self.log(line)
        if proc.returncode != 0:
            raise InstallError(_("Failed to install UroSeg (pip exit code {code}). See the log for details.").format(code=proc.returncode))

    def installPackages(self, packages):
        em = slicer.app.extensionsManagerModel()

        restartNeeded = False

        # Extensions
        if "PyTorch" in packages:
            if not em.isExtensionInstalled("PyTorch"):
                em.installExtensionFromServer("PyTorch")
                restartNeeded = True
            else:
                try:
                    import PyTorchUtils
                    torchLogic = PyTorchUtils.PyTorchUtilsLogic()
                    if not torchLogic.torchInstalled():
                        torchLogic.installTorch(askConfirmation=False)
                except ImportError:
                    restartNeeded = True

        if "NNUNet" in packages:
            if not em.isExtensionInstalled("NNUNet"):
                em.installExtensionFromServer("NNUNet")
                restartNeeded = True
            else:
                try:
                    import SlicerNNUNetLib
                except ImportError:
                    restartNeeded = True

        if restartNeeded:
            return True

        if "nnunetv2" in packages:
            # Install nnunetv2 through the NNUNet extension, so that pip does not install or replace
            # PyTorch and other packages that Slicer manages (SimpleITK, requests)
            import sys
            import SlicerNNUNetLib
            nnunetLogic = SlicerNNUNetLib.InstallLogic(doAskConfirmation=False)
            nnunetLogic.progressInfo.connect(self.log)
            # macOS with Rosetta2 requires nnunetv2 2.7.0 or higher, see https://github.com/MIC-DKFZ/nnUNet/issues/2742
            nnunetRequirement = "nnunetv2>=2.7.0" if sys.platform == "darwin" else "nnunetv2"
            if not nnunetLogic.setupPythonRequirements(nnunetRequirement):
                raise RuntimeError(_("Failed to install nnunetv2. See the log for details."))
            if nnunetLogic.needsRestart:
                return True

        # Plain Python packages
        pipPackages = [p for p in ["nibabel", "scipy", "pillow", "pydicom", "tqdm"] if p in packages]
        if pipPackages:
            slicer.util.pip_install(pipPackages)

        if "uroseg" in packages:
            self.installUroSegPackage()

        return False

    def logProcessOutput(self, proc):
        from subprocess import CalledProcessError
        while True:
            try:
                line = proc.stdout.readline()
                if not line:
                    break
                self.log(line.rstrip())
            except UnicodeDecodeError:
                pass
        proc.wait()
        if proc.returncode != 0:
            raise CalledProcessError(proc.returncode, proc.args, output=proc.stdout, stderr=proc.stderr)

    def resolveDevice(self, device):
        if device and device != "auto":
            return device
        import sys
        # UroSeg falls back to CPU if the requested GPU is not available
        return "mps" if sys.platform == "darwin" else "cuda"

    def process(self, inputVolume, outputSegmentation, outputVolumesTable=None, model="prostate", device="auto", iso=False, useStandardNames=True, waitForCompletion=False):
        if not inputVolume:
            raise ValueError("Input volume is invalid")
        if not outputSegmentation:
            raise ValueError("Output segmentation is invalid")

        import time
        startTime = time.time()

        import shutil
        tempFolder = slicer.util.tempDirectory()
        inputFile = os.path.join(tempFolder, "input.nii")
        outputFolder = os.path.join(tempFolder, "output")
        os.makedirs(outputFolder, exist_ok=True)

        self.log(_("Writing input file to {input_file}").format(input_file=inputFile))
        slicer.util.saveNode(inputVolume, inputFile)

        pythonSlicerExecutablePath = shutil.which('PythonSlicer')
        if not pythonSlicerExecutablePath:
            raise RuntimeError("Python was not found")

        cmd = [pythonSlicerExecutablePath, self.runnerScriptPath(), model, inputFile, outputFolder,
               "--no-preview", "--overwrite", "--device", self.resolveDevice(device)]
        if iso:
            cmd.append("--iso")

        self.log(_('Running UroSeg AI ({model})...').format(model=model))
        self.log(f"Command: {cmd}")

        finishedArgs = (model, outputSegmentation, outputVolumesTable, useStandardNames, tempFolder, startTime, outputFolder)

        if waitForCompletion:
            proc = slicer.util.launchConsoleProcess(cmd)
            self.logProcessOutput(proc)
            self.onProcessFinished(0, *finishedArgs)
        else:
            self.processRunner = qt.QProcess()
            env = qt.QProcessEnvironment.systemEnvironment()
            startupEnv = slicer.util.startupEnvironment()
            for key, value in startupEnv.items():
                env.insert(key, value)
            env.insert("PYTHONUNBUFFERED", "1")
            self.processRunner.setProcessEnvironment(env)
            self.processRunner.setProcessChannelMode(qt.QProcess.MergedChannels)
            self.processOutputBuffer = ""
            self.progressLineShown = False

            self.processRunner.connect('readyReadStandardOutput()', self.onProcessOutput)
            self.processRunner.connect('finished(int, QProcess::ExitStatus)', lambda exitCode, exitStatus: self.onProcessFinished(exitCode, *finishedArgs))

            self.processRunner.start(cmd[0], cmd[1:])

    def onProcessOutput(self):
        if not self.processRunner:
            return
        # Progress bars (tqdm) redraw the current line using '\r'; show them in place instead of appending
        self.processOutputBuffer += self.processRunner.readAllStandardOutput().data().decode('utf-8', errors='replace')
        # Remove terminal control sequences (e.g. cursor movement used by nested progress bars)
        self.processOutputBuffer = re.sub(r'\x1b\[[0-9;?]*[A-Za-z]', '', self.processOutputBuffer)
        parts = re.split(r'(\r\n|\n|\r)', self.processOutputBuffer)
        self.processOutputBuffer = parts.pop()
        for line, terminator in zip(parts[::2], parts[1::2]):
            self.logProcessLine(line, terminator == '\r')

    def logProcessLine(self, line, isProgress):
        if line.strip():
            self.log(line.rstrip(), replaceLast=self.progressLineShown)
        self.progressLineShown = isProgress and (bool(line.strip()) or self.progressLineShown)

    def onProcessFinished(self, exitCode, model, outputSegmentation, outputVolumesTable, useStandardNames, tempFolder, startTime, outputFolder):
        import time
        self.onProcessOutput()
        if self.processOutputBuffer.strip():
            self.logProcessLine(self.processOutputBuffer, False)
            self.processOutputBuffer = ""
        if exitCode != 0:
            self.log("Process failed with exit code " + str(exitCode))
            if self.processingFinishedCallback:
                self.processingFinishedCallback(False)
            return

        self.log(_('Importing results...'))

        self.importSegmentation(outputSegmentation, os.path.join(outputFolder, "seg"), model, applyTerm=useStandardNames)

        volumesCsv = os.path.join(outputFolder, f"{model}_volumes.csv")
        volumes = self.readVolumes(volumesCsv)
        for name, mm3 in volumes:
            self.log(f"  {name}: {mm3 / 1000.0:.2f} mL")
        if outputVolumesTable is not None:
            self.updateVolumesTable(outputVolumesTable, volumes)

        if self.clearOutputFolder:
            import shutil
            shutil.rmtree(tempFolder, ignore_errors=True)

        stopTime = time.time()
        self.log(_("Processing completed in {time:.2f}s").format(time=stopTime - startTime))

        if self.processingFinishedCallback:
            self.processingFinishedCallback(True)

    def importSegmentation(self, node, folder, model, applyTerm=False):
        import glob
        if not os.path.exists(folder):
            self.log(f"Folder {folder} not found.")
            return

        files = sorted(glob.glob(os.path.join(folder, "*.nii.gz")) + glob.glob(os.path.join(folder, "*.nii")))
        if not files:
            self.log(f"No segmentation found in {folder}.")
            return

        path = files[0]
        self.log(f"Importing {path} to {node.GetName()}")

        labelNode = slicer.util.loadLabelVolume(path, {"show": False})
        if labelNode:
            node.GetSegmentation().RemoveAllSegments()
            slicer.modules.segmentations.logic().ImportLabelmapToSegmentationNode(labelNode, node)
            slicer.mrmlScene.RemoveNode(labelNode)

            if not node.GetDisplayNode():
                node.CreateDefaultDisplayNodes()

            if applyTerm:
                self.applyUroSegTerminology(node, model)

    def readVolumes(self, csvPath):
        """Return [(structure name, volume in mm3)] from the UroSeg volumes CSV (single row)."""
        if not os.path.exists(csvPath):
            self.log(f"Volumes file {csvPath} not found.")
            return []
        with open(csvPath, newline="") as f:
            rows = list(csv.DictReader(f))
        if not rows:
            return []
        volumes = []
        for name, value in rows[0].items():
            if name == "filename":
                continue
            try:
                volumes.append((name, float(value)))
            except (TypeError, ValueError):
                pass
        return volumes

    def updateVolumesTable(self, tableNode, volumes):
        table = tableNode.GetTable()
        wasModified = tableNode.StartModify()
        tableNode.RemoveAllColumns()
        structureColumn = tableNode.AddColumn(vtk.vtkStringArray())
        structureColumn.SetName("Structure")
        mm3Column = tableNode.AddColumn(vtk.vtkDoubleArray())
        mm3Column.SetName("Volume [mm3]")
        mlColumn = tableNode.AddColumn(vtk.vtkDoubleArray())
        mlColumn.SetName("Volume [mL]")
        table.SetNumberOfRows(len(volumes))
        for row, (name, mm3) in enumerate(volumes):
            table.SetValue(row, 0, vtk.vtkVariant(name))
            table.SetValue(row, 1, vtk.vtkVariant(mm3))
            table.SetValue(row, 2, vtk.vtkVariant(round(mm3 / 1000.0, 3)))
        tableNode.Modified()
        tableNode.EndModify(wasModified)

    def showTable(self, tableNode):
        currentLayout = slicer.app.layoutManager().layout
        layoutWithTable = slicer.modules.tables.logic().GetLayoutWithTable(currentLayout)
        slicer.app.layoutManager().setLayout(layoutWithTable)
        slicer.app.applicationLogic().GetSelectionNode().SetActiveTableID(tableNode.GetID())
        slicer.app.applicationLogic().PropagateTableSelection()

    def getTerminologyMapping(self, model):
        """Label value -> segment name. Region entries (e.g. prostate = [1, 2, 3]) are named after their first label."""
        mapping = {}
        for name, value in self.modelLabels(model).items():
            labelValue = value[0] if isinstance(value, list) else value
            try:
                labelValue = int(labelValue)
            except (TypeError, ValueError):
                continue
            if labelValue != 0:
                mapping[labelValue] = name
        return mapping

    def applyUroSegTerminology(self, node, model):
        segmentation = node.GetSegmentation()
        mapping = self.getTerminologyMapping(model)
        known_names = set(mapping.values())

        for i in range(segmentation.GetNumberOfSegments()):
            segmentId = segmentation.GetNthSegmentID(i)
            segment = segmentation.GetSegment(segmentId)
            segmentName = segment.GetName()

            newName = None
            if segmentName in known_names:
                newName = segmentName
            else:
                labelValue = None
                try:
                    labelValue = int(segmentName)
                except ValueError:
                    numbers = re.findall(r'\d+', segmentName)
                    if numbers:
                        labelValue = int(numbers[-1])
                if labelValue is not None and labelValue in mapping:
                    newName = mapping[labelValue]

            if newName is None:
                continue
            segment.SetName(newName)
            if newName in SEGMENT_COLORS:
                segment.SetColor(*SEGMENT_COLORS[newName])


class UroSegTest(ScriptedLoadableModuleTest):
    def setUp(self):
        slicer.mrmlScene.Clear()

    def runTest(self):
        self.setUp()
        self.test_UroSeg1()

    def test_UroSeg1(self):
        self.delayDisplay("Starting the test")
        logic = UroSegLogic()

        # Terminology mapping (does not require the uroseg package)
        mapping = logic.getTerminologyMapping("prostate")
        self.assertEqual(mapping.get(2), "prostate_tz")
        self.assertEqual(mapping.get(3), "prostate_pz")

        # Volumes table
        tableNode = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLTableNode")
        logic.updateVolumesTable(tableNode, [("prostate", 30000.0), ("prostate_tz", 12000.0)])
        self.assertEqual(tableNode.GetNumberOfRows(), 2)
        self.assertAlmostEqual(float(tableNode.GetCellText(0, 2)), 30.0)

        testLogic = False
        if testLogic:
            import SampleData
            inputVolume = SampleData.downloadSample('CTACardio')
            outputSegmentation = slicer.mrmlScene.AddNewNodeByClass('vtkMRMLSegmentationNode')
            logic.process(inputVolume, outputSegmentation, waitForCompletion=True)
        else:
            logging.warning("test_UroSeg1 logic testing was skipped.")
        self.delayDisplay('Test passed')
