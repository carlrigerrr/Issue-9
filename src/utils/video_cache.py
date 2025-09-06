"""
Video Cache Management System

This module provides caching functionality for downloaded videos to avoid
redundant downloads when upload retries are needed.
"""

import os
import json
import shutil
import hashlib
from datetime import datetime, timedelta
from typing import Dict, List, Optional
from dataclasses import dataclass, asdict
from pathlib import Path

@dataclass
class CacheEntry:
    """Represents a cached video entry"""
    job_id: str
    original_path: str
    cached_path: str
    metadata: Dict
    cached_at: str
    file_size: int
    file_hash: str

class VideoCache:
    """Cache downloaded videos to avoid re-downloading"""
    
    def __init__(self, base_cache_dir: str = None):
        self.base_cache_dir = base_cache_dir or os.path.join("output", "cache", "scheduled")
        self.cache_index_file = os.path.join(self.base_cache_dir, "cache_index.json")
        
        # Ensure cache directory exists
        os.makedirs(self.base_cache_dir, exist_ok=True)
        
        # Load existing cache index
        self.cache_index = self._load_cache_index()
    
    def _load_cache_index(self) -> Dict[str, List[Dict]]:
        """Load cache index from disk"""
        if os.path.exists(self.cache_index_file):
            try:
                with open(self.cache_index_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except (json.JSONDecodeError, IOError):
                # If index is corrupted, start fresh
                return {}
        return {}
    
    def _save_cache_index(self):
        """Save cache index to disk"""
        try:
            with open(self.cache_index_file, 'w', encoding='utf-8') as f:
                json.dump(self.cache_index, f, indent=2, ensure_ascii=False)
        except IOError as e:
            print(f"Warning: Could not save cache index: {e}")
    
    def _calculate_file_hash(self, file_path: str) -> str:
        """Calculate SHA-256 hash of file"""
        hash_sha256 = hashlib.sha256()
        try:
            with open(file_path, "rb") as f:
                for chunk in iter(lambda: f.read(4096), b""):
                    hash_sha256.update(chunk)
            return hash_sha256.hexdigest()
        except IOError:
            return ""
    
    def _copy_to_cache(self, video_path: str, job_id: str) -> str:
        """Copy video to cache directory"""
        # Create job-specific cache directory
        job_cache_dir = os.path.join(self.base_cache_dir, job_id)
        os.makedirs(job_cache_dir, exist_ok=True)
        
        # Generate cache filename
        original_name = os.path.basename(video_path)
        cached_path = os.path.join(job_cache_dir, original_name)
        
        # Copy file
        shutil.copy2(video_path, cached_path)
        return cached_path
    
    def cache_video(self, job_id: str, video_path: str, metadata: Dict) -> Optional[CacheEntry]:
        """Cache a downloaded video"""
        if not os.path.exists(video_path):
            return None
        
        try:
            # Copy to cache
            cached_path = self._copy_to_cache(video_path, job_id)
            
            # Calculate file info
            file_size = os.path.getsize(video_path)
            file_hash = self._calculate_file_hash(video_path)
            
            # Create cache entry
            cache_entry = CacheEntry(
                job_id=job_id,
                original_path=video_path,
                cached_path=cached_path,
                metadata=metadata,
                cached_at=datetime.now().isoformat(),
                file_size=file_size,
                file_hash=file_hash
            )
            
            # Add to index
            if job_id not in self.cache_index:
                self.cache_index[job_id] = []
            
            self.cache_index[job_id].append(asdict(cache_entry))
            self._save_cache_index()
            
            return cache_entry
            
        except (OSError, IOError) as e:
            print(f"Error caching video {video_path}: {e}")
            return None
    
    def get_cached_videos(self, job_id: str) -> List[CacheEntry]:
        """Get cached videos for a job"""
        if job_id not in self.cache_index:
            return []
        
        cached_entries = []
        for entry_dict in self.cache_index[job_id]:
            try:
                # Verify cached file still exists
                if os.path.exists(entry_dict['cached_path']):
                    cached_entries.append(CacheEntry(**entry_dict))
                else:
                    # Remove invalid entry
                    print(f"Warning: Cached file not found: {entry_dict['cached_path']}")
            except (KeyError, TypeError):
                # Skip malformed entries
                continue
        
        return cached_entries
    
    def has_cached_videos(self, job_id: str) -> bool:
        """Check if job has any cached videos"""
        return len(self.get_cached_videos(job_id)) > 0
    
    def restore_cached_videos(self, job_id: str, target_dir: str) -> List[str]:
        """Restore cached videos to target directory for retry"""
        cached_videos = self.get_cached_videos(job_id)
        restored_paths = []
        
        os.makedirs(target_dir, exist_ok=True)
        
        for cache_entry in cached_videos:
            try:
                # Generate target path
                original_filename = os.path.basename(cache_entry.original_path)
                target_path = os.path.join(target_dir, original_filename)
                
                # Copy from cache to target
                shutil.copy2(cache_entry.cached_path, target_path)
                restored_paths.append(target_path)
                
            except (OSError, IOError) as e:
                print(f"Error restoring cached video {cache_entry.cached_path}: {e}")
        
        return restored_paths
    
    def clear_job_cache(self, job_id: str):
        """Clear cache for a specific job after success"""
        if job_id not in self.cache_index:
            return
        
        # Remove cached files
        for entry_dict in self.cache_index[job_id]:
            cached_path = entry_dict.get('cached_path', '')
            if cached_path and os.path.exists(cached_path):
                try:
                    os.remove(cached_path)
                except OSError as e:
                    print(f"Warning: Could not remove cached file {cached_path}: {e}")
        
        # Remove job cache directory if empty
        job_cache_dir = os.path.join(self.base_cache_dir, job_id)
        try:
            if os.path.exists(job_cache_dir):
                os.rmdir(job_cache_dir)
        except OSError:
            # Directory not empty or other issue - ignore
            pass
        
        # Remove from index
        del self.cache_index[job_id]
        self._save_cache_index()
    
    def cleanup_old_cache(self, max_age_hours: int = 24):
        """Clean up old cache entries"""
        cutoff_time = datetime.now() - timedelta(hours=max_age_hours)
        jobs_to_remove = []
        
        for job_id, entries in self.cache_index.items():
            for entry_dict in entries:
                try:
                    cached_at = datetime.fromisoformat(entry_dict['cached_at'])
                    if cached_at < cutoff_time:
                        jobs_to_remove.append(job_id)
                        break
                except (KeyError, ValueError):
                    # Invalid timestamp, mark for removal
                    jobs_to_remove.append(job_id)
                    break
        
        # Remove old jobs
        for job_id in jobs_to_remove:
            print(f"Cleaning up old cache for job: {job_id}")
            self.clear_job_cache(job_id)
    
    def get_cache_stats(self) -> Dict:
        """Get cache statistics"""
        total_jobs = len(self.cache_index)
        total_files = sum(len(entries) for entries in self.cache_index.values())
        total_size = 0
        
        for entries in self.cache_index.values():
            for entry_dict in entries:
                total_size += entry_dict.get('file_size', 0)
        
        return {
            'total_jobs': total_jobs,
            'total_files': total_files,
            'total_size_mb': round(total_size / 1024 / 1024, 2),
            'cache_dir': self.base_cache_dir
        }

    def generate_job_id(self, schedule_id: int, upload_time: str, date_str: str = None) -> str:
        """Generate unique job ID for caching"""
        if date_str is None:
            date_str = datetime.now().strftime('%Y%m%d')
        
        return f"schedule_{schedule_id}_{upload_time.replace(':', '')}_{date_str}"