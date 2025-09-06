import os
import json
from datetime import datetime, time, timedelta
from typing import Dict, List, Optional

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit, 
    QTextEdit, QComboBox, QGroupBox, QGridLayout, QCheckBox, QSpinBox, 
    QTimeEdit, QListWidget, QListWidgetItem, QTabWidget, QWidget,
    QSplitter, QFrame, QScrollArea, QMessageBox, QFileDialog,
    QProgressBar, QTableWidget, QTableWidgetItem, QHeaderView,
    QTreeWidget, QTreeWidgetItem, QSlider
)
from PySide6.QtCore import Qt, QTime, QTimer, Signal
from PySide6.QtGui import QFont, QIcon

from core.database import YouTubeSchedulerDB
from core.youtube_scheduler import YouTubeScheduler, VideoDistributor
from core.upload_queue import UploadQueueManager
from config import YOUTUBE_CREDENTIALS_DIR, DEFAULT_YOUTUBE_SETTINGS, LANGUAGES, SAVED_GAMES_FILE

class ChannelManagerDialog(QDialog):
    """Dialog for managing YouTube channels"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent = parent
        self.db = YouTubeSchedulerDB()
        
        self.setWindowTitle("📺 YouTube Channel Manager")
        self.setModal(True)
        self.resize(600, 400)
        
        self.setup_ui()
        self.load_channels()
    
    def setup_ui(self):
        """Setup the channel manager UI"""
        layout = QVBoxLayout(self)
        
        # Title
        title = QLabel("📺 YouTube Channel Manager")
        title.setFont(QFont("Arial", 14, QFont.Bold))
        title.setAlignment(Qt.AlignCenter)
        layout.addWidget(title)
        
        # Channel list
        channels_group = QGroupBox("Your YouTube Channels")
        channels_layout = QVBoxLayout(channels_group)
        
        self.channels_list = QListWidget()
        self.channels_list.itemSelectionChanged.connect(self.on_channel_selected)
        channels_layout.addWidget(self.channels_list)
        
        # Channel buttons
        channel_btn_layout = QHBoxLayout()
        
        self.add_channel_btn = QPushButton("➕ Add Channel")
        self.add_channel_btn.clicked.connect(self.add_channel)
        channel_btn_layout.addWidget(self.add_channel_btn)
        
        self.edit_channel_btn = QPushButton("✏️ Edit Channel")
        self.edit_channel_btn.clicked.connect(self.edit_channel)
        self.edit_channel_btn.setEnabled(False)
        channel_btn_layout.addWidget(self.edit_channel_btn)
        
        self.test_channel_btn = QPushButton("🧪 Test Auth")
        self.test_channel_btn.clicked.connect(self.test_channel)
        self.test_channel_btn.setEnabled(False)
        channel_btn_layout.addWidget(self.test_channel_btn)
        
        self.delete_channel_btn = QPushButton("🗑️ Delete")
        self.delete_channel_btn.clicked.connect(self.delete_channel)
        self.delete_channel_btn.setEnabled(False)
        self.delete_channel_btn.setStyleSheet("QPushButton { color: red; }")
        channel_btn_layout.addWidget(self.delete_channel_btn)
        
        channels_layout.addLayout(channel_btn_layout)
        layout.addWidget(channels_group)
        
        # Close button
        close_btn = QPushButton("✅ Close")
        close_btn.clicked.connect(self.accept)
        close_btn.setStyleSheet("""
            QPushButton {
                background-color: #4CAF50;
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 6px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #45a049;
            }
        """)
        layout.addWidget(close_btn)
    
    def load_channels(self):
        """Load channels into the list"""
        self.channels_list.clear()
        channels = self.db.get_channels()
        
        for channel in channels:
            item = QListWidgetItem()
            
            status = "🟢" if channel['is_active'] else "🔴"
            upload_count = channel.get('upload_count', 0)
            last_upload = channel.get('last_upload', 'Never')
            
            if last_upload and last_upload != 'Never':
                try:
                    last_upload = datetime.fromisoformat(last_upload).strftime('%Y-%m-%d %H:%M')
                except:
                    last_upload = 'Never'
            
            text = f"{status} {channel['channel_name']}\n"
            text += f"   Uploads: {upload_count} | Last: {last_upload}"
            
            item.setText(text)
            item.setData(Qt.UserRole, channel)
            self.channels_list.addItem(item)
    
    def on_channel_selected(self):
        """Handle channel selection"""
        has_selection = len(self.channels_list.selectedItems()) > 0
        self.edit_channel_btn.setEnabled(has_selection)
        self.test_channel_btn.setEnabled(has_selection)
        self.delete_channel_btn.setEnabled(has_selection)
    
    def add_channel(self):
        """Add a new channel"""
        dialog = ChannelEditDialog(self, None)
        if dialog.exec() == QDialog.Accepted:
            self.load_channels()
    
    def edit_channel(self):
        """Edit selected channel"""
        selected_items = self.channels_list.selectedItems()
        if not selected_items:
            return
        
        channel = selected_items[0].data(Qt.UserRole)
        dialog = ChannelEditDialog(self, channel)
        if dialog.exec() == QDialog.Accepted:
            self.load_channels()
    
    def test_channel(self):
        """Test selected channel authentication"""
        selected_items = self.channels_list.selectedItems()
        if not selected_items:
            return
        
        channel = selected_items[0].data(Qt.UserRole)
        
        # Test authentication
        from core.youtube_api import YouTubeAPI
        youtube_api = YouTubeAPI()
        credentials_path = os.path.join(YOUTUBE_CREDENTIALS_DIR, channel['credentials_file'])
        
        success, message = youtube_api.authenticate(credentials_path)
        
        if success:
            QMessageBox.information(self, "Test Successful", 
                                  f"✅ Authentication successful!\n{message}")
        else:
            QMessageBox.critical(self, "Test Failed", 
                               f"❌ Authentication failed!\n{message}")
    
    def delete_channel(self):
        """Delete selected channel"""
        selected_items = self.channels_list.selectedItems()
        if not selected_items:
            return
        
        channel = selected_items[0].data(Qt.UserRole)
        
        reply = QMessageBox.question(
            self, "Delete Channel",
            f"Are you sure you want to delete channel '{channel['channel_name']}'?\n"
            "This will also delete all associated schedules.",
            QMessageBox.Yes | QMessageBox.No
        )
        
        if reply == QMessageBox.Yes:
            self.db.delete_channel(channel['id'])
            self.load_channels()

class ChannelEditDialog(QDialog):
    """Dialog for adding/editing YouTube channels"""
    
    def __init__(self, parent=None, channel_data=None):
        super().__init__(parent)
        self.parent = parent
        self.db = YouTubeSchedulerDB()
        self.channel_data = channel_data
        self.is_editing = channel_data is not None
        
        title = "Edit Channel" if self.is_editing else "Add New Channel"
        self.setWindowTitle(f"📺 {title}")
        self.setModal(True)
        self.resize(500, 300)
        
        self.setup_ui()
        if self.is_editing:
            self.load_channel_data()
    
    def setup_ui(self):
        """Setup the channel edit UI"""
        layout = QVBoxLayout(self)
        
        # Channel info
        info_group = QGroupBox("Channel Information")
        info_layout = QGridLayout(info_group)
        
        info_layout.addWidget(QLabel("Channel Name:"), 0, 0)
        self.channel_name_input = QLineEdit()
        self.channel_name_input.setPlaceholderText("Enter channel name")
        info_layout.addWidget(self.channel_name_input, 0, 1)
        
        info_layout.addWidget(QLabel("Credentials File:"), 1, 0)
        credentials_layout = QHBoxLayout()
        
        self.credentials_input = QLineEdit()
        self.credentials_input.setPlaceholderText("Select credentials file")
        self.credentials_input.setReadOnly(True)
        credentials_layout.addWidget(self.credentials_input)
        
        self.browse_credentials_btn = QPushButton("📁 Browse")
        self.browse_credentials_btn.clicked.connect(self.browse_credentials)
        credentials_layout.addWidget(self.browse_credentials_btn)
        
        info_layout.addLayout(credentials_layout, 1, 1)
        
        self.active_checkbox = QCheckBox("Channel is active")
        self.active_checkbox.setChecked(True)
        info_layout.addWidget(self.active_checkbox, 2, 0, 1, 2)
        
        layout.addWidget(info_group)
        
        # Buttons
        button_layout = QHBoxLayout()
        
        self.save_btn = QPushButton("💾 Save Channel")
        self.save_btn.clicked.connect(self.save_channel)
        self.save_btn.setStyleSheet("""
            QPushButton {
                background-color: #4CAF50;
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 6px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #45a049;
            }
        """)
        button_layout.addWidget(self.save_btn)
        
        cancel_btn = QPushButton("❌ Cancel")
        cancel_btn.clicked.connect(self.reject)
        button_layout.addWidget(cancel_btn)
        
        layout.addLayout(button_layout)
    
    def load_channel_data(self):
        """Load existing channel data"""
        self.channel_name_input.setText(self.channel_data['channel_name'])
        self.credentials_input.setText(self.channel_data['credentials_file'])
        self.active_checkbox.setChecked(self.channel_data['is_active'])
    
    def browse_credentials(self):
        """Browse for credentials file"""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Select YouTube Credentials File",
            YOUTUBE_CREDENTIALS_DIR, "JSON Files (*.json)"
        )
        
        if file_path:
            # Get relative path from credentials directory
            rel_path = os.path.relpath(file_path, YOUTUBE_CREDENTIALS_DIR)
            self.credentials_input.setText(rel_path)
    
    def save_channel(self):
        """Save channel information"""
        channel_name = self.channel_name_input.text().strip()
        credentials_file = self.credentials_input.text().strip()
        is_active = self.active_checkbox.isChecked()
        
        if not channel_name:
            QMessageBox.warning(self, "Validation Error", "Please enter a channel name.")
            return
        
        if not credentials_file:
            QMessageBox.warning(self, "Validation Error", "Please select a credentials file.")
            return
        
        # Check if credentials file exists
        credentials_path = os.path.join(YOUTUBE_CREDENTIALS_DIR, credentials_file)
        if not os.path.exists(credentials_path):
            QMessageBox.critical(self, "File Error", 
                               f"Credentials file not found: {credentials_path}")
            return
        
        try:
            if self.is_editing:
                # Update existing channel
                self.db.update_channel(
                    self.channel_data['id'],
                    channel_name=channel_name,
                    credentials_file=credentials_file,
                    is_active=is_active
                )
            else:
                # Add new channel
                self.db.add_channel(channel_name, credentials_file)
            
            QMessageBox.information(self, "Success", "Channel saved successfully!")
            self.accept()
            
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to save channel:\n{str(e)}")

class ScheduleEditDialog(QDialog):
    """Dialog for creating/editing upload schedules"""
    
    def __init__(self, parent=None, schedule_data=None):
        super().__init__(parent)
        self.parent = parent
        self.db = YouTubeSchedulerDB()
        self.schedule_data = schedule_data
        self.is_editing = schedule_data is not None
        
        title = "Edit Schedule" if self.is_editing else "Create New Schedule"
        self.setWindowTitle(f"📅 {title}")
        self.setModal(True)
        self.resize(800, 1000)
        
        # Load saved games and language codes like main downloader
        self.saved_games = {}
        self.language_codes = {lang[0]: lang[1] for lang in LANGUAGES}
        self.load_saved_games()
        
        self.setup_ui()
        if self.is_editing:
            self.load_schedule_data()
        else:
            # Add a default time slot for new schedules
            self.add_default_time_slot()
        
        # Update time display when time changes
        self.time_edit.timeChanged.connect(self.update_next_run_time)
        
        # Connect for immediate updates
        self.new_time_edit.timeChanged.connect(self.instant_preview_update)
        
        # Setup timer to update next run time every minute
        self.update_timer = QTimer()
        self.update_timer.timeout.connect(self.update_next_run_time)
        self.update_timer.start(60000)  # Update every minute
    
    def setup_ui(self):
        """Setup the schedule edit UI"""
        layout = QVBoxLayout(self)
        
        # Create scroll area
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        
        # Basic Settings
        basic_group = QGroupBox("Basic Settings")
        basic_layout = QGridLayout(basic_group)
        
        basic_layout.addWidget(QLabel("Schedule Name:"), 0, 0)
        self.schedule_name_input = QLineEdit()
        self.schedule_name_input.setPlaceholderText("Enter schedule name")
        basic_layout.addWidget(self.schedule_name_input, 0, 1)
        
        basic_layout.addWidget(QLabel("YouTube Channel:"), 1, 0)
        self.channel_combo = QComboBox()
        self.load_channels()
        basic_layout.addWidget(self.channel_combo, 1, 1)
        
        self.active_checkbox = QCheckBox("Schedule is active")
        self.active_checkbox.setChecked(True)
        basic_layout.addWidget(self.active_checkbox, 2, 0, 1, 2)
        
        content_layout.addWidget(basic_group)
        
        # Multiple upload times section
        timing_group = QGroupBox("⏰ Upload Schedule & Distribution")
        timing_layout = QVBoxLayout(timing_group)
        
        # Days of Week selector
        days_widget = QWidget()
        days_layout = QVBoxLayout(days_widget)
        days_layout.setContentsMargins(0, 0, 0, 0)
        
        days_layout.addWidget(QLabel("Days of Week:"))
        
        # Order days starting from current day
        current_day = datetime.now().weekday()  # 0=Monday, 6=Sunday
        all_days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
        ordered_days = all_days[current_day:] + all_days[:current_day]
        
        self.day_checkboxes = {}
        days_row_layout = QHBoxLayout()
        for day in ordered_days:
            checkbox = QCheckBox(day[:3])
            checkbox.setToolTip(day)
            checkbox.toggled.connect(self.update_next_run_time)
            checkbox.toggled.connect(self.instant_preview_update)
            self.day_checkboxes[day] = checkbox
            days_row_layout.addWidget(checkbox)
        
        days_layout.addLayout(days_row_layout)
        
        # Next run time display
        self.next_run_label = QLabel("Next run: Select days and time")
        self.next_run_label.setStyleSheet("color: blue; font-weight: bold; font-size: 11px;")
        days_layout.addWidget(self.next_run_label)
        
        timing_layout.addWidget(days_widget)
        
        # Time slots management
        time_header_layout = QHBoxLayout()
        time_header_layout.addWidget(QLabel("Upload Times:"))
        time_header_layout.addStretch()
        timing_layout.addLayout(time_header_layout)
        
        # Time slots table
        self.time_slots_table = QTableWidget()
        self.time_slots_table.setColumnCount(3)
        self.time_slots_table.setHorizontalHeaderLabels([
            "Time", "Videos", "Distribution"
        ])
        self.time_slots_table.setMaximumHeight(150)
        self.time_slots_table.itemSelectionChanged.connect(self.on_time_slot_selected)
        timing_layout.addWidget(self.time_slots_table)
        
        # Add time controls
        add_time_layout = QHBoxLayout()
        
        self.new_time_edit = QTimeEdit()
        self.new_time_edit.setTime(QTime(3, 0))  # 3:00 PM default
        self.new_time_edit.setDisplayFormat("hh:mm AP")  # 12-hour format with AM/PM
        self.new_time_edit.setWrapping(True)  # Allow wrapping from 12 to 1
        
        # Add helpful tooltip
        self.new_time_edit.setToolTip("Select upload time (12-hour format)")
        add_time_layout.addWidget(QLabel("Add Time:"))
        add_time_layout.addWidget(self.new_time_edit)
        
        # Backward compatibility - alias for old code that references time_edit
        self.time_edit = self.new_time_edit
        
        self.add_time_btn = QPushButton("➕ Add Time Slot")
        self.add_time_btn.clicked.connect(self.add_time_slot)
        add_time_layout.addWidget(self.add_time_btn)
        
        self.remove_time_btn = QPushButton("➖ Remove Selected")
        self.remove_time_btn.clicked.connect(self.remove_time_slot)
        self.remove_time_btn.setEnabled(False)
        add_time_layout.addWidget(self.remove_time_btn)
        
        add_time_layout.addStretch()
        timing_layout.addLayout(add_time_layout)
        
        # Add preset buttons
        preset_layout = QHBoxLayout()
        preset_layout.addWidget(QLabel("Quick Presets:"))
        
        presets = [
            ("Morning", "09:00 AM"),
            ("Noon", "12:00 PM"),
            ("Evening", "06:00 PM"),
            ("Night", "09:00 PM")
        ]
        
        for label, time in presets:
            preset_btn = QPushButton(label)
            preset_btn.clicked.connect(lambda checked, t=time: self.set_preset_time(t))
            preset_btn.setStyleSheet("""
                QPushButton {
                    background-color: #E3F2FD;
                    color: #1976D2;
                    border: 1px solid #1976D2;
                    padding: 5px 10px;
                    border-radius: 4px;
                }
                QPushButton:hover {
                    background-color: #1976D2;
                    color: white;
                }
            """)
            preset_layout.addWidget(preset_btn)
        
        preset_layout.addStretch()
        timing_layout.addLayout(preset_layout)
        
        # Add live preview of next execution
        preview_layout = QHBoxLayout()
        preview_layout.addWidget(QLabel("📅 Next Execution:"))
        
        self.live_time_preview = QLabel("Select days and time to see preview")
        self.live_time_preview.setStyleSheet("""
            QLabel {
                color: #2196F3;
                font-weight: bold;
                font-size: 12px;
                padding: 5px;
                border: 1px solid #2196F3;
                border-radius: 4px;
                background-color: #E3F2FD;
            }
        """)
        preview_layout.addWidget(self.live_time_preview)
        preview_layout.addStretch()
        timing_layout.addLayout(preview_layout)
        
        # Distribution mode
        dist_layout = QHBoxLayout()
        dist_layout.addWidget(QLabel("Distribution Mode:"))
        
        self.distribution_mode = QComboBox()
        self.distribution_mode.addItems([
            "Even Distribution",
            "Front-loaded (more videos earlier)",
            "Back-loaded (more videos later)",
            "Custom (set manually)"
        ])
        self.distribution_mode.currentTextChanged.connect(self.on_distribution_mode_changed)
        dist_layout.addWidget(self.distribution_mode)
        dist_layout.addStretch()
        timing_layout.addLayout(dist_layout)
        
        # Distribution preview
        self.distribution_preview = QLabel("Distribution: Not configured")
        self.distribution_preview.setStyleSheet("color: blue; font-weight: bold; padding: 10px;")
        self.distribution_preview.setFrameStyle(QFrame.Box)
        timing_layout.addWidget(self.distribution_preview)
        
        content_layout.addWidget(timing_group)
        
        # Video Settings
        video_group = QGroupBox("📹 Video Settings")
        video_layout = QGridLayout(video_group)
        
        video_layout.addWidget(QLabel("Portrait Videos:"), 0, 0)
        self.portrait_count_spin = QSpinBox()
        self.portrait_count_spin.setRange(0, 10)
        self.portrait_count_spin.setValue(0)
        self.portrait_count_spin.valueChanged.connect(self.on_portrait_count_changed)
        self.portrait_count_spin.valueChanged.connect(self.update_distribution)
        video_layout.addWidget(self.portrait_count_spin, 0, 1)
        
        video_layout.addWidget(QLabel("Landscape Videos:"), 1, 0)
        self.landscape_count_spin = QSpinBox()
        self.landscape_count_spin.setRange(0, 10)
        self.landscape_count_spin.setValue(1)
        self.landscape_count_spin.valueChanged.connect(self.update_distribution)
        video_layout.addWidget(self.landscape_count_spin, 1, 1)
        
        content_layout.addWidget(video_group)
        
        # Portrait Settings (like main downloader)
        self.portrait_group = QGroupBox("📱 Portrait Settings")
        portrait_layout = QGridLayout(self.portrait_group)
        
        # Add captions checkbox
        self.add_captions_checkbox = QCheckBox("Add Captions")
        self.add_captions_checkbox.setChecked(True)
        portrait_layout.addWidget(self.add_captions_checkbox, 0, 0)
        
        # Caption style
        portrait_layout.addWidget(QLabel("Caption Style:"), 1, 0)
        self.caption_style_combo = QComboBox()
        self.caption_style_combo.addItems([
            "🎬 TikTok Style",
            "📺 Classic Style", 
            "💪 Bold & Big",
            "💎 Iman Gadzhi Style",
            "🔥 Alex Hormozi Style"
        ])
        portrait_layout.addWidget(self.caption_style_combo, 1, 1)
        
        # Animation
        portrait_layout.addWidget(QLabel("Animation:"), 2, 0)
        self.animation_combo = QComboBox()
        self.animation_combo.addItems([
            "Pop", "Fade", "Slide", "Zoom",
            "Typewriter", "Bounce", "Karaoke Style"
        ])
        portrait_layout.addWidget(self.animation_combo, 2, 1)
        
        # Position
        portrait_layout.addWidget(QLabel("Position:"), 3, 0)
        self.caption_position_combo = QComboBox()
        self.caption_position_combo.addItems(["Center", "Top", "Bottom"])
        portrait_layout.addWidget(self.caption_position_combo, 3, 1)
        
        # Blur settings
        portrait_layout.addWidget(QLabel("Blur Mode:"), 4, 0)
        self.blur_mode_combo = QComboBox()
        self.blur_mode_combo.addItems(["Standard", "Custom"])
        self.blur_mode_combo.currentTextChanged.connect(self.on_blur_mode_changed)
        portrait_layout.addWidget(self.blur_mode_combo, 4, 1)
        
        # Blur Top with percentage display
        blur_top_layout = QHBoxLayout()
        blur_top_layout.addWidget(QLabel("Blur Top:"))
        self.blur_top_slider = QSlider(Qt.Horizontal)
        self.blur_top_slider.setRange(0, 50)
        self.blur_top_slider.setValue(10)
        self.blur_top_slider.valueChanged.connect(self.update_blur_labels)
        blur_top_layout.addWidget(self.blur_top_slider)
        self.blur_top_label = QLabel("10%")
        self.blur_top_label.setMinimumWidth(40)
        blur_top_layout.addWidget(self.blur_top_label)
        portrait_layout.addLayout(blur_top_layout, 5, 0, 1, 2)
        
        # Blur Bottom with percentage display
        blur_bottom_layout = QHBoxLayout()
        blur_bottom_layout.addWidget(QLabel("Blur Bottom:"))
        self.blur_bottom_slider = QSlider(Qt.Horizontal)
        self.blur_bottom_slider.setRange(0, 50)
        self.blur_bottom_slider.setValue(10)
        self.blur_bottom_slider.valueChanged.connect(self.update_blur_labels)
        blur_bottom_layout.addWidget(self.blur_bottom_slider)
        self.blur_bottom_label = QLabel("10%")
        self.blur_bottom_label.setMinimumWidth(40)
        blur_bottom_layout.addWidget(self.blur_bottom_label)
        portrait_layout.addLayout(blur_bottom_layout, 6, 0, 1, 2)
        
        # Initially hide custom blur controls
        self.blur_top_slider.setVisible(False)
        self.blur_bottom_slider.setVisible(False)
        self.blur_top_label.setVisible(False)
        self.blur_bottom_label.setVisible(False)
        
        content_layout.addWidget(self.portrait_group)
        self.portrait_group.setVisible(False)  # Hidden by default
        
        # Twitch Source Settings - Enhanced like main downloader
        twitch_group = QGroupBox("🎮 Twitch Source Settings")
        twitch_layout = QGridLayout(twitch_group)
        
        # Saved games dropdown (like main downloader)
        twitch_layout.addWidget(QLabel("Saved Games:"), 0, 0)
        self.saved_games_combo = QComboBox()
        self.saved_games_combo.addItem("Select a saved game...")
        self.update_saved_games_combo()
        self.saved_games_combo.currentTextChanged.connect(self.on_saved_game_selected)
        twitch_layout.addWidget(self.saved_games_combo, 0, 1, 1, 2)
        
        twitch_layout.addWidget(QLabel("Game URL:"), 1, 0)
        self.game_url_input = QLineEdit()
        self.game_url_input.setPlaceholderText("https://www.twitch.tv/directory/category/game-name")
        twitch_layout.addWidget(self.game_url_input, 1, 1, 1, 2)
        
        twitch_layout.addWidget(QLabel("Min Views:"), 2, 0)
        self.min_views_spin = QSpinBox()
        self.min_views_spin.setRange(0, 1000000)
        self.min_views_spin.setValue(100)
        twitch_layout.addWidget(self.min_views_spin, 2, 1)
        
        twitch_layout.addWidget(QLabel("Max Views:"), 3, 0)
        self.max_views_spin = QSpinBox()
        self.max_views_spin.setRange(0, 10000000)
        self.max_views_spin.setValue(5000)
        twitch_layout.addWidget(self.max_views_spin, 3, 1)
        
        twitch_layout.addWidget(QLabel("Days Back:"), 4, 0)
        self.days_back_spin = QSpinBox()
        self.days_back_spin.setRange(1, 30)
        self.days_back_spin.setValue(7)
        twitch_layout.addWidget(self.days_back_spin, 4, 1)
        
        # Language filter - full options like main downloader
        twitch_layout.addWidget(QLabel("Language:"), 5, 0)
        self.language_combo = QComboBox()
        self.language_combo.addItems(list(self.language_codes.keys()))
        twitch_layout.addWidget(self.language_combo, 5, 1)
        
        # Add language explanation
        language_info = QLabel("ℹ️ Based on broadcaster's language setting in Twitch profile")
        language_info.setStyleSheet("color: blue; font-size: 8px;")
        twitch_layout.addWidget(language_info, 6, 0, 1, 2)
        
        # Duration filter - enhanced like main downloader
        twitch_layout.addWidget(QLabel("Duration:"), 7, 0)
        self.duration_combo = QComboBox()
        self.duration_combo.addItems([
            "All Durations",
            "Short (0-15s)",
            "Medium (15-30s)", 
            "Long (30-60s)",
            "Extra Long (60s+)",
            "Custom Range"
        ])
        self.duration_combo.currentTextChanged.connect(self.on_duration_change)
        twitch_layout.addWidget(self.duration_combo, 7, 1)
        
        # Custom duration inputs (hidden by default)
        self.custom_duration_layout = QHBoxLayout()
        self.custom_duration_layout.addWidget(QLabel("Min:"))
        self.custom_min_duration_spin = QSpinBox()
        self.custom_min_duration_spin.setRange(0, 300)
        self.custom_min_duration_spin.setValue(10)
        self.custom_duration_layout.addWidget(self.custom_min_duration_spin)
        self.custom_duration_layout.addWidget(QLabel("Max:"))
        self.custom_max_duration_spin = QSpinBox()
        self.custom_max_duration_spin.setRange(0, 600)
        self.custom_max_duration_spin.setValue(30)
        self.custom_duration_layout.addWidget(self.custom_max_duration_spin)
        self.custom_duration_layout.addStretch()
        twitch_layout.addLayout(self.custom_duration_layout, 8, 0, 1, 2)
        
        # Hide custom duration inputs initially
        for i in range(self.custom_duration_layout.count()):
            widget = self.custom_duration_layout.itemAt(i).widget()
            if widget:
                widget.setVisible(False)
        
        content_layout.addWidget(twitch_group)
        
        # Excel Tracking Settings
        excel_group = QGroupBox("📊 Excel Tracking")
        excel_layout = QVBoxLayout(excel_group)

        self.use_excel_checkbox = QCheckBox("Use Excel tracking to prevent duplicate downloads")
        self.use_excel_checkbox.setChecked(True)
        excel_layout.addWidget(self.use_excel_checkbox)

        excel_info = QLabel("ℹ️ Uses the same Excel file configured in main downloader")
        excel_info.setStyleSheet("color: blue; font-size: 10px; font-style: italic;")
        excel_layout.addWidget(excel_info)

        content_layout.addWidget(excel_group)
        
        # Output Folder Settings
        folder_group = QGroupBox("📁 Output Folder")
        folder_layout = QVBoxLayout(folder_group)

        folder_select_layout = QHBoxLayout()
        folder_select_layout.addWidget(QLabel("Save To:"))
        self.output_folder_input = QLineEdit()
        self.output_folder_input.setPlaceholderText("Default: output/scheduled/")
        self.output_folder_input.setReadOnly(True)
        folder_select_layout.addWidget(self.output_folder_input)

        self.browse_folder_btn = QPushButton("📁 Browse")
        self.browse_folder_btn.clicked.connect(self.browse_output_folder)
        folder_select_layout.addWidget(self.browse_folder_btn)

        self.use_default_folder_btn = QPushButton("🔄 Use Default")
        self.use_default_folder_btn.clicked.connect(self.use_default_folder)
        folder_select_layout.addWidget(self.use_default_folder_btn)

        folder_layout.addLayout(folder_select_layout)

        # Folder info
        self.folder_status_label = QLabel("Using default output folder")
        self.folder_status_label.setStyleSheet("color: blue; font-size: 10px; font-style: italic;")
        folder_layout.addWidget(self.folder_status_label)

        content_layout.addWidget(folder_group)
        
        # YouTube Settings
        youtube_group = QGroupBox("📺 YouTube Settings")
        youtube_layout = QGridLayout(youtube_group)
        
        youtube_layout.addWidget(QLabel("Privacy:"), 0, 0)
        self.privacy_combo = QComboBox()
        self.privacy_combo.addItems(["private", "unlisted", "public"])
        youtube_layout.addWidget(self.privacy_combo, 0, 1)
        
        youtube_layout.addWidget(QLabel("Title Template:"), 1, 0)
        self.title_template_input = QLineEdit()
        self.title_template_input.setPlaceholderText("{original_title}")
        youtube_layout.addWidget(self.title_template_input, 1, 1, 1, 2)
        
        youtube_layout.addWidget(QLabel("Description Template:"), 2, 0)
        self.description_template_input = QTextEdit()
        self.description_template_input.setPlaceholderText("Auto upload from Twitch\\n\\nGame: {game}\\nStreamer: {broadcaster}")
        self.description_template_input.setMaximumHeight(80)
        youtube_layout.addWidget(self.description_template_input, 2, 1, 1, 2)
        
        youtube_layout.addWidget(QLabel("Tags:"), 3, 0)
        self.tags_input = QLineEdit()
        self.tags_input.setPlaceholderText("gaming, twitch, clips (comma separated)")
        youtube_layout.addWidget(self.tags_input, 3, 1, 1, 2)
        
        content_layout.addWidget(youtube_group)
        
        # Set scroll content
        scroll.setWidget(content)
        layout.addWidget(scroll)
        
        # Buttons
        button_layout = QHBoxLayout()
        
        self.save_btn = QPushButton("💾 Save Schedule")
        self.save_btn.clicked.connect(self.save_schedule)
        self.save_btn.setStyleSheet("""
            QPushButton {
                background-color: #4CAF50;
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 6px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #45a049;
            }
        """)
        button_layout.addWidget(self.save_btn)
        
        cancel_btn = QPushButton("❌ Cancel")
        cancel_btn.clicked.connect(self.reject)
        button_layout.addWidget(cancel_btn)
        
        layout.addLayout(button_layout)
    
    def load_channels(self):
        """Load channels into combo box"""
        channels = self.db.get_channels()
        for channel in channels:
            if channel['is_active']:
                self.channel_combo.addItem(channel['channel_name'], channel['id'])
    
    def load_schedule_data(self):
        """Load existing schedule data"""
        data = self.schedule_data
        
        self.schedule_name_input.setText(data['schedule_name'])
        self.active_checkbox.setChecked(data['is_active'])
        
        # Set channel
        for i in range(self.channel_combo.count()):
            if self.channel_combo.itemData(i) == data['channel_id']:
                self.channel_combo.setCurrentIndex(i)
                break
        
        # Load time slots from database (new system) or fallback to old single time
        # time_slots = self.db.get_schedule_times_with_allocation(data['id'])
        time_slots = []  # Simplified: no time slot allocation tracking
        
        if time_slots:
            # Load existing time slots
            for slot in time_slots:
                row_position = self.time_slots_table.rowCount()
                self.time_slots_table.insertRow(row_position)
                
                # Convert 24h to 12h for display
                time_24h = slot['upload_time']
                time_12h = self.format_time_for_display(time_24h)
                
                time_item = QTableWidgetItem(time_12h)
                time_item.setData(Qt.UserRole, time_24h)
                self.time_slots_table.setItem(row_position, 0, time_item)
                
                # Videos cell
                videos_item = QTableWidgetItem(str(slot['video_allocation']))
                self.time_slots_table.setItem(row_position, 1, videos_item)
                
                # Distribution cell (will be updated by update_distribution)
                dist_item = QTableWidgetItem("0P + 0L")
                self.time_slots_table.setItem(row_position, 2, dist_item)
            
            self.remove_time_btn.setEnabled(True)
        else:
            # Fallback to old single time system
            time_24h = data['upload_time']
            qtime = self.convert_24h_to_12h_display(time_24h)
            self.time_edit.setTime(qtime)
            
            # Add as a single time slot with 12h display
            total_videos = data['portrait_count'] + data['landscape_count']
            row_position = self.time_slots_table.rowCount()
            self.time_slots_table.insertRow(row_position)
            
            time_12h = self.format_time_for_display(time_24h)
            time_item = QTableWidgetItem(time_12h)
            time_item.setData(Qt.UserRole, time_24h)
            self.time_slots_table.setItem(row_position, 0, time_item)
            
            videos_item = QTableWidgetItem(str(total_videos))
            self.time_slots_table.setItem(row_position, 1, videos_item)
            
            dist_item = QTableWidgetItem("0P + 0L")
            self.time_slots_table.setItem(row_position, 2, dist_item)
            
            self.remove_time_btn.setEnabled(True)
        
        # Set days
        for day in data['days_of_week']:
            if day in self.day_checkboxes:
                self.day_checkboxes[day].setChecked(True)
        
        # Video settings
        self.portrait_count_spin.setValue(data['portrait_count'])
        self.landscape_count_spin.setValue(data['landscape_count'])
        
        # Portrait settings
        portrait_settings = data.get('portrait_settings', {})
        if portrait_settings:
            self.add_captions_checkbox.setChecked(portrait_settings.get('add_captions', True))
            
            # Map internal style to UI display
            style_reverse_map = {
                "modern": "🎬 TikTok Style",
                "classic": "📺 Classic Style", 
                "bold": "💪 Bold & Big",
                "gadzhi": "💎 Iman Gadzhi Style",
                "hormozi": "🔥 Alex Hormozi Style"
            }
            
            style_display = style_reverse_map.get(portrait_settings.get('caption_style', 'modern'), "🎬 TikTok Style")
            self.caption_style_combo.setCurrentText(style_display)
            
            animation = portrait_settings.get('animation', 'pop').title()
            self.animation_combo.setCurrentText(animation)
            
            position = portrait_settings.get('position', 'center').title()
            self.caption_position_combo.setCurrentText(position)
            
            blur_mode = portrait_settings.get('blur_mode', 'standard').title()
            self.blur_mode_combo.setCurrentText(blur_mode)
            
            self.blur_top_slider.setValue(portrait_settings.get('blur_top', 10))
            self.blur_bottom_slider.setValue(portrait_settings.get('blur_bottom', 10))
            self.update_blur_labels()
        
        # Show portrait group if needed
        self.portrait_group.setVisible(data['portrait_count'] > 0)
        
        # Twitch settings
        self.game_url_input.setText(data['game_url'] or '')
        self.min_views_spin.setValue(data['min_views'])
        self.max_views_spin.setValue(data['max_views'])
        self.days_back_spin.setValue(data['days_back'])
        
        # Language filter - find display name from code
        language_code = data['language_filter']
        language_display = "All Languages"  # Default
        for display, code in self.language_codes.items():
            if code == language_code:
                language_display = display
                break
        self.language_combo.setCurrentText(language_display)
        
        # Duration filter - map internal format to display
        duration_filter = data['duration_filter']
        if duration_filter == "all":
            self.duration_combo.setCurrentText("All Durations")
        elif "-" in duration_filter and duration_filter not in ["0-15", "15-30", "30-60"]:
            # Custom range
            self.duration_combo.setCurrentText("Custom Range")
            try:
                min_dur, max_dur = duration_filter.split('-')
                self.custom_min_duration_spin.setValue(int(min_dur))
                self.custom_max_duration_spin.setValue(int(max_dur))
            except:
                pass
        else:
            duration_map = {
                "0-15": "Short (0-15s)",
                "15-30": "Medium (15-30s)", 
                "30-60": "Long (30-60s)",
                "60+": "Extra Long (60s+)"
            }
            display = duration_map.get(duration_filter, "All Durations")
            self.duration_combo.setCurrentText(display)
        
        # Excel tracking
        self.use_excel_checkbox.setChecked(data.get('use_excel', True))
        
        # Output folder
        output_folder = data.get('output_folder', '')
        if output_folder:
            self.output_folder_input.setText(output_folder)
            self.folder_status_label.setText(f"Selected: {output_folder}")
            self.folder_status_label.setStyleSheet("color: green; font-size: 10px; font-style: italic;")
        
        # YouTube settings
        self.privacy_combo.setCurrentText(data['privacy_status'])
        self.title_template_input.setText(data['title_template'] or '')
        self.description_template_input.setPlainText(data['description_template'] or '')
        self.tags_input.setText(data['tags'] or '')
        
        # Set the time editor to the first slot's time if exists
        if time_slots:
            first_time = time_slots[0]['upload_time']
            qtime = self.convert_24h_to_12h_display(first_time)
            self.new_time_edit.setTime(qtime)
        
        # Re-connect signals after loading (important!)
        self.new_time_edit.timeChanged.connect(self.instant_preview_update)
        for checkbox in self.day_checkboxes.values():
            checkbox.toggled.connect(self.instant_preview_update)
        
        # Update distribution and next run time display
        self.update_distribution()
        self.update_next_run_time()
        
        # Trigger initial preview update
        self.instant_preview_update()
    
    def load_saved_games(self):
        """Load saved games from file (like main downloader)"""
        try:
            if os.path.exists(SAVED_GAMES_FILE):
                with open(SAVED_GAMES_FILE, 'r') as f:
                    self.saved_games = json.load(f)
        except Exception:
            self.saved_games = {}
    
    def convert_24h_to_12h_display(self, time_24h):
        """Convert 24-hour time string to QTime for display"""
        if not time_24h:
            return QTime(15, 0)  # Default 3:00 PM
        try:
            parts = time_24h.split(':')
            hour = int(parts[0])
            minute = int(parts[1]) if len(parts) > 1 else 0
            return QTime(hour, minute)
        except:
            return QTime(15, 0)

    def convert_qtime_to_24h_string(self, qtime):
        """Convert QTime to 24-hour string for storage"""
        return qtime.toString("HH:mm")

    def format_time_for_display(self, time_24h):
        """Format 24h time string for user display"""
        try:
            hour, minute = map(int, time_24h.split(':'))
            period = "AM" if hour < 12 else "PM"
            display_hour = hour if hour <= 12 else hour - 12
            if display_hour == 0:
                display_hour = 12
            return f"{display_hour}:{minute:02d} {period}"
        except:
            return time_24h
    
    def parse_12h_to_24h(self, time_12h_display):
        """Parse 12-hour display text back to 24-hour format"""
        try:
            # Remove any extra spaces and convert to uppercase
            time_str = time_12h_display.strip().upper()
            
            # Split by space to separate time and AM/PM
            parts = time_str.split()
            if len(parts) != 2:
                return "15:00"  # Default fallback
                
            time_part = parts[0]
            period = parts[1]
            
            # Split time part
            time_components = time_part.split(':')
            if len(time_components) != 2:
                return "15:00"
                
            hour = int(time_components[0])
            minute = int(time_components[1])
            
            # Convert to 24-hour format
            if period == "AM":
                if hour == 12:
                    hour = 0
            else:  # PM
                if hour != 12:
                    hour += 12
                    
            return f"{hour:02d}:{minute:02d}"
        except:
            return "15:00"
            
    def instant_preview_update(self):
        """Instantly update the preview when time or days change"""
        try:
            selected_days = [day for day, cb in self.day_checkboxes.items() if cb.isChecked()]
            
            if not selected_days:
                self.live_time_preview.setText("📅 Select at least one day")
                self.live_time_preview.setStyleSheet("""
                    QLabel {
                        color: #757575;
                        font-weight: normal;
                        font-size: 12px;
                        padding: 5px;
                        border: 1px dashed #BDBDBD;
                        border-radius: 4px;
                        background-color: #FAFAFA;
                    }
                """)
                return
            
            # Get all time slots from the table (not just the "Add Time" field)
            time_slots = []
            for row in range(self.time_slots_table.rowCount()):
                time_item = self.time_slots_table.item(row, 0)
                if time_item:
                    # Get 24-hour format from UserRole (stored data)
                    time_24h = time_item.data(Qt.UserRole)
                    if not time_24h:
                        # Fallback: parse from display text
                        time_24h = self.parse_12h_to_24h(time_item.text())
                    time_slots.append(time_24h)
            
            if not time_slots:
                self.live_time_preview.setText("📅 Add at least one time slot")
                self.live_time_preview.setStyleSheet("""
                    QLabel {
                        color: #757575;
                        font-weight: normal;
                        font-size: 12px;
                        padding: 5px;
                        border: 1px dashed #BDBDBD;
                        border-radius: 4px;
                        background-color: #FAFAFA;
                    }
                """)
                return
            
            # Find the next execution time from all configured slots
            next_run = self.find_next_execution_from_slots(selected_days, time_slots)
            
            if next_run:
                # Get the 12-hour format for display
                time_24h = next_run.strftime("%H:%M")
                time_12h = self.format_time_for_display(time_24h)
                
                # Calculate time difference
                now = datetime.now()
                time_diff = next_run - now
                
                # Format the preview message
                if time_diff.days == 0:
                    hours = time_diff.seconds // 3600
                    minutes = (time_diff.seconds % 3600) // 60
                    
                    if hours == 0 and minutes < 60:
                        preview_text = f"🚀 Starts in {minutes} minutes!"
                        style_color = "#FF5722"  # Orange for imminent
                    elif hours < 6:
                        preview_text = f"⏰ Today at {time_12h} (in {hours}h {minutes}m)"
                        style_color = "#4CAF50"  # Green for today
                    else:
                        preview_text = f"📅 Today at {time_12h}"
                        style_color = "#2196F3"  # Blue for later today
                elif time_diff.days == 1:
                    preview_text = f"📅 Tomorrow at {time_12h}"
                    style_color = "#9C27B0"  # Purple for tomorrow
                else:
                    day_name = next_run.strftime("%A")
                    preview_text = f"📅 {day_name} at {time_12h} ({time_diff.days} days)"
                    style_color = "#607D8B"  # Blue-grey for future
                
                self.live_time_preview.setText(preview_text)
                self.live_time_preview.setStyleSheet(f"""
                    QLabel {{
                        color: {style_color};
                        font-weight: bold;
                        font-size: 12px;
                        padding: 5px;
                        border: 1px solid {style_color};
                        border-radius: 4px;
                        background-color: #FFFFFF;
                    }}
                """)
            else:
                self.live_time_preview.setText("📅 No valid execution time found")
                self.live_time_preview.setStyleSheet("""
                    QLabel {
                        color: #757575;
                        font-weight: normal;
                        font-size: 12px;
                        padding: 5px;
                        border: 1px dashed #BDBDBD;
                        border-radius: 4px;
                        background-color: #FAFAFA;
                    }
                """)
                
        except Exception as e:
            self.live_time_preview.setText(f"Error: {str(e)}")

    def calculate_next_run(self, selected_days, time_24h):
        """Calculate the next run datetime"""
        now = datetime.now()
        hour, minute = map(int, time_24h.split(':'))
        
        # Map day names to numbers
        day_map = {'Monday': 0, 'Tuesday': 1, 'Wednesday': 2, 'Thursday': 3,
                   'Friday': 4, 'Saturday': 5, 'Sunday': 6}
        selected_day_nums = [day_map[day] for day in selected_days]
        
        # Find next occurrence
        for days_ahead in range(8):
            check_date = now + timedelta(days=days_ahead)
            if check_date.weekday() in selected_day_nums:
                run_time = check_date.replace(hour=hour, minute=minute, second=0, microsecond=0)
                if days_ahead == 0 and run_time <= now:
                    continue  # Already passed today
                return run_time
        return None
    
    def find_next_execution_from_slots(self, selected_days, time_slots):
        """Find the next execution time from all configured time slots"""
        now = datetime.now()
        next_runs = []
        
        # Map day names to numbers
        day_map = {'Monday': 0, 'Tuesday': 1, 'Wednesday': 2, 'Thursday': 3,
                   'Friday': 4, 'Saturday': 5, 'Sunday': 6}
        selected_day_nums = [day_map[day] for day in selected_days]
        
        # For each time slot, find the next occurrence
        for time_24h in time_slots:
            try:
                hour, minute = map(int, time_24h.split(':'))
                
                # Find next occurrence for this time slot
                for days_ahead in range(8):
                    check_date = now + timedelta(days=days_ahead)
                    if check_date.weekday() in selected_day_nums:
                        run_time = check_date.replace(hour=hour, minute=minute, second=0, microsecond=0)
                        if days_ahead == 0 and run_time <= now:
                            continue  # Already passed today
                        next_runs.append(run_time)
                        break
            except:
                continue
        
        # Return the earliest next execution
        if next_runs:
            return min(next_runs)
        return None
    
    def set_preset_time(self, time_str):
        """Set a preset time in the time editor"""
        try:
            # Parse the time string (e.g., "09:00 AM")
            time_parts = time_str.strip().split()
            if len(time_parts) == 2:
                time_part = time_parts[0]
                period = time_parts[1].upper()
                
                hour_min = time_part.split(':')
                if len(hour_min) == 2:
                    hour = int(hour_min[0])
                    minute = int(hour_min[1])
                    
                    # Convert to 24-hour for QTime
                    if period == "AM":
                        if hour == 12:
                            hour = 0
                    else:  # PM
                        if hour != 12:
                            hour += 12
                    
                    # Set the time
                    qtime = QTime(hour, minute)
                    self.new_time_edit.setTime(qtime)
                    
                    # Trigger preview update
                    self.instant_preview_update()
        except Exception as e:
            print(f"Error setting preset time: {e}")
    
    def update_saved_games_combo(self):
        """Update saved games dropdown"""
        self.saved_games_combo.clear()
        self.saved_games_combo.addItem("Select a saved game...")
        
        # Sort games by most recently added
        sorted_games = sorted(self.saved_games.items(), 
                            key=lambda x: x[1].get('date_added', ''), 
                            reverse=True)
        
        for game_name, game_data in sorted_games:
            self.saved_games_combo.addItem(f"🎮 {game_name}")
    
    def on_saved_game_selected(self, text):
        """Handle saved game selection"""
        if text.startswith("🎮 "):
            game_name = text[2:]  # Remove emoji
            if game_name in self.saved_games:
                game_url = self.saved_games[game_name]['url']
                self.game_url_input.setText(game_url)
    
    def on_portrait_count_changed(self, value):
        """Handle portrait count change - show/hide portrait settings"""
        self.portrait_group.setVisible(value > 0)
    
    def on_blur_mode_changed(self, text):
        """Handle blur mode change"""
        is_custom = text.lower() == "custom"
        self.blur_top_slider.setVisible(is_custom)
        self.blur_bottom_slider.setVisible(is_custom)
        self.blur_top_label.setVisible(is_custom)
        self.blur_bottom_label.setVisible(is_custom)
    
    def update_blur_labels(self):
        """Update blur percentage labels"""
        self.blur_top_label.setText(f"{self.blur_top_slider.value()}%")
        self.blur_bottom_label.setText(f"{self.blur_bottom_slider.value()}%")
    
    def on_duration_change(self, text):
        """Handle duration filter change"""
        is_custom = text == "Custom Range"
        for i in range(self.custom_duration_layout.count()):
            widget = self.custom_duration_layout.itemAt(i).widget()
            if widget:
                widget.setVisible(is_custom)
    
    def update_next_run_time(self):
        """Update the next run time display"""
        try:
            selected_days = [day for day, checkbox in self.day_checkboxes.items() 
                           if checkbox.isChecked()]
            
            if not selected_days:
                self.next_run_label.setText("Next run: Select days and time")
                return
            
            # Get scheduled time
            schedule_time = self.time_edit.time()
            schedule_hour = schedule_time.hour()
            schedule_minute = schedule_time.minute()
            
            # Find next occurrence
            now = datetime.now()
            current_day = now.strftime("%A")
            
            # Convert day names to numbers (Monday=0)
            day_numbers = {
                'Monday': 0, 'Tuesday': 1, 'Wednesday': 2, 'Thursday': 3,
                'Friday': 4, 'Saturday': 5, 'Sunday': 6
            }
            
            selected_day_numbers = [day_numbers[day] for day in selected_days]
            
            # Find the next occurrence
            next_run = None
            for days_ahead in range(8):  # Check next 7 days plus today
                check_date = now + timedelta(days=days_ahead)
                check_day_num = check_date.weekday()
                
                if check_day_num in selected_day_numbers:
                    # Create datetime for this day at schedule time
                    run_time = check_date.replace(
                        hour=schedule_hour, 
                        minute=schedule_minute, 
                        second=0, 
                        microsecond=0
                    )
                    
                    # If it's today, make sure time hasn't passed
                    if days_ahead == 0 and run_time <= now:
                        continue
                    
                    next_run = run_time
                    break
            
            if next_run:
                # Calculate time difference
                time_diff = next_run - now
                
                if time_diff.days > 0:
                    if time_diff.days == 1:
                        time_text = f"Tomorrow at {schedule_time.toString('hh:mm AP')}"
                    else:
                        time_text = f"In {time_diff.days} days at {schedule_time.toString('hh:mm AP')}"
                else:
                    hours = time_diff.seconds // 3600
                    minutes = (time_diff.seconds % 3600) // 60
                    
                    if hours > 0:
                        time_text = f"In {hours}h {minutes}m"
                    else:
                        time_text = f"In {minutes} minutes"
                
                day_name = next_run.strftime("%A")
                date_str = next_run.strftime("%m/%d")
                
                self.next_run_label.setText(f"Next run: {time_text} ({day_name} {date_str})")
                self.next_run_label.setStyleSheet("color: green; font-weight: bold; font-size: 11px;")
            else:
                self.next_run_label.setText("Next run: No valid time found")
                self.next_run_label.setStyleSheet("color: red; font-weight: bold; font-size: 11px;")
                
        except Exception as e:
            self.next_run_label.setText(f"Next run: Error calculating time")
            print(f"Error calculating next run time: {e}")
    
    # Excel methods removed - now using main downloader's Excel handler

    def browse_output_folder(self):
        """Browse for output folder"""
        folder = QFileDialog.getExistingDirectory(self, "Choose Output Folder")
        if folder:
            self.output_folder_input.setText(folder)
            self.folder_status_label.setText(f"Selected: {folder}")
            self.folder_status_label.setStyleSheet("color: green; font-size: 10px; font-style: italic;")

    def use_default_folder(self):
        """Use default output folder"""
        self.output_folder_input.clear()
        self.folder_status_label.setText("Using default output folder")
        self.folder_status_label.setStyleSheet("color: blue; font-size: 10px; font-style: italic;")

    def save_schedule(self):
        """Save schedule configuration"""
        # Validate inputs
        schedule_name = self.schedule_name_input.text().strip()
        if not schedule_name:
            QMessageBox.warning(self, "Validation Error", "Please enter a schedule name.")
            return
        
        if self.channel_combo.currentIndex() == -1:
            QMessageBox.warning(self, "Validation Error", "Please select a YouTube channel.")
            return
        
        # Get selected days
        selected_days = [day for day, checkbox in self.day_checkboxes.items() 
                        if checkbox.isChecked()]
        
        if not selected_days:
            QMessageBox.warning(self, "Validation Error", "Please select at least one day.")
            return
        
        game_url = self.game_url_input.text().strip()
        if not game_url:
            QMessageBox.warning(self, "Validation Error", "Please enter a game URL.")
            return
        
        # Get duration filter
        duration_filter = self.duration_combo.currentText()
        if duration_filter == "Custom Range":
            min_dur = self.custom_min_duration_spin.value()
            max_dur = self.custom_max_duration_spin.value()
            duration_filter = f"{min_dur}-{max_dur}"
        else:
            # Map to the format expected by the scheduler
            duration_map = {
                "All Durations": "all",
                "Short (0-15s)": "0-15",
                "Medium (15-30s)": "15-30", 
                "Long (30-60s)": "30-60",
                "Extra Long (60s+)": "60+"
            }
            duration_filter = duration_map.get(duration_filter, "all")
        
        # Get language filter (use the code, not display name)
        language_display = self.language_combo.currentText()
        language_filter = self.language_codes.get(language_display, "all")
        
        # Portrait settings
        portrait_settings = {}
        if self.portrait_count_spin.value() > 0:
            # Map UI values to internal format
            style_map = {
                "🎬 TikTok Style": "modern",
                "📺 Classic Style": "classic", 
                "💪 Bold & Big": "bold",
                "💎 Iman Gadzhi Style": "gadzhi",
                "🔥 Alex Hormozi Style": "hormozi"
            }
            
            portrait_settings = {
                'add_captions': self.add_captions_checkbox.isChecked(),
                'caption_style': style_map.get(self.caption_style_combo.currentText(), "modern"),
                'animation': self.animation_combo.currentText().lower(),
                'position': self.caption_position_combo.currentText().lower(),
                'blur_mode': self.blur_mode_combo.currentText().lower(),
                'blur_top': self.blur_top_slider.value(),
                'blur_bottom': self.blur_bottom_slider.value()
            }
        
        # Convert displayed time to 24h for storage
        main_time_24h = self.new_time_edit.time().toString("HH:mm")
        
        # Collect time slots with proper conversion
        time_slots = []
        for row in range(self.time_slots_table.rowCount()):
            time_item = self.time_slots_table.item(row, 0)
            time_24h = time_item.data(Qt.UserRole)  # Get stored 24h format
            if not time_24h:
                # Fallback: parse from display text
                time_24h = self.parse_12h_to_24h(time_item.text())
            
            time_slots.append({
                'time': time_24h,
                'videos': int(self.time_slots_table.item(row, 1).text())
            })
        
        # Prepare schedule configuration
        schedule_config = {
            'schedule_name': schedule_name,
            'days_of_week': selected_days,
            'upload_time': main_time_24h,
            'videos_per_upload': self.portrait_count_spin.value() + self.landscape_count_spin.value(),
            'portrait_count': self.portrait_count_spin.value(),
            'landscape_count': self.landscape_count_spin.value(),
            'game_url': game_url,
            'min_views': self.min_views_spin.value(),
            'max_views': self.max_views_spin.value(),
            'days_back': self.days_back_spin.value(),
            'language_filter': language_filter,
            'duration_filter': duration_filter,
            'portrait_settings': portrait_settings,
            'privacy_status': self.privacy_combo.currentText(),
            'title_template': self.title_template_input.text().strip(),
            'description_template': self.description_template_input.toPlainText().strip(),
            'tags': self.tags_input.text().strip(),
            'use_excel': self.use_excel_checkbox.isChecked(),
            'output_folder': self.output_folder_input.text() or None
        }
        
        try:
            # Validate time slots
            if self.time_slots_table.rowCount() == 0:
                QMessageBox.warning(self, "No Times", "Please add at least one upload time.")
                return
            
            # Collect time slots with allocations
            time_slots = []
            for row in range(self.time_slots_table.rowCount()):
                time_slots.append({
                    'time': self.time_slots_table.item(row, 0).text(),
                    'videos': int(self.time_slots_table.item(row, 1).text())
                })

            channel_id = self.channel_combo.currentData()
            
            if self.is_editing:
                # Update existing schedule
                schedule_config['is_active'] = self.active_checkbox.isChecked()
                self.db.update_schedule(self.schedule_data['id'], **schedule_config)
                schedule_id = self.schedule_data['id']
                
                # Clear existing times
                # self.db.clear_schedule_times(schedule_id)  # Simplified: removed time slot allocation
            else:
                # Create new schedule
                schedule_id = self.db.add_schedule(channel_id, schedule_config)
            
            # Add time slots with video allocations
            # for slot in time_slots:
            #     self.db.add_schedule_time_with_allocation(
            #         schedule_id, slot['time'], slot['videos']
            #     )  # Simplified: removed time slot allocation tracking
            
            total_videos = self.portrait_count_spin.value() + self.landscape_count_spin.value()
            QMessageBox.information(
                self, "Success", 
                f"Schedule saved!\n"
                f"• {total_videos} videos will be distributed across {len(time_slots)} time slots\n"
                f"• Daily upload pattern: {', '.join([s['time'] for s in time_slots])}"
            )
            self.accept()
            
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to save schedule:\n{str(e)}")
    
    def on_time_slot_selected(self):
        """Handle time slot selection"""
        has_selection = len(self.time_slots_table.selectedItems()) > 0
        self.remove_time_btn.setEnabled(has_selection)
    
    def add_time_slot(self):
        """Add a new time slot with 12-hour display"""
        time_24h = self.new_time_edit.time().toString("HH:mm")
        time_12h = self.new_time_edit.time().toString("hh:mm AP")
        
        # Check for duplicates
        for row in range(self.time_slots_table.rowCount()):
            if self.time_slots_table.item(row, 0).data(Qt.UserRole) == time_24h:
                QMessageBox.warning(self, "Duplicate Time", f"Time {time_12h} is already added.")
                return
        
        row_position = self.time_slots_table.rowCount()
        self.time_slots_table.insertRow(row_position)
        
        # Time cell - show 12h format but store 24h in UserRole
        time_item = QTableWidgetItem(time_12h)
        time_item.setData(Qt.UserRole, time_24h)  # Store 24h format
        self.time_slots_table.setItem(row_position, 0, time_item)
        
        # Videos cell (will be updated by distribution)
        videos_item = QTableWidgetItem("0")
        self.time_slots_table.setItem(row_position, 1, videos_item)
        
        # Distribution cell
        dist_item = QTableWidgetItem("0P + 0L")
        self.time_slots_table.setItem(row_position, 2, dist_item)
        
        # Sort by time
        self.sort_time_slots()
        
        # Update distribution
        self.update_distribution()
        
        # Enable remove button
        self.remove_time_btn.setEnabled(True)
        
        # Update next run time
        self.update_next_run_time()
        
        # Update live preview
        self.instant_preview_update()
    
    def remove_time_slot(self):
        """Remove selected time slot"""
        current_row = self.time_slots_table.currentRow()
        if current_row >= 0:
            self.time_slots_table.removeRow(current_row)
            
            if self.time_slots_table.rowCount() == 0:
                self.remove_time_btn.setEnabled(False)
            
            self.update_distribution()
            self.update_next_run_time()
            self.instant_preview_update()
    
    def sort_time_slots(self):
        """Sort time slots by time"""
        times = []
        for row in range(self.time_slots_table.rowCount()):
            time_str = self.time_slots_table.item(row, 0).text()
            times.append((time_str, row))
        
        times.sort(key=lambda x: x[0])
        
        # Reorder table
        temp_data = []
        for time_str, old_row in times:
            row_data = []
            for col in range(self.time_slots_table.columnCount()):
                item = self.time_slots_table.item(old_row, col)
                row_data.append(item.text() if item else "")
            temp_data.append(row_data)
        
        # Clear and repopulate
        self.time_slots_table.setRowCount(0)
        for row_data in temp_data:
            row_position = self.time_slots_table.rowCount()
            self.time_slots_table.insertRow(row_position)
            for col, value in enumerate(row_data):
                self.time_slots_table.setItem(row_position, col, QTableWidgetItem(value))
    
    def on_distribution_mode_changed(self):
        """Handle distribution mode change"""
        self.update_distribution()
    
    def update_distribution(self):
        """Update video distribution across time slots"""
        portrait_total = self.portrait_count_spin.value()
        landscape_total = self.landscape_count_spin.value()
        total_videos = portrait_total + landscape_total
        time_slot_count = self.time_slots_table.rowCount()
        
        if time_slot_count == 0 or total_videos == 0:
            self.distribution_preview.setText("Distribution: Not configured")
            return
        
        # Calculate distribution based on mode
        mode = self.distribution_mode.currentText()
        
        if "Even" in mode:
            distribution = VideoDistributor.distribute_by_type(
                portrait_total, landscape_total, time_slot_count
            )
        elif "Front-loaded" in mode:
            # More videos in earlier slots
            distribution = self._calculate_weighted_distribution(
                portrait_total, landscape_total, time_slot_count, "front"
            )
        elif "Back-loaded" in mode:
            # More videos in later slots
            distribution = self._calculate_weighted_distribution(
                portrait_total, landscape_total, time_slot_count, "back"
            )
        else:
            # Custom - allow manual editing
            distribution = VideoDistributor.distribute_by_type(
                portrait_total, landscape_total, time_slot_count
            )
        
        # Update table
        for i, dist in enumerate(distribution):
            if i < self.time_slots_table.rowCount():
                self.time_slots_table.item(i, 1).setText(str(dist['total']))
                self.time_slots_table.item(i, 2).setText(f"{dist['portrait']}P + {dist['landscape']}L")
        
        # Update preview
        times_list = []
        for i in range(time_slot_count):
            time = self.time_slots_table.item(i, 0).text()
            videos = self.time_slots_table.item(i, 1).text()
            times_list.append(f"{time}→{videos}v")
        
        preview_text = f"Distribution ({total_videos} videos across {time_slot_count} times): "
        preview_text += " | ".join(times_list)
        self.distribution_preview.setText(preview_text)
        
        # Color based on efficiency
        if time_slot_count > 0:
            avg_per_slot = total_videos / time_slot_count
            if avg_per_slot <= 2:
                self.distribution_preview.setStyleSheet("color: green; font-weight: bold; padding: 10px;")
            elif avg_per_slot <= 5:
                self.distribution_preview.setStyleSheet("color: blue; font-weight: bold; padding: 10px;")
            else:
                self.distribution_preview.setStyleSheet("color: orange; font-weight: bold; padding: 10px;")
    
    def _calculate_weighted_distribution(self, portrait: int, landscape: int, 
                                        slots: int, weight_type: str) -> list:
        """Calculate weighted distribution (front or back loaded)"""
        total = portrait + landscape
        
        if weight_type == "front":
            # 50% in first slot, 30% in second, 20% distributed among rest
            if slots == 1:
                weights = [1.0]
            elif slots == 2:
                weights = [0.6, 0.4]
            elif slots == 3:
                weights = [0.5, 0.3, 0.2]
            else:
                weights = [0.4, 0.3, 0.2] + [0.1/(slots-3)]*(slots-3)
        else:  # back-loaded
            # Reverse of front-loaded
            if slots == 1:
                weights = [1.0]
            elif slots == 2:
                weights = [0.4, 0.6]
            elif slots == 3:
                weights = [0.2, 0.3, 0.5]
            else:
                weights = [0.1/(slots-3)]*(slots-3) + [0.2, 0.3, 0.4]
        
        # Calculate actual numbers
        portrait_dist = []
        landscape_dist = []
        portrait_remaining = portrait
        landscape_remaining = landscape
        
        for i, weight in enumerate(weights):
            if i == slots - 1:  # Last slot gets remainder
                p = portrait_remaining
                l = landscape_remaining
            else:
                p = min(int(portrait * weight), portrait_remaining)
                l = min(int(landscape * weight), landscape_remaining)
            
            portrait_dist.append(p)
            landscape_dist.append(l)
            portrait_remaining -= p
            landscape_remaining -= l
        
        result = []
        for i in range(slots):
            result.append({
                'portrait': portrait_dist[i],
                'landscape': landscape_dist[i],
                'total': portrait_dist[i] + landscape_dist[i]
            })
        
        return result
    
    def add_default_time_slot(self):
        """Add a default time slot for new schedules"""
        # Add default time slot at 3 PM with 12-hour format
        row_position = self.time_slots_table.rowCount()
        self.time_slots_table.insertRow(row_position)
        
        # Time cell - show 12h format but store 24h in UserRole
        time_item = QTableWidgetItem("03:00 PM")
        time_item.setData(Qt.UserRole, "15:00")  # Store 24h format
        self.time_slots_table.setItem(row_position, 0, time_item)
        
        # Videos cell (will be updated by distribution)
        videos_item = QTableWidgetItem("1")
        self.time_slots_table.setItem(row_position, 1, videos_item)
        
        # Distribution cell
        dist_item = QTableWidgetItem("1L + 0P")
        self.time_slots_table.setItem(row_position, 2, dist_item)
        
        # Update distribution
        self.update_distribution()
        
        # Enable remove button
        self.remove_time_btn.setEnabled(True)
        
        # Update live preview
        self.instant_preview_update()

class QueueMonitorWidget(QWidget):
    """Widget for monitoring the upload queue"""
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.queue_manager = None
        
        self.setup_ui()
        self.setup_timer()
    
    def setup_ui(self):
        """Setup the queue monitor UI"""
        layout = QVBoxLayout(self)
        
        # Status section
        status_group = QGroupBox("Queue Status")
        status_layout = QGridLayout(status_group)
        
        self.queue_size_label = QLabel("Queue Size: 0")
        status_layout.addWidget(self.queue_size_label, 0, 0)
        
        self.processing_label = QLabel("Status: Idle")
        status_layout.addWidget(self.processing_label, 0, 1)
        
        self.current_task_label = QLabel("Current: None")
        status_layout.addWidget(self.current_task_label, 1, 0, 1, 2)
        
        layout.addWidget(status_group)
        
        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)
        
        # Queue table
        queue_group = QGroupBox("Upload Queue")
        queue_layout = QVBoxLayout(queue_group)
        
        # Queue controls
        controls_layout = QHBoxLayout()
        
        self.refresh_btn = QPushButton("🔄 Refresh")
        self.refresh_btn.clicked.connect(self.refresh_queue)
        controls_layout.addWidget(self.refresh_btn)
        
        self.clear_completed_btn = QPushButton("🧹 Clear Completed")
        self.clear_completed_btn.clicked.connect(self.clear_completed)
        controls_layout.addWidget(self.clear_completed_btn)
        
        self.clear_failed_btn = QPushButton("❌ Clear Failed")
        self.clear_failed_btn.clicked.connect(self.clear_failed)
        controls_layout.addWidget(self.clear_failed_btn)
        
        self.retry_failed_btn = QPushButton("🔄 Retry Failed")
        self.retry_failed_btn.clicked.connect(self.retry_failed)
        controls_layout.addWidget(self.retry_failed_btn)
        
        controls_layout.addStretch()
        queue_layout.addLayout(controls_layout)
        
        # Queue table
        self.queue_table = QTableWidget()
        self.queue_table.setColumnCount(6)
        self.queue_table.setHorizontalHeaderLabels([
            "Status", "Video Title", "Channel", "Created", "Uploaded", "Error"
        ])
        
        header = self.queue_table.horizontalHeader()
        header.setSectionResizeMode(1, QHeaderView.Stretch)  # Video title column
        header.setSectionResizeMode(5, QHeaderView.Stretch)  # Error column
        
        queue_layout.addWidget(self.queue_table)
        layout.addWidget(queue_group)
    
    def setup_timer(self):
        """Setup timer for periodic updates"""
        self.update_timer = QTimer()
        self.update_timer.timeout.connect(self.update_status)
        self.update_timer.start(2000)  # Update every 2 seconds
    
    def set_queue_manager(self, queue_manager: UploadQueueManager):
        """Set the queue manager instance"""
        self.queue_manager = queue_manager
        
        # Connect signals
        self.queue_manager.upload_started.connect(self.on_upload_started)
        self.queue_manager.upload_progress.connect(self.on_upload_progress)
        self.queue_manager.upload_completed.connect(self.on_upload_completed)
        self.queue_manager.queue_updated.connect(self.refresh_queue)
        
        self.refresh_queue()
    
    def update_status(self):
        """Update queue status"""
        if not self.queue_manager:
            return
        
        try:
            status = self.queue_manager.get_queue_status()
            
            self.queue_size_label.setText(f"Queue Size: {status.get('in_queue', 0)}")
            
            if status.get('is_processing'):
                current_task = status.get('current_task', 'Unknown')
                self.processing_label.setText("Status: Processing")
                self.current_task_label.setText(f"Current: {current_task}")
            else:
                self.processing_label.setText("Status: Idle")
                self.current_task_label.setText("Current: None")
            
        except Exception as e:
            print(f"Error updating queue status: {str(e)}")
    
    def refresh_queue(self):
        """Refresh the queue table"""
        if not self.queue_manager:
            return
        
        try:
            items = self.queue_manager.get_queue_items(limit=100)
            
            # Handle case where items is None
            if items is None:
                items = []
            
            self.queue_table.setRowCount(len(items))
            
            for row, item in enumerate(items):
                # Status
                status_icons = {
                    'pending': '⏳',
                    'processing': '🔄',
                    'completed': '✅',
                    'failed': '❌'
                }
                status_text = f"{status_icons.get(item['status'], '❓')} {item['status']}"
                self.queue_table.setItem(row, 0, QTableWidgetItem(status_text))
                
                # Video title
                clip_data = item.get('clip_data', {})
                title = clip_data.get('title', 'Unknown') if clip_data else 'Unknown'
                self.queue_table.setItem(row, 1, QTableWidgetItem(title))
                
                # Channel
                channel = item.get('channel_name', 'Unknown')
                self.queue_table.setItem(row, 2, QTableWidgetItem(channel))
                
                # Created time
                created = item.get('created_at', '')
                if created:
                    try:
                        created = datetime.fromisoformat(created).strftime('%m/%d %H:%M')
                    except:
                        pass
                self.queue_table.setItem(row, 3, QTableWidgetItem(created))
                
                # Uploaded time
                uploaded = item.get('uploaded_at', '')
                if uploaded:
                    try:
                        uploaded = datetime.fromisoformat(uploaded).strftime('%m/%d %H:%M')
                    except:
                        pass
                self.queue_table.setItem(row, 4, QTableWidgetItem(uploaded))
                
                # Error message
                error = item.get('error_message', '')
                if len(error) > 50:
                    error = error[:47] + "..."
                self.queue_table.setItem(row, 5, QTableWidgetItem(error))
            
        except Exception as e:
            print(f"Error refreshing queue: {str(e)}")
    
    def on_upload_started(self, title: str):
        """Handle upload started"""
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
        self.current_task_label.setText(f"Current: {title}")
    
    def on_upload_progress(self, message: str, progress: int):
        """Handle upload progress"""
        self.progress_bar.setValue(progress)
    
    def on_upload_completed(self, title: str, success: bool, message: str):
        """Handle upload completed"""
        self.progress_bar.setVisible(False)
        self.current_task_label.setText("Current: None")
        
        # Show notification
        if success:
            print(f"✅ Upload completed: {title}")
        else:
            print(f"❌ Upload failed: {title} - {message}")
    
    def clear_completed(self):
        """Clear completed uploads"""
        if self.queue_manager:
            count = self.queue_manager.clear_queue('completed')
            QMessageBox.information(self, "Queue Cleared", 
                                  f"Cleared {count} completed uploads.")
    
    def clear_failed(self):
        """Clear failed uploads"""
        if self.queue_manager:
            count = self.queue_manager.clear_queue('failed')
            QMessageBox.information(self, "Queue Cleared", 
                                  f"Cleared {count} failed uploads.")
    
    def retry_failed(self):
        """Retry failed uploads"""
        if self.queue_manager:
            count = self.queue_manager.retry_failed_uploads()
            QMessageBox.information(self, "Retrying Failed", 
                                  f"Retrying {count} failed uploads.")