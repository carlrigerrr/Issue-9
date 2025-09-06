import sqlite3
import os
import json
from datetime import datetime
from typing import Optional, List, Dict, Tuple
from config import YOUTUBE_DATABASE_FILE

class YouTubeSchedulerDB:
    """Database manager for YouTube scheduler functionality"""
    
    def __init__(self, db_path: str = None):
        self.db_path = db_path or YOUTUBE_DATABASE_FILE
        self.ensure_database_exists()
    
    def ensure_database_exists(self):
        """Create database and tables if they don't exist"""
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("PRAGMA foreign_keys = ON")
            self.create_tables(conn)
    
    def create_tables(self, conn):
        """Create all required tables"""
        
        # Check if we need to migrate existing tables
        self._migrate_tables(conn)
        
        # YouTube Channels Table
        conn.execute("""
        CREATE TABLE IF NOT EXISTS channels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_name TEXT UNIQUE NOT NULL,
            credentials_file TEXT NOT NULL,
            is_active BOOLEAN DEFAULT 1,
            created_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_upload TIMESTAMP,
            upload_count INTEGER DEFAULT 0
        )
        """)
        
        # Upload Schedules Table
        conn.execute("""
        CREATE TABLE IF NOT EXISTS schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id INTEGER NOT NULL,
            schedule_name TEXT NOT NULL,
            is_active BOOLEAN DEFAULT 1,
            
            -- Schedule Settings
            days_of_week TEXT NOT NULL,  -- JSON: ["Monday", "Tuesday"]
            upload_time TEXT NOT NULL,   -- "14:00" (24-hour format)
            
            -- Video Settings
            videos_per_upload INTEGER DEFAULT 1,
            portrait_count INTEGER DEFAULT 0,
            landscape_count INTEGER DEFAULT 1,
            
            -- Twitch Source Settings
            game_url TEXT,
            min_views INTEGER DEFAULT 100,
            max_views INTEGER DEFAULT 5000,
            days_back INTEGER DEFAULT 7,
            language_filter TEXT DEFAULT 'all',
            duration_filter TEXT DEFAULT 'all',
            
            -- Portrait Settings (JSON)
            portrait_settings TEXT,
            
            -- YouTube Settings
            privacy_status TEXT DEFAULT 'private',
            title_template TEXT,
            description_template TEXT,
            tags TEXT,  -- Comma-separated
            
            -- Additional settings
            use_excel BOOLEAN DEFAULT 1,
            output_folder TEXT,
            
            created_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_run TIMESTAMP,
            
            FOREIGN KEY (channel_id) REFERENCES channels(id) ON DELETE CASCADE
        )
        """)
        
        # Upload Queue Table
        conn.execute("""
        CREATE TABLE IF NOT EXISTS upload_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            schedule_id INTEGER NOT NULL,
            video_path TEXT NOT NULL,
            clip_data TEXT,  -- JSON
            status TEXT DEFAULT 'pending',  -- pending, processing, completed, failed
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            uploaded_at TIMESTAMP,
            youtube_video_id TEXT,
            youtube_url TEXT,
            error_message TEXT,
            retry_count INTEGER DEFAULT 0,
            
            FOREIGN KEY (schedule_id) REFERENCES schedules(id) ON DELETE CASCADE
        )
        """)
        
        # Scheduler State Table
        conn.execute("""
        CREATE TABLE IF NOT EXISTS scheduler_state (
            id INTEGER PRIMARY KEY,
            is_running BOOLEAN DEFAULT 0,
            started_at TIMESTAMP,
            last_check TIMESTAMP,
            total_uploads INTEGER DEFAULT 0,
            failed_uploads INTEGER DEFAULT 0
        )
        """)
        
        # REMOVED: Complex tracking tables for simplified approach
        # - schedule_times (multiple upload times per schedule)
        # - schedule_executions (execution history tracking) 
        # - daily_video_allocation (video distribution state)
        # - video_reservations (two-phase allocation system)
        
        # Initialize scheduler state if not exists
        conn.execute("""
        INSERT OR IGNORE INTO scheduler_state (id, is_running, total_uploads, failed_uploads)
        VALUES (1, 0, 0, 0)
        """)
        
        conn.commit()
    
    # Channel Management
    def add_channel(self, channel_name: str, credentials_file: str) -> int:
        """Add a new YouTube channel"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
            INSERT INTO channels (channel_name, credentials_file, created_date)
            VALUES (?, ?, ?)
            """, (channel_name, credentials_file, datetime.now()))
            conn.commit()
            return cursor.lastrowid
    
    def get_channels(self) -> List[Dict]:
        """Get all YouTube channels"""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("""
            SELECT * FROM channels ORDER BY created_date DESC
            """)
            return [dict(row) for row in cursor.fetchall()]
    
    def get_channel(self, channel_id: int) -> Optional[Dict]:
        """Get a specific channel by ID"""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("SELECT * FROM channels WHERE id = ?", (channel_id,))
            row = cursor.fetchone()
            return dict(row) if row else None
    
    def update_channel(self, channel_id: int, **kwargs) -> bool:
        """Update channel information"""
        if not kwargs:
            return False
            
        set_clause = ", ".join([f"{key} = ?" for key in kwargs.keys()])
        values = list(kwargs.values()) + [channel_id]
        
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute(f"""
            UPDATE channels SET {set_clause} WHERE id = ?
            """, values)
            conn.commit()
            return cursor.rowcount > 0
    
    def delete_channel(self, channel_id: int) -> bool:
        """Delete a channel and all its schedules"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("DELETE FROM channels WHERE id = ?", (channel_id,))
            conn.commit()
            return cursor.rowcount > 0
    
    # Schedule Management
    def add_schedule(self, channel_id: int, schedule_config: Dict) -> int:
        """Add a new upload schedule"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
            INSERT INTO schedules (
                channel_id, schedule_name, days_of_week, upload_time,
                videos_per_upload, portrait_count, landscape_count,
                game_url, min_views, max_views, days_back,
                language_filter, duration_filter, portrait_settings,
                privacy_status, title_template, description_template, tags,
                use_excel, output_folder
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                channel_id,
                schedule_config.get('schedule_name'),
                json.dumps(schedule_config.get('days_of_week', [])),
                schedule_config.get('upload_time'),
                schedule_config.get('videos_per_upload', 1),
                schedule_config.get('portrait_count', 0),
                schedule_config.get('landscape_count', 1),
                schedule_config.get('game_url'),
                schedule_config.get('min_views', 100),
                schedule_config.get('max_views', 5000),
                schedule_config.get('days_back', 7),
                schedule_config.get('language_filter', 'all'),
                schedule_config.get('duration_filter', 'all'),
                json.dumps(schedule_config.get('portrait_settings', {})),
                schedule_config.get('privacy_status', 'private'),
                schedule_config.get('title_template'),
                schedule_config.get('description_template'),
                schedule_config.get('tags', ''),
                schedule_config.get('use_excel', True),
                schedule_config.get('output_folder')
            ))
            conn.commit()
            return cursor.lastrowid
    
    def get_schedules(self, channel_id: int = None) -> List[Dict]:
        """Get schedules for a channel or all schedules"""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            if channel_id:
                cursor = conn.execute("""
                SELECT s.*, c.channel_name 
                FROM schedules s 
                JOIN channels c ON s.channel_id = c.id 
                WHERE s.channel_id = ? 
                ORDER BY s.created_date DESC
                """, (channel_id,))
            else:
                cursor = conn.execute("""
                SELECT s.*, c.channel_name 
                FROM schedules s 
                JOIN channels c ON s.channel_id = c.id 
                ORDER BY s.created_date DESC
                """)
            
            schedules = []
            for row in cursor.fetchall():
                schedule = dict(row)
                # Parse JSON fields
                schedule['days_of_week'] = json.loads(schedule['days_of_week'])
                schedule['portrait_settings'] = json.loads(schedule['portrait_settings'])
                schedules.append(schedule)
            return schedules
    
    def get_active_schedules(self) -> List[Dict]:
        """Get all active schedules"""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("""
            SELECT s.*, c.channel_name, c.credentials_file, c.is_active as channel_active
            FROM schedules s 
            JOIN channels c ON s.channel_id = c.id 
            WHERE s.is_active = 1 AND c.is_active = 1
            ORDER BY s.upload_time
            """)
            
            schedules = []
            for row in cursor.fetchall():
                schedule = dict(row)
                schedule['days_of_week'] = json.loads(schedule['days_of_week'])
                schedule['portrait_settings'] = json.loads(schedule['portrait_settings'])
                schedules.append(schedule)
            return schedules
    
    def update_schedule(self, schedule_id: int, **kwargs) -> bool:
        """Update schedule configuration"""
        if not kwargs:
            return False
            
        # Handle JSON fields
        if 'days_of_week' in kwargs:
            kwargs['days_of_week'] = json.dumps(kwargs['days_of_week'])
        if 'portrait_settings' in kwargs:
            kwargs['portrait_settings'] = json.dumps(kwargs['portrait_settings'])
            
        set_clause = ", ".join([f"{key} = ?" for key in kwargs.keys()])
        values = list(kwargs.values()) + [schedule_id]
        
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute(f"""
            UPDATE schedules SET {set_clause} WHERE id = ?
            """, values)
            conn.commit()
            return cursor.rowcount > 0
    
    def delete_schedule(self, schedule_id: int) -> bool:
        """Delete a schedule"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
            conn.commit()
            return cursor.rowcount > 0
    
    # Queue Management
    def add_to_queue(self, schedule_id: int, video_path: str, clip_data: Dict) -> int:
        """Add video to upload queue"""
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
            INSERT INTO upload_queue (schedule_id, video_path, clip_data, created_at)
            VALUES (?, ?, ?, ?)
            """, (schedule_id, video_path, json.dumps(clip_data), datetime.now()))
            conn.commit()
            return cursor.lastrowid
    
    def get_queue_items(self, status: str = None) -> List[Dict]:
        """Get items from upload queue"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.row_factory = sqlite3.Row
                if status:
                    cursor = conn.execute("""
                    SELECT q.*, s.schedule_name, c.channel_name 
                    FROM upload_queue q
                    JOIN schedules s ON q.schedule_id = s.id
                    JOIN channels c ON s.channel_id = c.id
                    WHERE q.status = ?
                    ORDER BY q.created_at ASC
                    """, (status,))
                else:
                    cursor = conn.execute("""
                    SELECT q.*, s.schedule_name, c.channel_name 
                    FROM upload_queue q
                    JOIN schedules s ON q.schedule_id = s.id
                    JOIN channels c ON s.channel_id = c.id
                    ORDER BY q.created_at DESC
                    """)
                
                items = []
                for row in cursor.fetchall():
                    item = dict(row)
                    item['clip_data'] = json.loads(item['clip_data']) if item['clip_data'] else {}
                    items.append(item)
                return items
        except sqlite3.OperationalError as e:
            # Table might not exist yet
            if "no such table" in str(e).lower():
                return []
            raise
        except Exception as e:
            print(f"Error in get_queue_items: {str(e)}")
            return []
    
    def update_queue_item(self, item_id: int, **kwargs) -> bool:
        """Update queue item status"""
        if not kwargs:
            return False
            
        set_clause = ", ".join([f"{key} = ?" for key in kwargs.keys()])
        values = list(kwargs.values()) + [item_id]
        
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute(f"""
            UPDATE upload_queue SET {set_clause} WHERE id = ?
            """, values)
            conn.commit()
            return cursor.rowcount > 0
    
    def clear_queue(self, status: str = None) -> int:
        """Clear queue items by status"""
        with sqlite3.connect(self.db_path) as conn:
            if status:
                cursor = conn.execute("DELETE FROM upload_queue WHERE status = ?", (status,))
            else:
                cursor = conn.execute("DELETE FROM upload_queue")
            conn.commit()
            return cursor.rowcount
    
    # Scheduler State Management
    def get_scheduler_state(self) -> Dict:
        """Get scheduler state"""
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.execute("SELECT * FROM scheduler_state WHERE id = 1")
            row = cursor.fetchone()
            return dict(row) if row else {}
    
    def update_scheduler_state(self, **kwargs) -> bool:
        """Update scheduler state"""
        if not kwargs:
            return False
            
        set_clause = ", ".join([f"{key} = ?" for key in kwargs.keys()])
        values = list(kwargs.values())
        
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute(f"""
            UPDATE scheduler_state SET {set_clause} WHERE id = 1
            """, values)
            conn.commit()
            return cursor.rowcount > 0
    
    # Utility Methods
    def get_statistics(self) -> Dict:
        """Get scheduler statistics"""
        with sqlite3.connect(self.db_path) as conn:
            # Channel count
            cursor = conn.execute("SELECT COUNT(*) FROM channels WHERE is_active = 1")
            active_channels = cursor.fetchone()[0]
            
            # Schedule count
            cursor = conn.execute("SELECT COUNT(*) FROM schedules WHERE is_active = 1")
            active_schedules = cursor.fetchone()[0]
            
            # Queue stats
            cursor = conn.execute("SELECT status, COUNT(*) FROM upload_queue GROUP BY status")
            queue_stats = dict(cursor.fetchall())
            
            # Upload stats
            cursor = conn.execute("SELECT COUNT(*) FROM upload_queue WHERE status = 'completed'")
            total_uploads = cursor.fetchone()[0]
            
            cursor = conn.execute("SELECT COUNT(*) FROM upload_queue WHERE status = 'failed'")
            failed_uploads = cursor.fetchone()[0]
            
            return {
                'active_channels': active_channels,
                'active_schedules': active_schedules,
                'queue_stats': queue_stats,
                'total_uploads': total_uploads,
                'failed_uploads': failed_uploads
            }
    
    def cleanup_old_queue_items(self, days: int = 7) -> int:
        """Clean up old completed/failed queue items"""
        cutoff_date = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        cutoff_date = cutoff_date.replace(day=cutoff_date.day - days)
        
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
            DELETE FROM upload_queue 
            WHERE status IN ('completed', 'failed') 
            AND created_at < ?
            """, (cutoff_date,))
            conn.commit()
            return cursor.rowcount
    
    # Schedule Time Management Methods
    # def add_schedule_time_with_allocation(self, schedule_id: int, upload_time: str, video_allocation: int) -> int:
    #     """Add a new upload time with video allocation"""
    #     with sqlite3.connect(self.db_path) as conn:
    #         cursor = conn.execute("""
    #         INSERT INTO schedule_times (schedule_id, upload_time, video_allocation)
    #         VALUES (?, ?, ?)
    #         """, (schedule_id, upload_time, video_allocation))
    #         conn.commit()
    #         return cursor.lastrowid

    # def get_schedule_times_with_allocation(self, schedule_id: int) -> List[Dict]:
    #     """Get all upload times with their video allocations"""
    #     with sqlite3.connect(self.db_path) as conn:
    #         conn.row_factory = sqlite3.Row
    #         cursor = conn.execute("""
    #         SELECT upload_time, video_allocation, is_active 
    #         FROM schedule_times 
    #         WHERE schedule_id = ? AND is_active = 1
    #         ORDER BY upload_time
    #         """, (schedule_id,))
    #         return [dict(row) for row in cursor.fetchall()]
    
    # def clear_schedule_times(self, schedule_id: int) -> bool:
    #     """Clear all time slots for a schedule"""
    #     with sqlite3.connect(self.db_path) as conn:
    #         cursor = conn.execute("DELETE FROM schedule_times WHERE schedule_id = ?", (schedule_id,))
    #         conn.commit()
    #         return cursor.rowcount > 0

    # def get_or_create_daily_allocation(self, schedule_id: int, date, 
    #                                   total_portrait: int, total_landscape: int) -> Dict:
    #     """Get or create daily video allocation for a schedule"""
    #     with sqlite3.connect(self.db_path) as conn:
    #         conn.row_factory = sqlite3.Row
    #         
    #         # Try to get existing allocation
    #         cursor = conn.execute("""
    #         SELECT * FROM daily_video_allocation 
    #         WHERE schedule_id = ? AND allocation_date = ?
    #         """, (schedule_id, date))
    #         
    #         row = cursor.fetchone()
    #         if row:
    #             return dict(row)
    #         
    #         # Create new allocation for the day
    #         cursor = conn.execute("""
    #         INSERT INTO daily_video_allocation 
    #         (schedule_id, allocation_date, total_portrait, total_landscape, 
    #          portrait_remaining, landscape_remaining)
    #         VALUES (?, ?, ?, ?, ?, ?)
    #         """, (schedule_id, date, total_portrait, total_landscape, 
    #               total_portrait, total_landscape))
    #         conn.commit()
    #         
    #         # Return the created allocation
    #         cursor = conn.execute("""
    #         SELECT * FROM daily_video_allocation 
    #         WHERE schedule_id = ? AND allocation_date = ?
    #         """, (schedule_id, date))
    #         return dict(cursor.fetchone())

    # def consume_video_allocation(self, schedule_id: int, date, 
    #                             portrait_count: int, landscape_count: int) -> Dict:
    #     """Consume videos from daily allocation"""
    #     with sqlite3.connect(self.db_path) as conn:
    #         # Get current allocation
    #         allocation = self.get_or_create_daily_allocation(schedule_id, date, 0, 0)
    #         
    #         # Calculate what we can actually consume
    #         portrait_to_consume = min(portrait_count, allocation['portrait_remaining'])
    #         landscape_to_consume = min(landscape_count, allocation['landscape_remaining'])
    #         
    #         # Update remaining counts
    #         conn.execute("""
    #         UPDATE daily_video_allocation 
    #         SET portrait_remaining = portrait_remaining - ?,
    #             landscape_remaining = landscape_remaining - ?,
    #             last_updated = CURRENT_TIMESTAMP
    #         WHERE schedule_id = ? AND allocation_date = ?
    #         """, (portrait_to_consume, landscape_to_consume, schedule_id, date))
    #         conn.commit()
    #         
    #         return {
    #             'portrait_consumed': portrait_to_consume,
    #             'landscape_consumed': landscape_to_consume,
    #             'portrait_remaining': allocation['portrait_remaining'] - portrait_to_consume,
    #             'landscape_remaining': allocation['landscape_remaining'] - landscape_to_consume
    #         }

    # def get_remaining_videos_for_day(self, schedule_id: int, date) -> Dict:
    #     """Get remaining video allocation for the day"""
    #     with sqlite3.connect(self.db_path) as conn:
    #         conn.row_factory = sqlite3.Row
    #         cursor = conn.execute("""
    #         SELECT portrait_remaining, landscape_remaining 
    #         FROM daily_video_allocation 
    #         WHERE schedule_id = ? AND allocation_date = ?
    #         """, (schedule_id, date))
    #         
    #         row = cursor.fetchone()
    #         if row:
    #             return dict(row)
    #         return {'portrait_remaining': 0, 'landscape_remaining': 0}

    # def reset_daily_allocation(self, schedule_id: int, date):
    #     """Reset daily allocation (useful for retries or manual reset)"""
    #     with sqlite3.connect(self.db_path) as conn:
    #         conn.execute("""
    #         DELETE FROM daily_video_allocation 
    #         WHERE schedule_id = ? AND allocation_date = ?
    #         """, (schedule_id, date))
    #         conn.commit()

    # def record_execution_with_video_count(self, schedule_id: int, upload_time: str, 
    #                                      videos_allocated: int, videos_processed: int,
    #                                      portrait_processed: int, landscape_processed: int,
    #                                      status: str = 'completed', error_message: str = None):
    #     """Record execution with detailed video count tracking"""
    #     today = datetime.now().date()
    #     with sqlite3.connect(self.db_path) as conn:
    #         conn.execute("""
    #         INSERT OR REPLACE INTO schedule_executions 
    #         (schedule_id, upload_time, execution_date, status, 
    #          videos_allocated, videos_processed, portrait_processed, 
    #          landscape_processed, error_message)
    #         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    #         """, (schedule_id, upload_time, today, status, videos_allocated, 
    #               videos_processed, portrait_processed, landscape_processed, error_message))
    #         conn.commit()
    
    # def reserve_video_allocation(self, schedule_id: int, date, 
    #                             portrait_count: int, landscape_count: int, 
    #                             job_name: str = None) -> Optional[int]:
    #     """Reserve videos without consuming them (Phase 1 of two-phase system)"""
    #     with sqlite3.connect(self.db_path) as conn:
    #         # Check if there are enough videos available
    #         allocation = self.get_or_create_daily_allocation(schedule_id, date, 0, 0)
    #         
    #         if (allocation['portrait_remaining'] < portrait_count or 
    #             allocation['landscape_remaining'] < landscape_count):
    #             return None  # Not enough videos available
    #         
    #         # Create reservation
    #         cursor = conn.execute("""
    #             INSERT INTO video_reservations 
    #             (schedule_id, reservation_date, portrait_reserved, landscape_reserved, 
    #              status, job_name)
    #             VALUES (?, ?, ?, ?, 'pending', ?)
    #         """, (schedule_id, date, portrait_count, landscape_count, job_name))
    #         
    #         reservation_id = cursor.lastrowid
    #         
    #         # Temporarily reduce available allocation
    #         conn.execute("""
    #             UPDATE daily_video_allocation 
    #             SET portrait_remaining = portrait_remaining - ?,
    #                 landscape_remaining = landscape_remaining - ?,
    #                 last_updated = CURRENT_TIMESTAMP
    #             WHERE schedule_id = ? AND allocation_date = ?
    #         """, (portrait_count, landscape_count, schedule_id, date))
    #         
    #         conn.commit()
    #         return reservation_id
    
    # def confirm_reservation(self, reservation_id: int) -> bool:
    #     """Confirm reservation and permanently consume allocation (Phase 2 - on success)"""
    #     with sqlite3.connect(self.db_path) as conn:
    #         # Update reservation status
    #         cursor = conn.execute("""
    #             UPDATE video_reservations 
    #             SET status = 'confirmed', confirmed_at = CURRENT_TIMESTAMP
    #             WHERE id = ? AND status = 'pending'
    #         """, (reservation_id,))
    #         
    #         if cursor.rowcount == 0:
    #             return False  # Reservation not found or already processed
    #             
    #         conn.commit()
    #         return True
    
    # def release_reservation(self, reservation_id: int) -> bool:
    #     """Release reservation and return videos to available pool (Phase 2 - on failure)"""
    #     with sqlite3.connect(self.db_path) as conn:
    #         # Get reservation details
    #         conn.row_factory = sqlite3.Row
    #         cursor = conn.execute("""
    #             SELECT schedule_id, reservation_date, portrait_reserved, landscape_reserved
    #             FROM video_reservations 
    #             WHERE id = ? AND status = 'pending'
    #         """, (reservation_id,))
    #         
    #         reservation = cursor.fetchone()
    #         if not reservation:
    #             return False  # Reservation not found or already processed
    #             
    #         # Return videos to available allocation
    #         conn.execute("""
    #             UPDATE daily_video_allocation 
    #             SET portrait_remaining = portrait_remaining + ?,
    #                 landscape_remaining = landscape_remaining + ?,
    #                 last_updated = CURRENT_TIMESTAMP
    #             WHERE schedule_id = ? AND allocation_date = ?
    #         """, (reservation['portrait_reserved'], reservation['landscape_reserved'],
    #               reservation['schedule_id'], reservation['reservation_date']))
    #         
    #         # Mark reservation as released
    #         conn.execute("""
    #             UPDATE video_reservations 
    #             SET status = 'released', released_at = CURRENT_TIMESTAMP
    #             WHERE id = ?
    #         """, (reservation_id,))
    #         
    #         conn.commit()
    #         return True

    # def has_executed_today(self, schedule_id: int, upload_time: str) -> bool:
    #     """Check if schedule has executed at specific time today"""
    #     today = datetime.now().date()
    #     with sqlite3.connect(self.db_path) as conn:
    #         cursor = conn.execute("""
    #         SELECT COUNT(*) FROM schedule_executions 
    #         WHERE schedule_id = ? AND upload_time = ? AND execution_date = ?
    #         """, (schedule_id, upload_time, today))
    #         return cursor.fetchone()[0] > 0

    def _migrate_tables(self, conn):
        """Migrate existing database tables to add new columns"""
        try:
            # Check if schedules table exists and get current columns
            cursor = conn.execute("PRAGMA table_info(schedules)")
            columns = [column[1] for column in cursor.fetchall()]
            
            if 'schedules' in [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]:
                # Table exists, check and add missing columns
                migrations_performed = False
                
                if 'use_excel' not in columns:
                    print("🔧 Migrating schedules table: Adding use_excel column...")
                    conn.execute("ALTER TABLE schedules ADD COLUMN use_excel BOOLEAN DEFAULT 1")
                    migrations_performed = True
                
                # excel_file_path column removed - not needed anymore
                
                if 'output_folder' not in columns:
                    print("🔧 Migrating schedules table: Adding output_folder column...")
                    conn.execute("ALTER TABLE schedules ADD COLUMN output_folder TEXT")
                    migrations_performed = True
                
                if migrations_performed:
                    conn.commit()
                    print("✅ Database migration completed successfully!")
        except Exception as e:
            print(f"Warning: Database migration failed: {str(e)}")