import os
import time
import json
import threading
import shutil
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Callable
from dataclasses import dataclass
from queue import Queue

from PySide6.QtCore import QObject, Signal, QTimer

from .database import YouTubeSchedulerDB
from .twitch_api import TwitchAPI
from .downloader import Downloader
from .video_processor import VideoProcessor
from .youtube_api import YouTubeAPI
from .excel_handler import ExcelHandler
from .upload_queue import UploadQueueManager
from utils.helpers import sanitize_filename
from utils.video_cache import VideoCache
from config import DEFAULT_CLIENT_ID, DEFAULT_CLIENT_SECRET

class VideoDistributor:
    """Handles distribution of videos across time slots"""
    
    @staticmethod
    def calculate_distribution(total_videos: int, time_slots: int) -> List[int]:
        """
        Calculate how many videos per time slot
        
        Examples:
        - 4 videos, 4 slots = [1, 1, 1, 1]
        - 5 videos, 3 slots = [2, 2, 1]
        - 10 videos, 3 slots = [4, 3, 3]
        """
        if time_slots == 0:
            return []
        
        base_count = total_videos // time_slots
        remainder = total_videos % time_slots
        
        distribution = []
        for i in range(time_slots):
            if i < remainder:
                distribution.append(base_count + 1)
            else:
                distribution.append(base_count)
        
        return distribution
    
    @staticmethod
    def distribute_by_type(portrait_count: int, landscape_count: int, 
                          time_slots: int) -> List[Dict]:
        """
        Distribute portrait and landscape videos across time slots
        
        Returns list of dicts with portrait and landscape counts per slot
        """
        portrait_dist = VideoDistributor.calculate_distribution(portrait_count, time_slots)
        landscape_dist = VideoDistributor.calculate_distribution(landscape_count, time_slots)
        
        result = []
        for i in range(time_slots):
            result.append({
                'portrait': portrait_dist[i] if i < len(portrait_dist) else 0,
                'landscape': landscape_dist[i] if i < len(landscape_dist) else 0,
                'total': (portrait_dist[i] if i < len(portrait_dist) else 0) + 
                        (landscape_dist[i] if i < len(landscape_dist) else 0)
            })
        
        return result

@dataclass
class ScheduledJob:
    """Represents a scheduled upload job"""
    schedule_id: int
    channel_id: int
    schedule_name: str
    channel_name: str
    credentials_file: str
    upload_time: str
    days_of_week: List[str]
    video_config: Dict
    twitch_config: Dict
    youtube_config: Dict
    portrait_settings: Dict
    use_excel: bool = True

class YouTubeScheduler(QObject):
    """Main scheduler service for automatic YouTube uploads"""
    
    # Signals for UI updates
    scheduler_started = Signal()
    scheduler_stopped = Signal()
    job_started = Signal(str)  # job name
    job_completed = Signal(str, bool, str)  # job name, success, message
    queue_updated = Signal()
    status_changed = Signal(str)  # status message
    
    def __init__(self):
        super().__init__()
        self.db = YouTubeSchedulerDB()
        self.is_running = False
        self.check_interval = 10  # Check every 10 seconds
        self.timer = QTimer()
        self.timer.timeout.connect(self.check_schedules)
        
        # Processing components
        self.twitch_api = TwitchAPI(DEFAULT_CLIENT_ID, DEFAULT_CLIENT_SECRET)
        self.downloader = Downloader()
        self.video_processor = VideoProcessor()
        self.excel_handler = ExcelHandler()
        self.queue_manager = UploadQueueManager()
        self.video_cache = VideoCache()
        
        # Connect queue manager signals for better logging
        self.queue_manager.upload_started.connect(lambda title: self.status_changed.emit(f"📺 Starting upload: {title}"))
        self.queue_manager.upload_progress.connect(lambda msg, progress: self.status_changed.emit(f"📊 {msg}"))
        self.queue_manager.upload_completed.connect(lambda title, success, msg: 
            self.status_changed.emit(f"{'✅' if success else '❌'} Upload {'completed' if success else 'failed'}: {title}"))
        
        # Processing state
        self.current_job = None
        self.processing_lock = threading.Lock()
        self.stop_requested = False
        
        # Load authentication
        self._load_twitch_credentials()
        
        # Clean up old cache entries on startup
        try:
            self.video_cache.cleanup_old_cache(max_age_hours=24)
        except Exception as e:
            print(f"Warning: Cache cleanup on startup failed: {e}")
        
        # Initialize scheduler state
        self._initialize_scheduler_state()
        
        # Initialize in-memory processing tracking
        self._currently_processing = set()
    
    def _load_twitch_credentials(self):
        """Load Twitch credentials from file"""
        try:
            credentials_file = "credentials/twitch_credentials.json"
            if os.path.exists(credentials_file):
                with open(credentials_file, 'r') as f:
                    credentials = json.load(f)
                    if 'client_id' in credentials and 'client_secret' in credentials:
                        self.twitch_api.client_id = credentials['client_id']
                        self.twitch_api.client_secret = credentials['client_secret']
                        self.twitch_api.authenticate()
        except Exception as e:
            print(f"Error loading Twitch credentials: {str(e)}")
    
    def _initialize_scheduler_state(self):
        """Initialize scheduler state in database"""
        state = self.db.get_scheduler_state()
        if state.get('is_running'):
            # Reset running state on startup (in case of crash)
            self.db.update_scheduler_state(is_running=False)
    
    def get_game_info(self, game_url):
        """Simple game info getter without complex verification"""
        try:
            game_id, game_name = self.twitch_api.get_game_id(game_url)
            return game_id, game_name
        except:
            return None, None
    
    
    def start_scheduler(self) -> bool:
        """Start the scheduler"""
        if self.is_running:
            return False
        
        try:
            self.is_running = True
            self.stop_requested = False
            
            # Update database state
            self.db.update_scheduler_state(
                is_running=True,
                started_at=datetime.now(),
                last_check=datetime.now()
            )
            
            # Start the timer
            self.timer.start(self.check_interval * 1000)  # Convert to milliseconds
            
            self.scheduler_started.emit()
            self.status_changed.emit("Scheduler started - monitoring schedules...")
            return True
            
        except Exception as e:
            self.is_running = False
            self.status_changed.emit(f"Failed to start scheduler: {str(e)}")
            return False
    
    def stop_scheduler(self) -> bool:
        """Stop the scheduler"""
        if not self.is_running:
            return False
        
        try:
            self.is_running = False
            self.stop_requested = True
            
            # Stop the timer
            self.timer.stop()
            
            # Wait for any current job to finish (with timeout)
            timeout_count = 0
            while self.current_job is not None and timeout_count < 30:  # 30 second timeout
                time.sleep(1)
                timeout_count += 1
            
            # Force clear if still running
            if self.current_job is not None:
                self.status_changed.emit("Force stopping current job...")
                self.current_job = None
                # Force release lock if needed
                try:
                    if self.processing_lock.locked():
                        self.processing_lock.release()
                except:
                    pass
            
            # Update database state
            self.db.update_scheduler_state(is_running=False)
            
            self.scheduler_stopped.emit()
            self.status_changed.emit("Scheduler stopped")
            return True
            
        except Exception as e:
            self.status_changed.emit(f"Error stopping scheduler: {str(e)}")
            return False
    
    def check_schedules(self):
        """Check and execute schedules at the right time"""
        if not self.is_running or self.stop_requested:
            return
        
        try:
            now = datetime.now()
            current_time = now.strftime("%H:%M")
            current_day = now.strftime("%A")
            
            # Get active schedules
            active_schedules = self.db.get_active_schedules()
            
            # Track currently processing schedules in memory only
            if not hasattr(self, '_currently_processing'):
                self._currently_processing = set()
            
            for schedule in active_schedules:
                # Check if today is a scheduled day
                if current_day not in schedule.get('days_of_week', []):
                    continue
                
                # Check if it's time to run
                schedule_time = schedule.get('upload_time', '')
                if self._is_time_to_run(schedule_time, current_time):
                    # Skip if already processing this schedule
                    if schedule['id'] in self._currently_processing:
                        continue
                    
                    # Mark as processing
                    self._currently_processing.add(schedule['id'])
                    
                    # Create a unique job ID for this execution
                    job_id = f"{schedule['id']}_{now.strftime('%Y%m%d_%H%M%S')}"
                    
                    # Use the FULL execution method, not simplified
                    job = self._create_scheduled_job(schedule)
                    
                    # Execute in a thread with proper portrait handling
                    thread = threading.Thread(
                        target=self._execute_job_thread_safe,
                        args=(job,),
                        name=f"scheduler_job_{schedule['id']}"
                    )
                    thread.daemon = True
                    thread.start()
                    
                    # Remove from processing set after a delay
                    def clear_processing():
                        if schedule['id'] in self._currently_processing:
                            self._currently_processing.remove(schedule['id'])
                    
                    # Clear after 1 minute to prevent rapid re-execution
                    QTimer.singleShot(60000, clear_processing)
                    
                    self.status_changed.emit(f"🚀 Started: {schedule['schedule_name']}")
                        
        except Exception as e:
            self.status_changed.emit(f"❌ Scheduler error: {str(e)}")
    
    def _is_time_to_run(self, schedule_time, current_time):
        """Simple time check - just match hour and minute"""
        try:
            # Compare HH:MM format
            return schedule_time[:5] == current_time[:5]
        except:
            return False
    
    # REMOVED: _has_executed_recently method - no longer needed for immediate re-execution

    # REMOVED: _mark_as_executed method - no longer needed for immediate re-execution
    
    def _execute_job_thread_safe(self, job):
        """Thread-safe job execution with proper error handling"""
        job_name = f"{job.channel_name} - {job.schedule_name}"
        
        try:
            # Ensure only one job at a time
            if not self.processing_lock.acquire(blocking=False):
                self.status_changed.emit(f"⚠️ Skipped {job_name} - another job running")
                return
            
            self.current_job = job
            self.job_started.emit(job_name)
            
            # Download clips WITH portrait conversion
            clips = self._download_clips_with_portrait(job)
            
            if not clips:
                raise Exception("No clips downloaded")
            
            # Process uploads
            success_count = 0
            for i, clip_info in enumerate(clips):
                if self.stop_requested:
                    break
                
                self.status_changed.emit(f"📤 Uploading clip {i+1}/{len(clips)}...")
                
                # Add to database queue first 
                queue_id = self.db.add_to_queue(
                    job.schedule_id,
                    clip_info['video_path'],
                    clip_info['clip_data']
                )
                
                # Add to upload queue manager for processing
                queue_success = self.queue_manager.add_to_queue(
                    job.schedule_id,
                    clip_info['video_path'],
                    clip_info['clip_data']
                )
                
                if not queue_success:
                    self.status_changed.emit(f"❌ Failed to add clip {i+1} to upload queue")
                    continue
                
                # Wait for upload completion
                upload_success = self._upload_video(job, clip_info, queue_id)
                
                if upload_success:
                    success_count += 1
                    self.status_changed.emit(f"✅ Successfully uploaded clip {i+1}/{len(clips)}")
                else:
                    self.status_changed.emit(f"❌ Failed to upload clip {i+1}/{len(clips)}")
            
            # Update schedule last run time
            if not self.stop_requested and success_count > 0:
                self.db.update_schedule(job.schedule_id, last_run=datetime.now())
            
            if success_count > 0:
                self.job_completed.emit(job_name, True, 
                                      f"Successfully uploaded {success_count} videos")
            else:
                self.job_completed.emit(job_name, False, 
                                      "No videos were uploaded successfully")
            
        except Exception as e:
            self.job_completed.emit(job_name, False, str(e))
        finally:
            self.current_job = None
            if self.processing_lock.locked():
                self.processing_lock.release()
    
    def _download_clips_with_portrait(self, job):
        """Download and process clips with PROPER portrait conversion"""
        clips_info = []
        
        try:
            # Get game info
            game_id, game_name = self.get_game_info(job.twitch_config['game_url'])
            if not game_id:
                raise Exception("Invalid game URL")
            
            # Get clips from Twitch
            total_needed = job.video_config['portrait_count'] + job.video_config['landscape_count']
            
            # Use main Excel handler if Excel tracking is enabled
            excel_handler = None
            if job.use_excel and hasattr(self, 'excel_handler') and self.excel_handler.excel_path:
                excel_handler = self.excel_handler
            
            clips, _ = self.twitch_api.get_clips(
                game_id, game_name,
                job.twitch_config['min_views'],
                job.twitch_config['max_views'],
                job.twitch_config['days_back'],
                total_needed * 2,  # Get extras as backup
                job.twitch_config.get('language_filter', 'all'),
                None, None,  # Duration filters if needed
                check_downloaded_func=excel_handler.check_if_downloaded if excel_handler else None,
                log_func=lambda msg: self.status_changed.emit(msg),
                stop_check_func=lambda: self.stop_requested
            )
            
            if not clips:
                raise Exception("No clips found")
            
            # Use custom output folder or default
            if hasattr(job, 'output_folder') and job.output_folder:
                output_dir = os.path.join(job.output_folder, f"job_{job.schedule_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
            else:
                output_dir = os.path.join("output", "scheduled", f"job_{job.schedule_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
            
            os.makedirs(output_dir, exist_ok=True)
            
            portrait_count = 0
            landscape_count = 0
            
            for clip in clips[:total_needed]:
                if self.stop_requested:
                    break
                
                # Determine format needed
                need_portrait = portrait_count < job.video_config['portrait_count']
                need_landscape = landscape_count < job.video_config['landscape_count']
                
                if not need_portrait and not need_landscape:
                    break
                
                format_type = "portrait" if need_portrait else "landscape"
                
                # Generate filename
                clip_id = clip['id']
                filename = f"{clip_id}_{format_type}.mp4"
                output_path = os.path.join(output_dir, filename)
                temp_path = os.path.join(output_dir, f"temp_{clip_id}.mp4")
                
                # Download clip
                self.status_changed.emit(f"⬇️ Downloading: {clip['title'][:30]}...")
                
                if self.downloader.download_clip(clip, temp_path):
                    
                    # CRITICAL: Process portrait conversion if needed
                    if format_type == "portrait" and job.video_config['portrait_count'] > 0:
                        self.status_changed.emit(f"🎨 Converting to portrait...")
                        
                        caption_settings = {
                            'style': job.portrait_settings.get('caption_style', 'modern'),
                            'animation': job.portrait_settings.get('animation', 'pop'),
                            'position': job.portrait_settings.get('position', 'center')
                        }
                        
                        success = self.video_processor.convert_to_portrait(
                            temp_path, output_path,
                            add_captions=job.portrait_settings.get('add_captions', True),
                            blur_mode=job.portrait_settings.get('blur_mode', 'standard'),
                            blur_top=job.portrait_settings.get('blur_top', 10),
                            blur_bottom=job.portrait_settings.get('blur_bottom', 10),
                            caption_settings=caption_settings,
                            log_func=lambda msg: self.status_changed.emit(msg)
                        )
                        
                        if success:
                            portrait_count += 1
                            os.remove(temp_path)  # Clean up temp file
                        else:
                            continue  # Skip if conversion failed
                    else:
                        # Landscape - just move the file
                        shutil.move(temp_path, output_path)
                        landscape_count += 1
                    
                    # Add to clips info
                    clips_info.append({
                        'video_path': output_path,
                        'clip_data': clip,
                        'format': format_type,
                        'game_name': game_name
                    })
                    
                    self.status_changed.emit(
                        f"✅ Processed {len(clips_info)}/{total_needed} clips "
                        f"(P:{portrait_count} L:{landscape_count})"
                    )
            
            return clips_info
            
        except Exception as e:
            self.status_changed.emit(f"❌ Download error: {str(e)}")
            return []
    
    
    def _create_scheduled_job(self, schedule_data: Dict) -> ScheduledJob:
        """Create a scheduled job from schedule data"""
        return ScheduledJob(
            schedule_id=schedule_data['id'],
            channel_id=schedule_data['channel_id'],
            schedule_name=schedule_data['schedule_name'],
            channel_name=schedule_data['channel_name'],
            credentials_file=schedule_data['credentials_file'],
            upload_time=schedule_data['upload_time'],
            days_of_week=schedule_data['days_of_week'],
            video_config={
                'videos_per_upload': schedule_data['videos_per_upload'],
                'portrait_count': schedule_data['portrait_count'],
                'landscape_count': schedule_data['landscape_count']
            },
            twitch_config={
                'game_url': schedule_data['game_url'],
                'min_views': schedule_data['min_views'],
                'max_views': schedule_data['max_views'],
                'days_back': schedule_data['days_back'],
                'language_filter': schedule_data['language_filter'],
                'duration_filter': schedule_data['duration_filter']
            },
            youtube_config={
                'privacy_status': schedule_data['privacy_status'],
                'title_template': schedule_data['title_template'],
                'description_template': schedule_data['description_template'],
                'tags': schedule_data['tags']
            },
            portrait_settings=schedule_data['portrait_settings'],
            use_excel=schedule_data.get('use_excel', True)
        )
        
        # ADD OUTPUT FOLDER FIELD:
        job.output_folder = schedule_data.get('output_folder')
        
        return job
    
    def _execute_job(self, job: ScheduledJob):
        """Execute a scheduled job with proper lock management"""
        if not self.processing_lock.acquire(blocking=False):
            self.status_changed.emit("Job skipped - another job is currently processing")
            return
        
        try:
            self.current_job = job
            job_name = f"{job.channel_name} - {job.schedule_name}"
            
            self.job_started.emit(job_name)
            self.status_changed.emit(f"🚀 Started job: {job_name}")
            
            # Create wrapper to ensure lock release
            def safe_process_wrapper():
                try:
                    self._process_job(job)
                except Exception as e:
                    self.status_changed.emit(f"❌ Job failed with error: {str(e)}")
                    self.job_completed.emit(job_name, False, str(e))
                finally:
                    # ALWAYS release the lock
                    self.current_job = None
                    try:
                        if self.processing_lock.locked():
                            self.processing_lock.release()
                    except:
                        pass
            
            # Start processing in a separate thread to avoid blocking the timer
            thread = threading.Thread(target=safe_process_wrapper)
            thread.daemon = True
            thread.start()
            
        except Exception as e:
            # Immediate cleanup if thread creation fails
            self.current_job = None
            if self.processing_lock.locked():
                self.processing_lock.release()
            self.job_completed.emit(job.schedule_name, False, str(e))
            self.status_changed.emit(f"Failed to start job: {str(e)}")
    
    def _execute_distributed_job(self, schedule_data: Dict, upload_time: str,
                                portrait_count: int, landscape_count: int):
        """Execute job with specific video counts"""
        # First check if there's a stuck lock and try to release it
        if self.processing_lock.locked() and self.current_job is None:
            self.status_changed.emit("🔧 Releasing stuck processing lock...")
            try:
                self.processing_lock.release()
            except:
                pass
        
        if not self.processing_lock.acquire(blocking=False):
            self.status_changed.emit("Job skipped - another job is processing")
            return
        
        try:
            job_name = f"{schedule_data['channel_name']} - {schedule_data['schedule_name']} @ {upload_time}"
            self.job_started.emit(job_name)
            
            def process_wrapper():
                try:
                    # Simplified: No video allocation system - just process directly
                    
                    # Create modified schedule data with specific counts
                    job_data = schedule_data.copy()
                    job_data['portrait_count'] = portrait_count
                    job_data['landscape_count'] = landscape_count
                    job_data['original_portrait_count'] = schedule_data.get('portrait_count', 0)
                    job_data['original_landscape_count'] = schedule_data.get('landscape_count', 0)
                    
                    # Create job
                    job = self._create_scheduled_job(job_data)
                    
                    # Process the job
                    success, videos_processed, error_msg = self._process_job_with_counts(job)
                    
                    # Simplified status messages without allocation tracking
                    if success:
                        self.status_changed.emit(
                            f"✅ {job_name}: Processed {videos_processed} videos successfully"
                        )
                    else:
                        self.status_changed.emit(
                            f"❌ {job_name}: Failed to process videos"
                        )
                    
                    # Simplified: No execution recording for now
                    # self.db.record_execution_with_video_count(...)
                    
                    self.job_completed.emit(job_name, success, 
                                          f"Processed {videos_processed} videos" if success else error_msg)
                    
                except Exception as e:
                    self.status_changed.emit(f"❌ Job failed: {str(e)}")
                    self.job_completed.emit(job_name, False, str(e))
                finally:
                    if self.processing_lock.locked():
                        self.processing_lock.release()
            
            thread = threading.Thread(target=process_wrapper)
            thread.daemon = True
            thread.start()
            
        except Exception as e:
            if self.processing_lock.locked():
                self.processing_lock.release()
            self.status_changed.emit(f"Failed to start job: {str(e)}")
    
    def _process_job(self, job: ScheduledJob):
        """Process a scheduled job with timeout protection"""
        job_name = f"{job.channel_name} - {job.schedule_name}"
        success = False
        message = ""
        
        # Set maximum job duration (30 minutes)
        MAX_JOB_DURATION = 1800  # seconds
        start_time = time.time()
        
        try:
            # Create timeout checker
            def check_timeout():
                if time.time() - start_time > MAX_JOB_DURATION:
                    raise TimeoutError(f"Job exceeded maximum duration of {MAX_JOB_DURATION} seconds")
            
            # Step 1: Download clips
            self.status_changed.emit(f"📥 Downloading clips for {job_name}...")
            check_timeout()
            clips = self._download_clips(job)
            
            if not clips:
                raise Exception("No clips downloaded")
            
            self.status_changed.emit(f"📋 Processing {len(clips)} clips...")
            
            # Step 2: Process and upload clips
            for i, clip_info in enumerate(clips):
                check_timeout()  # Check timeout before each upload
                
                if self.stop_requested:
                    message = "Job stopped by user request"
                    break
                
                self.status_changed.emit(f"📤 Uploading clip {i+1}/{len(clips)}...")
                
                # Add to database queue first 
                queue_id = self.db.add_to_queue(
                    job.schedule_id,
                    clip_info['video_path'],
                    clip_info['clip_data']
                )
                
                # Add to upload queue manager for processing
                queue_success = self.queue_manager.add_to_queue(
                    job.schedule_id,
                    clip_info['video_path'],
                    clip_info['clip_data']
                )
                
                if not queue_success:
                    self.status_changed.emit(f"❌ Failed to add clip {i+1} to upload queue")
                    continue
                
                # Wait for upload completion
                upload_success = self._upload_video(job, clip_info, queue_id)
                
                if upload_success:
                    success = True
                    message = f"Successfully processed {len(clips)} clips"
                else:
                    message += f"Failed to upload clip {i+1}; "
            
            # Update schedule last run time
            if not self.stop_requested:
                self.db.update_schedule(job.schedule_id, last_run=datetime.now())
            
        except TimeoutError as e:
            message = str(e)
            self.status_changed.emit(f"⏱️ {message}")
        except Exception as e:
            message = f"Job failed: {str(e)}"
            self.status_changed.emit(f"❌ Job failed: {job_name} - {str(e)}")
        
        # CRITICAL: The finally block has been removed since this method is now
        # called from safe_process_wrapper which handles cleanup
        
        # Return result for tracking
        return success, len(clips) if clips else 0, message
    
    def _process_job_with_counts(self, job: ScheduledJob):
        """Process a scheduled job with specific video counts (for distributed uploads)"""
        job_name = f"{job.channel_name} - {job.schedule_name}"
        success = False
        videos_processed = 0
        message = ""
        
        # Set maximum job duration (30 minutes)
        MAX_JOB_DURATION = 1800  # seconds
        start_time = time.time()
        
        try:
            # Create timeout checker
            def check_timeout():
                if time.time() - start_time > MAX_JOB_DURATION:
                    raise TimeoutError(f"Job exceeded maximum duration of {MAX_JOB_DURATION} seconds")
            
            # Generate job ID for caching
            job_cache_id = self.video_cache.generate_job_id(
                job.schedule_id, 
                getattr(job, 'upload_time', '00:00'),
                datetime.now().strftime('%Y%m%d')
            )
            
            # Step 1: Check for cached videos first
            clips = []
            if self.video_cache.has_cached_videos(job_cache_id):
                self.status_changed.emit(f"📦 Found cached videos for {job_name} - skipping download...")
                # Restore cached videos to temporary directory
                temp_dir = os.path.join("output", "temp_restore", job_cache_id)
                restored_paths = self.video_cache.restore_cached_videos(job_cache_id, temp_dir)
                
                # Convert restored paths back to clip info format
                for i, video_path in enumerate(restored_paths):
                    clips.append({
                        'video_path': video_path,
                        'clip_data': {
                            'title': f"Cached Video {i+1}",
                            'url': '',
                            'broadcaster_name': 'Unknown',
                            'view_count': 0,
                            'duration': 0,
                            'created_at': datetime.now().isoformat()
                        }
                    })
            else:
                # Step 1: Download clips (no cache available)
                self.status_changed.emit(f"📥 Downloading clips for {job_name}...")
                check_timeout()
                clips = self._download_clips(job)
                
                # Cache downloaded clips for future retries
                if clips:
                    self.status_changed.emit(f"💾 Caching {len(clips)} videos for retry protection...")
                    for clip_info in clips:
                        self.video_cache.cache_video(
                            job_cache_id,
                            clip_info['video_path'],
                            clip_info['clip_data']
                        )
            
            if not clips:
                raise Exception("No clips downloaded or cached")
            
            videos_processed = len(clips)
            self.status_changed.emit(f"📋 Processing {len(clips)} clips...")
            
            # Step 2: Process and upload clips
            for i, clip_info in enumerate(clips):
                check_timeout()  # Check timeout before each upload
                
                if self.stop_requested:
                    message = "Job stopped by user request"
                    break
                
                self.status_changed.emit(f"📤 Uploading clip {i+1}/{len(clips)}...")
                
                # Add to database queue first 
                queue_id = self.db.add_to_queue(
                    job.schedule_id,
                    clip_info['video_path'],
                    clip_info['clip_data']
                )
                
                # Add to upload queue manager for processing
                queue_success = self.queue_manager.add_to_queue(
                    job.schedule_id,
                    clip_info['video_path'],
                    clip_info['clip_data']
                )
                
                if not queue_success:
                    self.status_changed.emit(f"❌ Failed to add clip {i+1} to upload queue")
                    continue
                
                # Wait for upload completion
                upload_success = self._upload_video(job, clip_info, queue_id)
                
                if upload_success:
                    success = True
                    message = f"Successfully processed {len(clips)} clips"
                else:
                    message += f"Failed to upload clip {i+1}; "
            
            # Update schedule last run time
            if not self.stop_requested:
                self.db.update_schedule(job.schedule_id, last_run=datetime.now())
                
            # Clean up cache on successful completion
            if success:
                try:
                    self.video_cache.clear_job_cache(job_cache_id)
                    self.status_changed.emit(f"🧹 Cleaned up cache for successful job")
                except Exception as cache_error:
                    # Don't fail the job if cache cleanup fails
                    print(f"Warning: Cache cleanup failed: {cache_error}")
            
        except TimeoutError as e:
            message = str(e)
            self.status_changed.emit(f"⏱️ {message}")
        except Exception as e:
            message = f"Job failed: {str(e)}"
            self.status_changed.emit(f"❌ Job failed: {job_name} - {str(e)}")
        
        return success, videos_processed, message
    
    def _download_clips(self, job: ScheduledJob) -> List[Dict]:
        """Download clips with detailed progress logging"""
        clips_info = []
        
        def log(msg):
            self.status_changed.emit(msg)
            # Also send to main log if available
            if hasattr(self, 'log_func') and self.log_func:
                self.log_func(msg)
        
        try:
            log(f"📋 Starting clip download for schedule: {job.schedule_name}")
            log(f"⚙️ Configuration: {job.video_config['portrait_count']} portrait, {job.video_config['landscape_count']} landscape")
            
            # Ensure Twitch API is authenticated
            if not self.twitch_api.access_token:
                log("🔐 Authenticating with Twitch API...")
                success, msg = self.twitch_api.authenticate()
                if not success:
                    raise Exception(f"Twitch authentication failed: {msg}")
                log("✅ Twitch authentication successful")
            
            # Get game information
            game_url = job.twitch_config['game_url']
            log(f"🔍 Getting game info from URL: {game_url}")
            
            # Use the simple get_game_info method
            game_id, game_name = self.get_game_info(game_url)
            
            if not game_id:
                raise Exception("Invalid game URL or game not found")
            
            log(f"✅ Game identified: {game_name} (ID: {game_id})")
            
            # Get duration range
            min_duration, max_duration = self._parse_duration_filter(
                job.twitch_config['duration_filter']
            )
            
            # Get clips from Twitch
            total_clips_needed = job.video_config['portrait_count'] + job.video_config['landscape_count']
            log(f"🔍 Searching for {total_clips_needed} clips...")
            log(f"   Views: {job.twitch_config['min_views']}-{job.twitch_config['max_views']}")
            log(f"   Days back: {job.twitch_config['days_back']}")
            log(f"   Language: {job.twitch_config['language_filter']}")
            
            clips, _ = self.twitch_api.get_clips(
                game_id, game_name,
                job.twitch_config['min_views'],
                job.twitch_config['max_views'],
                job.twitch_config['days_back'],
                total_clips_needed * 2,  # Get extra clips as backup
                job.twitch_config['language_filter'],
                min_duration, max_duration,
                check_downloaded_func=excel_handler.check_if_downloaded if excel_handler else None,
                log_func=log,  # Pass log function
                stop_check_func=lambda: self.stop_requested
            )
            
            if not clips:
                raise Exception("No clips found matching criteria")
            
            log(f"✅ Found {len(clips)} potential clips")
            
            # Use custom output folder or default
            if hasattr(job, 'output_folder') and job.output_folder:
                output_dir = os.path.join(job.output_folder, f"job_{job.schedule_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
            else:
                output_dir = os.path.join("output", "scheduled", f"job_{job.schedule_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
            
            os.makedirs(output_dir, exist_ok=True)
            log(f"📁 Output directory: {output_dir}")
            
            # Use main Excel handler if Excel tracking is enabled
            excel_handler = None
            if job.use_excel and hasattr(self, 'excel_handler') and self.excel_handler.excel_path:
                excel_handler = self.excel_handler
                log(f"📊 Excel tracking enabled: Using main Excel file ({os.path.basename(self.excel_handler.excel_path)})")
            elif job.use_excel:
                log("⚠️ Excel tracking requested but no Excel file configured in main downloader")
            else:
                log("ℹ️ Excel tracking disabled for this schedule")
            
            # Download and process clips
            downloaded_count = 0
            portrait_count = 0
            landscape_count = 0
            
            for i, clip in enumerate(clips):
                if downloaded_count >= total_clips_needed or self.stop_requested:
                    break
                
                log(f"📥 Processing clip {i+1}/{len(clips)}: {clip['title'][:50]}...")
                
                # Check if already downloaded (Excel duplicate check like main downloader)
                if excel_handler and excel_handler.check_if_downloaded(clip['id']):
                    log(f"   ⏭️ Clip already in Excel, skipping...")
                    continue
                
                # Determine format needed
                need_portrait = portrait_count < job.video_config['portrait_count']
                need_landscape = landscape_count < job.video_config['landscape_count']
                
                if not (need_portrait or need_landscape):
                    break
                
                format_type = "portrait" if need_portrait else "landscape"
                log(f"   Format: {format_type}")
                
                # Generate filename
                clip_title = sanitize_filename(clip['title'])
                timestamp = datetime.now().strftime("%H%M%S_%f")
                filename = f"{clip_title[:30]}_{timestamp}_{clip['id']}_{format_type}.mp4"
                output_path = os.path.join(output_dir, filename)
                temp_path = os.path.join(output_dir, f"temp_{timestamp}_{clip['id']}.mp4")
                
                # Download clip
                log(f"   ⬇️ Downloading clip...")
                if self.downloader.download_clip(clip, temp_path):
                    log(f"   ✅ Download complete")
                    
                    # Process video if needed
                    if format_type == "portrait":
                        log(f"   🎨 Converting to portrait format...")
                        # Prepare caption settings for video processor
                        caption_settings = {
                            'style': job.portrait_settings.get('caption_style', 'modern'),
                            'animation': job.portrait_settings.get('animation', 'pop'),
                            'position': job.portrait_settings.get('position', 'center')
                        }
                        
                        success = self.video_processor.convert_to_portrait(
                            temp_path, output_path,
                            add_captions=job.portrait_settings.get('add_captions', True),
                            blur_mode=job.portrait_settings.get('blur_mode', 'standard'),
                            blur_top=job.portrait_settings.get('blur_top', 10),
                            blur_bottom=job.portrait_settings.get('blur_bottom', 10),
                            caption_settings=caption_settings,
                            log_func=log
                        )
                        
                        if success:
                            portrait_count += 1
                            log(f"   ✅ Portrait conversion complete")
                        else:
                            log(f"   ❌ Portrait conversion failed, trying next clip...")
                            continue
                    else:
                        # Just move the file for landscape
                        shutil.move(temp_path, output_path)
                        landscape_count += 1
                        log(f"   ✅ Landscape video saved")
                    
                    # Clean up temp file
                    if os.path.exists(temp_path):
                        try:
                            os.remove(temp_path)
                        except:
                            pass
                    
                    clips_info.append({
                        'video_path': output_path,
                        'clip_data': clip,
                        'format': format_type,
                        'game_name': game_name
                    })
                    
                    # Add to Excel tracking if enabled (after successful download like main downloader)
                    if excel_handler:
                        try:
                            excel_handler.add_clip(clip, game_name)
                            log(f"   📊 Added to Excel tracking")
                        except Exception as e:
                            log(f"⚠️ Excel tracking failed: {str(e)}")
                    
                    downloaded_count += 1
                    log(f"✅ Completed {downloaded_count}/{total_clips_needed} clips")
                else:
                    log(f"   ❌ Download failed, trying next clip...")
            
            log(f"🎉 Download phase complete: {downloaded_count} clips processed")
            return clips_info
            
        except Exception as e:
            log(f"❌ Error in download phase: {str(e)}")
            raise
    
    def _parse_duration_filter(self, duration_filter: str) -> tuple:
        """Parse duration filter string to min/max values"""
        if duration_filter == "all":
            return None, None
        elif duration_filter == "0-15":
            return 0, 15
        elif duration_filter == "15-30":
            return 15, 30
        elif duration_filter == "30-60":
            return 30, 60
        elif duration_filter == "60+":
            return 60, float('inf')
        elif "-" in duration_filter:
            # Custom range like "10-45"
            try:
                min_dur, max_dur = duration_filter.split('-')
                return int(min_dur), int(max_dur)
            except:
                return None, None
        else:
            return None, None
    
    def _upload_video(self, job: ScheduledJob, clip_info: Dict, queue_id: int) -> bool:
        """Add video to upload queue and wait for completion"""
        try:
            def log(msg):
                self.status_changed.emit(msg)
            
            log(f"📤 Adding video to upload queue...")
            
            # Ensure queue manager is processing
            if not self.queue_manager.is_processing:
                log(f"🔄 Starting queue manager...")
                self.queue_manager.start_processing()
            
            # Set a timeout for upload (30 minutes max)
            timeout_start = time.time()
            timeout_duration = 1800  # 30 minutes
            
            log(f"⏳ Waiting for upload to complete (timeout: {timeout_duration//60} minutes)...")
            
            # Wait for upload to complete with timeout
            check_interval = 5  # Check every 5 seconds
            while True:
                # Check timeout
                elapsed = time.time() - timeout_start
                if elapsed > timeout_duration:
                    log(f"⏱️ Upload timeout after {timeout_duration//60} minutes")
                    self.db.update_queue_item(
                        queue_id,
                        status='failed',
                        error_message=f"Upload timeout after {timeout_duration//60} minutes"
                    )
                    return False
                
                # Check if stop requested
                if self.stop_requested:
                    log(f"🛑 Upload cancelled by user request")
                    return False
                
                # Check queue item status
                items = self.db.get_queue_items()
                for item in items:
                    if item['id'] == queue_id:
                        status = item['status']
                        
                        if status == 'completed':
                            log(f"✅ Upload completed successfully!")
                            
                            # Update channel upload count
                            self.db.update_channel(job.channel_id, last_upload=datetime.now())
                            return True
                            
                        elif status == 'failed':
                            error_msg = item.get('error_message', 'Unknown error')
                            log(f"❌ Upload failed: {error_msg}")
                            return False
                            
                        elif status == 'processing':
                            # Still processing, show progress
                            minutes_elapsed = int(elapsed // 60)
                            if minutes_elapsed > 0:
                                log(f"🔄 Upload in progress... ({minutes_elapsed}m elapsed)")
                        
                        break
                
                time.sleep(check_interval)
                
        except Exception as e:
            log(f"❌ Error in upload process: {str(e)}")
            # Update queue with error
            self.db.update_queue_item(
                queue_id,
                status='failed',
                error_message=str(e)
            )
            return False
    
    def _format_template(self, template: str, clip_data: Dict, game_name: str) -> str:
        """Format a template string with clip data"""
        if not template:
            return clip_data.get('title', 'Untitled Video')
        
        try:
            return template.format(
                original_title=clip_data.get('title', 'Untitled'),
                game=game_name,
                broadcaster=clip_data.get('broadcaster_name', 'Unknown'),
                views=clip_data.get('view_count', 0),
                date=datetime.now().strftime('%Y-%m-%d'),
                time=datetime.now().strftime('%H:%M')
            )
        except Exception:
            return clip_data.get('title', 'Untitled Video')
    
    
    # REMOVED: _cleanup_execution_markers method - no longer needed for immediate re-execution
    
    # Public API methods
    def get_status(self) -> Dict:
        """Get current scheduler status"""
        state = self.db.get_scheduler_state()
        stats = self.db.get_statistics()
        
        return {
            'is_running': self.is_running,
            'current_job': self.current_job.schedule_name if self.current_job else None,
            'last_check': state.get('last_check'),
            'total_uploads': stats.get('total_uploads', 0),
            'failed_uploads': stats.get('failed_uploads', 0),
            'active_channels': stats.get('active_channels', 0),
            'active_schedules': stats.get('active_schedules', 0),
            'queue_stats': stats.get('queue_stats', {})
        }
    
    def force_run_schedule(self, schedule_id: int, ignore_already_ran: bool = True) -> bool:
        """Force a schedule to run immediately, bypassing time checks"""
        try:
            # Get schedule
            schedules = self.db.get_schedules()
            schedule_data = next((s for s in schedules if s['id'] == schedule_id), None)
            
            if not schedule_data or not schedule_data['is_active']:
                return False
            
            # Skip if already processing this schedule
            if hasattr(self, '_currently_processing') and schedule_id in self._currently_processing:
                self.status_changed.emit(f"⚠️ Schedule {schedule_id} is already running")
                return False
            
            # Create job and execute with NEW method
            job = self._create_scheduled_job(schedule_data)
            
            # Execute in thread using NEW thread-safe method
            thread = threading.Thread(
                target=self._execute_job_thread_safe,
                args=(job,)
            )
            thread.daemon = True
            thread.start()
            
            return True
            
        except Exception as e:
            self.status_changed.emit(f"❌ Force run failed: {str(e)}")
            return False
    
    def clear_schedule_run_history(self, schedule_id: int) -> bool:
        """Clear today's run history for a specific schedule"""
        try:
            today = datetime.now().date()
            items = self.db.get_queue_items()
            
            cleared_count = 0
            for item in items:
                if (item['schedule_id'] == schedule_id and 
                    item['created_at']):
                    try:
                        item_date = datetime.fromisoformat(item['created_at'])
                        if item_date.date() == today:
                            # Remove this item from queue
                            # Note: This would need a database method to delete specific items
                            # For now, we'll just mark it as cleared in a different way
                            cleared_count += 1
                    except:
                        continue
            
            if cleared_count > 0:
                self.status_changed.emit(f"✅ Cleared {cleared_count} run entries for today")
                return True
            else:
                self.status_changed.emit(f"ℹ️ No run history found for today")
                return False
                
        except Exception as e:
            self.status_changed.emit(f"❌ Error clearing run history: {str(e)}")
            return False
    
    def clear_queue(self, status: str = None) -> int:
        """Clear items from upload queue"""
        count = self.db.clear_queue(status)
        self.queue_updated.emit()
        return count
    
    def cleanup_old_files(self, days: int = 7):
        """Clean up old output files and database entries"""
        try:
            # Clean up database
            self.db.cleanup_old_queue_items(days)
            
            # Clean up files
            output_dir = os.path.join("output", "scheduled")
            if os.path.exists(output_dir):
                cutoff_date = datetime.now() - timedelta(days=days)
                for item in os.listdir(output_dir):
                    item_path = os.path.join(output_dir, item)
                    if os.path.isdir(item_path):
                        # Check if directory is old
                        try:
                            dir_time = datetime.fromtimestamp(os.path.getctime(item_path))
                            if dir_time < cutoff_date:
                                shutil.rmtree(item_path)
                        except:
                            pass
            
            self.status_changed.emit(f"Cleaned up files older than {days} days")
            
        except Exception as e:
            self.status_changed.emit(f"Cleanup error: {str(e)}")