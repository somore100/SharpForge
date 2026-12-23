"""The reorganized window: Single/Batch tabs, an Enhance split button, a
collapsible Cleanup row, one Export menu, a menu bar and a collapsible
activity log. Nothing is removed: existing controls are moved, not rebuilt,
so every feature keeps working exactly as before."""

from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QActionGroup, QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QGridLayout, QHBoxLayout, QLabel, QMenu, QMessageBox,
    QPushButton, QSizePolicy, QStackedWidget, QTabBar, QToolButton, QVBoxLayout,
    QWidget, QWidgetAction,
)

from engine import settings
from engine.runtime import output_root

VERSION = "0.11.0"
PROJECT_URL = "https://github.com/somore100/SharpForge"

STYLE = """
QTabBar::tab { background: #2b3140; padding: 7px 22px; border-radius: 6px;
               margin-right: 4px; font-weight: bold; }
QTabBar::tab:selected { background: #3478f6; color: white; }
QTabBar::tab:hover:!selected { background: #3a4256; }
QToolButton { background: #2b3140; border: none; border-radius: 7px;
              padding: 7px 12px; color: #e8eaf0; font-weight: bold; }
QToolButton:hover { background: #3a4256; }
QToolButton:disabled { background: #252a36; color: #6b7388; }
QToolButton::menu-button { border: none; width: 18px; }
QMenu { background: #20232b; color: #e8eaf0; border: 1px solid #414858; padding: 4px; }
QMenu::item { padding: 6px 22px; border-radius: 4px; }
QMenu::item:selected { background: #3478f6; }
QMenu::item:disabled { color: #6b7388; }
QMenuBar { background: #1a1d24; }
QMenuBar::item:selected { background: #2b3140; }
"""


def _tip(widget, text):
    import textwrap
    widget.setToolTip(textwrap.fill(text, 58))
    flt = getattr(widget.window(), "_help_filter", None)
    if flt is not None:
        widget.setProperty("help_text", text)
        widget.installEventFilter(flt)


def choose_output_folder(window):
    root = output_root()
    picked = QFileDialog.getExistingDirectory(window, "Choose output folder", str(root))
    if picked:
        apply_output_folder(window, picked)


def apply_output_folder(window, folder):
    """Save the choice and point the running app at it."""
    import sys
    settings.set("output_dir", str(folder) if folder else None)
    root = output_root()
    module = sys.modules[type(window).__module__]
    module.OUTPUT = root / "generated"
    module.BATCH_OUTPUT = root / "outputs"
    window.status.setText(f"Output folder: {root}")
    window.log.append(f"Output folder is now {root}")


def _find_labels(window, *texts):
    from PySide6.QtWidgets import QLabel as L
    found = {}
    for label in window.findChildren(L):
        if label.text() in texts and label.text() not in found:
            found[label.text()] = label
    return found


def reorganize(window):
    central = window.centralWidget()
    clayout = central.layout()
    clayout.itemAt(0).widget().hide()   # big title and tagline: the window title has it
    clayout.itemAt(1).widget().hide()
    splitter = clayout.itemAt(2).widget()
    old_left, old_right = splitter.widget(0), splitter.widget(1)
    window.setStyleSheet(window.styleSheet() + STYLE)

    parking = QWidget(central)          # hidden home for superseded buttons
    parking.hide()
    window._parking = parking
    labels = _find_labels(window, "Smooth:", "Decimate:")
    reset_button = next(b for b in old_right.findChildren(QPushButton) if b.text() == "Reset Camera")
    for name in ("enh_single_button", "enh_batch_button", "engine_button",
                 "obj_button", "ply_button", "stl_button", "glb_button", "export_orientation"):
        getattr(window, name).setParent(parking)

    # ------------------------------------------------------------- left
    left = QWidget()
    L = QVBoxLayout(left)
    tabs = QTabBar()
    tabs.addTab("Single")
    tabs.addTab("Batch")
    tabs.setExpanding(False)
    tabs.setDrawBase(False)
    L.addWidget(tabs)

    prompt_stack, action_stack, lower_stack = QStackedWidget(), QStackedWidget(), QStackedWidget()
    page = QWidget(); QVBoxLayout(page).setContentsMargins(0, 0, 0, 0)
    page.layout().addWidget(window.prompt)
    prompt_stack.addWidget(page)
    page = QWidget(); pl = QVBoxLayout(page); pl.setContentsMargins(0, 0, 0, 0)
    window.batch_prompts.setMaximumHeight(150)
    pl.addWidget(window.batch_prompts, 1)
    pl.addWidget(window.batch_count)
    prompt_stack.addWidget(page)
    L.addWidget(prompt_stack)

    # Enhance split button + Quality
    row = QHBoxLayout()
    enhance = QToolButton()
    enhance.setText("Enhance")
    enhance.setPopupMode(QToolButton.MenuButtonPopup)
    menu = QMenu(enhance)
    act_single = menu.addAction("Enhance the prompt", window.enh_single_button.click)
    act_batch = menu.addAction("Enhance the whole batch", window.enh_batch_button.click)
    menu.addSeparator()
    pop = QWidget()
    pv = QVBoxLayout(pop)
    pop.setMinimumWidth(270)
    pv.addWidget(QLabel("Style added to prompts"))
    pv.addWidget(window.enh_style)
    pv.addWidget(QLabel("Rewrite with"))
    pv.addWidget(window.enh_model)
    pv.addWidget(window.enh_status)
    pv.addWidget(window.enh_action)
    widget_action = QWidgetAction(menu)
    widget_action.setDefaultWidget(pop)
    menu.addAction(widget_action)
    enhance.setMenu(menu)
    enhance.clicked.connect(lambda: (window.enh_single_button if tabs.currentIndex() == 0
                                     else window.enh_batch_button).click())
    menu.aboutToShow.connect(lambda: (act_single.setEnabled(window.enh_single_button.isEnabled()),
                                      act_batch.setEnabled(window.enh_batch_button.isEnabled())))
    row.addWidget(enhance, 1)
    row.addWidget(QLabel("Quality"))
    row.addWidget(window.quality_combo, 1)
    L.addLayout(row)
    window.enhance_button = enhance

    page = QWidget(); QVBoxLayout(page).setContentsMargins(0, 0, 0, 0)
    page.layout().addWidget(window.generate_button)
    action_stack.addWidget(page)
    page = QWidget(); hl = QHBoxLayout(page); hl.setContentsMargins(0, 0, 0, 0)
    window.batch_button.setText("Start Batch")
    hl.addWidget(window.batch_button, 1)
    hl.addWidget(window.stop_button, 1)
    action_stack.addWidget(page)
    L.addWidget(action_stack)

    lower_stack.addWidget(QWidget())
    lower_stack.addWidget(window.build_queue_ui())
    L.addWidget(lower_stack, 1)

    def tab_changed(index):
        for stack in (prompt_stack, action_stack, lower_stack):
            stack.setCurrentIndex(index)
            for i in range(stack.count()):  # a hidden page must not set the height
                stack.widget(i).setSizePolicy(
                    QSizePolicy.Preferred,
                    QSizePolicy.Preferred if i == index else QSizePolicy.Ignored)
            stack.updateGeometry()
        settings.set("tab", index)
        enhance.setToolTip("Rewrite the prompt for Shap-E" if index == 0
                           else "Rewrite every prompt line in the batch")
    tabs.currentChanged.connect(tab_changed)
    window.tabs = tabs

    # ------------------------------------------------------------- right
    right = QWidget()
    R = QVBoxLayout(right)
    R.addWidget(window.view, 1)
    toolbar = QHBoxLayout()
    for button in window.mode_buttons.values():
        toolbar.addWidget(button)
    toolbar.addWidget(window.color_button)
    toolbar.addStretch(1)
    toolbar.addWidget(reset_button)
    R.addLayout(toolbar)
    R.addWidget(window.mesh_info)

    cleanup = QHBoxLayout()
    for name in ("clean_button", "show_original_button", "show_cleaned_button", "auto_clean"):
        cleanup.addWidget(getattr(window, name))
    cleanup.addStretch(1)
    opts_toggle = QToolButton()
    opts_toggle.setText("Cleanup options \u25b8")
    opts_toggle.setCheckable(True)
    cleanup.addWidget(opts_toggle)
    R.addLayout(cleanup)
    options = QWidget()
    grid = QGridLayout(options)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.addWidget(window.clean_fragments, 0, 0)
    grid.addWidget(window.clean_fragment_size, 0, 1)
    grid.addWidget(window.clean_holes, 0, 2)
    grid.addWidget(labels["Smooth:"], 1, 0, Qt.AlignRight)
    grid.addWidget(window.clean_smooth, 1, 1)
    grid.addWidget(labels["Decimate:"], 1, 2, Qt.AlignRight)
    grid.addWidget(window.clean_decimate, 1, 3)
    grid.setColumnStretch(4, 1)
    options.hide()

    def toggle_options(on):
        options.setVisible(on)
        opts_toggle.setText("Cleanup options " + ("\u25be" if on else "\u25b8"))
    opts_toggle.toggled.connect(toggle_options)
    R.addWidget(options)
    R.addWidget(window.help_label)
    R.addWidget(window.results)

    export_row = QHBoxLayout()
    export = QToolButton()
    export.setText("Export")
    export.setPopupMode(QToolButton.InstantPopup)
    emenu = QMenu(export)
    eacts = []
    for fmt in ("obj", "ply", "stl", "glb"):
        button = getattr(window, f"{fmt}_button")
        eacts.append((emenu.addAction(f"Export {fmt.upper()}", button.click), button))
    emenu.addSeparator()
    orient = emenu.addMenu("Orientation")
    group = QActionGroup(orient)
    combo = window.export_orientation
    orient_actions = []
    for i in range(combo.count()):
        name = combo.itemText(i).replace("Orientation: ", "")
        action = orient.addAction(name)
        action.setCheckable(True)
        group.addAction(action)
        action.triggered.connect(lambda _=False, idx=i: combo.setCurrentIndex(idx))
        orient_actions.append(action)

    def sync_export():
        for action, button in eacts:
            action.setEnabled(button.isEnabled())
        for i, action in enumerate(orient_actions):
            action.setChecked(i == combo.currentIndex())
    emenu.aboutToShow.connect(sync_export)
    export.setMenu(emenu)
    export_row.addWidget(export)
    export_row.addStretch(1)
    export_row.addWidget(window.folder_button)
    R.addLayout(export_row)
    window.export_button = export

    # swap the panels in
    splitter.insertWidget(0, left)      # insertWidget hands ownership to the splitter
    splitter.insertWidget(1, right)
    for old in (old_left, old_right):
        old.hide()
        old.setParent(None)
        old.deleteLater()
    splitter.setSizes([380, 820])
    window._panels = (left, right)

    # --------------------------------------------- bottom: status + log
    bottom = QWidget()
    B = QVBoxLayout(bottom)
    B.setContentsMargins(0, 0, 0, 0)
    status_row = QHBoxLayout()
    status_row.addWidget(window.status, 1)
    activity = QToolButton()
    activity.setText("Activity log \u25b8")
    activity.setCheckable(True)
    status_row.addWidget(activity)
    B.addLayout(status_row)
    window.log.setFixedHeight(150)
    window.log.hide()
    B.addWidget(window.log)
    clayout.addWidget(bottom)

    def toggle_log(on):
        window.log.setVisible(on)
        activity.setText("Activity log " + ("\u25be" if on else "\u25b8"))
    activity.toggled.connect(toggle_log)
    window.activity_button = activity

    _build_menus(window)

    for widget, text in (
            (enhance, "Rewrites the prompt for Shap-E. The arrow holds the style, the "
                      "rewrite model (Rules = no AI needed) and AI setup."),
            (window.quality_combo, "Draft is fastest, High detail is slowest and finest."),
            (export, "Export the model as OBJ, PLY, STL or GLB, and set its orientation."),
            (opts_toggle, "Show or hide the cleanup settings (fragments, holes, smoothing, decimate)."),
            (activity, "Show or hide the generation log."),
            (tabs, "Single: one model. Batch: many prompts in a queue.")):
        _tip(widget, text)

    # remember a few choices between sessions
    saved_tab = settings.get("tab")          # read before tab_changed() overwrites it
    saved = settings.get("quality")
    if saved and window.quality_combo.findText(saved) >= 0:
        window.quality_combo.setCurrentText(saved)
    window.quality_combo.currentTextChanged.connect(lambda t: settings.set("quality", t))
    style = settings.get("enhance_style")
    if style and window.enh_style.findText(style) >= 0:
        window.enh_style.setCurrentText(style)
    window.enh_style.currentTextChanged.connect(lambda t: settings.set("enhance_style", t))
    tabs.setCurrentIndex(0)
    tab_changed(0)
    if saved_tab in (0, 1):
        tabs.setCurrentIndex(saved_tab)


def _build_menus(window):
    bar = window.menuBar()
    file_menu = bar.addMenu("&File")
    file_menu.addAction("Open output folder", window.folder_button.click)
    file_menu.addSeparator()
    file_menu.addAction("Quit", window.close)

    sett = bar.addMenu("&Settings")
    current = sett.addAction("")
    current.setEnabled(False)
    sett.addAction("Output folder...", lambda: choose_output_folder(window))
    sett.addAction("Use the default output folder", lambda: apply_output_folder(window, None))
    sett.addSeparator()
    sett.addAction("Engine setup...", window.engine_button.click)
    sett.addAction("AI prompt rewriting setup...", window.enh_action.click)
    sett.aboutToShow.connect(lambda: current.setText(f"Saving to: {output_root()}"))

    help_menu = bar.addMenu("&Help")
    help_menu.addAction("Project page", lambda: QDesktopServices.openUrl(QUrl(PROJECT_URL)))
    help_menu.addAction("About SharpForge", lambda: QMessageBox.about(
        window, "About SharpForge",
        f"<b>SharpForge {VERSION}</b><br>Local AI text-to-3D, powered by OpenAI Shap-E.<br>"
        f"MIT license.<br><a href='{PROJECT_URL}'>{PROJECT_URL}</a>"))
